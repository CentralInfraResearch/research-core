#!/usr/bin/env python3
"""Fetch and verify one uploaded Actions artifact by its exact upload-time ID.

This module deliberately does not enumerate artifacts or select by name.  It
polls only the expected artifact ID for a bounded period, then checks the
artifact metadata, downloaded ZIP digest, sole snapshot member, snapshot seal,
and source revision before returning success.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Protocol

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ci

API_ORIGIN = "https://api.github.com"
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
ARTIFACT_ID = re.compile(r"[1-9][0-9]*\Z")


class ReadbackError(RuntimeError):
    pass


class ArtifactAPI(Protocol):
    def get_artifact(self, repository: str, artifact_id: str,
                     timeout: float | None = None) -> dict[str, Any]: ...
    def download_artifact(self, repository: str, artifact_id: str,
                          timeout: float | None = None) -> bytes: ...


class GitHubArtifactAPI:
    """Minimal REST client; bearer credentials are sent only to api.github.com."""

    def __init__(self, token: str, timeout: float = 20.0) -> None:
        if not token or "\n" in token or "\r" in token:
            raise ValueError("a valid GitHub token is required")
        self._token = token
        self._timeout = timeout

    def _api_request(self, path: str, timeout: float | None = None) -> tuple[int, bytes, dict[str, str]]:
        request = urllib.request.Request(
            API_ORIGIN + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self._token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "CIR-Research-Artifact-Readback/1",
            },
        )
        # Do not let urllib automatically follow redirects with Authorization.
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            response = opener.open(request, timeout=timeout or self._timeout)
        except urllib.error.HTTPError as error:
            try:
                return error.code, error.read(), dict(error.headers.items())
            finally:
                error.close()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ReadbackError(f"GitHub API transport failed ({type(error).__name__})") from None
        with response:
            return response.status, response.read(), dict(response.headers.items())

    def get_artifact(self, repository: str, artifact_id: str,
                     timeout: float | None = None) -> dict[str, Any]:
        status, body, _ = self._api_request(_artifact_path(repository, artifact_id), timeout)
        if status == 404:
            raise ArtifactNotVisible()
        if status in (401, 403):
            raise ReadbackError(f"GitHub artifact API denied access (HTTP {status})")
        if status != 200:
            raise ReadbackError(f"GitHub artifact metadata failed (HTTP {status})")
        try:
            value = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ReadbackError("GitHub artifact metadata was not valid JSON") from None
        if type(value) is not dict:
            raise ReadbackError("GitHub artifact metadata was not an object")
        return value

    def download_artifact(self, repository: str, artifact_id: str,
                          timeout: float | None = None) -> bytes:
        status, body, headers = self._api_request(
            _artifact_path(repository, artifact_id) + "/zip", timeout)
        if status == 404:
            raise ArtifactNotVisible()
        if status != 302:
            if status in (401, 403):
                raise ReadbackError(f"GitHub artifact download denied access (HTTP {status})")
            raise ReadbackError(f"GitHub artifact download did not redirect (HTTP {status})")
        location = headers.get("Location") or headers.get("location")
        parsed = urllib.parse.urlsplit(location or "")
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.fragment):
            raise ReadbackError("GitHub artifact download returned an unsafe redirect")
        # The signed URL is intentionally never included in an exception or log.
        request = urllib.request.Request(location, headers={"User-Agent": "CIR-Research-Artifact-Readback/1"})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self._timeout) as response:
                if response.status != 200:
                    raise ReadbackError(f"artifact storage download failed (HTTP {response.status})")
                return response.read()
        except ReadbackError:
            raise
        except urllib.error.HTTPError as error:
            raise ReadbackError(f"artifact storage download failed (HTTP {error.code})") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ReadbackError(f"artifact storage transport failed ({type(error).__name__})") from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class ArtifactNotVisible(Exception):
    """The exact artifact ID or its ZIP is not yet available (HTTP 404)."""


def _artifact_path(repository: str, artifact_id: str) -> str:
    parts = repository.split("/")
    if len(parts) != 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in parts):
        raise ValueError("repository must be owner/name")
    if not ARTIFACT_ID.fullmatch(artifact_id):
        raise ValueError("artifact ID must be a positive decimal integer")
    owner, name = (urllib.parse.quote(p, safe="") for p in parts)
    return f"/repos/{owner}/{name}/actions/artifacts/{artifact_id}"


def _validate_metadata(value: dict[str, Any], *, artifact_id: str,
                       expected_name: str, expected_digest: str,
                       repository_id: int, run_id: int, head_sha: str) -> None:
    if value.get("id") != int(artifact_id):
        raise ReadbackError("artifact API returned a different artifact ID")
    if value.get("name") != expected_name:
        raise ReadbackError("artifact name does not match the expected upload")
    if value.get("expired") is not False:
        raise ReadbackError("expected artifact is expired or has invalid expiry metadata")
    workflow_run = value.get("workflow_run")
    if type(workflow_run) is not dict:
        raise ReadbackError("artifact metadata lacks workflow run provenance")
    if (workflow_run.get("id") != run_id or workflow_run.get("head_sha") != head_sha
            or workflow_run.get("repository_id") != repository_id):
        raise ReadbackError("artifact metadata does not match the expected run and HEAD")
    api_digest = value.get("digest")
    if api_digest is not None and api_digest != "sha256:" + expected_digest:
        raise ReadbackError("artifact API digest differs from the upload digest")


def _extract_snapshot(archive: bytes, destination: Path) -> None:
    try:
        from io import BytesIO
        with zipfile.ZipFile(BytesIO(archive)) as zipped:
            entries = zipped.infolist()
            if len(entries) != 1 or entries[0].filename != "research-snapshot.json" or entries[0].is_dir():
                raise ReadbackError("artifact ZIP must contain only research-snapshot.json")
            payload = zipped.read(entries[0])
    except (zipfile.BadZipFile, KeyError, OSError):
        raise ReadbackError("artifact ZIP is invalid") from None
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(destination)


def readback(*, api: ArtifactAPI, repository: str, artifact_id: str,
             artifact_name: str, expected_digest: str, run_id: int,
             repository_id: int, head_sha: str, project_index: Path, destination: Path,
             timeout_seconds: float = 30.0, poll_interval: float = 1.0,
             clock=time.monotonic, sleep=time.sleep) -> dict[str, Any]:
    if not ARTIFACT_ID.fullmatch(artifact_id):
        raise ReadbackError("upload did not return a valid artifact ID")
    if not SHA256.fullmatch(expected_digest):
        raise ReadbackError("upload did not return a valid artifact SHA-256")
    if not SHA40.fullmatch(head_sha) or type(run_id) is not int or run_id < 1:
        raise ReadbackError("expected run ID or HEAD is invalid")
    if timeout_seconds <= 0 or poll_interval <= 0:
        raise ReadbackError("readback deadline and poll interval must be positive")

    deadline = clock() + timeout_seconds
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise ReadbackError("timed out waiting for the expected artifact ID")
        try:
            metadata = api.get_artifact(repository, artifact_id, timeout=remaining)
            break
        except ArtifactNotVisible:
            remaining = deadline - clock()
            if remaining <= 0:
                raise ReadbackError("timed out waiting for the expected artifact ID") from None
            sleep(min(poll_interval, remaining))
    _validate_metadata(metadata, artifact_id=artifact_id, expected_name=artifact_name,
                       expected_digest=expected_digest, repository_id=repository_id,
                       run_id=run_id, head_sha=head_sha)

    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise ReadbackError("timed out waiting for the expected artifact ZIP")
        try:
            archive = api.download_artifact(repository, artifact_id, timeout=remaining)
            break
        except ArtifactNotVisible:
            remaining = deadline - clock()
            if remaining <= 0:
                raise ReadbackError("timed out waiting for the expected artifact ZIP") from None
            sleep(min(poll_interval, remaining))
    actual_digest = hashlib.sha256(archive).hexdigest()
    if actual_digest != expected_digest:
        raise ReadbackError("artifact ZIP SHA-256 mismatch")
    _extract_snapshot(archive, destination)
    snapshot = research_ci.verify_snapshot_file(
        destination, project_index, repository, head_sha)
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--artifact-name", required=True)
    parser.add_argument("--artifact-digest", required=True,
                        help="upload-artifact output, as sha256:<hex> or <hex>")
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--repository-id", type=int, required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--project-index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--poll-interval-seconds", type=float, default=1.0)
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN", "")
    digest = args.artifact_digest.removeprefix("sha256:")
    try:
        api = GitHubArtifactAPI(token)
        snapshot = readback(
            api=api, repository=args.repository, artifact_id=args.artifact_id,
            artifact_name=args.artifact_name, expected_digest=digest,
            run_id=args.run_id, repository_id=args.repository_id,
            head_sha=args.head, project_index=args.project_index,
            destination=args.output, timeout_seconds=args.timeout_seconds,
            poll_interval=args.poll_interval_seconds)
    except (ReadbackError, ValueError, OSError, json.JSONDecodeError) as error:
        print(f"FAIL artifact readback: {error}", file=sys.stderr)
        raise SystemExit(2)
    print(f"PASS artifact readback: {snapshot['project_id']} {snapshot['source_commit']} {snapshot['snapshot_sha256']}")


if __name__ == "__main__":
    main()
