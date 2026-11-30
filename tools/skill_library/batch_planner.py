"""Adaptive, proposal-only batch planning for Librarian intake."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .batch_common import slugify
from .batch_destinations import map_cluster
from .batch_domains import DOMAIN_RULES
from .batch_models import SkillSignal
from .batch_orphans import map_orphan_resources
from .batch_signals import build_skill_signals, cluster_signals
from .intake import compute_dice_similarity
from .intake_inventory import InventoryError, validate_output_dir


STRATEGIES = {
    "SINGLE",
    "DEDUPE",
    "CONSOLIDATE",
    "CLUSTER_AND_ROUTE",
    "SPLIT",
    "RECONCILE",
    "KEEP_SEPARATE",
    "MIXED",
}


def _internal_edges(cluster: Dict[str, Any], edges: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    members = set(cluster["members"])
    return [edge for edge in edges if edge["source"] in members and edge["target"] in members]


def choose_cluster_strategy(cluster: Dict[str, Any], signals: List[SkillSignal], edges: List[Dict[str, Any]]) -> Tuple[str, str, str]:
    internal = _internal_edges(cluster, edges)
    if len(signals) == 1:
        signal = signals[0]
        level_two = [item for item in signal.headings if item.get("level") == 2]
        if len(signal.body.splitlines()) >= 250 and len(level_two) >= 10:
            return "SPLIT", "low", "One broad skill contains many candidate facets"
        if signal.canonical_path:
            return "RECONCILE", "medium", "Submitted skill matches an existing canonical package"
        return "SINGLE", "high", "One substantive skill; no batch reorganization needed"

    hashes = {signal.body_hash for signal in signals}
    if len(hashes) == 1:
        return "DEDUPE", "high", "Every submitted skill has the same normalized body"

    similarities = [edge["similarity"] for edge in internal if edge["relationship"] != "COMPLEMENT"]
    average_similarity = sum(similarities) / len(similarities) if similarities else 0.0
    if cluster["domain"] == "mixed":
        return "CLUSTER_AND_ROUTE", "medium", "Cluster spans multiple domains and needs separate routed packages"
    if any(signal.is_master_candidate for signal in signals) or average_similarity >= 0.25 or (
        cluster["domain"] != "general" and len(signals) >= 3
    ):
        confidence = "high" if average_similarity >= 0.35 or any(signal.is_master_candidate for signal in signals) else "medium"
        return "CONSOLIDATE", confidence, "Shared domain plus overlap or a master-router candidate"
    return "KEEP_SEPARATE", "medium", "Related vocabulary but insufficient evidence for consolidation"


def choose_batch_strategy(clusters: List[Dict[str, Any]]) -> str:
    strategies = {cluster["strategy"] for cluster in clusters}
    if len(clusters) == 1:
        return clusters[0]["strategy"]
    if len(strategies) == 1 and strategies <= {"CONSOLIDATE", "KEEP_SEPARATE", "SINGLE", "DEDUPE"}:
        return "CLUSTER_AND_ROUTE"
    return "MIXED"


def _master_path(cluster: Dict[str, Any], signals: List[SkillSignal], used: set) -> str:
    rule = DOMAIN_RULES.get(cluster["domain"], {})
    base = "/".join(
        part for part in (signals[0].category, signals[0].subcategory, rule.get("master", f"{slugify(cluster['domain'])}s"))
        if part
    )
    if base not in used:
        used.add(base)
        return base
    alternate = f"{base}-{cluster['id'].rsplit('-', 1)[-1]}"
    used.add(alternate)
    return alternate


def build_batch_plan(inventory: Dict[str, Any], intake: Path, library: Optional[Path] = None) -> Dict[str, Any]:
    intake = intake.resolve()
    signals = build_skill_signals(inventory, intake, library)
    by_source = {signal.source_dir: signal for signal in signals}
    clusters, edges = cluster_signals(signals)
    used_master_paths: set = set()
    source_map: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []

    for cluster in clusters:
        members = [by_source[source] for source in cluster["members"]]
        strategy, confidence, reason = choose_cluster_strategy(cluster, members, edges)
        cluster.update({"strategy": strategy, "confidence": confidence, "reason": reason})
        if strategy == "CONSOLIDATE":
            cluster["master_path"] = _master_path(cluster, members, used_master_paths)
        mapped, cluster_decisions = map_cluster(inventory, cluster, members)
        source_map.extend(mapped)
        decisions.extend(cluster_decisions)

    source_map.extend(map_orphan_resources(
        inventory,
        clusters,
        set(by_source),
        {entry["destination"] for entry in source_map},
    ))
    source_map.sort(key=lambda entry: entry["source"])
    decisions.sort(key=lambda decision: decision["id"])
    expected = {record["path"] for record in inventory["files"]}
    accounted = {entry["source"] for entry in source_map}
    missing = sorted(expected - accounted)
    duplicates = sorted(path for path in expected if sum(entry["source"] == path for entry in source_map) > 1)
    if missing or duplicates:
        raise InventoryError(f"Batch plan source accounting failed: missing={missing}, duplicates={duplicates}")

    destination_sources: Dict[str, set] = {}
    destination_actions: Dict[str, set] = {}
    for entry in source_map:
        destination_sources.setdefault(entry["destination"], set()).add(entry["source"])
        destination_actions.setdefault(entry["destination"], set()).add(entry["action"])
    collisions = sorted(
        destination for destination, sources in destination_sources.items()
        if len(sources) > 1
        and not destination_actions[destination] <= {"MERGE_INTO_MASTER", "SUPPLEMENTAL_REFERENCE", "CONSOLIDATE_AS_GUIDE", "ALIAS", "KEEP_STANDALONE"}
    )
    if collisions:
        raise InventoryError(f"Batch plan destination collisions: {collisions}")

    plan = {
        "version": "1.0",
        "status": "PROPOSED",
        "intake": str(intake),
        "strategy": choose_batch_strategy(clusters),
        "summary": {
            "skills": len(signals),
            "files": len(expected),
            "clusters": len(clusters),
            "review_decisions": len(decisions),
            "all_sources_accounted": True,
        },
        "clusters": clusters,
        "signals": [signal.to_dict() for signal in signals],
        "relationship_graph": edges,
        "source_map": source_map,
        "decisions": decisions,
    }
    if plan["strategy"] not in STRATEGIES:
        raise InventoryError(f"Unknown batch strategy: {plan['strategy']}")
    return plan


def render_batch_summary(plan: Dict[str, Any]) -> str:
    names = {signal["source_dir"]: signal["name"] for signal in plan.get("signals", [])}
    lines = [
        f"STRATEGY: {plan['strategy']}",
        f"CLUSTERS: {plan['summary']['clusters']}",
        f"REVIEW DECISIONS: {plan['summary']['review_decisions']}",
        "",
        "SUBMITTED -> PROPOSED RETURN",
        "",
    ]
    for entry in plan["source_map"]:
        if Path(entry["source"]).name == "SKILL.md":
            name = names.get(entry["source_skill"], Path(entry["source_skill"]).name)
            lines.append(f"{name} -> {entry['destination']}")
    return "\n".join(lines) + "\n"


def write_batch_plan(plan: Dict[str, Any], intake: Path, output_dir: Path) -> Path:
    output_dir = validate_output_dir(intake, output_dir, ("batch-plan.json",))
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "batch-plan.json"
    destination.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return destination
