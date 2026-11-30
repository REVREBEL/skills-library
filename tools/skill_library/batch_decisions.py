"""Human decision records emitted by batch planning."""

from __future__ import annotations

from typing import Any, Dict

from .batch_common import slugify
from .batch_models import SkillSignal


def master_creation(cluster: Dict[str, Any], master_path: str, count: int) -> Dict[str, Any]:
    return {
        "id": f"{cluster['id']}-master-creation",
        "kind": "MASTER_CREATION",
        "question": f"Create master package {master_path} from {count} submitted skills?",
        "recommended": "APPROVE",
        "confidence": cluster.get("confidence", "medium"),
        "affected_sources": cluster["members"],
        "evidence": cluster.get("reason", ""),
        "status": "PROPOSED",
        "note": "",
    }


def reconciliation(signal: SkillSignal, package_path: str) -> Dict[str, Any]:
    return {
        "id": f"reconcile-{slugify(signal.source_dir)}",
        "kind": "CANONICAL_RECONCILIATION",
        "question": f"Reconcile {signal.source_dir} into existing {package_path}?",
        "recommended": "REVIEW",
        "confidence": "medium",
        "affected_sources": [signal.source_dir],
        "evidence": "Name or directory matches an existing canonical skill",
        "status": "PROPOSED",
        "note": "",
    }


def split_boundary(cluster: Dict[str, Any], signal: SkillSignal) -> Dict[str, Any]:
    facets = [item["text"] for item in signal.headings if item.get("level") == 2][:12]
    return {
        "id": f"{cluster['id']}-split-{slugify(signal.source_dir)}",
        "kind": "SPLIT_BOUNDARY",
        "question": f"Split {signal.source_dir} into independent facets?",
        "recommended": "REVIEW",
        "confidence": "low",
        "affected_sources": [signal.source_dir],
        "evidence": {"body_lines": len(signal.body.splitlines()), "candidate_facets": facets},
        "status": "PROPOSED",
        "note": "",
    }
