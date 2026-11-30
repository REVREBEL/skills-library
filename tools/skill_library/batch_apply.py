"""Controlled, snapshot-protected application of approved batch plans."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .batch_materialize import materialize_source_map, safe_destination
from .batch_review import load_plan, refresh_status, save_plan
from .proposal_apply import validate_test_library

SUPPORTED_ACTIONS = {
    "MERGE_INTO_MASTER",
    "CONSOLIDATE_AS_GUIDE",
    "SUPPLEMENTAL_REFERENCE",
    "PRESERVE_RESOURCE",
    "KEEP_STANDALONE",
    "ALIAS",
}


class BatchApplyError(ValueError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _plan_hash(plan: Dict[str, Any]) -> str:
    payload = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _safe_source(intake: Path, value: str) -> Path:
    source = Path(value)
    if source.is_absolute() or ".." in source.parts or not source.parts:
        raise BatchApplyError(f"Unsafe source path: {value}")
    resolved = (intake / source).resolve()
    if intake != resolved and intake not in resolved.parents:
        raise BatchApplyError(f"Source escapes intake: {value}")
    return resolved


def preflight_batch_plan(
    plan_path: Path,
    library: Path,
    real_library: Path,
) -> Tuple[Dict[str, Any], Path, Path, Dict[str, Any]]:
    plan = load_plan(plan_path)
    library = validate_test_library(library, real_library)
    if not library.exists():
        raise BatchApplyError(f"Test library does not exist: {library}")
    if plan.get("status") in {"APPLIED", "ROLLED_BACK"}:
        raise BatchApplyError(f"Cannot apply a {plan['status']} plan")
    if plan["decisions"] and not all(item.get("status") == "APPROVED" for item in plan["decisions"]):
        raise BatchApplyError("Every batch decision must be approved before apply")
    refresh_status(plan)
    intake = Path(plan["intake"]).resolve()
    if not intake.is_dir():
        raise BatchApplyError(f"Intake directory does not exist: {intake}")

    destinations: Dict[str, set] = {}
    actions: Dict[str, set] = {}
    for entry in plan["source_map"]:
        action = entry.get("action")
        if action not in SUPPORTED_ACTIONS:
            raise BatchApplyError(f"Unsupported batch action: {action}")
        source = _safe_source(intake, entry["source"])
        if not source.is_file() or source.is_symlink():
            raise BatchApplyError(f"Source file is missing or symlinked: {source}")
        if _sha256(source) != entry.get("sha256"):
            raise BatchApplyError(f"Source hash changed after planning: {entry['source']}")
        destination = safe_destination(library, entry["destination"])
        if destination.exists() or destination.is_symlink():
            raise BatchApplyError(f"Destination already exists: {destination}")
        destinations.setdefault(entry["destination"], set()).add(entry["source"])
        actions.setdefault(entry["destination"], set()).add(action)
    for destination, sources in destinations.items():
        if len(sources) > 1 and not actions[destination] <= {
            "MERGE_INTO_MASTER", "SUPPLEMENTAL_REFERENCE", "CONSOLIDATE_AS_GUIDE", "ALIAS", "KEEP_STANDALONE",
        }:
            raise BatchApplyError(f"Unsafe destination collision: {destination}")
    info = {
        "strategy": plan["strategy"],
        "skills": plan["summary"].get("skills", 0),
        "files": len(plan["source_map"]),
        "clusters": len(plan["clusters"]),
        "decisions": len(plan["decisions"]),
        "plan_hash": _plan_hash(plan),
    }
    return plan, intake, library, info


def create_snapshot(library: Path, snapshots: Path, plan_path: Path, plan_hash: str) -> Path:
    snapshots.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    snapshot = snapshots / f"snap-batch-{stamp}"
    shutil.copytree(library, snapshot / "library")
    (snapshot / "metadata.json").write_text(json.dumps({
        "snapshot": snapshot.name,
        "plan_path": str(plan_path.resolve()),
        "plan_hash": plan_hash,
        "library_path": str(library.resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n", encoding="utf-8")
    return snapshot


def restore_snapshot(library: Path, snapshot: Path) -> None:
    source = snapshot / "library"
    if not source.exists():
        raise BatchApplyError(f"Snapshot has no library payload: {snapshot}")
    if library.exists():
        shutil.rmtree(library)
    shutil.copytree(source, library)


def _append_ledger(library: Path, entry: Dict[str, Any]) -> None:
    ledger = library / "change-ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def _update_manifest(library: Path, entries: List[Dict[str, Any]]) -> None:
    manifest_path = library / "runtime-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"version": "1.0", "skills": {}}
    manifest.setdefault("skills", {})
    for entry in entries:
        manifest["skills"][entry["name"]] = {
            "canonical_path": entry["canonical_path"],
            "category": entry["category"],
            "subcategory": entry["subcategory"],
            "role": entry["role"],
            "source": entry["source"],
        }
    manifest["total_managed_skills"] = len(manifest["skills"])
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def apply_batch_plan(plan_path: Path, library: Path, real_library: Path, snapshots: Path) -> Path:
    plan, intake, library, info = preflight_batch_plan(plan_path, library, real_library)
    snapshot = create_snapshot(library, snapshots, plan_path, info["plan_hash"])
    try:
        stats, manifest_entries = materialize_source_map(plan, intake, library)
        _update_manifest(library, manifest_entries)
        from librarian_testpipe import generate_routers
        generate_routers(library)
        _append_ledger(library, {
            "action": "LIBRARIAN_BATCH_APPLY",
            "strategy": plan["strategy"],
            "snapshot": snapshot.name,
            "plan_hash": info["plan_hash"],
            "stats": dict(stats),
        })
        plan["status"] = "APPLIED"
        save_plan(plan_path, plan)
    except Exception:
        restore_snapshot(library, snapshot)
        raise
    return snapshot


def rollback_batch(snapshot_id: str, library: Path, snapshots: Path) -> Dict[str, Any]:
    if Path(snapshot_id).name != snapshot_id or snapshot_id in {".", ".."}:
        raise BatchApplyError("Snapshot ID must be a single directory name")
    snapshot = snapshots / snapshot_id
    metadata_path = snapshot / "metadata.json"
    if not metadata_path.exists():
        raise BatchApplyError(f"Unknown snapshot: {snapshot_id}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if Path(metadata["library_path"]).resolve() != library.resolve():
        raise BatchApplyError("Snapshot belongs to a different test library")
    restore_snapshot(library, snapshot)
    plan_path = Path(metadata["plan_path"])
    plan = load_plan(plan_path)
    plan["status"] = "ROLLED_BACK"
    save_plan(plan_path, plan)
    _append_ledger(library, {
        "action": "LIBRARIAN_BATCH_ROLLBACK",
        "snapshot": snapshot_id,
        "plan_hash": metadata.get("plan_hash", ""),
    })
    return plan
