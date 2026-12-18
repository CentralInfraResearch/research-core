#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and verify deterministic, offline CIR evidence bundles.

The archive verifies byte integrity and declared provenance. It does not assert
copyright ownership, scientific validity, or independent reproduction.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ci as ci

ARCHIVE_SCHEMA = "CIR-Research-Archive/1"
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
MANIFEST_NAME = "archive-manifest.json"
MANIFEST_DIGEST_NAME = "archive-manifest.sha256"
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_MEMBER_BYTES = 128 * 1024 * 1024


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def read_json_bytes(raw: bytes) -> Any:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(
                          ValueError(f"invalid JSON number: {value}")))


def safe_path(value: str) -> str:
    if (not isinstance(value, str) or not value or "\\" in value or "\x00" in value
            or value.startswith("/") or "//" in value or ":" in value):
        raise ValueError("unsafe archive path")
    raw_parts = value.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ValueError("unsafe archive path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("unsafe archive path")
    return path.as_posix()


def _read_file(root: Path, relative: str) -> bytes:
    relative = safe_path(relative)
    path = root.joinpath(*PurePosixPath(relative).parts)
    resolved_root = root.resolve(strict=True)
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(resolved_root) or not resolved.is_file() or path.is_symlink():
        raise ValueError(f"missing or unsafe input file: {relative}")
    if path.stat().st_size > MAX_MEMBER_BYTES:
        raise ValueError(f"input file too large: {relative}")
    return path.read_bytes()


def _validate_mcp_summary(root: Path, spec: dict[str, Any]) -> None:
    path = safe_path(spec["mcp_acceptance_path"])
    result = read_json_bytes(_read_file(root, path))
    if result.get("acceptance") != "PASS":
        raise ValueError("MCP acceptance result is not PASS")
    summary = result.get("aggregate_latest", {})
    if (summary.get("aggregate_status") != "COMPLETE"
            or summary.get("project_count") != 5
            or summary.get("record_count") != 43
            or summary.get("claim_count") != 15
            or summary.get("claim_status_counts") != {"proposed": 15}):
        raise ValueError("MCP acceptance aggregate does not describe five projects and 15 proposed claims")
    pinned = result.get("pinned_exact_p0_revisions")
    if not isinstance(pinned, dict) or set(pinned) != {f"CIR-0{i}" for i in range(1, 6)}:
        raise ValueError("MCP acceptance does not include all five pinned projects")
    for row in spec["projects"]:
        item = pinned[row["id"]]
        if (item.get("status") != "AVAILABLE" or item.get("source_commit") != row["source_commit"]
                or item.get("snapshot_sha256") != row["snapshot_sha256"]
                or item.get("workflow_run_id") != row["workflow_run_id"]
                or item.get("artifact_id") != row["artifact_id"]
                or item.get("artifact_digest") != "sha256:" + row["artifact_zip_sha256"]
                or item.get("record_counts") != row["record_counts"]
                or item.get("claim_statuses") != ["proposed"]):
            raise ValueError(f"MCP pinned acceptance does not match source snapshot: {row['id']}")


def _validate_previous_baseline(root: Path, metadata: dict[str, Any]) -> None:
    previous = metadata.get("previous_baseline")
    if not isinstance(previous, dict) or previous.get("baseline_id") != "CIR-RESEARCH-BASELINE-001":
        raise ValueError("previous baseline reference missing")
    prefix = safe_path(previous["path"])
    manifest_path = f"{prefix}/digest-manifest.json"
    manifest_bytes = _read_file(root, manifest_path)
    if digest_bytes(manifest_bytes) != previous.get("digest_manifest_sha256"):
        raise ValueError("BASELINE-001 digest manifest changed")
    digest_manifest = read_json_bytes(manifest_bytes)
    files = digest_manifest.get("files")
    if not isinstance(files, dict) or digest_manifest.get("count") != len(files):
        raise ValueError("BASELINE-001 manifest inventory invalid")
    expected_paths = {safe_path(f"{prefix}/{path}") for path in files}
    for path, digest in files.items():
        source_path = safe_path(f"{prefix}/{path}")
        if digest_bytes(_read_file(root, source_path)) != digest:
            raise ValueError(f"BASELINE-001 file digest mismatch: {path}")
    additional = previous.get("additional_files")
    if not isinstance(additional, dict):
        raise ValueError("BASELINE-001 supplemental inventory missing")
    for path, digest in additional.items():
        source_path = safe_path(f"{prefix}/{path}")
        if not SHA256.fullmatch(digest) or digest_bytes(_read_file(root, source_path)) != digest:
            raise ValueError(f"BASELINE-001 supplemental file digest mismatch: {path}")
        expected_paths.add(source_path)
    actual_paths = {path.relative_to(root).as_posix() for path in root.joinpath(*PurePosixPath(prefix).parts).rglob("*")
                    if path.is_file() and path.name != "digest-manifest.json"}
    if expected_paths != actual_paths:
        raise ValueError("BASELINE-001 file inventory is incomplete or contains unexpected files")


def _validate_project(root: Path, row: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    pid = row["id"]
    if pid not in {f"CIR-0{i}" for i in range(1, 6)}:
        raise ValueError("invalid project id")
    if not SHA40.fullmatch(row.get("source_commit", "")):
        raise ValueError(f"{pid}: invalid source revision")
    if (type(row.get("workflow_run_id")) is not int or row["workflow_run_id"] <= 0
            or type(row.get("workflow_run_attempt")) is not int or row["workflow_run_attempt"] < 1
            or type(row.get("artifact_id")) is not int or row["artifact_id"] <= 0):
        raise ValueError(f"{pid}: invalid run/artifact provenance")
    if (row.get("workflow_event") != "push" or row.get("source_branch") != "main"
            or row.get("workflow_path") != ".github/workflows/research-integrity.yml"
            or row.get("workflow_conclusion") != "success"):
        raise ValueError(f"{pid}: workflow provenance does not identify a successful main run")
    for field in ("artifact_created_at", "artifact_expires_at"):
        if not isinstance(row.get(field), str) or not row[field].endswith("Z"):
            raise ValueError(f"{pid}: missing artifact {field}")
    if not re.fullmatch(r"CentralInfraResearch/[a-z0-9-]+", row.get("repository", "")):
        raise ValueError(f"{pid}: invalid source repository")
    snapshot_path = safe_path(row["snapshot_path"])
    artifact_path = safe_path(row["artifact_path"])
    snapshot_bytes = _read_file(root, snapshot_path)
    snapshot = read_json_bytes(snapshot_bytes)
    expected = {"id": pid, "repository": row["repository"]}
    ci.verify_snapshot(snapshot, expected)
    if snapshot["source_commit"] != row["source_commit"]:
        raise ValueError(f"{pid}: snapshot source revision mismatch")
    if snapshot["snapshot_sha256"] != row.get("snapshot_sha256"):
        raise ValueError(f"{pid}: snapshot seal differs from P0 source manifest")
    if digest_bytes(snapshot_bytes) != row.get("snapshot_file_sha256"):
        raise ValueError(f"{pid}: snapshot file digest differs from P0 source manifest")

    artifact_bytes = _read_file(root, artifact_path)
    if digest_bytes(artifact_bytes) != row.get("artifact_zip_sha256"):
        raise ValueError(f"{pid}: original GitHub artifact ZIP digest mismatch")
    try:
        with zipfile.ZipFile(__import__("io").BytesIO(artifact_bytes)) as artifact:
            infos = artifact.infolist()
            if len(infos) != 1 or infos[0].filename != "research-snapshot.json" or infos[0].is_dir():
                raise ValueError(f"{pid}: original artifact ZIP layout mismatch")
            if artifact.read(infos[0]) != snapshot_bytes:
                raise ValueError(f"{pid}: original artifact snapshot bytes differ")
    except zipfile.BadZipFile as error:
        raise ValueError(f"{pid}: original artifact ZIP is invalid") from error

    source_prefix = safe_path(row["source_tree_prefix"])
    source_files = []
    raw_files = snapshot["raw_files"]
    for raw in raw_files:
        source_path = safe_path(raw["path"])
        archive_path = f"{source_prefix}/{source_path}"
        content = _read_file(root, archive_path)
        if digest_bytes(content) != raw["sha256"]:
            raise ValueError(f"{pid}: raw source digest mismatch: {source_path}")
        source_files.append({"path": archive_path, "source_path": source_path,
                             "sha256": raw["sha256"],
                             "license_status": "LICENSE-REVIEW-REQUIRED"})
    expected_paths = {item["path"] for item in source_files}
    source_root = root.joinpath(*PurePosixPath(source_prefix).parts)
    actual_paths = {path.relative_to(root).as_posix() for path in source_root.rglob("*") if path.is_file()}
    if actual_paths != expected_paths:
        raise ValueError(f"{pid}: source file inventory differs from snapshot manifest")

    claims = [record for record in snapshot["records"] if record["kind"] == "claim"]
    evidence = [record for record in snapshot["records"] if record["kind"] == "evidence"]
    reviews = [record for record in snapshot["records"] if record["kind"] == "review"]
    if any(record["status"] != "proposed" for record in claims):
        raise ValueError(f"{pid}: a claim is not proposed")
    claim_ids = {record["id"] for record in claims}
    evidence_ids = {record["id"] for record in evidence}
    review_ids = {record["id"] for record in reviews}
    for claim in claims:
        value = claim["value"]
        for evidence_id in value.get("evidence_refs", []):
            if evidence_id not in evidence_ids:
                raise ValueError(f"{pid}: unresolved evidence reference {evidence_id}")
        for review_id in value.get("review_refs", []):
            if review_id not in review_ids:
                raise ValueError(f"{pid}: unresolved review reference {review_id}")
    declared = row.get("record_counts")
    observed = {"claim": len(claims), "evidence": len(evidence), "review": len(reviews)}
    if declared != observed:
        raise ValueError(f"{pid}: record counts differ from source manifest")
    if row.get("claim_ids") != sorted(claim_ids):
        raise ValueError(f"{pid}: claim inventory differs from source manifest")

    summary = {
        "id": pid,
        "repository": row["repository"],
        "source_commit": row["source_commit"],
        "workflow_run_id": row["workflow_run_id"],
        "workflow_run_attempt": row["workflow_run_attempt"],
        "workflow_event": row["workflow_event"],
        "source_branch": row["source_branch"],
        "workflow_path": row["workflow_path"],
        "workflow_conclusion": row["workflow_conclusion"],
        "artifact_id": row["artifact_id"],
        "artifact_created_at": row["artifact_created_at"],
        "artifact_expires_at": row["artifact_expires_at"],
        "artifact_zip_sha256": row["artifact_zip_sha256"],
        "snapshot_sha256": snapshot["snapshot_sha256"],
        "snapshot_file_sha256": digest_bytes(snapshot_bytes),
        "record_counts": observed,
        "claim_ids": sorted(claim_ids),
        "evidence_ids": sorted(evidence_ids),
        "review_ids": sorted(review_ids),
        "raw_source_files": source_files,
        "source_tree_prefix": source_prefix,
        "rights_status": "MIXED_OR_UNRESOLVED; do not relicense",
    }
    return summary, snapshot["records"]


def _spec_files(root: Path, spec: dict[str, Any]) -> list[dict[str, Any]]:
    files = []
    protected_prefixes = ("baseline-001/", "p0/", "core-source/")
    allowed_rights = {"CC-BY-4.0", "Apache-2.0", "LICENSE-REVIEW-REQUIRED"}
    for path in root.rglob("*"):
        if not path.is_file() or path.name in {MANIFEST_NAME, MANIFEST_DIGEST_NAME}:
            continue
        rel = path.relative_to(root).as_posix()
        safe_path(rel)
        if path.is_symlink():
            raise ValueError(f"symlink input is unsupported: {rel}")
        matching = next((item for item in spec.get("file_rights", []) if item["path"] == rel), None)
        status = matching["status"] if matching else "LICENSE-REVIEW-REQUIRED"
        if status not in allowed_rights:
            raise ValueError(f"unknown license status: {rel}")
        if (rel.startswith(protected_prefixes) or rel == "verification-tools/tools/research_ci.py") \
                and status != "LICENSE-REVIEW-REQUIRED":
            raise ValueError(f"protected upstream material cannot be relicensed here: {rel}")
        files.append({"path": rel, "sha256": digest_bytes(path.read_bytes()),
                      "license_status": status})
    return sorted(files, key=lambda item: item["path"].encode("utf-8"))


def build_archive(input_dir: Path, output: Path, *, expected_spec_sha256: str | None = None) -> tuple[str, str]:
    root = input_dir.resolve(strict=True)
    spec_path = root / "archive-spec.json"
    spec_bytes = spec_path.read_bytes()
    if expected_spec_sha256 and digest_bytes(spec_bytes) != expected_spec_sha256:
        raise ValueError("archive spec digest mismatch")
    spec = read_json_bytes(spec_bytes)
    if spec.get("baseline_id") != "CIR-RESEARCH-BASELINE-002":
        raise ValueError("unexpected baseline ID")
    rows = spec.get("projects")
    if not isinstance(rows, list) or [row.get("id") for row in rows] != [f"CIR-0{i}" for i in range(1, 6)]:
        raise ValueError("baseline must enumerate CIR-01 through CIR-05 exactly once")
    _validate_mcp_summary(root, spec)
    _validate_previous_baseline(root, spec)
    unknown_path = safe_path(spec["unknowns_path"])
    unknown_data = read_json_bytes(_read_file(root, unknown_path))
    if (not isinstance(unknown_data, dict) or not isinstance(unknown_data.get("items"), list)
            or any(not isinstance(item, dict) or item.get("status") != "UNKNOWN"
                   or not isinstance(item.get("reason"), str) or not item["reason"]
                   for item in unknown_data["items"])):
        raise ValueError("UNKNOWN register must explicitly explain each unresolved item")
    projects, all_records = [], []
    for row in rows:
        summary, records = _validate_project(root, row)
        projects.append(summary)
        all_records.extend({"project_id": row["id"], **record} for record in records)
    counts = {
        "projects": len(projects),
        "claims": sum(row["record_counts"]["claim"] for row in projects),
        "evidence": sum(row["record_counts"]["evidence"] for row in projects),
        "reviews": sum(row["record_counts"]["review"] for row in projects),
    }
    if counts != {"projects": 5, "claims": 15, "evidence": 28, "reviews": 0}:
        raise ValueError(f"unexpected baseline record counts: {counts}")
    for row in rows:
        if row.get("artifact_zip_sha256") != next(
                project["artifact_zip_sha256"] for project in projects if project["id"] == row["id"]):
            raise ValueError("artifact digest mismatch in project inventory")
    files = _spec_files(root, spec)
    payload = {
        "archive_schema": ARCHIVE_SCHEMA,
        "baseline_id": spec["baseline_id"],
        "core_revision": spec["core_revision"],
        "snapshot_schema_revision": spec["snapshot_schema_revision"],
        "snapshot_verifier_revision": spec["snapshot_verifier_revision"],
        "mcp_contract_version": spec["mcp_contract_version"],
        "mcp_acceptance_path": spec["mcp_acceptance_path"],
        "mcp_acceptance_sha256": digest_bytes(_read_file(root, spec["mcp_acceptance_path"])),
        "projects": projects,
        "record_counts": counts,
        "unknowns_path": spec["unknowns_path"],
        "unknowns_sha256": digest_bytes(_read_file(root, spec["unknowns_path"])),
        "previous_baseline": spec["previous_baseline"],
        "files": files,
        "verification_scope": "byte_integrity_and_declared_provenance_only",
        "scientific_validity": "NOT_ASSESSED",
        "license_scope": "per-file status only; no rights are granted by this archive",
    }
    manifest = {**payload, "manifest_sha256": digest_bytes(canonical_bytes(payload))}
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for entry in files:
                rel = entry["path"]
                info = zipfile.ZipInfo(rel, ZIP_EPOCH)
                info.compress_type = zipfile.ZIP_STORED
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.flag_bits = 0
                archive.writestr(info, _read_file(root, rel))
            info = zipfile.ZipInfo(MANIFEST_NAME, ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, canonical_bytes(manifest) + b"\n")
        os.replace(tmp, output)
    finally:
        if tmp.exists():
            tmp.unlink()
    manifest_digest = manifest["manifest_sha256"]
    output.with_suffix(output.suffix + ".manifest.sha256").write_text(
        manifest_digest + "  " + MANIFEST_NAME + "\n", encoding="ascii")
    return digest_bytes(output.read_bytes()), manifest_digest


@contextmanager
def _verified_archive_bytes(raw: bytes, trusted_manifest_sha256: str):
    """Validate and expose one ZIP reader backed by the exact immutable input bytes."""
    if len(raw) > MAX_ARCHIVE_BYTES:
        raise ValueError("archive exceeds size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            names = [safe_path(info.filename) for info in infos]
            if len(names) != len(set(names)):
                raise ValueError("duplicate archive member")
            if sum(info.file_size for info in infos) > MAX_ARCHIVE_BYTES:
                raise ValueError("archive expanded size exceeds limit")
            if MANIFEST_NAME not in names:
                raise ValueError("archive manifest missing")
            if any(info.file_size > MAX_MEMBER_BYTES for info in infos):
                raise ValueError("archive member exceeds size limit")
            if any(info.flag_bits & 0x1 for info in infos):
                raise ValueError("encrypted archive member is unsupported")
            manifest = read_json_bytes(archive.read(MANIFEST_NAME))
            stated = manifest.get("manifest_sha256")
            body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
            computed = digest_bytes(canonical_bytes(body))
            if stated != computed:
                raise ValueError("archive manifest digest mismatch")
            if not isinstance(trusted_manifest_sha256, str) or not SHA256.fullmatch(trusted_manifest_sha256):
                raise ValueError("an independently trusted manifest digest is required")
            if stated != trusted_manifest_sha256:
                raise ValueError("trusted manifest digest mismatch")
            if manifest.get("archive_schema") != ARCHIVE_SCHEMA:
                raise ValueError("unsupported archive schema")
            entries = manifest.get("files")
            if not isinstance(entries, list):
                raise ValueError("archive file inventory missing")
            expected = {}
            last = None
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {"path", "sha256", "license_status"}:
                    raise ValueError("invalid archive file inventory entry")
                path = safe_path(entry["path"])
                if path == MANIFEST_NAME or path in expected:
                    raise ValueError("duplicate or reserved archive path")
                if not SHA256.fullmatch(entry["sha256"]):
                    raise ValueError(f"invalid file digest: {path}")
                if last is not None and path.encode("utf-8") <= last:
                    raise ValueError("archive inventory is not sorted")
                last = path.encode("utf-8")
                expected[path] = entry
            if set(names) != set(expected) | {MANIFEST_NAME}:
                raise ValueError("archive member inventory mismatch")
            for path, entry in expected.items():
                if digest_bytes(archive.read(path)) != entry["sha256"]:
                    raise ValueError(f"archive file digest mismatch: {path}")
            _verify_payload(archive, manifest)
            verified = {"status": "PASS", "baseline_id": manifest["baseline_id"],
                        "manifest_sha256": stated, "archive_sha256": digest_bytes(raw),
                        "project_count": manifest["record_counts"]["projects"],
                        "record_counts": manifest["record_counts"],
                        "unknowns_sha256": manifest["unknowns_sha256"],
                        "verification_scope": manifest["verification_scope"]}
            yield archive, manifest, verified
    except zipfile.BadZipFile as error:
        raise ValueError("invalid archive ZIP") from error


def verify_archive(archive_path: Path, *, trusted_manifest_sha256: str) -> dict[str, Any]:
    raw = archive_path.read_bytes()
    with _verified_archive_bytes(raw, trusted_manifest_sha256) as (_archive, _manifest, verified):
        return verified


def _verify_payload(archive: zipfile.ZipFile, manifest: dict[str, Any]) -> None:
    by_name = {info.filename: info for info in archive.infolist()}
    spec_like = {"mcp_acceptance_path": manifest["mcp_acceptance_path"]}
    mcp = read_json_bytes(archive.read(spec_like["mcp_acceptance_path"]))
    if digest_bytes(archive.read(spec_like["mcp_acceptance_path"])) != manifest["mcp_acceptance_sha256"]:
        raise ValueError("MCP acceptance digest mismatch")
    aggregate = mcp.get("aggregate_latest", {})
    if (mcp.get("acceptance") != "PASS" or aggregate.get("aggregate_status") != "COMPLETE"
            or aggregate.get("project_count") != 5 or aggregate.get("record_count") != 43
            or aggregate.get("claim_count") != 15
            or mcp.get("aggregate_latest", {}).get("claim_status_counts") != {"proposed": 15}):
        raise ValueError("MCP acceptance content mismatch")
    unknown_path = manifest["unknowns_path"]
    unknown_bytes = archive.read(unknown_path)
    if digest_bytes(unknown_bytes) != manifest["unknowns_sha256"]:
        raise ValueError("UNKNOWN register digest mismatch")
    unknowns = read_json_bytes(unknown_bytes)
    if not isinstance(unknowns, dict) or not isinstance(unknowns.get("items"), list):
        raise ValueError("UNKNOWN register is malformed")
    if any(not isinstance(item, dict) or item.get("status") != "UNKNOWN"
           or not isinstance(item.get("reason"), str) or not item["reason"] for item in unknowns["items"]):
        raise ValueError("UNKNOWN register contains an unresolved item without explicit status/reason")
    project_rows = manifest.get("projects")
    if not isinstance(project_rows, list) or len(project_rows) != 5:
        raise ValueError("archive does not contain five project descriptors")
    total = {"projects": 5, "claims": 0, "evidence": 0, "reviews": 0}
    seen_projects = set()
    for row in project_rows:
        pid = row["id"]
        if pid in seen_projects:
            raise ValueError("duplicate project descriptor")
        seen_projects.add(pid)
        snapshot_path = f"p0/{pid}/research-snapshot.json"
        if snapshot_path not in by_name:
            raise ValueError(f"missing project snapshot: {pid}")
        snapshot_bytes = archive.read(snapshot_path)
        snapshot = read_json_bytes(snapshot_bytes)
        ci.verify_snapshot(snapshot, {"id": pid, "repository": row["repository"]})
        if snapshot["source_commit"] != row["source_commit"]:
            raise ValueError(f"snapshot source revision mismatch: {pid}")
        if snapshot["snapshot_sha256"] != row["snapshot_sha256"]:
            raise ValueError(f"snapshot seal mismatch: {pid}")
        if digest_bytes(snapshot_bytes) != row["snapshot_file_sha256"]:
            raise ValueError(f"snapshot file digest mismatch: {pid}")
        if (type(row.get("workflow_run_id")) is not int or row["workflow_run_id"] <= 0
                or type(row.get("workflow_run_attempt")) is not int or row["workflow_run_attempt"] < 1
                or type(row.get("artifact_id")) is not int or row["artifact_id"] <= 0
                or row.get("workflow_event") != "push" or row.get("source_branch") != "main"
                or row.get("workflow_path") != ".github/workflows/research-integrity.yml"
                or row.get("workflow_conclusion") != "success"
                or not isinstance(row.get("artifact_created_at"), str)
                or not isinstance(row.get("artifact_expires_at"), str)):
            raise ValueError(f"workflow provenance is incomplete: {pid}")
        pinned = mcp.get("pinned_exact_p0_revisions", {}).get(pid, {})
        if (pinned.get("status") != "AVAILABLE" or pinned.get("source_commit") != row["source_commit"]
                or pinned.get("snapshot_sha256") != row["snapshot_sha256"]
                or pinned.get("workflow_run_id") != row["workflow_run_id"]
                or pinned.get("artifact_id") != row["artifact_id"]
                or pinned.get("artifact_digest") != "sha256:" + row["artifact_zip_sha256"]
                or pinned.get("record_counts") != row["record_counts"]
                or pinned.get("claim_statuses") != ["proposed"]):
            raise ValueError(f"MCP pinned response differs from archived snapshot: {pid}")
        artifact_path = f"p0/{pid}/github-artifact.zip"
        if artifact_path not in by_name:
            raise ValueError(f"missing original workflow artifact ZIP: {pid}")
        artifact_bytes = archive.read(artifact_path)
        if digest_bytes(artifact_bytes) != row["artifact_zip_sha256"]:
            raise ValueError(f"original workflow artifact ZIP digest mismatch: {pid}")
        try:
            with zipfile.ZipFile(__import__("io").BytesIO(artifact_bytes)) as source_zip:
                items = source_zip.infolist()
                if (len(items) != 1 or items[0].filename != "research-snapshot.json"
                        or source_zip.read(items[0]) != snapshot_bytes):
                    raise ValueError(f"original artifact snapshot bytes differ: {pid}")
        except zipfile.BadZipFile as error:
            raise ValueError(f"original workflow artifact ZIP invalid: {pid}") from error
        actual = {"claim": 0, "evidence": 0, "review": 0}
        claim_ids = []
        evidence_ids = {rec["id"] for rec in snapshot["records"] if rec["kind"] == "evidence"}
        review_ids = {rec["id"] for rec in snapshot["records"] if rec["kind"] == "review"}
        for record in snapshot["records"]:
            actual[record["kind"]] += 1
            if record["kind"] == "claim":
                claim_ids.append(record["id"])
                if record["status"] != "proposed":
                    raise ValueError(f"claim is not proposed: {record['id']}")
                for evidence_id in record["value"].get("evidence_refs", []):
                    if evidence_id not in evidence_ids:
                        raise ValueError(f"unresolved evidence reference: {record['id']} -> {evidence_id}")
                for review_id in record["value"].get("review_refs", []):
                    if review_id not in review_ids:
                        raise ValueError(f"unresolved review reference: {record['id']} -> {review_id}")
        raw_by_path = {item["path"]: item["sha256"] for item in snapshot["raw_files"]}
        if len(raw_by_path) != len(snapshot["raw_files"]):
            raise ValueError(f"duplicate raw-file inventory entry: {pid}")
        record_raw = {}
        for record in snapshot["records"]:
            raw_path = record.get("raw_path")
            raw_digest = record.get("raw_sha256")
            if not isinstance(raw_path, str) or not isinstance(raw_digest, str):
                raise ValueError(f"record lacks raw source binding: {pid}/{record['id']}")
            if raw_path in record_raw:
                raise ValueError(f"multiple records bind to one raw file: {pid}/{raw_path}")
            if raw_by_path.get(raw_path) != raw_digest:
                raise ValueError(f"record source binding is absent or mismatched: {pid}/{record['id']}")
            record_raw[raw_path] = raw_digest
        if not set(record_raw).issubset(raw_by_path):
            raise ValueError(f"snapshot record references are not covered by the raw inventory: {pid}")
        if actual != row["record_counts"] or sorted(claim_ids) != row["claim_ids"]:
            raise ValueError(f"project record inventory mismatch: {pid}")
        snapshot_raw = {item["path"]: item["sha256"] for item in snapshot["raw_files"]}
        archived_raw = {item["source_path"]: item["sha256"] for item in row["raw_source_files"]}
        if snapshot_raw != archived_raw:
            raise ValueError(f"source tree inventory differs from snapshot raw_files: {pid}")
        for source in row["raw_source_files"]:
            path = safe_path(source["path"])
            if path not in by_name or digest_bytes(archive.read(path)) != source["sha256"]:
                raise ValueError(f"raw source record missing or changed: {pid}/{source['source_path']}")
            expected_path = f"{row['source_tree_prefix']}/{source['source_path']}"
            if path != expected_path:
                raise ValueError(f"raw source path binding mismatch: {pid}/{source['source_path']}")
        total["claims"] += actual["claim"]
        total["evidence"] += actual["evidence"]
        total["reviews"] += actual["review"]
    if seen_projects != {f"CIR-0{i}" for i in range(1, 6)}:
        raise ValueError("archive project set is incomplete")
    if total != manifest.get("record_counts") or total != {"projects": 5, "claims": 15, "evidence": 28, "reviews": 0}:
        raise ValueError("archive aggregate record counts mismatch")


def archive_pinned_response(archive_path: Path, project_id: str, commit_sha: str,
                            *, trusted_manifest_sha256: str,
                            record_id: str | None = None) -> dict[str, Any]:
    """Return a pinned response with the Research MCP fields from a verified archive."""
    if not SHA40.fullmatch(commit_sha):
        raise ValueError("commit_sha must be a full lowercase Git SHA-1")
    raw = archive_path.read_bytes()
    with _verified_archive_bytes(raw, trusted_manifest_sha256) as (archive, manifest, verified):
        row = next((item for item in manifest["projects"] if item["id"] == project_id), None)
        if row is None or row["source_commit"] != commit_sha:
            result = {"status": "UNAVAILABLE", "project_id": project_id,
                      "source_commit": commit_sha, "reason": "archive_snapshot_unavailable"}
        else:
            snapshot = read_json_bytes(archive.read(f"p0/{project_id}/research-snapshot.json"))
            records = snapshot["records"]
            if record_id is not None:
                records = [record for record in records if record["id"] == record_id]
                if not records:
                    result = {"status": "NOT_FOUND", "project_id": project_id,
                              "source_commit": commit_sha, "record_id": record_id,
                              "provenance": _archive_provenance(row, verified)}
                else:
                    result = {"status": "AVAILABLE", "project_id": project_id,
                              "source_commit": commit_sha, "snapshot_sha256": snapshot["snapshot_sha256"],
                              "validation": snapshot["validation"], "records": records,
                              "provenance": _archive_provenance(row, verified)}
            else:
                result = {"status": "AVAILABLE", "project_id": project_id,
                          "source_commit": commit_sha, "snapshot_sha256": snapshot["snapshot_sha256"],
                          "validation": snapshot["validation"], "records": records,
                          "provenance": _archive_provenance(row, verified)}
    result["response_sha256"] = digest_bytes(canonical_bytes(result))
    return result


def _archive_provenance(row: dict[str, Any], verified: dict[str, Any]) -> dict[str, Any]:
    return {
        "repository": row["repository"], "source_commit": row["source_commit"],
        "workflow_run_id": row["workflow_run_id"], "workflow_run_attempt": row["workflow_run_attempt"],
        "artifact_id": row["artifact_id"], "artifact_created_at": row["artifact_created_at"],
        "workflow_event": row["workflow_event"], "source_branch": row["source_branch"],
        "artifact_digest": "sha256:" + row["artifact_zip_sha256"],
        "artifact_expires_at": row["artifact_expires_at"],
        "core_validation_scope": "structural_and_local_integrity_only",
        "archive_id": verified["baseline_id"], "archive_sha256": verified["archive_sha256"],
        "archive_manifest_sha256": verified["manifest_sha256"],
    }


def restore_archive(archive_path: Path, destination: Path, *, trusted_manifest_sha256: str) -> dict[str, Any]:
    raw = archive_path.read_bytes()
    with _verified_archive_bytes(raw, trusted_manifest_sha256) as (archive, _manifest, result):
        destination.mkdir(parents=True, exist_ok=False)
        for info in archive.infolist():
            rel = safe_path(info.filename)
            if info.is_dir():
                raise ValueError("directory entries are not permitted")
            target = destination.joinpath(*PurePosixPath(rel).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--input", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--expected-spec-sha256")
    verify = sub.add_parser("verify")
    verify.add_argument("archive", type=Path)
    verify.add_argument("--trusted-manifest-sha256", required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--destination", type=Path, required=True)
    restore.add_argument("--trusted-manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            archive_sha, manifest_sha = build_archive(args.input, args.output,
                                                       expected_spec_sha256=args.expected_spec_sha256)
            print(json.dumps({"status": "PASS", "archive_sha256": archive_sha,
                              "manifest_sha256": manifest_sha}, sort_keys=True))
        elif args.command == "verify":
            print(json.dumps(verify_archive(args.archive,
                trusted_manifest_sha256=args.trusted_manifest_sha256), sort_keys=True))
        else:
            print(json.dumps(restore_archive(args.archive, args.destination,
                trusted_manifest_sha256=args.trusted_manifest_sha256), sort_keys=True))
        return 0
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
