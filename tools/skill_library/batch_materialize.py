"""Deterministic materialization of an approved batch source map."""

from __future__ import annotations

import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .batch_master import write_master, write_reference
from .frontmatter import parse_frontmatter


class MaterializationError(ValueError):
    pass


def safe_destination(library: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise MaterializationError(f"Unsafe destination: {value}")
    return library / path


def _cluster_domain(plan: Dict[str, Any], source_skill: str) -> str:
    for cluster in plan["clusters"]:
        if source_skill in cluster.get("members", []):
            return cluster.get("domain", "")
    return ""


def _keep_standalone(entry: Dict[str, Any], intake: Path, destination: Path, library: Path) -> Dict[str, Any]:
    source = intake / entry["source"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    if Path(entry["source"]).name != "SKILL.md":
        return {}
    frontmatter = parse_frontmatter(source.read_text(encoding="utf-8")) or {}
    name = frontmatter.get("name") or source.parent.name
    relative_destination = destination.relative_to(library)
    return {
        "name": name,
        "description": frontmatter.get("description", ""),
        "role": "capability",
        "category": relative_destination.parts[0],
        "subcategory": "/".join(relative_destination.parts[1:-2]),
        "source": str(source),
        "canonical_path": relative_destination.parent.as_posix(),
    }


def materialize_source_map(plan: Dict[str, Any], intake: Path, library: Path) -> Tuple[Counter, List[Dict[str, Any]]]:
    stats: Counter = Counter()
    manifest_entries: List[Dict[str, Any]] = []
    merge_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for entry in plan["source_map"]:
        source = intake / entry["source"]
        destination = safe_destination(library, entry["destination"])
        action = entry["action"]
        if action == "MERGE_INTO_MASTER":
            merge_groups[entry["destination"]].append(entry)
            stats[action] += 1
        elif action == "ALIAS":
            stats[action] += 1
        elif action == "PRESERVE_RESOURCE":
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            stats[action] += 1
        elif action in {"CONSOLIDATE_AS_GUIDE", "SUPPLEMENTAL_REFERENCE"}:
            write_reference(source, destination, entry)
            stats[action] += 1
        elif action == "KEEP_STANDALONE":
            manifest_entry = _keep_standalone(entry, intake, destination, library)
            if manifest_entry:
                manifest_entries.append(manifest_entry)
            stats[action] += 1
        else:
            raise MaterializationError(f"Unsupported batch action: {action}")

    for destination_value, entries in sorted(merge_groups.items()):
        destination = safe_destination(library, destination_value)
        domain = _cluster_domain(plan, entries[0]["source_skill"])
        reference_prefix = Path(destination_value).parent.as_posix() + "/references/"
        reference_entries = [
            entry for entry in plan["source_map"]
            if entry["destination"].startswith(reference_prefix)
        ]
        manifest_entries.append(write_master(entries, intake, destination, domain, library, reference_entries))
        stats["MASTERS_WRITTEN"] += 1

    reconciliation = {
        "version": "1.0",
        "strategy": plan["strategy"],
        "source_map": plan["source_map"],
        "stats": dict(sorted(stats.items())),
    }
    (library / "batch-source-reconciliation.json").write_text(
        json.dumps(reconciliation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return stats, manifest_entries
