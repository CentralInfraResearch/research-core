"""Read-only Research CI snapshot service over public GitHub Actions artifacts."""
from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "research-index.json"
API = "https://api.github.com"
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024
API_ORIGIN = ("https", "api.github.com", 443)


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        return scheme, host, -1
    return scheme, host, port if port is not None else (443 if scheme == "https" else 80)


class GitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep GitHub credentials on the GitHub API origin and require HTTPS redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme.lower() != "https" or not target.hostname:
            raise urllib.error.URLError("non_https_redirect")
        if target.username is not None or target.password is not None:
            raise urllib.error.URLError("redirect_credentials_not_allowed")

        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None

        if _origin(newurl) != API_ORIGIN:
            redirected.remove_header("Authorization")
        return redirected


def _github_urlopen(request, timeout=20):
    opener = urllib.request.build_opener(GitHubRedirectHandler())
    return opener.open(request, timeout=timeout)


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def response_digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


class GitHubReadError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


class GitHub:
    """Minimal GET-only GitHub client. Optional token is read from the environment."""
    def __init__(self, opener: Callable[..., Any] | None = None, token: str | None = None):
        self.opener = opener or _github_urlopen
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")

    def get(self, url: str, *, binary: bool = False) -> bytes:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "cir-research-mcp/0.1"}
        if self.token and url.startswith(API + "/"):
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self.opener(request, timeout=20) as response:
                data = response.read(MAX_ARCHIVE_BYTES + 1 if binary else MAX_JSON_BYTES + 1)
                limit = MAX_ARCHIVE_BYTES if binary else MAX_JSON_BYTES
                if len(data) > limit:
                    raise GitHubReadError("response_too_large")
                return data
        except urllib.error.HTTPError as error:
            raise GitHubReadError(f"http_{error.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise GitHubReadError("transport") from None

    def json(self, url: str) -> Any:
        try:
            return json.loads(self.get(url).decode("utf-8"), object_pairs_hook=_unique_pairs)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise GitHubReadError("invalid_json") from None


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


class ResearchService:
    def __init__(self, catalog_path: Path = DEFAULT_CATALOG, github: GitHub | None = None):
        self.github = github or GitHub()
        self.offline_archive: tuple[Path, str] | None = None
        archive_value = os.environ.get("CIR_RESEARCH_ARCHIVE")
        archive_digest = os.environ.get("CIR_RESEARCH_ARCHIVE_MANIFEST_SHA256")
        if archive_value or archive_digest:
            if not archive_value or not archive_digest or not re.fullmatch(r"[0-9a-f]{64}", archive_digest):
                raise ValueError("offline archive requires a path and an independently trusted manifest SHA-256")
            archive_path = Path(archive_value).resolve(strict=True)
            import sys
            sys.path.insert(0, str(ROOT / "tools"))
            import evidence_archive
            try:
                evidence_archive.verify_archive(archive_path, trusted_manifest_sha256=archive_digest)
            except (ValueError, OSError, KeyError, TypeError) as error:
                raise ValueError("offline evidence archive failed integrity verification") from error
            self.offline_archive = (archive_path, archive_digest)
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        projects = catalog.get("projects") if isinstance(catalog, dict) else None
        if not isinstance(projects, list) or len(projects) != 5:
            raise ValueError("pinned project catalog must contain exactly five projects")
        self.projects: dict[str, dict[str, str]] = {}
        for project in projects:
            if (not isinstance(project, dict) or not isinstance(project.get("id"), str)
                    or not isinstance(project.get("repository"), str)
                    or project["id"] in self.projects):
                raise ValueError("invalid project catalog")
            self.projects[project["id"]] = {"id": project["id"], "repository": project["repository"]}
        self.core = self._load_core()

    def _load_core(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools"))
        import research_ci
        return research_ci

    def _project(self, project_id: str) -> dict[str, str]:
        try:
            return self.projects[project_id]
        except KeyError:
            raise ValueError("unknown project_id") from None

    def _url(self, path: str) -> str:
        return API + path

    @staticmethod
    def _timestamp(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None
        return parsed

    def _get_snapshot(self, project_id: str, commit_sha: str, *, main_only: bool = False) -> dict[str, Any]:
        project = self._project(project_id)
        if not SHA40.fullmatch(commit_sha):
            raise ValueError("commit_sha must be a full lowercase Git SHA-1")
        owner, repo = project["repository"].split("/", 1)
        encoded_repo = urllib.parse.quote(project["repository"], safe="/")
        repo_info = self.github.json(self._url(f"/repos/{encoded_repo}"))
        if not isinstance(repo_info, dict):
            raise GitHubReadError("repository_metadata_invalid")
        repo_id = repo_info.get("id")
        if type(repo_id) is not int:
            raise GitHubReadError("repository_metadata_invalid")
        event_filter = "&event=push" if main_only else ""
        runs = self.github.json(self._url(
            f"/repos/{encoded_repo}/actions/runs?head_sha={commit_sha}{event_filter}&per_page=100"))
        if not isinstance(runs, dict) or not isinstance(runs.get("workflow_runs"), list):
            raise GitHubReadError("workflow_run_metadata_invalid")
        candidates = [run for run in runs.get("workflow_runs", [])
                      if isinstance(run, dict)
                      and run.get("head_sha") == commit_sha
                      and type(run.get("run_attempt")) is int and run["run_attempt"] >= 1
                      and (not main_only or run.get("head_branch") == repo_info.get("default_branch"))
                      and run.get("path") == ".github/workflows/research-integrity.yml"
                      and run.get("status") == "completed" and run.get("conclusion") == "success"]
        candidates.sort(key=lambda run: (run.get("run_number", 0), run.get("run_attempt", 0), run.get("id", 0)), reverse=True)
        artifact_name = f"cir-research-snapshot-{repo_id}-{commit_sha}"
        for run in candidates:
            run_id = run.get("id")
            if type(run_id) is not int:
                continue
            attempt = run["run_attempt"]
            data = self.github.json(self._url(f"/repos/{encoded_repo}/actions/runs/{run_id}/artifacts?per_page=100"))
            if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list):
                raise GitHubReadError("artifact_metadata_invalid")
            matches = [artifact for artifact in data.get("artifacts", [])
                       if isinstance(artifact, dict)
                       and artifact.get("name") == artifact_name
                       and isinstance(artifact.get("workflow_run"), dict)
                       and artifact["workflow_run"].get("id") == run_id]
            if not matches:
                continue
            if attempt == 1:
                attempt_matches = matches
            else:
                attempt_info = self.github.json(self._url(
                    f"/repos/{encoded_repo}/actions/runs/{run_id}/attempts/{attempt}"))
                started = self._timestamp(attempt_info.get("run_started_at")) if isinstance(attempt_info, dict) else None
                completed = self._timestamp(attempt_info.get("updated_at")) if isinstance(attempt_info, dict) else None
                if (not isinstance(attempt_info, dict) or attempt_info.get("id") != run_id
                        or attempt_info.get("run_attempt") != attempt
                        or attempt_info.get("head_sha") != commit_sha
                        or attempt_info.get("path") != run.get("path")
                        or attempt_info.get("head_branch") != run.get("head_branch")
                        or attempt_info.get("status") != "completed"
                        or attempt_info.get("conclusion") != "success"
                        or (main_only and attempt_info.get("head_branch") != repo_info.get("default_branch"))
                        or started is None or completed is None or completed < started):
                    raise GitHubReadError("workflow_attempt_metadata_invalid")
                attempt_matches = []
                for item in matches:
                    created = self._timestamp(item.get("created_at"))
                    if created is not None and started <= created <= completed:
                        attempt_matches.append(item)
            if len(attempt_matches) != 1:
                if attempt_matches:
                    raise GitHubReadError("artifact_attempt_ambiguous")
                continue
            artifact = attempt_matches[0]
            if artifact.get("expired") is not False:
                raise GitHubReadError("artifact_expired")
            artifact_id = artifact.get("id")
            if type(artifact_id) is not int:
                raise GitHubReadError("artifact_metadata_invalid")
            expected_digest = artifact.get("digest")
            if not isinstance(expected_digest, str) or not SHA256.fullmatch(expected_digest):
                raise GitHubReadError("artifact_digest_missing_or_invalid")
            archive = self.github.get(self._url(f"/repos/{encoded_repo}/actions/artifacts/{artifact_id}/zip"), binary=True)
            if expected_digest != "sha256:" + hashlib.sha256(archive).hexdigest():
                raise GitHubReadError("artifact_digest_mismatch")
            snapshot = self._unzip_snapshot(archive)
            expected = {"id": project_id, "repository": project["repository"]}
            try:
                self.core.verify_snapshot(snapshot, expected)
            except (ValueError, TypeError, KeyError, AttributeError):
                raise GitHubReadError("snapshot_integrity_failed") from None
            if snapshot.get("source_commit") != commit_sha:
                raise GitHubReadError("snapshot_revision_mismatch")
            return {"snapshot": snapshot, "provenance": {
                "repository": project["repository"], "source_commit": commit_sha,
                "workflow_run_id": run_id, "artifact_id": artifact_id,
                "workflow_run_attempt": attempt, "artifact_created_at": artifact.get("created_at"),
                "workflow_event": run.get("event"), "source_branch": run.get("head_branch"),
                "artifact_digest": artifact.get("digest"), "artifact_expires_at": artifact.get("expires_at"),
                "core_validation_scope": snapshot["validation"]["scope"],
            }}
        raise GitHubReadError("snapshot_unavailable")

    @staticmethod
    def _unzip_snapshot(data: bytes) -> dict[str, Any]:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if (len(entries) != 1 or entries[0].is_dir()
                        or entries[0].filename != "research-snapshot.json"):
                    raise GitHubReadError("artifact_layout_invalid")
                if entries[0].file_size > MAX_JSON_BYTES:
                    raise GitHubReadError("snapshot_too_large")
                payload = archive.read(entries[0])
                value = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_pairs)
                if not isinstance(value, dict):
                    raise GitHubReadError("snapshot_invalid")
                return value
        except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise GitHubReadError("artifact_invalid") from None

    def _result(self, status: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = {"status": status, **payload}
        result["response_sha256"] = response_digest(result)
        return result

    def pinned(self, project_id: str, commit_sha: str, record_id: str | None = None) -> dict[str, Any]:
        if self.offline_archive is not None:
            self._project(project_id)
            if not SHA40.fullmatch(commit_sha):
                raise ValueError("commit_sha must be a full lowercase Git SHA-1")
            import sys
            sys.path.insert(0, str(ROOT / "tools"))
            import evidence_archive
            archive_path, manifest_sha256 = self.offline_archive
            try:
                answer = evidence_archive.archive_pinned_response(
                    archive_path, project_id, commit_sha,
                    trusted_manifest_sha256=manifest_sha256, record_id=record_id)
            except (ValueError, OSError, KeyError, TypeError):
                return self._result("UNAVAILABLE", {"project_id": project_id,
                    "source_commit": commit_sha, "reason": "archive_integrity_failed"})
            return self._result(answer["status"], {key: value for key, value in answer.items()
                if key not in {"status", "response_sha256"}})
        try:
            fetched = self._get_snapshot(project_id, commit_sha)
            snapshot = fetched["snapshot"]
            records = snapshot["records"]
            if record_id is not None:
                records = [row for row in records if row["id"] == record_id]
                if not records:
                    return self._result("NOT_FOUND", {"project_id": project_id, "source_commit": commit_sha,
                                                       "record_id": record_id, "provenance": fetched["provenance"]})
            return self._result("AVAILABLE", {"project_id": project_id, "source_commit": commit_sha,
                "snapshot_sha256": snapshot["snapshot_sha256"], "validation": snapshot["validation"],
                "records": records, "provenance": fetched["provenance"]})
        except GitHubReadError as error:
            return self._result("UNAVAILABLE", {"project_id": project_id, "source_commit": commit_sha,
                                                 "reason": error.status})

    def latest(self, project_id: str, record_id: str | None = None) -> dict[str, Any]:
        project = self._project(project_id)
        try:
            repo = urllib.parse.quote(project["repository"], safe="/")
            metadata = self.github.json(self._url(f"/repos/{repo}"))
            if not isinstance(metadata, dict):
                raise GitHubReadError("repository_metadata_invalid")
            branch = metadata.get("default_branch")
            if not isinstance(branch, str) or not branch:
                raise GitHubReadError("default_branch_unavailable")
            commit = self.github.json(self._url(f"/repos/{repo}/commits/{urllib.parse.quote(branch, safe='')}"))
            if not isinstance(commit, dict):
                raise GitHubReadError("main_revision_unavailable")
            sha = commit.get("sha")
            if not isinstance(sha, str) or not SHA40.fullmatch(sha):
                raise GitHubReadError("main_revision_unavailable")
            try:
                fetched = self._get_snapshot(project_id, sha, main_only=True)
                snapshot = fetched["snapshot"]
                records = snapshot["records"]
                if record_id is not None:
                    records = [row for row in records if row["id"] == record_id]
                answer = self._result("AVAILABLE" if record_id is None or records else "NOT_FOUND", {
                    "project_id": project_id, "source_commit": sha,
                    "snapshot_sha256": snapshot["snapshot_sha256"], "validation": snapshot["validation"],
                    "records": records, "provenance": fetched["provenance"]
                })
            except GitHubReadError as error:
                answer = self._result("UNAVAILABLE", {"project_id": project_id,
                                                        "source_commit": sha, "reason": error.status})
            answer["resolved_at"] = datetime.now(timezone.utc).isoformat()
            answer["response_sha256"] = response_digest({k: v for k, v in answer.items() if k != "response_sha256"})
            return answer
        except GitHubReadError as error:
            return self._result("UNAVAILABLE", {"project_id": project_id, "reason": error.status})

    def aggregate_latest(self) -> dict[str, Any]:
        """Aggregate each project's exact current-main snapshot; missing inputs stay UNKNOWN."""
        responses: dict[str, dict[str, Any]] = {}
        try:
            with tempfile.TemporaryDirectory(prefix="cir-research-mcp-") as temp:
                inputs = []
                for project_id in sorted(self.projects):
                    project = self.projects[project_id]
                    repository = urllib.parse.quote(project["repository"], safe="/")
                    try:
                        metadata = self.github.json(self._url(f"/repos/{repository}"))
                        if not isinstance(metadata, dict) or not isinstance(metadata.get("default_branch"), str):
                            raise GitHubReadError("default_branch_unavailable")
                        branch = urllib.parse.quote(metadata["default_branch"], safe="")
                        commit = self.github.json(self._url(f"/repos/{repository}/commits/{branch}"))
                        sha = commit.get("sha") if isinstance(commit, dict) else None
                        if not isinstance(sha, str) or not SHA40.fullmatch(sha):
                            raise GitHubReadError("main_revision_unavailable")
                        fetched = self._get_snapshot(project_id, sha, main_only=True)
                        snapshot = fetched["snapshot"]
                        path = Path(temp) / f"{project_id}.json"
                        self.core.write_json(path, snapshot)
                        inputs.append(f"{project_id}={path}")
                        responses[project_id] = {"status": "AVAILABLE", "source_commit": sha,
                            "snapshot_sha256": snapshot["snapshot_sha256"], "provenance": fetched["provenance"]}
                    except (GitHubReadError, ValueError, OSError) as error:
                        responses[project_id] = {"status": "UNAVAILABLE", "source_commit": None,
                            "snapshot_sha256": None,
                            "reason": getattr(error, "status", "snapshot_integrity_failed")}
                aggregate = self.core.aggregate_snapshots(DEFAULT_CATALOG, inputs)
            status = "AVAILABLE" if aggregate["status"] == "COMPLETE" else "UNKNOWN"
            return self._result(status, {"aggregate": aggregate,
                "project_queries": {pid: {"status": response["status"],
                    "source_commit": response.get("source_commit"),
                    "snapshot_sha256": response.get("snapshot_sha256"),
                    "provenance": response.get("provenance"),
                    "reason": response.get("reason")} for pid, response in responses.items()}})
        except (GitHubReadError, OSError, ValueError, TypeError) as error:
            return self._result("UNAVAILABLE", {"reason": getattr(error, "status", "aggregate_failed")})

    def delta(self, project_id: str, before_commit: str, after_commit: str) -> dict[str, Any]:
        before = self.pinned(project_id, before_commit)
        after = self.pinned(project_id, after_commit)
        if before["status"] != "AVAILABLE" or after["status"] != "AVAILABLE":
            return self._result("UNAVAILABLE", {"project_id": project_id, "before": before, "after": after,
                                                 "reason": "one_or_both_snapshots_unavailable"})
        def keyed(rows):
            return {(row["kind"], row["id"]): row for row in rows}
        old, new = keyed(before["records"]), keyed(after["records"])
        added = [new[key] for key in sorted(new.keys() - old.keys())]
        removed = [old[key] for key in sorted(old.keys() - new.keys())]
        changed = [{"identity": {"kind": key[0], "id": key[1]}, "before": old[key], "after": new[key]}
                   for key in sorted(old.keys() & new.keys()) if canonical_bytes(old[key]) != canonical_bytes(new[key])]
        return self._result("AVAILABLE", {"project_id": project_id,
            "before_commit": before_commit, "after_commit": after_commit,
            "before_snapshot_sha256": before["snapshot_sha256"], "after_snapshot_sha256": after["snapshot_sha256"],
            "added": added, "changed": changed, "removed": removed})
