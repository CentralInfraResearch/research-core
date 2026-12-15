import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import research_ci as ci


def fixture_catalog():
    return ci.load_json(ROOT / "tests/fixtures/research-ci/five-project-snapshots.json")


def write_project_index(path):
    projects = [
        {"id": item["id"], "repository": item["repository"], "stage": "proposal"}
        for item in fixture_catalog()["projects"]
    ]
    ci.write_json(path, {"schema_version": "0.1.0", "projects": projects})
    return path


def make_snapshot(project, records=None, revision=None):
    records = copy.deepcopy(records if records is not None else project["records"])
    metadata_path = "research.json"
    metadata_value = {"id": project["id"], "schema_version": "0.1.0"}
    raw = [{"path": metadata_path, "sha256": ci.digest_object(metadata_value)}]
    normalized = []
    for item in records:
        kind = item["record_kind"]
        value = item["value"]
        plural = {"claim": "claims", "evidence": "evidence", "review": "reviews"}[kind]
        path = f"{plural}/{value['id']}.json"
        raw_sha = ci.digest_object(value)
        raw.append({"path": path, "sha256": raw_sha})
        status_key = {"claim": "status", "evidence": "kind", "review": "decision"}[kind]
        normalized.append({"kind": kind, "id": value["id"],
                           "status": value.get(status_key, "unknown"),
                           "raw_path": path, "raw_sha256": raw_sha, "value": value})
    raw.sort(key=lambda item: item["path"].encode("utf-8"))
    normalized.sort(key=lambda item: (item["kind"].encode("utf-8"), item["id"].encode("utf-8")))
    snapshot = {
        "schema": ci.SNAPSHOT_SCHEMA,
        "schema_version": ci.SCHEMA_VERSION,
        "project_id": project["id"],
        "repository": project["repository"],
        "source_commit": revision or project["source_commit"],
        "index_schema_version": "0.1.0",
        "validation": {"result": "PASS", "scope": "structural_and_local_integrity_only"},
        "raw_files": raw,
        "records": normalized,
    }
    return ci.seal(snapshot, "snapshot_sha256")


def write_snapshot(directory, project_id, value):
    path = directory / f"{project_id}.json"
    ci.write_json(path, value)
    return f"{project_id}={path}"


class ResearchCIContractTests(unittest.TestCase):
    def setUp(self):
        self.catalog = fixture_catalog()
        self.snapshots = [make_snapshot(project) for project in self.catalog["projects"]]
        self.catalog_tmp = tempfile.TemporaryDirectory()
        self.project_index = write_project_index(Path(self.catalog_tmp.name) / "research-index.json")

    def tearDown(self):
        self.catalog_tmp.cleanup()

    def test_pinned_five_project_fixture_is_explicitly_synthetic(self):
        self.assertEqual(self.catalog["fixture_kind"], "synthetic_conformance_only")
        self.assertEqual(len(self.catalog["projects"]), 5)
        for project, snapshot in zip(self.catalog["projects"], self.snapshots):
            self.assertEqual(len(project["source_commit"]), 40)
            ci.verify_snapshot(snapshot, project)

    def test_versioned_schemas_and_artifact_readback(self):
        for name, schema_id in (
                ("research-snapshot.schema.json", ci.SNAPSHOT_SCHEMA),
                ("research-aggregate.schema.json", ci.AGGREGATE_SCHEMA),
                ("research-delta.schema.json", ci.DELTA_SCHEMA)):
            schema = ci.load_json(ROOT / "schemas" / name)
            self.assertEqual(schema["$id"], schema_id)
            self.assertFalse(schema["additionalProperties"])
        project = self.catalog["projects"][0]
        snapshot = self.snapshots[0]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "snapshot.json"
            ci.write_json(path, snapshot)
            readback = ci.verify_snapshot_file(path, self.project_index,
                                               project["repository"], project["source_commit"])
            self.assertEqual(readback, snapshot)
            with self.assertRaisesRegex(ValueError, "source revision"):
                ci.verify_snapshot_file(path, self.project_index,
                                        project["repository"], "0" * 40)

    def test_snapshot_rejects_duplicate_ids_unknown_status_and_unknown_fields(self):
        project = self.catalog["projects"][0]
        duplicate = copy.deepcopy(self.snapshots[0])
        duplicate["records"].append(copy.deepcopy(duplicate["records"][0]))
        duplicate["snapshot_sha256"] = ci.digest_object({
            key: value for key, value in duplicate.items() if key != "snapshot_sha256"})
        with self.assertRaisesRegex(ValueError, "duplicate record identity"):
            ci.verify_snapshot(duplicate, project)

        invalid_status = copy.deepcopy(self.snapshots[0])
        invalid_status["records"][0]["value"]["status"] = "unrecognized"
        invalid_status["records"][0]["status"] = "unrecognized"
        invalid_status["snapshot_sha256"] = ci.digest_object({
            key: value for key, value in invalid_status.items() if key != "snapshot_sha256"})
        with self.assertRaisesRegex(ValueError, "invalid or inconsistent"):
            ci.verify_snapshot(invalid_status, project)

        unknown = copy.deepcopy(self.snapshots[0])
        unknown["surprise"] = True
        unknown["snapshot_sha256"] = ci.digest_object({
            key: value for key, value in unknown.items() if key != "snapshot_sha256"})
        with self.assertRaisesRegex(ValueError, "missing or unknown fields"):
            ci.verify_snapshot(unknown, project)

    def test_snapshot_rejects_wrong_repository_even_with_valid_digest(self):
        project = self.catalog["projects"][0]
        wrong = copy.deepcopy(self.snapshots[0])
        wrong["repository"] = "CentralInfraResearch/other"
        wrong["snapshot_sha256"] = ci.digest_object({
            key: value for key, value in wrong.items() if key != "snapshot_sha256"})
        with self.assertRaisesRegex(ValueError, "project/repository mismatch"):
            ci.verify_snapshot(wrong, project)

    def test_aggregate_is_deterministic_under_input_reordering(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = [write_snapshot(root, project["id"], snapshot)
                    for project, snapshot in zip(self.catalog["projects"], self.snapshots)]
            first = ci.aggregate_snapshots(self.project_index, args)
            second = ci.aggregate_snapshots(self.project_index, list(reversed(args)))
            self.assertEqual(first, second)
            self.assertEqual(first["status"], "COMPLETE")
            self.assertEqual(len(first["projects"]), 5)
            self.assertEqual(len(first["records"]), 7)

    def test_missing_and_corrupt_snapshots_remain_explicit_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = [write_snapshot(root, project["id"], snapshot)
                    for project, snapshot in zip(self.catalog["projects"][:4], self.snapshots[:4])]
            aggregate = ci.aggregate_snapshots(self.project_index, args)
            row = next(project for project in aggregate["projects"] if project["id"] == "CIR-05")
            self.assertEqual(row["status"], "UNAVAILABLE")
            self.assertEqual(aggregate["status"], "UNKNOWN")

            corrupt = copy.deepcopy(self.snapshots[0])
            corrupt["records"][0]["value"]["statement"] = "tampered"
            ci.write_json(root / "bad.json", corrupt)
            args = [f"CIR-01={root / 'bad.json'}"] + [
                write_snapshot(root, project["id"], snapshot)
                for project, snapshot in zip(self.catalog["projects"][1:], self.snapshots[1:])]
            aggregate = ci.aggregate_snapshots(self.project_index, args)
            row = next(project for project in aggregate["projects"] if project["id"] == "CIR-01")
            self.assertEqual(row["status"], "INVALID")
            self.assertEqual(aggregate["status"], "UNKNOWN")

    def test_aggregate_rejects_malformed_raw_inventory_and_status(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = [write_snapshot(root, project["id"], snapshot)
                    for project, snapshot in zip(self.catalog["projects"], self.snapshots)]
            aggregate = ci.aggregate_snapshots(self.project_index, args)

            corrupt_raw = copy.deepcopy(aggregate)
            corrupt_raw["projects"][0]["raw_files"][0]["sha256"] = "bad"
            corrupt_raw = ci.seal(corrupt_raw, "aggregate_sha256")
            with self.assertRaisesRegex(ValueError, "raw file digest"):
                ci.verify_aggregate(corrupt_raw)

            corrupt_status = copy.deepcopy(aggregate)
            corrupt_status["records"][0]["status"] = "made-up"
            corrupt_status["records"][0]["value"]["status"] = "made-up"
            corrupt_status = ci.seal(corrupt_status, "aggregate_sha256")
            with self.assertRaisesRegex(ValueError, "record status"):
                ci.verify_aggregate(corrupt_status)

    def test_duplicate_project_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "snapshot.json"
            ci.write_json(path, self.snapshots[0])
            with self.assertRaisesRegex(ValueError, "duplicate or empty"):
                ci.aggregate_snapshots(self.project_index,
                                       [f"CIR-01={path}", f"CIR-01={path}"])

    def test_delta_reports_add_change_remove_review_and_source_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            before_args = [write_snapshot(Path(temp), project["id"], snapshot)
                           for project, snapshot in zip(self.catalog["projects"], self.snapshots)]
            before = ci.aggregate_snapshots(self.project_index, before_args)

            changed_project = copy.deepcopy(self.catalog["projects"][0])
            changed_records = [
                {"record_kind": "claim", "value": {"id": "CIR-01-C001", "status": "supported",
                                                   "statement": "synthetic changed claim"}},
                {"record_kind": "claim", "value": {"id": "CIR-01-C002", "status": "proposed",
                                                   "statement": "synthetic added claim"}},
                {"record_kind": "review", "value": {"id": "CIR-01-R001", "claim_id": "CIR-01-C001",
                                                    "decision": "supported", "rationale": "synthetic review"}},
            ]
            after_snapshots = [make_snapshot(changed_project, changed_records,
                                             "9" * 40)] + self.snapshots[1:]
            after_args = [write_snapshot(Path(temp), project["id"], snapshot)
                          for project, snapshot in zip(self.catalog["projects"], after_snapshots)]
            after = ci.aggregate_snapshots(self.project_index, after_args)
            delta = ci.build_delta(before, after)
            self.assertEqual(len(delta["added"]), 1)
            self.assertEqual(len(delta["changed"]), 2)
            self.assertEqual(len(delta["removed"]), 1)
            self.assertEqual(len(delta["review_status_changes"]), 1)
            self.assertEqual(len(delta["source_revision_changes"]), 1)
            self.assertEqual(delta["incomplete_projects"], [])

    def test_unavailable_project_is_not_misreported_as_removals(self):
        with tempfile.TemporaryDirectory() as temp:
            before_args = [write_snapshot(Path(temp), project["id"], snapshot)
                           for project, snapshot in zip(self.catalog["projects"], self.snapshots)]
            before = ci.aggregate_snapshots(self.project_index, before_args)
            after_args = [write_snapshot(Path(temp), project["id"], snapshot)
                          for project, snapshot in zip(self.catalog["projects"][1:], self.snapshots[1:])]
            after = ci.aggregate_snapshots(self.project_index, after_args)
            delta = ci.build_delta(before, after)
            self.assertEqual(delta["incomplete_projects"], ["CIR-01"])
            self.assertEqual(delta["removed"], [])

    def test_snapshot_binds_exact_checked_out_commit_and_raw_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "claims").mkdir()
            (root / "evidence").mkdir()
            (root / "reviews").mkdir()
            metadata = {"id": "CIR-01", "schema_version": "0.1.0"}
            claim = {"id": "CIR-01-C001", "status": "proposed",
                     "statement": "synthetic snapshot test"}
            (root / "research.json").write_text(json.dumps(metadata), encoding="utf-8")
            artifact = {"fixture": "evidence payload"}
            evidence = {"id": "CIR-01-E001", "kind": "source",
                        "path": "artifacts/CIR-01-E001.json",
                        "sha256": ci.digest_object(artifact)}
            review = {"id": "CIR-01-R001", "decision": "inconclusive"}
            (root / "claims/CIR-01-C001.json").write_text(json.dumps(claim), encoding="utf-8")
            (root / "artifacts").mkdir()
            (root / "artifacts/CIR-01-E001.json").write_text(
                json.dumps(artifact), encoding="utf-8")
            (root / "evidence/CIR-01-E001.json").write_text(json.dumps(evidence), encoding="utf-8")
            (root / "reviews/CIR-01-R001.json").write_text(json.dumps(review), encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "fixture"], check=True)
            commit = ci.current_commit(root)
            validated = {"topic": "CIR-01", "schema_version": "0.1.0",
                         "claims": [claim], "evidence": [evidence], "reviews": [review],
                         "validation": "structural_and_local_integrity_only"}
            snapshot = ci.build_snapshot(root, "CentralInfraResearch/merkle-ci",
                                         commit, validated,
                                         ci.project_catalog(self.project_index))
            ci.verify_snapshot(snapshot, {"id": "CIR-01",
                                          "repository": "CentralInfraResearch/merkle-ci"})
            self.assertEqual([row["kind"] for row in snapshot["records"]],
                             ["claim", "evidence", "review"])
            with tempfile.TemporaryDirectory() as readback_temp:
                snapshot_path = Path(readback_temp) / "snapshot.json"
                ci.write_json(snapshot_path, snapshot)
                verified = ci.verify_snapshot_file(
                    snapshot_path, self.project_index,
                    "CentralInfraResearch/merkle-ci", commit)
                self.assertEqual(verified, snapshot)
            with self.assertRaisesRegex(ValueError, "revision mismatch"):
                ci.build_snapshot(root, "CentralInfraResearch/merkle-ci",
                                  "0" * 40, validated,
                                  ci.project_catalog(self.project_index))

            stale = copy.deepcopy(validated)
            stale["claims"][0]["statement"] = "different indexed content"
            with self.assertRaisesRegex(ValueError, "validated index record does not match source bytes"):
                ci.build_snapshot(root, "CentralInfraResearch/merkle-ci",
                                  commit, stale, ci.project_catalog(self.project_index))

            unknown_record_type = {**validated, "mutants": []}
            with self.assertRaisesRegex(ValueError, "unknown record type"):
                ci.build_snapshot(root, "CentralInfraResearch/merkle-ci",
                                  commit, unknown_record_type,
                                  ci.project_catalog(self.project_index))


    def test_snapshot_refuses_edited_worktree_and_stale_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ci.write_json(root / "research.json", {"id": "CIR-01", "schema_version": "0.1.0"})
            claim = {"id": "CIR-01-C001", "status": "proposed"}
            ci.write_json(root / "claims/CIR-01-C001.json", claim)
            def git(*args):
                subprocess.run(["git", "-C", str(root), *args], check=True)
            git("init", "-q")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Test")
            git("add", ".")
            git("commit", "-qm", "initial claim")
            catalog = ci.project_catalog(self.project_index)
            index = {"topic": "CIR-01", "schema_version": "0.1.0", "claims": [claim],
                     "evidence": [], "reviews": [],
                     "validation": "structural_and_local_integrity_only"}
            commit = ci.current_commit(root)
            snapshot = ci.build_snapshot(root, catalog[0]["repository"], commit, index, catalog)
            meta = root / "research.json"
            meta.write_bytes(meta.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "bytes differ from source commit"):
                ci.build_snapshot(root, catalog[0]["repository"], commit, index, catalog)

            git("checkout", "--", "research.json")
            added = {"id": "CIR-01-C002", "status": "proposed"}
            ci.write_json(root / "claims/CIR-01-C002.json", added)
            with self.assertRaisesRegex(ValueError, "inventory does not match source commit"):
                ci.build_snapshot(root, catalog[0]["repository"], commit, index, catalog)
            git("add", ".")
            git("commit", "-qm", "second claim")
            commit = ci.current_commit(root)
            with self.assertRaisesRegex(ValueError, "index omits committed records"):
                ci.build_snapshot(root, catalog[0]["repository"], commit, index, catalog)
            result = ci.build_snapshot(
                root, catalog[0]["repository"], commit,
                {**index, "claims": [claim, added]}, catalog,
            )
            self.assertEqual(len(result["records"]), 2)
            ci.verify_snapshot(result, catalog[0])
            self.assertEqual(len(snapshot["records"]), 1)

    def test_snapshot_readback_rejects_missing_normalized_record(self):
        snapshot = copy.deepcopy(self.snapshots[0])
        snapshot["records"].pop()
        snapshot = ci.seal(snapshot, "snapshot_sha256")
        with self.assertRaisesRegex(ValueError, "records do not cover the raw record inventory"):
            ci.verify_snapshot(snapshot, self.catalog["projects"][0])

    def test_snapshot_accepts_an_empty_record_population(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for directory in ("claims", "evidence", "reviews"):
                (root / directory).mkdir()
            (root / "research.json").write_text(
                json.dumps({"id": "CIR-01", "schema_version": "0.1.0"}),
                encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email",
                            "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name",
                            "Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "empty fixture"],
                           check=True)
            commit = ci.current_commit(root)
            validated = {"topic": "CIR-01", "schema_version": "0.1.0",
                         "claims": [], "evidence": [], "reviews": [],
                         "validation": "structural_and_local_integrity_only"}
            snapshot = ci.build_snapshot(
                root, "CentralInfraResearch/merkle-ci", commit, validated,
                ci.project_catalog(self.project_index))
            ci.verify_snapshot(snapshot, {"id": "CIR-01",
                                          "repository": "CentralInfraResearch/merkle-ci"})
            self.assertEqual(snapshot["records"], [])
            self.assertEqual(len(snapshot["raw_files"]), 1)

if __name__ == "__main__":
    unittest.main()
