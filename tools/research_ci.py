#!/usr/bin/env python3
"""Deterministic P1 research snapshot, aggregate, and delta CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0.0"
SNAPSHOT_SCHEMA = "CIR-Research-Snapshot/1"
AGGREGATE_SCHEMA = "CIR-Research-Aggregate/1"
DELTA_SCHEMA = "CIR-Research-Delta/1"
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
RECORD_KINDS = ("claims", "evidence", "reviews")
RECORD_DIRECTORY_TO_KIND = {
    "claims": "claim",
    "evidence": "evidence",
    "reviews": "review",
}
RECORD_KIND_TO_DIRECTORY = {kind: directory for directory, kind in RECORD_DIRECTORY_TO_KIND.items()}
RECORD_STATUS_CONTRACTS = {
    "claim": ("status", {"proposed", "supported", "contradicted", "inconclusive", "withdrawn"}),
    "evidence": ("kind", {"measurement", "test", "source", "counterexample", "other"}),
    "review": ("decision", {"supported", "contradicted", "inconclusive"}),
}
VALIDATED_INDEX_FIELDS = {
    "topic", "schema_version", "claims", "evidence", "reviews", "validation",
}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_object(value: Any) -> str:
    return digest_bytes(canonical_bytes(value))


def load_json(path: Path) -> Any:
    return parse_json(path.read_bytes())


def parse_json(data: bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate JSON key: {key}")
            out[key] = value
        return out
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(
                          ValueError(f"invalid JSON number: {value}")))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(value) + b"\n")


def safe_relative(value: Any) -> str:
    if type(value) is not str or not value or value.startswith("/") or "\\" in value:
        raise ValueError("unsafe repository path")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("unsafe repository path")
    return value


def seal(value: dict[str, Any], digest_field: str) -> dict[str, Any]:
    payload = {key: item for key, item in value.items() if key != digest_field}
    return {**payload, digest_field: digest_object(payload)}


def verify_seal(value: Any, digest_field: str, label: str) -> None:
    if type(value) is not dict:
        raise ValueError(f"{label} must be an object")
    stated = value.get(digest_field)
    if type(stated) is not str or not SHA256.fullmatch(stated):
        raise ValueError(f"{label} has invalid digest")
    if stated != digest_object({key: item for key, item in value.items()
                                if key != digest_field}):
        raise ValueError(f"{label} digest mismatch")


def project_catalog(index_path: Path) -> list[dict[str, str]]:
    index = load_json(index_path)
    if type(index) is not dict or index.get("schema_version") != "0.1.0":
        raise ValueError("unsupported project index")
    projects = index.get("projects")
    if type(projects) is not list:
        raise ValueError("project index has no project list")
    result = []
    seen = set()
    repositories = set()
    for project in projects:
        if type(project) is not dict or set(project) != {"id", "repository", "stage"}:
            raise ValueError("invalid project index row")
        pid, repo = project["id"], project["repository"]
        if (type(pid) is not str or not re.fullmatch(r"CIR-0[1-5]", pid)
                or type(repo) is not str or not repo or pid in seen or repo in repositories):
            raise ValueError("invalid or duplicate project identity")
        seen.add(pid)
        repositories.add(repo)
        result.append({"id": pid, "repository": repo})
    if seen != {f"CIR-0{i}" for i in range(1, 6)}:
        raise ValueError("P1 requires the five declared topic projects")
    return sorted(result, key=lambda row: row["id"].encode("utf-8"))


def current_commit(root: Path) -> str:
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True)
    value = result.stdout.strip()
    if not SHA40.fullmatch(value):
        raise ValueError("repository HEAD is not a full commit SHA")
    return value


def committed_blobs(root: Path, commit_sha: str) -> dict[bytes, bytes]:
    """Index ordinary file blobs in the exact tree, not the Git index."""
    tree = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), "ls-tree", "-rz", commit_sha],
        check=True, capture_output=True,
    ).stdout
    blobs = {}
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        attributes, path = entry.split(b"\t", 1)
        mode, kind, object_id = attributes.split()
        if kind == b"blob" and mode in (b"100644", b"100755"):
            blobs[path] = object_id
    return blobs


def record_inventory(paths: Iterable[str]) -> set[str]:
    return {path for path in paths
            if path.count("/") == 1
            and path.split("/", 1)[0] in RECORD_KINDS
            and path.endswith(".json")}


def build_snapshot(root: Path, repository: str, commit_sha: str,
                   validated_index: dict[str, Any], catalog: list[dict[str, str]]) -> dict[str, Any]:
    root = root.resolve(strict=True)
    if type(validated_index) is not dict or set(validated_index) != VALIDATED_INDEX_FIELDS:
        raise ValueError("validated index has missing or unknown record type fields")
    if not SHA40.fullmatch(commit_sha):
        raise ValueError("commit SHA must be full lowercase SHA-1")
    actual_commit = current_commit(root)
    if actual_commit != commit_sha:
        raise ValueError(f"checked-out revision mismatch: {actual_commit}")
    blobs = committed_blobs(root, commit_sha)
    raw: dict[str, bytes] = {}

    def add_raw(path_value: str) -> None:
        rel = safe_relative(path_value)
        if rel in raw:
            return
        path = root / rel
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError(f"missing or unsafe raw file: {rel}")
        if path.is_symlink():
            raise ValueError(f"symlink raw file is unsupported: {rel}")
        blob = blobs.get(rel.encode("utf-8"))
        if blob is None:
            raise ValueError(f"raw file is not a committed regular file: {rel}")
        data = resolved.read_bytes()
        committed = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), "cat-file", "blob",
             blob.decode("ascii")],
            check=True, capture_output=True,
        ).stdout
        if data != committed:
            raise ValueError(f"raw file bytes differ from source commit: {rel}")
        raw[rel] = data

    add_raw("research.json")
    metadata = parse_json(raw["research.json"])
    project_id = metadata.get("id")
    expected = {item["id"]: item["repository"] for item in catalog}
    if project_id not in expected or expected[project_id] != repository:
        raise ValueError("repository does not match the pinned project catalog")
    if validated_index.get("topic") != project_id:
        raise ValueError("validated index topic mismatch")
    schema_version = metadata.get("schema_version")
    if validated_index.get("schema_version") != schema_version:
        raise ValueError("validated index schema version mismatch")

    working_record_paths = {
        path.relative_to(root).as_posix()
        for kind in RECORD_KINDS for path in (root / kind).glob("*.json")
    }
    committed_record_paths = record_inventory(
        path.decode("utf-8", errors="surrogateescape") for path in blobs
    )
    if working_record_paths != committed_record_paths:
        raise ValueError("working record inventory does not match source commit")
    for path in sorted(committed_record_paths):
        add_raw(path)

    evidence = validated_index.get("evidence")
    if type(evidence) is not list:
        raise ValueError("validated index has no evidence list")
    for item in evidence:
        add_raw(item["path"])

    records = []
    projected_paths = set()
    for kind in RECORD_KINDS:
        items = validated_index.get(kind)
        if type(items) is not list:
            raise ValueError(f"validated index has no {kind} list")
        for value in items:
            if type(value) is not dict or type(value.get("id")) is not str:
                raise ValueError(f"invalid {kind} record")
            rel = f"{kind}/{value['id']}.json"
            if rel not in raw:
                raise ValueError(f"raw record bytes missing: {rel}")
            if rel in projected_paths:
                raise ValueError(f"duplicate validated index record: {rel}")
            projected_paths.add(rel)
            if rel not in committed_record_paths or parse_json(raw[rel]) != value:
                raise ValueError(f"validated index record does not match source bytes: {rel}")
            status = value.get("status", value.get("kind", value.get("decision", "unknown")))
            records.append({
                "kind": RECORD_DIRECTORY_TO_KIND[kind],
                "id": value["id"],
                "status": status,
                "raw_path": rel,
                "raw_sha256": digest_bytes(raw[rel]),
                "value": value,
            })
    if projected_paths != committed_record_paths:
        missing = ", ".join(sorted(committed_record_paths - projected_paths))
        raise ValueError(f"validated index omits committed records: {missing}")
    records.sort(key=lambda row: (row["kind"].encode("utf-8"),
                                  row["id"].encode("utf-8")))
    snapshot = {
        "schema": SNAPSHOT_SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "project_id": project_id,
        "repository": repository,
        "source_commit": commit_sha,
        "index_schema_version": schema_version,
        "validation": {
            "result": "PASS",
            "scope": validated_index.get("validation", "structural_and_local_integrity_only"),
        },
        "raw_files": [{"path": path, "sha256": digest_bytes(raw[path])}
                      for path in sorted(raw, key=lambda item: item.encode("utf-8"))],
        "records": records,
    }
    return seal(snapshot, "snapshot_sha256")


def verify_snapshot(value: Any, expected: dict[str, str]) -> None:
    verify_seal(value, "snapshot_sha256", "snapshot")
    required = {"schema", "schema_version", "project_id", "repository", "source_commit",
                "index_schema_version", "validation", "raw_files", "records", "snapshot_sha256"}
    if type(value) is not dict or set(value) != required:
        raise ValueError("snapshot has missing or unknown fields")
    if value.get("schema") != SNAPSHOT_SCHEMA or value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported snapshot schema")
    project_id = expected["id"]
    if value.get("project_id") != project_id or value.get("repository") != expected["repository"]:
        raise ValueError("snapshot project/repository mismatch")
    if type(value.get("source_commit")) is not str or not SHA40.fullmatch(value["source_commit"]):
        raise ValueError("snapshot source commit is not a full SHA")
    if type(value.get("index_schema_version")) is not str or not value["index_schema_version"]:
        raise ValueError("snapshot index schema version missing")
    if value.get("validation") != {
            "result": "PASS", "scope": "structural_and_local_integrity_only"}:
        raise ValueError("snapshot validation result/scope is unsupported")
    raw_files = value.get("raw_files")
    if type(raw_files) is not list:
        raise ValueError("snapshot raw_files must be an array")
    raw_seen: dict[str, str] = {}
    raw_order = []
    for item in raw_files:
        if type(item) is not dict or set(item) != {"path", "sha256"}:
            raise ValueError("invalid raw file digest entry")
        path = safe_relative(item["path"])
        if path in raw_seen or type(item["sha256"]) is not str or not SHA256.fullmatch(item["sha256"]):
            raise ValueError("duplicate or invalid raw file digest entry")
        raw_seen[path] = item["sha256"]
        raw_order.append(path)
    if raw_order != sorted(raw_order, key=lambda item: item.encode("utf-8")):
        raise ValueError("raw file inventory is not deterministically ordered")
    if "research.json" not in raw_seen:
        raise ValueError("raw file inventory omits research.json")
    records = value.get("records")
    if type(records) is not list:
        raise ValueError("snapshot records must be an array")
    identities = set()
    record_order = []
    projected_paths = set()
    for record in records:
        if type(record) is not dict or set(record) != {
                "kind", "id", "status", "raw_path", "raw_sha256", "value"}:
            raise ValueError("invalid snapshot record")
        kind, record_id = record["kind"], record["id"]
        if kind not in {"claim", "evidence", "review"}:
            raise ValueError("invalid record kind")
        if type(record_id) is not str or not record_id.startswith(project_id + "-"):
            raise ValueError("invalid record ID for project")
        identity = (kind, record_id)
        if identity in identities:
            raise ValueError("duplicate record identity")
        identities.add(identity)
        record_order.append(identity)
        raw_path = safe_relative(record["raw_path"])
        projected_paths.add(raw_path)
        expected_dir = RECORD_KIND_TO_DIRECTORY[kind]
        expected_path = expected_dir + "/" + record_id + ".json"
        if raw_path != expected_path or raw_seen.get(raw_path) != record["raw_sha256"]:
            raise ValueError("record raw path/digest not present in raw file inventory")
        if type(record["value"]) is not dict or record["value"].get("id") != record_id:
            raise ValueError("record value identity mismatch")
        status_key, allowed = RECORD_STATUS_CONTRACTS[kind]
        status = record["value"].get(status_key)
        if status not in allowed or record["status"] != status:
            raise ValueError("invalid or inconsistent record status")
    if projected_paths != record_inventory(raw_seen):
        raise ValueError("snapshot records do not cover the raw record inventory")
    if record_order != sorted(record_order, key=lambda item: (item[0].encode("utf-8"), item[1].encode("utf-8"))):
        raise ValueError("snapshot records are not deterministically ordered")


def verify_snapshot_file(path: Path, index_path: Path, repository: str,
                        commit_sha: str) -> dict[str, Any]:
    catalog = project_catalog(index_path)
    expected = next((row for row in catalog if row["repository"] == repository), None)
    if expected is None:
        raise ValueError("repository is not in the pinned project catalog")
    snapshot = load_json(path)
    verify_snapshot(snapshot, expected)
    if snapshot.get("source_commit") != commit_sha:
        raise ValueError("snapshot source revision does not match expected commit")
    return snapshot


def aggregate_snapshots(index_path: Path, snapshot_args: list[str]) -> dict[str, Any]:
    catalog = project_catalog(index_path)
    by_id: dict[str, Path] = {}
    for arg in snapshot_args:
        if "=" not in arg:
            raise ValueError("snapshot input must be PROJECT_ID=PATH")
        pid, raw_path = arg.split("=", 1)
        if not pid or pid in by_id:
            raise ValueError("duplicate or empty snapshot project input")
        by_id[pid] = Path(raw_path)
    expected_ids = {row["id"] for row in catalog}
    if not set(by_id) <= expected_ids:
        raise ValueError("snapshot input contains an undeclared project")
    project_rows = []
    records = []
    record_ids = set()
    for expected in catalog:
        pid = expected["id"]
        path = by_id.get(pid)
        if path is None:
            project_rows.append({**expected, "status": "UNAVAILABLE",
                                 "source_commit": None, "snapshot_sha256": None,
                                 "error": "snapshot not supplied"})
            continue
        try:
            snapshot = load_json(path)
            verify_snapshot(snapshot, expected)
            project_rows.append({**expected, "status": "VALID",
                                 "source_commit": snapshot["source_commit"],
                                 "snapshot_sha256": snapshot["snapshot_sha256"],
                                 "raw_files": snapshot["raw_files"]})
            for record in snapshot["records"]:
                identity = (pid, record["kind"], record["id"])
                if identity in record_ids:
                    raise ValueError(f"duplicate aggregate record identity: {identity}")
                record_ids.add(identity)
                records.append({
                    "project_id": pid,
                    "repository": expected["repository"],
                    "source_commit": snapshot["source_commit"],
                    **record,
                })
        except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as error:
            project_rows.append({**expected, "status": "INVALID",
                                 "source_commit": None, "snapshot_sha256": None,
                                 "error": str(error)})
    records.sort(key=lambda row: (row["project_id"].encode("utf-8"),
                                  row["kind"].encode("utf-8"),
                                  row["id"].encode("utf-8")))
    counts: dict[str, dict[str, int]] = {}
    for record in records:
        category = {"claim": "status", "evidence": "kind", "review": "decision"}[record["kind"]]
        value = record["value"].get(category, "unknown")
        key = f"{record['kind']}.{category}"
        counts.setdefault(key, {})
        counts[key][value] = counts[key].get(value, 0) + 1
    complete = all(row["status"] == "VALID" for row in project_rows)
    aggregate = {
        "schema": AGGREGATE_SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "catalog_sha256": digest_bytes(index_path.read_bytes()),
        "status": "COMPLETE" if complete else "UNKNOWN",
        "projects": project_rows,
        "records": records,
        "status_counts": counts,
    }
    return seal(aggregate, "aggregate_sha256")


def verify_aggregate(value: Any) -> None:
    verify_seal(value, "aggregate_sha256", "aggregate")
    required = {"schema", "schema_version", "catalog_sha256", "status",
                "projects", "records", "status_counts", "aggregate_sha256"}
    if type(value) is not dict or set(value) != required:
        raise ValueError("aggregate has missing or unknown fields")
    if value.get("schema") != AGGREGATE_SCHEMA or value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported aggregate schema")
    if type(value.get("catalog_sha256")) is not str or not SHA256.fullmatch(value["catalog_sha256"]):
        raise ValueError("invalid project catalog digest")
    projects = value.get("projects")
    if type(projects) is not list:
        raise ValueError("aggregate projects must be an array")
    by_id = {}
    project_order = []
    repositories = set()
    allowed_project_fields = {
        "id", "repository", "status", "source_commit", "snapshot_sha256",
        "raw_files", "error",
    }
    for project in projects:
        if type(project) is not dict or not {"id", "repository", "status",
                "source_commit", "snapshot_sha256"} <= set(project) or not set(project) <= allowed_project_fields:
            raise ValueError("invalid aggregate project row")
        pid = project["id"]
        if type(pid) is not str or not re.fullmatch(r"CIR-0[1-5]", pid) or pid in by_id:
            raise ValueError("duplicate or invalid aggregate project identity")
        if type(project["repository"]) is not str or not project["repository"] or project["repository"] in repositories:
            raise ValueError("invalid or duplicate aggregate repository")
        repositories.add(project["repository"])
        if type(project["status"]) is not str or project["status"] not in {"VALID", "INVALID", "UNAVAILABLE"}:
            raise ValueError("invalid project availability status")
        if project["status"] == "VALID":
            if (type(project["source_commit"]) is not str or not SHA40.fullmatch(project["source_commit"])
                    or type(project["snapshot_sha256"]) is not str
                    or not SHA256.fullmatch(project["snapshot_sha256"])):
                raise ValueError("valid project lacks revision or snapshot digest")
            if type(project.get("raw_files")) is not list or "error" in project:
                raise ValueError("valid project has invalid raw file inventory or error")
            raw_paths = []
            raw_seen = set()
            for item in project["raw_files"]:
                if type(item) is not dict or set(item) != {"path", "sha256"}:
                    raise ValueError("invalid aggregate raw file entry")
                path = safe_relative(item["path"])
                if (path in raw_seen or type(item["sha256"]) is not str
                        or not SHA256.fullmatch(item["sha256"])):
                    raise ValueError("duplicate or invalid aggregate raw file digest")
                raw_seen.add(path)
                raw_paths.append(path)
            if (raw_paths != sorted(raw_paths, key=lambda item: item.encode("utf-8"))
                    or "research.json" not in raw_seen):
                raise ValueError("aggregate raw file inventory is incomplete or unordered")
        else:
            if project["source_commit"] is not None or project["snapshot_sha256"] is not None:
                raise ValueError("invalid/unavailable project carries a pinned snapshot")
            if "raw_files" in project or type(project.get("error")) is not str or not project["error"]:
                raise ValueError("invalid/unavailable project lacks a reason or carries raw files")
        by_id[pid] = project
        project_order.append(pid)
    if set(by_id) != {f"CIR-0{i}" for i in range(1, 6)}:
        raise ValueError("aggregate must retain all five declared projects")
    if project_order != sorted(project_order):
        raise ValueError("aggregate projects are not deterministically ordered")
    expected_status = "COMPLETE" if all(row["status"] == "VALID" for row in by_id.values()) else "UNKNOWN"
    if value.get("status") != expected_status:
        raise ValueError("aggregate completeness status is inconsistent")
    records = value.get("records")
    if type(records) is not list:
        raise ValueError("aggregate records must be an array")
    identities = set()
    counts: dict[str, dict[str, int]] = {}
    order = []
    for record in records:
        required_record = {"project_id", "repository", "source_commit", "kind", "id",
                           "status", "raw_path", "raw_sha256", "value"}
        if type(record) is not dict or set(record) != required_record:
            raise ValueError("invalid aggregate record")
        pid = record["project_id"]
        project = by_id.get(pid)
        if project is None or project["status"] != "VALID":
            raise ValueError("aggregate record belongs to invalid/unavailable project")
        if record["repository"] != project["repository"] or record["source_commit"] != project["source_commit"]:
            raise ValueError("aggregate record provenance mismatch")
        if record["kind"] not in {"claim", "evidence", "review"} or not record["id"].startswith(pid + "-"):
            raise ValueError("invalid aggregate record identity")
        identity = (pid, record["kind"], record["id"])
        if identity in identities:
            raise ValueError("duplicate aggregate record identity")
        identities.add(identity)
        order.append(identity)
        if type(record["value"]) is not dict or record["value"].get("id") != record["id"]:
            raise ValueError("aggregate record value identity mismatch")
        raw_path = safe_relative(record["raw_path"])
        raw_inventory = {item["path"]: item["sha256"] for item in project["raw_files"]}
        if raw_inventory.get(raw_path) != record["raw_sha256"]:
            raise ValueError("aggregate record raw evidence mismatch")
        status_key, allowed_status = {
            "claim": ("status", {"proposed", "supported", "contradicted", "inconclusive", "withdrawn"}),
            "evidence": ("kind", {"measurement", "test", "source", "counterexample", "other"}),
            "review": ("decision", {"supported", "contradicted", "inconclusive"}),
        }[record["kind"]]
        status = record["status"]
        if (type(status) is not str or status not in allowed_status
                or record["value"].get(status_key) != status):
            raise ValueError("aggregate record status mismatch")
        count_key = f"{record['kind']}.{status_key}"
        counts.setdefault(count_key, {})
        status = record["status"]
        counts[count_key][status] = counts[count_key].get(status, 0) + 1
    if order != sorted(order, key=lambda item: tuple(part.encode("utf-8") for part in item)):
        raise ValueError("aggregate records are not deterministically ordered")
    if value.get("status_counts") != counts:
        raise ValueError("aggregate status counts do not match records")


def _aggregate_records(aggregate: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
    project_status = {row["id"]: row["status"] for row in aggregate.get("projects", [])}
    result = {}
    for row in aggregate.get("records", []):
        if project_status.get(row.get("project_id")) == "VALID":
            key = (row["project_id"], row["kind"], row["id"])
            if key in result:
                raise ValueError(f"duplicate record identity in aggregate: {key}")
            result[key] = row
    return result


def build_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    verify_aggregate(before)
    verify_aggregate(after)
    if before.get("catalog_sha256") != after.get("catalog_sha256"):
        raise ValueError("cannot compare aggregates from different project catalogs")
    b_projects = {row["id"]: row for row in before.get("projects", [])}
    a_projects = {row["id"]: row for row in after.get("projects", [])}
    source_revision_changes = []
    for pid in sorted(set(b_projects) & set(a_projects)):
        b, a = b_projects[pid], a_projects[pid]
        if b.get("status") == a.get("status") == "VALID" and b.get("source_commit") != a.get("source_commit"):
            source_revision_changes.append({"project_id": pid, "before": b["source_commit"],
                                            "after": a["source_commit"]})
    before_records = _aggregate_records(before)
    after_records = _aggregate_records(after)
    before_valid = {pid for pid, row in b_projects.items() if row.get("status") == "VALID"}
    after_valid = {pid for pid, row in a_projects.items() if row.get("status") == "VALID"}
    comparable = before_valid & after_valid
    added, removed, changed, review_changes = [], [], [], []
    for identity in sorted(set(before_records) | set(after_records)):
        pid, kind, record_id = identity
        if pid not in comparable:
            continue
        b, a = before_records.get(identity), after_records.get(identity)
        if b is None:
            added.append(a)
        elif a is None:
            removed.append(b)
        elif canonical_bytes(b["value"]) != canonical_bytes(a["value"]) or b["raw_sha256"] != a["raw_sha256"]:
            entry = {"identity": {"project_id": pid, "kind": kind, "id": record_id},
                     "before": b, "after": a}
            changed.append(entry)
            if kind == "review" and b["value"].get("decision") != a["value"].get("decision"):
                review_changes.append({"identity": entry["identity"],
                                       "before": b["value"].get("decision"),
                                       "after": a["value"].get("decision")})
    project_unknown = sorted((set(b_projects) | set(a_projects)) - comparable)
    delta = {
        "schema": DELTA_SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "before_aggregate_sha256": before["aggregate_sha256"],
        "after_aggregate_sha256": after["aggregate_sha256"],
        "incomplete_projects": project_unknown,
        "source_revision_changes": source_revision_changes,
        "added": added,
        "changed": changed,
        "removed": removed,
        "review_status_changes": review_changes,
    }
    return seal(delta, "delta_sha256")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot")
    snap.add_argument("--root", type=Path, required=True)
    snap.add_argument("--repository", required=True)
    snap.add_argument("--commit", required=True)
    snap.add_argument("--validated-index", type=Path, required=True)
    snap.add_argument("--project-index", type=Path, default=Path(__file__).resolve().parents[1] / "research-index.json")
    snap.add_argument("--output", type=Path, required=True)
    agg = commands.add_parser("aggregate")
    agg.add_argument("--project-index", type=Path, default=Path(__file__).resolve().parents[1] / "research-index.json")
    agg.add_argument("--snapshot", action="append", default=[], metavar="PROJECT_ID=PATH")
    agg.add_argument("--output", type=Path, required=True)
    delta = commands.add_parser("delta")
    delta.add_argument("--before", type=Path, required=True)
    delta.add_argument("--after", type=Path, required=True)
    delta.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify-snapshot")
    verify.add_argument("--file", type=Path, required=True)
    verify.add_argument("--project-index", type=Path, default=Path(__file__).resolve().parents[1] / "research-index.json")
    verify.add_argument("--repository", required=True)
    verify.add_argument("--commit", required=True)
    args = parser.parse_args()
    try:
        if args.command == "verify-snapshot":
            value = verify_snapshot_file(args.file, args.project_index, args.repository, args.commit)
            print(f"PASS snapshot {value['project_id']} {value['source_commit']} {value['snapshot_sha256']}")
            return
        if args.command == "snapshot":
            index = load_json(args.validated_index)
            value = build_snapshot(args.root, args.repository, args.commit, index,
                                   project_catalog(args.project_index))
        elif args.command == "aggregate":
            value = aggregate_snapshots(args.project_index, args.snapshot)
        else:
            value = build_delta(load_json(args.before), load_json(args.after))
        write_json(args.output, value)
        print(f"PASS {args.command}: {args.output}")
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError,
            json.JSONDecodeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
