"""Source accounting for resources that have no parent SKILL.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set

from .batch_common import join_parts, slugify
from .batch_domains import classify_domain


def map_orphan_resources(
    inventory: Dict[str, Any],
    clusters: List[Dict[str, Any]],
    known_sources: Set[str],
    used_destinations: Set[str],
) -> List[Dict[str, Any]]:
    mapped: List[Dict[str, Any]] = []
    for record in inventory["files"]:
        package = record.get("source_skill") or "."
        if package in known_sources:
            continue
        relative = Path(record["path"]).relative_to(package) if package != "." else Path(record["path"])
        domain, category, subcategory = classify_domain(package, "", [], relative.as_posix())
        cluster = next(
            (item for item in clusters if item["domain"] == domain and item["strategy"] == "CONSOLIDATE"),
            None,
        )
        if cluster:
            base = cluster["master_path"]
        else:
            base = join_parts(category, subcategory, slugify(package))
        if relative.parts and relative.parts[0] in {"references", "scripts", "assets", "data", "agents"}:
            destination_relative = relative
        else:
            destination_relative = Path("references") / relative.name
        destination = join_parts(base, destination_relative.as_posix())
        if destination in used_destinations:
            destination = join_parts(base, "references", f"{slugify(package)}-{relative.name}")
        used_destinations.add(destination)
        mapped.append({
            "source": record["path"],
            "source_skill": package,
            "sha256": record["sha256"],
            "destination": destination,
            "action": "PRESERVE_RESOURCE",
            "reason": "Orphan resource attributed to its package and domain cluster",
        })
    return mapped
