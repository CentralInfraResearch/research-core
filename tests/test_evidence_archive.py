# SPDX-License-Identifier: Apache-2.0
import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import evidence_archive as ea
import research_ci as ci
sys.path.insert(0, str(ROOT / "mcp"))
from research_service import GitHubReadError, ResearchService


REPOS = [
    "CentralInfraResearch/merkle-ci",
    "CentralInfraResearch/semantic-primitives",
    "CentralInfraResearch/semantic-state",
    "CentralInfraResearch/verifiable-state-transitions",
    "CentralInfraResearch/agentic-engineering",
]
EVIDENCE_COUNTS = [8, 5, 10, 3, 2]


def write_zip(path, snapshot_bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("research-snapshot.json", snapshot_bytes)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ci.canonical_bytes(value) + b"\n")


def make_input(root):
    projects = []
    for index in range(5):
        pid = f"CIR-0{index + 1}"
        source_commit = f"{index + 1:x}" * 40
        repository = REPOS[index]
        raw_files = {}
        records = []
        for n in range(3):
            value = {"id": f"{pid}-C00{n + 1}", "status": "proposed",
                     "evidence_refs": [f"{pid}-E001"], "review_refs": []}
            raw_files[f"claims/{value['id']}.json"] = value
            records.append({"kind": "claim", "id": value["id"], "status": "proposed",
                "raw_path": f"claims/{value['id']}.json", "raw_sha256": "",
                "value": value})
        for n in range(EVIDENCE_COUNTS[index]):
            value = {"id": f"{pid}-E{n + 1:03d}", "kind": "measurement"}
            raw_files[f"evidence/{value['id']}.json"] = value
            records.append({"kind": "evidence", "id": value["id"], "status": "measurement",
                "raw_path": f"evidence/{value['id']}.json", "raw_sha256": "",
                "value": value})
        metadata = {"id": pid, "schema_version": "0.1.0"}
        raw_files["research.json"] = metadata
        raw_inventory = []
        for rel, value in raw_files.items():
            data = ci.canonical_bytes(value) + b"\n"
            raw_inventory.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest()})
            target = root / "p0" / pid / "source-tree" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        raw_inventory.sort(key=lambda row: row["path"].encode())
        for record in records:
            rel = record["raw_path"]
            record["raw_sha256"] = next(item["sha256"] for item in raw_inventory if item["path"] == rel)
        records.sort(key=lambda row: (row["kind"].encode(), row["id"].encode()))
        snapshot = ci.seal({
            "schema": ci.SNAPSHOT_SCHEMA, "schema_version": ci.SCHEMA_VERSION,
            "project_id": pid, "repository": repository, "source_commit": source_commit,
            "index_schema_version": "0.1.0",
            "validation": {"result": "PASS", "scope": "structural_and_local_integrity_only"},
            "raw_files": raw_inventory, "records": records,
        }, "snapshot_sha256")
        snapshot_bytes = ci.canonical_bytes(snapshot) + b"\n"
        snapshot_rel = f"p0/{pid}/research-snapshot.json"
        artifact_rel = f"p0/{pid}/github-artifact.zip"
        snap_path = root / snapshot_rel
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path.write_bytes(snapshot_bytes)
        artifact_path = root / artifact_rel
        write_zip(artifact_path, snapshot_bytes)
        projects.append({
            "id": pid, "repository": repository, "source_commit": source_commit,
            "workflow_run_id": 1000 + index, "artifact_id": 2000 + index,
            "workflow_run_attempt": 1, "workflow_event": "push", "source_branch": "main",
            "workflow_path": ".github/workflows/research-integrity.yml",
            "workflow_conclusion": "success", "artifact_created_at": "2026-12-18T12:00:00Z",
            "artifact_expires_at": "2027-03-18T12:00:00Z",
            "artifact_zip_sha256": ea.digest_bytes(artifact_path.read_bytes()),
            "snapshot_path": snapshot_rel, "artifact_path": artifact_rel,
            "snapshot_sha256": snapshot["snapshot_sha256"],
            "snapshot_file_sha256": ea.digest_bytes(snapshot_bytes),
            "source_tree_prefix": f"p0/{pid}/source-tree",
            "record_counts": {"claim": 3, "evidence": EVIDENCE_COUNTS[index], "review": 0},
            "claim_ids": sorted(record["id"] for record in records if record["kind"] == "claim"),
        })
    acceptance = {
        "acceptance": "PASS", "tools": ["aggregate_latest", "delta", "latest", "pinned"],
        "aggregate_latest": {"aggregate_status": "COMPLETE", "project_count": 5,
            "record_count": 43, "claim_count": 15, "claim_status_counts": {"proposed": 15}},
        "pinned_exact_p0_revisions": {row["id"]: {"status": "AVAILABLE",
            "source_commit": row["source_commit"], "snapshot_sha256": row["snapshot_sha256"],
            "workflow_run_id": row["workflow_run_id"], "artifact_id": row["artifact_id"],
            "artifact_digest": "sha256:" + row["artifact_zip_sha256"],
            "record_counts": row["record_counts"], "claim_statuses": ["proposed"]}
            for row in projects},
    }
    write_json(root / "mcp-acceptance.json", acceptance)
    unknowns = {"schema": "CIR-Research-Unknowns/1", "items":[
        {"id": "TEST-UNKNOWN-001", "status": "UNKNOWN", "reason": "Fixture keeps an unresolved external reference explicit."}
    ]}
    write_json(root / "unknowns.json", unknowns)
    prior_readme = root / "baseline-001" / "README.md"
    prior_readme.parent.mkdir(parents=True, exist_ok=True)
    prior_bytes = b"unchanged prior baseline\n"
    prior_readme.write_bytes(prior_bytes)
    prior_manifest = {"baseline_id": "CIR-RESEARCH-BASELINE-001", "count": 1,
                      "files": {"README.md": ea.digest_bytes(prior_bytes)}}
    prior_manifest_bytes = ci.canonical_bytes(prior_manifest) + b"\n"
    (prior_readme.parent / "digest-manifest.json").write_bytes(prior_manifest_bytes)
    prior_provenance = b"{}\n"
    (prior_readme.parent / "provenance.json").write_bytes(prior_provenance)
    spec = {
        "baseline_id": "CIR-RESEARCH-BASELINE-002", "core_revision": "a" * 40,
        "snapshot_schema_revision": "a" * 40, "snapshot_verifier_revision": "a" * 40,
        "mcp_contract_version": "0.2.0", "mcp_acceptance_path": "mcp-acceptance.json",
        "unknowns_path": "unknowns.json", "projects": projects,
        "previous_baseline": {"baseline_id": "CIR-RESEARCH-BASELINE-001",
            "path": "baseline-001", "digest_manifest_sha256": ea.digest_bytes(prior_manifest_bytes),
            "additional_files": {"provenance.json": ea.digest_bytes(prior_provenance)}},
        "file_rights": [],
    }
    write_json(root / "archive-spec.json", spec)
    return spec


def rewrite_zip(source, target, edits):
    with zipfile.ZipFile(source) as old:
        values = {info.filename: old.read(info) for info in old.infolist()}
    values.update(edits)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as new:
        for name, value in values.items():
            new.writestr(name, value)


class EvidenceArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.payload = self.root / "input"
        self.payload.mkdir()
        self.spec = make_input(self.payload)
        self.archive = self.root / "baseline-002.zip"
        self.archive_sha, self.manifest_sha = ea.build_archive(self.payload, self.archive)

    def tearDown(self):
        self.temp.cleanup()

    def test_build_is_deterministic_and_clean_restore_verifies(self):
        second = self.root / "second.zip"
        archive_sha, manifest_sha = ea.build_archive(self.payload, second)
        self.assertEqual((archive_sha, manifest_sha), (self.archive_sha, self.manifest_sha))
        restored = self.root / "restored"
        result = ea.restore_archive(self.archive, restored, trusted_manifest_sha256=self.manifest_sha)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["record_counts"], {"projects": 5, "claims": 15, "evidence": 28, "reviews": 0})
        self.assertEqual((restored / "p0/CIR-01/research-snapshot.json").read_bytes(),
                         (self.payload / "p0/CIR-01/research-snapshot.json").read_bytes())

    def test_pinned_archive_response_requires_exact_revision_and_preserves_query_shape(self):
        commit = self.spec["projects"][0]["source_commit"]
        found = ea.archive_pinned_response(self.archive, "CIR-01", commit,
                                           trusted_manifest_sha256=self.manifest_sha)
        self.assertEqual(found["status"], "AVAILABLE")
        self.assertEqual(found["source_commit"], commit)
        self.assertEqual(found["provenance"]["artifact_id"], self.spec["projects"][0]["artifact_id"])
        self.assertEqual(found["provenance"]["archive_manifest_sha256"], self.manifest_sha)
        missing = ea.archive_pinned_response(self.archive, "CIR-01", "f" * 40,
                                             trusted_manifest_sha256=self.manifest_sha)
        self.assertEqual((missing["status"], missing["reason"]),
                         ("UNAVAILABLE", "archive_snapshot_unavailable"))
        no_record = ea.archive_pinned_response(self.archive, "CIR-01", commit,
            trusted_manifest_sha256=self.manifest_sha, record_id="absent")
        self.assertEqual(no_record["status"], "NOT_FOUND")

    def test_pinned_uses_validated_bytes_if_archive_path_is_replaced(self):
        commit = self.spec["projects"][0]["source_commit"]
        alternate = self.root / "attacker-replacement.zip"
        with zipfile.ZipFile(self.archive) as source:
            snapshot = ea.read_json_bytes(source.read("p0/CIR-01/research-snapshot.json"))
        snapshot["records"][0]["value"]["path_swap_marker"] = "unvalidated replacement"
        rewrite_zip(self.archive, alternate, {
            "p0/CIR-01/research-snapshot.json": ci.canonical_bytes(snapshot) + b"\n"})
        alternate_bytes = alternate.read_bytes()
        original_context = ea._verified_archive_bytes

        from contextlib import contextmanager
        @contextmanager
        def replace_path_after_validation(raw, trusted_manifest_sha256):
            with original_context(raw, trusted_manifest_sha256) as verified:
                self.archive.write_bytes(alternate_bytes)
                yield verified

        with patch.object(ea, "_verified_archive_bytes", replace_path_after_validation):
            response = ea.archive_pinned_response(
                self.archive, "CIR-01", commit,
                trusted_manifest_sha256=self.manifest_sha)
        self.assertNotIn("path_swap_marker", response["records"][0]["value"])
        self.assertEqual(response["provenance"]["archive_sha256"], self.archive_sha)

    def test_restore_uses_validated_bytes_if_archive_path_is_replaced(self):
        alternate = self.root / "attacker-replacement.zip"
        rewrite_zip(self.archive, alternate, {"baseline-001/README.md": b"unvalidated replacement\n"})
        alternate_bytes = alternate.read_bytes()
        original_context = ea._verified_archive_bytes

        from contextlib import contextmanager
        @contextmanager
        def replace_path_after_validation(raw, trusted_manifest_sha256):
            with original_context(raw, trusted_manifest_sha256) as verified:
                self.archive.write_bytes(alternate_bytes)
                yield verified

        destination = self.root / "restored-after-swap"
        with patch.object(ea, "_verified_archive_bytes", replace_path_after_validation):
            result = ea.restore_archive(
                self.archive, destination,
                trusted_manifest_sha256=self.manifest_sha)
        self.assertEqual(result["archive_sha256"], self.archive_sha)
        self.assertEqual((destination / "baseline-001/README.md").read_bytes(),
                         b"unchanged prior baseline\n")

    def test_path_traversal_and_ambiguous_path_forms_are_rejected(self):
        for value in ("../x", "/x", "a//b", "a/./b", "a/../b", "a\\b", "C:/x", "x\x00y"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ea.safe_path(value)

    def test_mcp_pinned_and_delta_can_use_archive_without_github(self):
        class NoNetwork:
            def json(self, _url):
                raise AssertionError("offline pinned query attempted GitHub")
            def get(self, _url, *, binary=False):
                raise AssertionError("offline pinned query attempted GitHub")
        commit = self.spec["projects"][0]["source_commit"]
        with patch.dict(os.environ, {
            "CIR_RESEARCH_ARCHIVE": str(self.archive),
            "CIR_RESEARCH_ARCHIVE_MANIFEST_SHA256": self.manifest_sha,
        }):
            service = ResearchService(github=NoNetwork())
        answer = service.pinned("CIR-01", commit)
        self.assertEqual(answer["status"], "AVAILABLE")
        self.assertIn("archive_sha256", answer["provenance"])
        with self.assertRaisesRegex(ValueError, "full lowercase Git SHA-1"):
            service.pinned("CIR-01", "short")
        delta = service.delta("CIR-01", commit, commit)
        self.assertEqual(delta["status"], "AVAILABLE")
        self.assertEqual((delta["added"], delta["removed"], delta["changed"]), ([], [], []))
        unavailable = service.pinned("CIR-01", "f" * 40)
        self.assertEqual(unavailable["status"], "UNAVAILABLE")

    def test_mcp_offline_mode_requires_independent_trust_anchor(self):
        with patch.dict(os.environ, {
            "CIR_RESEARCH_ARCHIVE": str(self.archive),
            "CIR_RESEARCH_ARCHIVE_MANIFEST_SHA256": "0" * 64,
        }):
            with self.assertRaisesRegex(ValueError, "failed integrity verification"):
                ResearchService(github=object())
        with patch.dict(os.environ, {"CIR_RESEARCH_ARCHIVE": str(self.archive)}, clear=True):
            with self.assertRaisesRegex(ValueError, "requires a path and an independently trusted"):
                ResearchService(github=object())

    def test_modified_file_fails_even_if_zip_container_is_valid(self):
        bad = self.root / "tampered.zip"
        rewrite_zip(self.archive, bad, {"mcp-acceptance.json": b"{}"})
        bad.with_suffix(".zip.manifest.sha256").write_text(self.manifest_sha + "\n")
        with self.assertRaisesRegex(ValueError, "file digest mismatch"):
            ea.verify_archive(bad, trusted_manifest_sha256=self.manifest_sha)

    def test_missing_claim_is_rejected_after_snapshot_is_resealed(self):
        with zipfile.ZipFile(self.archive) as source:
            snapshot = ea.read_json_bytes(source.read("p0/CIR-01/research-snapshot.json"))
            manifest = ea.read_json_bytes(source.read(ea.MANIFEST_NAME))
        snapshot["records"] = [row for row in snapshot["records"] if row["id"] != "CIR-01-C003"]
        snapshot = ci.seal({k: v for k, v in snapshot.items() if k != "snapshot_sha256"}, "snapshot_sha256")
        snapshot_bytes = ci.canonical_bytes(snapshot) + b"\n"
        artifact_buffer = io.BytesIO()
        write_zip_path = self.root / "replacement-artifact.zip"
        write_zip(write_zip_path, snapshot_bytes)
        artifact_bytes = write_zip_path.read_bytes()
        edits = {"p0/CIR-01/research-snapshot.json": snapshot_bytes,
                 "p0/CIR-01/github-artifact.zip": artifact_bytes}
        row = next(item for item in manifest["projects"] if item["id"] == "CIR-01")
        row["snapshot_sha256"] = snapshot["snapshot_sha256"]
        row["snapshot_file_sha256"] = ea.digest_bytes(snapshot_bytes)
        row["artifact_zip_sha256"] = ea.digest_bytes(artifact_bytes)
        with zipfile.ZipFile(self.archive) as source:
            mcp_bytes = source.read("mcp-acceptance.json")
        mcp = ea.read_json_bytes(mcp_bytes)
        mcp["pinned_exact_p0_revisions"]["CIR-01"]["snapshot_sha256"] = snapshot["snapshot_sha256"]
        edits["mcp-acceptance.json"] = ci.canonical_bytes(mcp) + b"\n"
        manifest["mcp_acceptance_sha256"] = ea.digest_bytes(edits["mcp-acceptance.json"])
        for entry in manifest["files"]:
            if entry["path"] in edits:
                entry["sha256"] = ea.digest_bytes(edits[entry["path"]])
        body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
        manifest["manifest_sha256"] = ea.digest_bytes(ea.canonical_bytes(body))
        edits[ea.MANIFEST_NAME] = ea.canonical_bytes(manifest) + b"\n"
        bad = self.root / "missing-record.zip"
        rewrite_zip(self.archive, bad, edits)
        bad.with_suffix(".zip.manifest.sha256").write_text(manifest["manifest_sha256"] + "\n")
        with self.assertRaisesRegex(ValueError, "snapshot records do not cover the raw record inventory"):
            ea.verify_archive(bad, trusted_manifest_sha256=manifest["manifest_sha256"])

    def test_wrong_trusted_manifest_digest_rejects_retagged_archive(self):
        with self.assertRaisesRegex(ValueError, "trusted manifest digest mismatch"):
            ea.verify_archive(self.archive, trusted_manifest_sha256="0" * 64)

    def test_unexpected_member_is_rejected(self):
        bad = self.root / "extra.zip"
        rewrite_zip(self.archive, bad, {"unexpected.txt": b"surprise"})
        bad.with_suffix(".zip.manifest.sha256").write_text(self.manifest_sha + "\n")
        with self.assertRaisesRegex(ValueError, "member inventory mismatch"):
            ea.verify_archive(bad, trusted_manifest_sha256=self.manifest_sha)

    def test_duplicate_member_is_rejected(self):
        bad = self.root / "duplicate.zip"
        with zipfile.ZipFile(self.archive) as source:
            entries = [(info.filename, source.read(info)) for info in source.infolist()]
        with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_STORED) as target:
            for name, data in entries:
                target.writestr(name, data)
            target.writestr(entries[0][0], entries[0][1])
        bad.with_suffix(".zip.manifest.sha256").write_text(self.manifest_sha + "\n")
        with self.assertRaisesRegex(ValueError, "duplicate archive member"):
            ea.verify_archive(bad, trusted_manifest_sha256=self.manifest_sha)

    def test_previous_baseline_mutation_stops_build(self):
        README = self.payload / "baseline-001/README.md"
        README.write_bytes(b"changed\n")
        with self.assertRaisesRegex(ValueError, "BASELINE-001 file digest mismatch"):
            ea.build_archive(self.payload, self.root / "should-not-exist.zip")

    def test_upstream_payload_cannot_be_relicensed_by_archive_spec(self):
        spec_path = self.payload / "archive-spec.json"
        value = ea.read_json_bytes(spec_path.read_bytes())
        value["file_rights"] = [{"path": "p0/CIR-01/source-tree/research.json",
                                 "status": "CC-BY-4.0"}]
        write_json(spec_path, value)
        with self.assertRaisesRegex(ValueError, "cannot be relicensed"):
            ea.build_archive(self.payload, self.root / "should-not-exist.zip")


if __name__ == "__main__":
    unittest.main()
