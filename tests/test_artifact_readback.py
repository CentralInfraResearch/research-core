import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import readback_artifact as rb
import research_ci as ci
from test_research_ci import fixture_catalog, make_snapshot, write_project_index


class FakeArtifactAPI:
    def __init__(self, metadata, archive, *, missing=0, permanent_missing=False,
                 denied=False, downloaded_id=None, download_missing=0,
                 permanent_download_missing=False):
        self.metadata = metadata
        self.archive = archive
        self.missing = missing
        self.permanent_missing = permanent_missing
        self.denied = denied
        self.downloaded_id = downloaded_id
        self.download_missing = download_missing
        self.permanent_download_missing = permanent_download_missing
        self.lookups = []
        self.downloads = []
        self.download_timeouts = []

    def get_artifact(self, repository, artifact_id, timeout=None):
        self.lookups.append((repository, artifact_id))
        if self.denied:
            raise rb.ReadbackError("GitHub artifact API denied access (HTTP 403)")
        if self.permanent_missing or self.missing:
            if self.permanent_missing:
                raise rb.ArtifactNotVisible()
            self.missing -= 1
            raise rb.ArtifactNotVisible()
        return self.metadata

    def download_artifact(self, repository, artifact_id, timeout=None):
        self.downloads.append((repository, artifact_id))
        self.download_timeouts.append(timeout)
        if self.downloaded_id is not None and artifact_id != self.downloaded_id:
            raise AssertionError("download must use the exact expected ID")
        if self.permanent_download_missing:
            raise rb.ArtifactNotVisible()
        if self.download_missing:
            self.download_missing -= 1
            raise rb.ArtifactNotVisible()
        return self.archive


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def archive_for(snapshot):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as zipped:
        zipped.writestr("research-snapshot.json", ci.canonical_bytes(snapshot) + b"\n")
    return out.getvalue()


class ArtifactReadbackTests(unittest.TestCase):
    def setUp(self):
        self.project = fixture_catalog()["projects"][0]
        self.snapshot = make_snapshot(self.project)
        self.head = self.snapshot["source_commit"]
        self.artifact_id = "123456789"
        self.artifact_name = f"cir-research-snapshot-1-{self.head}"
        self.run_id = 987654321
        self.archive = archive_for(self.snapshot)
        self.metadata = {
            "id": int(self.artifact_id), "name": self.artifact_name, "expired": False,
            "digest": "sha256:" + hashlib.sha256(self.archive).hexdigest(),
            "workflow_run": {"id": self.run_id, "head_sha": self.head,
                             "repository_id": 1},
        }
        self.tmp = tempfile.TemporaryDirectory()
        self.project_index = write_project_index(Path(self.tmp.name) / "research-index.json")
        self.output = Path(self.tmp.name) / "out" / "research-snapshot.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_readback(self, api=None, **kwargs):
        return rb.readback(
            api=api or FakeArtifactAPI(self.metadata, self.archive,
                                       downloaded_id=self.artifact_id),
            repository=self.project["repository"], artifact_id=self.artifact_id,
            artifact_name=self.artifact_name,
            expected_digest=hashlib.sha256(self.archive).hexdigest(),
            run_id=self.run_id, repository_id=1, head_sha=self.head,
            project_index=self.project_index, destination=self.output,
            timeout_seconds=kwargs.pop("timeout_seconds", 3), poll_interval=1,
            clock=kwargs.pop("clock", lambda: 0), sleep=kwargs.pop("sleep", lambda _: None),
            **kwargs)

    def test_exact_upload_id_is_polled_then_downloaded_and_verified(self):
        api = FakeArtifactAPI(self.metadata, self.archive, missing=1,
                              downloaded_id=self.artifact_id)
        clock = Clock()
        result = self.run_readback(api, clock=clock.monotonic, sleep=clock.sleep)
        self.assertEqual(result, self.snapshot)
        self.assertEqual(api.lookups, [(self.project["repository"], self.artifact_id)] * 2)
        self.assertEqual(api.downloads, [(self.project["repository"], self.artifact_id)])
        self.assertEqual(clock.sleeps, [1])

    def test_permanently_missing_expected_id_fails_at_deadline(self):
        api = FakeArtifactAPI(self.metadata, self.archive, permanent_missing=True)
        clock = Clock()
        with self.assertRaisesRegex(rb.ReadbackError, "timed out"):
            self.run_readback(api, timeout_seconds=2.5,
                              clock=clock.monotonic, sleep=clock.sleep)
        self.assertEqual(clock.now, 2.5)
        self.assertEqual(api.downloads, [])

    def test_exact_id_zip_is_polled_after_metadata_is_visible(self):
        api = FakeArtifactAPI(self.metadata, self.archive, download_missing=1,
                              downloaded_id=self.artifact_id)
        clock = Clock()
        result = self.run_readback(api, clock=clock.monotonic, sleep=clock.sleep)
        self.assertEqual(result, self.snapshot)
        self.assertEqual(api.lookups, [(self.project["repository"], self.artifact_id)])
        self.assertEqual(api.downloads,
                         [(self.project["repository"], self.artifact_id)] * 2)
        self.assertEqual(clock.sleeps, [1])
        self.assertTrue(all(timeout is not None for timeout in api.download_timeouts))

    def test_persistently_unavailable_zip_fails_at_deadline(self):
        api = FakeArtifactAPI(self.metadata, self.archive,
                              permanent_download_missing=True,
                              downloaded_id=self.artifact_id)
        clock = Clock()
        with self.assertRaisesRegex(rb.ReadbackError, "artifact ZIP"):
            self.run_readback(api, timeout_seconds=2.5,
                              clock=clock.monotonic, sleep=clock.sleep)
        self.assertEqual(clock.now, 2.5)
        self.assertEqual(api.lookups, [(self.project["repository"], self.artifact_id)])
        self.assertEqual(api.downloads,
                         [(self.project["repository"], self.artifact_id)] * 3)

    def test_foreign_artifact_id_is_rejected(self):
        metadata = dict(self.metadata, id=123456788)
        with self.assertRaisesRegex(rb.ReadbackError, "different artifact ID"):
            self.run_readback(FakeArtifactAPI(metadata, self.archive))

    def test_bad_zip_digest_is_rejected_before_extraction(self):
        api = FakeArtifactAPI(self.metadata, self.archive + b"x")
        with self.assertRaisesRegex(rb.ReadbackError, "ZIP SHA-256 mismatch"):
            self.run_readback(api)
        self.assertFalse(self.output.exists())

    def test_bad_snapshot_seal_is_rejected(self):
        bad = dict(self.snapshot, snapshot_sha256="0" * 64)
        archive = archive_for(bad)
        metadata = dict(self.metadata, digest="sha256:" + hashlib.sha256(archive).hexdigest())
        api = FakeArtifactAPI(metadata, archive)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            rb.readback(api=api, repository=self.project["repository"],
                        artifact_id=self.artifact_id, artifact_name=self.artifact_name,
                        expected_digest=hashlib.sha256(archive).hexdigest(),
                        run_id=self.run_id, repository_id=1, head_sha=self.head,
                        project_index=self.project_index, destination=self.output)

    def test_mismatched_head_is_rejected_by_metadata_and_snapshot(self):
        metadata = json.loads(json.dumps(self.metadata))
        metadata["workflow_run"]["head_sha"] = "0" * 40
        with self.assertRaisesRegex(rb.ReadbackError, "run and HEAD"):
            self.run_readback(FakeArtifactAPI(metadata, self.archive))
        altered_metadata = json.loads(json.dumps(self.metadata))
        altered_metadata["workflow_run"]["head_sha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "source revision"):
            rb.readback(api=FakeArtifactAPI(altered_metadata, self.archive),
                        repository=self.project["repository"],
                        artifact_id=self.artifact_id, artifact_name=self.artifact_name,
                        expected_digest=hashlib.sha256(self.archive).hexdigest(),
                        run_id=self.run_id, repository_id=1, head_sha="0" * 40,
                        project_index=self.project_index, destination=self.output)

    def test_permission_error_fails_without_retry(self):
        api = FakeArtifactAPI(self.metadata, self.archive, denied=True)
        with self.assertRaisesRegex(rb.ReadbackError, "HTTP 403"):
            self.run_readback(api)
        self.assertEqual(len(api.lookups), 1)
        self.assertEqual(api.downloads, [])

    def test_api_download_uses_exact_id_and_does_not_forward_bearer_to_signed_host(self):
        captured = {}
        signed = "https://artifact-storage.example/signed?secret=do-not-log"

        class FakeOpener:
            def open(self, request, timeout=None):
                captured["api_url"] = request.full_url
                captured["api_auth"] = request.get_header("Authorization")
                raise __import__("urllib.error").error.HTTPError(
                    request.full_url, 302, "Found", {"Location": signed}, None)

        def signed_download(request, timeout=None):
            captured["storage_url"] = request.full_url
            captured["storage_auth"] = request.get_header("Authorization")
            captured["storage_timeout"] = timeout
            return mock.MagicMock(__enter__=lambda self: self,
                                  __exit__=lambda *args: False,
                                  status=200, read=lambda: b"zip-bytes")

        with mock.patch.object(rb.urllib.request, "build_opener", return_value=FakeOpener()), \
                mock.patch.object(rb.urllib.request, "urlopen", side_effect=signed_download):
            api = rb.GitHubArtifactAPI("synthetic-token")
            self.assertEqual(api.download_artifact("owner/repo", self.artifact_id,
                                                   timeout=0.5), b"zip-bytes")
        self.assertEqual(captured["api_url"],
                         f"https://api.github.com/repos/owner/repo/actions/artifacts/{self.artifact_id}/zip")
        self.assertEqual(captured["api_auth"], "Bearer synthetic-token")
        self.assertEqual(captured["storage_url"], signed)
        self.assertIsNone(captured["storage_auth"])
        self.assertEqual(captured["storage_timeout"], 0.5)

    def test_unsafe_signed_redirect_is_rejected_without_logging_url(self):
        class FakeOpener:
            def open(self, request, timeout=None):
                raise __import__("urllib.error").error.HTTPError(
                    request.full_url, 302, "Found",
                    {"Location": "http://unsafe.example/private"}, None)

        with mock.patch.object(rb.urllib.request, "build_opener", return_value=FakeOpener()):
            with self.assertRaises(rb.ReadbackError) as caught:
                rb.GitHubArtifactAPI("synthetic-token").download_artifact(
                    "owner/repo", self.artifact_id)
        self.assertIn("unsafe redirect", str(caught.exception))
        self.assertNotIn("unsafe.example", str(caught.exception))

    def test_api_digest_mismatch_is_rejected(self):
        metadata = dict(self.metadata, digest="sha256:" + "0" * 64)
        with self.assertRaisesRegex(rb.ReadbackError, "API digest"):
            self.run_readback(FakeArtifactAPI(metadata, self.archive))


if __name__ == "__main__":
    unittest.main()
