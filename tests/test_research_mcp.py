import io
import hashlib
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "mcp"))
import research_ci as ci
from research_service import GitHub, GitHubReadError, GitHubRedirectHandler, ResearchService, canonical_bytes
from mcp import Client, StdioServerParameters


def valid_snapshot(project_id="CIR-01", repository="CentralInfraResearch/merkle-ci", sha="1" * 40, records=None):
    records = records or []
    value = {
        "schema": ci.SNAPSHOT_SCHEMA,
        "schema_version": ci.SCHEMA_VERSION,
        "project_id": project_id,
        "repository": repository,
        "source_commit": sha,
        "index_schema_version": "0.1.0",
        "validation": {"result": "PASS", "scope": "structural_and_local_integrity_only"},
        "raw_files": [{"path": "research.json", "sha256": "a" * 64}],
        "records": records,
    }
    return ci.seal(value, "snapshot_sha256")


def zip_snapshot(value, filename="research-snapshot.json"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(filename, json.dumps(value))
    return buffer.getvalue()


class FakeGitHub:
    def __init__(self):
        self.responses = {}
        self.binary = {}
        self.urls = []

    def json(self, url):
        self.urls.append(url)
        if url not in self.responses:
            raise GitHubReadError("snapshot_unavailable")
        return self.responses[url]

    def get(self, url, *, binary=False):
        self.urls.append(url)
        if url not in self.binary:
            raise GitHubReadError("snapshot_unavailable")
        return self.binary[url]


class ResearchMCPServiceTests(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub()
        self.service = ResearchService(github=self.github)

    def test_redirect_preserves_auth_only_on_github_api_origin(self):
        handler = GitHubRedirectHandler()
        initial = urllib.request.Request(
            "https://api.github.com/repos/example/repo/artifact",
            headers={"Authorization": "Bearer test-token"}, method="GET")

        same_origin = handler.redirect_request(
            initial, None, 302, "Found", {}, "https://api.github.com/repos/example/repo/next")
        self.assertEqual(same_origin.get_header("Authorization"), "Bearer test-token")

        external = handler.redirect_request(
            initial, None, 302, "Found", {},
            "https://storage.example/download?sig=signed-url-marker")
        self.assertIsNone(external.get_header("Authorization"))

        returned_to_api = handler.redirect_request(
            external, None, 302, "Found", {}, "https://api.github.com/repos/example/repo/final")
        self.assertIsNone(returned_to_api.get_header("Authorization"))

    def test_redirect_rejects_non_https_and_embedded_credentials(self):
        handler = GitHubRedirectHandler()
        request = urllib.request.Request("https://api.github.com/repos/example/repo")
        with self.assertRaisesRegex(urllib.error.URLError, "non_https_redirect"):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "http://storage.example/download")
        with self.assertRaisesRegex(urllib.error.URLError, "redirect_credentials_not_allowed"):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "https://user:pass@storage.example/download")

    def test_http_errors_do_not_expose_token_or_signed_url(self):
        token = "token-marker-do-not-log"
        signed_url = "https://storage.example/download?sig=signed-url-marker"

        def fail_with_http_error(_request, timeout=20):
            raise urllib.error.HTTPError(signed_url, 401, "Unauthorized", {}, None)

        github = GitHub(opener=fail_with_http_error, token=token)
        with self.assertRaises(GitHubReadError) as caught:
            github.get("https://api.github.com/repos/example/repo/actions/artifacts/1/zip",
                       binary=True)
        self.assertEqual(caught.exception.status, "http_401")
        self.assertNotIn(token, str(caught.exception))
        self.assertNotIn("signed-url-marker", str(caught.exception))

    def test_pinned_uses_immutable_sha_and_returns_digest(self):
        project = "CIR-01"
        sha = "1" * 40
        snapshot = valid_snapshot(sha=sha)
        self.service._get_snapshot = lambda pid, rev: {
            "snapshot": snapshot,
            "provenance": {"repository": "CentralInfraResearch/merkle-ci", "source_commit": rev,
                           "workflow_run_id": 9, "artifact_id": 8, "artifact_digest": "sha256:test",
                           "artifact_expires_at": "2099-01-01T00:00:00Z",
                           "core_validation_scope": "structural_and_local_integrity_only"}}
        answer = self.service.pinned(project, sha)
        self.assertEqual(answer["status"], "AVAILABLE")
        self.assertEqual(answer["source_commit"], sha)
        self.assertEqual(answer["response_sha256"], ci.digest_bytes(canonical_bytes({k: v for k, v in answer.items() if k != "response_sha256"})))

    def test_expired_or_missing_snapshot_is_unavailable(self):
        self.service._get_snapshot = lambda *_: (_ for _ in ()).throw(GitHubReadError("artifact_expired"))
        answer = self.service.pinned("CIR-01", "1" * 40)
        self.assertEqual((answer["status"], answer["reason"]), ("UNAVAILABLE", "artifact_expired"))

    def test_delta_is_revision_pinned_and_deterministic(self):
        before = valid_snapshot(sha="1" * 40)
        after = valid_snapshot(sha="2" * 40)
        def fetch(_pid, sha):
            return {"snapshot": before if sha == "1" * 40 else after, "provenance": {"source_commit": sha}}
        self.service._get_snapshot = fetch
        one = self.service.delta("CIR-01", "1" * 40, "2" * 40)
        two = self.service.delta("CIR-01", "1" * 40, "2" * 40)
        self.assertEqual(one, two)
        self.assertEqual(one["status"], "AVAILABLE")
        self.assertEqual(one["added"], [])
        self.assertEqual(one["removed"], [])

    def test_snapshot_archive_requires_exact_single_member(self):
        snapshot = valid_snapshot()
        self.assertEqual(ResearchService._unzip_snapshot(zip_snapshot(snapshot)), snapshot)
        with self.assertRaises(GitHubReadError):
            ResearchService._unzip_snapshot(zip_snapshot(snapshot, "../research-snapshot.json"))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("research-snapshot.json", json.dumps(snapshot))
            archive.writestr("extra.txt", "unexpected")
        with self.assertRaises(GitHubReadError):
            ResearchService._unzip_snapshot(buffer.getvalue())

    def test_latest_fetches_only_successful_main_snapshot_and_checks_archive_digest(self):
        sha = "1" * 40
        project = "CentralInfraResearch/merkle-ci"
        encoded = project
        base = "https://api.github.com"
        run_url = f"{base}/repos/{encoded}/actions/runs?head_sha={sha}&event=push&per_page=100"
        artifact_url = f"{base}/repos/{encoded}/actions/runs/99/artifacts?per_page=100"
        archive_url = f"{base}/repos/{encoded}/actions/artifacts/7/zip"
        snapshot = valid_snapshot(sha=sha)
        archive = zip_snapshot(snapshot)
        self.github.responses[f"{base}/repos/{encoded}"] = {"id": 123, "default_branch": "main"}
        self.github.responses[f"{base}/repos/{encoded}/commits/main"] = {"sha": sha}
        self.github.responses[run_url] = {"workflow_runs": [
            {"id": 98, "head_sha": sha, "head_branch": "main", "path": ".github/workflows/research-integrity.yml",
             "status": "completed", "conclusion": "failure", "run_number": 4, "run_attempt": 1},
            {"id": 99, "head_sha": sha, "head_branch": "main", "path": ".github/workflows/research-integrity.yml",
             "status": "completed", "conclusion": "success", "run_number": 5, "run_attempt": 1},
            {"id": 100, "head_sha": sha, "head_branch": "main", "path": ".github/workflows/other.yml",
             "status": "completed", "conclusion": "success", "run_number": 6, "run_attempt": 1},
        ]}
        self.github.responses[artifact_url] = {"artifacts": [{
            "id": 7, "name": "cir-research-snapshot-123-" + sha, "expired": False,
            "digest": "sha256:" + hashlib.sha256(archive).hexdigest(), "expires_at": "2099-01-01T00:00:00Z",
            "workflow_run": {"id": 99},
        }]}
        self.github.binary[archive_url] = archive
        answer = self.service.latest("CIR-01")
        self.assertEqual(answer["status"], "AVAILABLE")
        self.assertEqual(answer["source_commit"], sha)
        self.assertEqual(answer["provenance"]["workflow_run_id"], 99)
        self.assertEqual(answer["provenance"]["workflow_run_attempt"], 1)
        self.assertNotIn("/runs/98/", " ".join(self.github.urls))
        self.assertNotIn("/runs/100/", " ".join(self.github.urls))

    def test_artifact_digest_mismatch_fails_closed(self):
        sha = "1" * 40
        project = "CentralInfraResearch/merkle-ci"
        url = f"https://api.github.com/repos/{project}/actions/runs/99/artifacts?per_page=100"
        self.github.responses[url] = {"artifacts": [{"id": 7, "name": f"cir-research-snapshot-123-{sha}",
            "expired": False, "digest": "sha256:" + "0" * 64, "workflow_run": {"id": 99}}]}
        archive_url = f"https://api.github.com/repos/{project}/actions/artifacts/7/zip"
        self.github.binary[archive_url] = zip_snapshot(valid_snapshot(sha=sha))
        # Exercise the artifact verification after metadata discovery without relying on network calls.
        self.github.json = lambda requested: self.github.responses[url] if requested == url else (
            {"id": 123, "default_branch": "main"} if requested == f"https://api.github.com/repos/{project}" else
            {"workflow_runs": [{"id": 99, "head_sha": sha, "head_branch": "main",
             "path": ".github/workflows/research-integrity.yml", "status": "completed",
             "conclusion": "success", "run_number": 1}]})
        self.github.json = lambda requested: ({"id": 123, "default_branch": "main"}
            if requested == f"https://api.github.com/repos/{project}" else
            {"sha": sha} if requested.endswith("/commits/main") else
            {"workflow_runs": [{"id": 99, "head_sha": sha, "head_branch": "main",
             "path": ".github/workflows/research-integrity.yml", "status": "completed",
             "conclusion": "success", "run_number": 1, "run_attempt": 1}]} if "/actions/runs?" in requested else
            self.github.responses[url])
        answer = self.service.latest("CIR-01")
        self.assertEqual(answer["status"], "UNAVAILABLE")
        self.assertEqual(answer["reason"], "artifact_digest_mismatch")

    def test_artifact_without_digest_fails_closed_before_download(self):
        sha = "1" * 40
        project = "CentralInfraResearch/merkle-ci"
        artifact_url = f"https://api.github.com/repos/{project}/actions/runs/99/artifacts?per_page=100"
        self.github.responses[artifact_url] = {"artifacts": [{
            "id": 7, "name": f"cir-research-snapshot-123-{sha}", "expired": False,
            "workflow_run": {"id": 99},
        }]}
        base = f"https://api.github.com/repos/{project}"
        def fake_json(url):
            if url == base:
                return {"id": 123, "default_branch": "main"}
            if url == f"{base}/commits/main":
                return {"sha": sha}
            if "/actions/runs?" in url:
                return {"workflow_runs": [{"id": 99, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_number": 1, "run_attempt": 1}]}
            return self.github.responses[artifact_url]
        self.github.json = fake_json
        answer = self.service.latest("CIR-01")
        self.assertEqual(answer["status"], "UNAVAILABLE")
        self.assertEqual(answer["reason"], "artifact_digest_missing_or_invalid")
        self.assertFalse(any(url.endswith("/actions/artifacts/7/zip") for url in self.github.urls))

    def test_artifact_without_exact_workflow_binding_is_not_selected(self):
        sha = "1" * 40
        project = "CentralInfraResearch/merkle-ci"
        artifact_url = f"https://api.github.com/repos/{project}/actions/runs/99/artifacts?per_page=100"
        self.github.responses[artifact_url] = {"artifacts": [{
            "id": 7, "name": f"cir-research-snapshot-123-{sha}", "expired": False,
            "digest": "sha256:" + "a" * 64,
        }]}
        base = f"https://api.github.com/repos/{project}"
        def fake_json(url):
            if url == base:
                return {"id": 123, "default_branch": "main"}
            if url == f"{base}/commits/main":
                return {"sha": sha}
            if "/actions/runs?" in url:
                return {"workflow_runs": [{"id": 99, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_number": 1, "run_attempt": 1}]}
            return self.github.responses[artifact_url]
        self.github.json = fake_json
        answer = self.service.latest("CIR-01")
        self.assertEqual(answer["status"], "UNAVAILABLE")
        self.assertEqual(answer["reason"], "snapshot_unavailable")
        self.assertFalse(any(url.endswith("/actions/artifacts/7/zip") for url in self.github.urls))

    def test_latest_duplicate_artifacts_are_bound_to_successful_run_attempt_window(self):
        sha = "1" * 40
        project = "CentralInfraResearch/agentic-engineering"
        base = f"https://api.github.com/repos/{project}"
        run_id = 99
        artifact_url = f"{base}/actions/runs/{run_id}/artifacts?per_page=100"
        attempt_url = f"{base}/actions/runs/{run_id}/attempts/2"
        archive_old = zip_snapshot(valid_snapshot(project_id="CIR-05", repository=project, sha=sha))
        archive_current = zip_snapshot(valid_snapshot(project_id="CIR-05", repository=project, sha=sha))
        name = f"cir-research-snapshot-123-{sha}"
        digest_old = "sha256:" + hashlib.sha256(archive_old).hexdigest()
        digest_current = "sha256:" + hashlib.sha256(archive_current).hexdigest()
        self.github.responses[artifact_url] = {"artifacts": [
            {"id": 70, "name": name, "expired": False, "created_at": "2026-12-13T14:01:00Z",
             "digest": digest_old, "workflow_run": {"id": run_id}},
            {"id": 71, "name": name, "expired": False, "created_at": "2026-12-13T13:30:00Z",
             "digest": digest_current, "workflow_run": {"id": run_id}},
        ]}
        self.github.binary[f"{base}/actions/artifacts/70/zip"] = archive_old
        self.github.binary[f"{base}/actions/artifacts/71/zip"] = archive_current

        def fake_json(url):
            if url == base:
                return {"id": 123, "default_branch": "main"}
            if url == f"{base}/commits/main":
                return {"sha": sha}
            if "/actions/runs?" in url:
                return {"workflow_runs": [{"id": run_id, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_number": 1, "run_attempt": 2}]}
            if url == attempt_url:
                return {"id": run_id, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_attempt": 2,
                    "run_started_at": "2026-12-13T13:00:00Z", "updated_at": "2026-12-13T14:00:00Z"}
            if url == artifact_url:
                return self.github.responses[artifact_url]
            raise AssertionError(f"unexpected API request: {url}")

        self.github.json = fake_json
        answer = self.service.latest("CIR-05")
        self.assertEqual(answer["status"], "AVAILABLE")
        self.assertEqual(answer["provenance"]["workflow_run_attempt"], 2)
        self.assertEqual(answer["provenance"]["artifact_id"], 71)
        self.assertNotIn(f"{base}/actions/artifacts/70/zip", self.github.urls)
        self.assertIn(f"{base}/actions/artifacts/71/zip", self.github.urls)

    def test_retry_attempt_with_no_in_window_artifact_fails_closed(self):
        sha = "1" * 40
        project = "CentralInfraResearch/agentic-engineering"
        base = f"https://api.github.com/repos/{project}"
        run_id = 99
        artifact_url = f"{base}/actions/runs/{run_id}/artifacts?per_page=100"
        attempt_url = f"{base}/actions/runs/{run_id}/attempts/2"
        self.github.responses[artifact_url] = {"artifacts": [{
            "id": 70, "name": f"cir-research-snapshot-123-{sha}", "expired": False,
            "created_at": "2026-12-13T12:01:00Z", "digest": "sha256:" + "a" * 64,
            "workflow_run": {"id": run_id},
        }]}
        def fake_json(url):
            if url == base:
                return {"id": 123, "default_branch": "main"}
            if url == f"{base}/commits/main":
                return {"sha": sha}
            if "/actions/runs?" in url:
                return {"workflow_runs": [{"id": run_id, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_number": 1, "run_attempt": 2}]}
            if url == attempt_url:
                return {"id": run_id, "head_sha": sha, "head_branch": "main",
                    "path": ".github/workflows/research-integrity.yml", "status": "completed",
                    "conclusion": "success", "run_attempt": 2,
                    "run_started_at": "2026-12-13T13:00:00Z", "updated_at": "2026-12-13T14:00:00Z"}
            return self.github.responses[artifact_url]
        self.github.json = fake_json
        answer = self.service.latest("CIR-05")
        self.assertEqual(answer["status"], "UNAVAILABLE")
        self.assertEqual(answer["reason"], "snapshot_unavailable")
        self.assertFalse(any(url.endswith("/actions/artifacts/70/zip") for url in self.github.urls))

    def test_aggregate_latest_preserves_missing_projects_as_unknown(self):
        sha_by_id = {project_id: str(index) * 40 for index, project_id in enumerate(sorted(self.service.projects), 1)}
        for project_id, project in self.service.projects.items():
            repo = project["repository"]
            self.github.responses[f"https://api.github.com/repos/{repo}"] = {"id": 100, "default_branch": "main"}
            self.github.responses[f"https://api.github.com/repos/{repo}/commits/main"] = {"sha": sha_by_id[project_id]}
        def fetched(project_id, commit_sha, *, main_only=False):
            if project_id == "CIR-03":
                raise GitHubReadError("artifact_expired")
            project = self.service.projects[project_id]
            return {"snapshot": valid_snapshot(project_id, project["repository"], commit_sha),
                    "provenance": {"repository": project["repository"], "source_commit": commit_sha,
                        "workflow_run_id": 1, "artifact_id": 2, "artifact_digest": "sha256:test",
                        "artifact_expires_at": "2099-01-01T00:00:00Z",
                        "core_validation_scope": "structural_and_local_integrity_only"}}
        self.service._get_snapshot = fetched
        answer = self.service.aggregate_latest()
        self.assertEqual(answer["status"], "UNKNOWN")
        self.assertEqual(answer["aggregate"]["status"], "UNKNOWN")
        row = next(project for project in answer["aggregate"]["projects"] if project["id"] == "CIR-03")
        self.assertEqual(row["status"], "UNAVAILABLE")
        self.assertEqual(row["error"], "snapshot not supplied")

    def test_unknown_project_and_non_full_sha_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown project"):
            self.service.pinned("CIR-99", "1" * 40)
        with self.assertRaisesRegex(ValueError, "full lowercase"):
            self.service.pinned("CIR-01", "1" * 7)


class ResearchMCPProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_subprocess_serves_aggregate_latest_over_mcp(self):
        child = r'''
import sys
sys.path[:0] = ["mcp", "tools"]
import server
import research_ci as ci

service = server.service
sha = "a" * 40

class FakeGitHub:
    def json(self, url):
        for index, (project_id, project) in enumerate(sorted(service.projects.items()), 1):
            base = "https://api.github.com/repos/" + project["repository"]
            if url == base:
                return {"id": index, "default_branch": "main"}
            if url == base + "/commits/main":
                return {"sha": sha}
        raise AssertionError("unexpected GitHub URL")

def fake_snapshot(project_id, revision, *, main_only=False):
    project = service.projects[project_id]
    value = {
        "schema": ci.SNAPSHOT_SCHEMA,
        "schema_version": ci.SCHEMA_VERSION,
        "project_id": project_id,
        "repository": project["repository"],
        "source_commit": revision,
        "index_schema_version": "0.1.0",
        "validation": {"result": "PASS", "scope": "structural_and_local_integrity_only"},
        "raw_files": [{"path": "research.json", "sha256": "a" * 64}],
        "records": [],
    }
    snapshot = ci.seal(value, "snapshot_sha256")
    return {"snapshot": snapshot, "provenance": {
        "repository": project["repository"], "source_commit": revision,
        "workflow_run_id": 99, "artifact_id": 100 + int(project_id[-2:]),
        "workflow_run_attempt": 1, "artifact_digest": "sha256:" + "b" * 64,
        "artifact_expires_at": "2099-01-01T00:00:00Z",
        "core_validation_scope": snapshot["validation"]["scope"],
    }}

service.github = FakeGitHub()
service._get_snapshot = fake_snapshot
server.server.run(transport="stdio")
'''
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-c", child],
            cwd=ROOT,
            env={key: value for key, value in os.environ.items()
                 if key not in {"GITHUB_TOKEN", "GH_TOKEN"}} | {"PYTHONDONTWRITEBYTECODE": "1"},
        )
        async with Client(params, raise_exceptions=True, mode="legacy") as client:
            tools = await client.list_tools()
            self.assertEqual({tool.name for tool in tools.tools}, {"pinned", "latest", "aggregate_latest", "delta"})
            result = await client.call_tool("aggregate_latest", {})
            self.assertFalse(result.is_error)
            payload = result.structured_content
            if payload is None and result.content and result.content[0].type == "text":
                payload = json.loads(result.content[0].text)
            self.assertEqual(payload["status"], "AVAILABLE")
            self.assertEqual(payload["aggregate"]["status"], "COMPLETE")
            self.assertEqual(len(payload["project_queries"]), 5)
            self.assertTrue(all(item["status"] == "AVAILABLE"
                                for item in payload["project_queries"].values()))


if __name__ == "__main__":
    unittest.main()
