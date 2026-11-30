"""Destination mapping for proposed Librarian batch plans."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from .batch_common import join_parts as _join, slugify
from .batch_decisions import master_creation, reconciliation, split_boundary
from .batch_domains import DOMAIN_RULES
from .batch_models import SkillSignal


DATABASE_REFERENCE_NAMES = {
    "database-architect": "architecture.md",
    "database-optimizer": "optimization-guide.md",
    "database-design-expert": "sqlite-design-expert.md",
    "database-schema-designer": "schema-design-guide.md",
    "database-design": "schema-design.md",
    "database development": "workflow.md",
}


def _reference_name(signal: SkillSignal) -> str:
    source_slug = slugify(Path(signal.source_dir).name)
    if signal.domain == "database":
        if source_slug in DATABASE_REFERENCE_NAMES:
            return DATABASE_REFERENCE_NAMES[source_slug]
        if signal.name.lower() in DATABASE_REFERENCE_NAMES:
            return DATABASE_REFERENCE_NAMES[signal.name.lower()]
    return f"{source_slug}.md"


def _inferred_package(signal: SkillSignal) -> str:
    return _join(signal.category, signal.subcategory, slugify(Path(signal.source_dir).name))


def _files_by_skill(inventory: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for record in inventory["files"]:
        if record.get("source_skill"):
            grouped.setdefault(record["source_skill"], []).append(record)
    return grouped


def _resource_path(record: Dict[str, Any], signal: SkillSignal, master_path: str, used: Dict[str, str]) -> str:
    relative = Path(record["path"]).relative_to(signal.source_dir)
    parts = relative.parts
    if parts and parts[0] in {"references", "scripts", "assets", "data", "agents"}:
        destination = _join(master_path, *parts)
    elif relative.suffix.lower() == ".md":
        destination = _join(master_path, "references", relative.name)
    else:
        destination = _join(master_path, "references", relative.name)
    if destination in used and used[destination] != record["path"]:
        destination = _join(master_path, "references", f"{slugify(Path(signal.source_dir).name)}-{relative.name}")
    used[destination] = record["path"]
    return destination


def _entry(record: Dict[str, Any], signal: SkillSignal, destination: str, action: str, reason: str) -> Dict[str, Any]:
    return {
        "source": record["path"],
        "source_skill": signal.source_dir,
        "sha256": record["sha256"],
        "destination": destination,
        "action": action,
        "reason": reason,
    }


def _map_package_files(
    records: List[Dict[str, Any]],
    signal: SkillSignal,
    package_path: str,
    action: str,
    reason: str,
) -> List[Dict[str, Any]]:
    mapped: List[Dict[str, Any]] = []
    for record in records:
        relative = Path(record["path"]).relative_to(signal.source_dir)
        mapped.append(_entry(record, signal, _join(package_path, relative.as_posix()), action, reason))
    return mapped


def _consolidate(
    records_by_skill: Dict[str, List[Dict[str, Any]]],
    signals: List[SkillSignal],
    cluster: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    domain = cluster["domain"]
    rule = DOMAIN_RULES.get(domain, {})
    master_path = cluster.get("master_path") or _join(
        signals[0].category, signals[0].subcategory, rule.get("master", f"{slugify(domain)}s")
    )
    master_candidates = [signal for signal in signals if signal.is_master_candidate] or [signals[0]]
    master_hashes = {signal.body_hash for signal in master_candidates}
    reference_by_hash: Dict[str, str] = {}
    used: Dict[str, str] = {}
    mapped: List[Dict[str, Any]] = []

    for signal in signals:
        for record in records_by_skill.get(signal.source_dir, []):
            if record["kind"] == "skill":
                if signal.is_master_candidate or signal.body_hash in master_hashes:
                    destination = _join(master_path, "SKILL.md")
                    action = "MERGE_INTO_MASTER"
                    reason = "Router or duplicate master-body source"
                else:
                    if signal.body_hash in reference_by_hash:
                        destination = reference_by_hash[signal.body_hash]
                        action = "SUPPLEMENTAL_REFERENCE"
                        reason = "Exact duplicate variant retained by provenance"
                    else:
                        destination = _join(master_path, "references", _reference_name(signal))
                        reference_by_hash[signal.body_hash] = destination
                        action = "CONSOLIDATE_AS_GUIDE"
                        reason = "Preserve specialist body as a routed reference"
                if action not in {"MERGE_INTO_MASTER", "SUPPLEMENTAL_REFERENCE"} and destination in used and used[destination] != record["path"]:
                    destination = _join(master_path, "references", f"{slugify(Path(signal.source_dir).name)}-{Path(record['path']).name}")
                used[destination] = record["path"]
                mapped.append(_entry(record, signal, destination, action, reason))
            else:
                destination = _resource_path(record, signal, master_path, used)
                mapped.append(_entry(record, signal, destination, "PRESERVE_RESOURCE", "Keep bundled resource in the master package"))

    return mapped, [master_creation(cluster, master_path, len(signals))]


def _dedupe(
    records_by_skill: Dict[str, List[Dict[str, Any]]],
    signals: List[SkillSignal],
    cluster: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    primary = signals[0]
    package_path = _inferred_package(primary)
    mapped: List[Dict[str, Any]] = []
    used: Dict[str, str] = {}
    for signal in signals:
        action = "KEEP_STANDALONE" if signal is primary else "ALIAS"
        reason = "Canonical source for exact duplicate group" if signal is primary else "Exact duplicate of canonical source"
        for record in records_by_skill.get(signal.source_dir, []):
            relative = Path(record["path"]).relative_to(signal.source_dir)
            destination = _join(package_path, relative.as_posix())
            if record["kind"] != "skill" and destination in used and used[destination] != record["path"]:
                destination = _join(package_path, "references", f"{slugify(Path(signal.source_dir).name)}-{relative.name}")
            used[destination] = record["path"]
            mapped.append(_entry(record, signal, destination, action, reason))
    return mapped, []


def _keep_separate(
    records_by_skill: Dict[str, List[Dict[str, Any]]],
    signals: List[SkillSignal],
    strategy: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    mapped: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    for signal in signals:
        package_path = signal.canonical_path if strategy == "RECONCILE" and signal.canonical_path else _inferred_package(signal)
        action = "KEEP_STANDALONE" if strategy != "RECONCILE" else "RECONCILE"
        reason = "Distinct capability; preserve complete package" if strategy != "RECONCILE" else "Match existing canonical package"
        mapped.extend(_map_package_files(records_by_skill.get(signal.source_dir, []), signal, package_path, action, reason))
        if strategy == "RECONCILE":
            decisions.append(reconciliation(signal, package_path))
    return mapped, decisions


def _split(
    records_by_skill: Dict[str, List[Dict[str, Any]]],
    signals: List[SkillSignal],
    cluster: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    mapped: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    for signal in signals:
        package_path = _inferred_package(signal)
        mapped.extend(_map_package_files(
            records_by_skill.get(signal.source_dir, []), signal, package_path,
            "REVIEW_REQUIRED", "Broad skill may contain independently shippable facets",
        ))
        decisions.append(split_boundary(cluster, signal))
    return mapped, decisions


def map_cluster(
    inventory: Dict[str, Any],
    cluster: Dict[str, Any],
    signals: List[SkillSignal],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    records_by_skill = _files_by_skill(inventory)
    strategy = cluster["strategy"]
    if strategy == "CONSOLIDATE":
        return _consolidate(records_by_skill, signals, cluster)
    if strategy == "DEDUPE":
        return _dedupe(records_by_skill, signals, cluster)
    if strategy == "SPLIT":
        return _split(records_by_skill, signals, cluster)
    return _keep_separate(records_by_skill, signals, strategy)
