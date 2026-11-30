"""Human review state for adaptive Librarian batch plans."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

DECISION_STATUSES = {"PROPOSED", "APPROVED", "REJECTED"}
PLAN_STATUSES = DECISION_STATUSES | {"APPLIED", "ROLLED_BACK"}


class BatchReviewError(ValueError):
    pass


def load_plan(path: Path) -> Dict[str, Any]:
    path = Path(path)
    if path.is_symlink():
        raise BatchReviewError(f"Refusing to read symlinked plan: {path}")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BatchReviewError(f"Could not read batch plan: {error}") from error
    validate_plan(plan)
    for decision in plan["decisions"]:
        decision.setdefault("status", "PROPOSED")
        decision.setdefault("note", "")
    plan.setdefault("status", "PROPOSED")
    refresh_status(plan)
    return plan


def validate_plan(plan: Dict[str, Any]) -> None:
    if not isinstance(plan, dict):
        raise BatchReviewError("Batch plan must be a JSON object")
    required = {"version", "intake", "strategy", "summary", "clusters", "source_map", "decisions"}
    missing = sorted(required - set(plan))
    if missing:
        raise BatchReviewError(f"Batch plan missing fields: {', '.join(missing)}")
    if not isinstance(plan["source_map"], list) or not isinstance(plan["decisions"], list):
        raise BatchReviewError("source_map and decisions must be arrays")
    if not isinstance(plan["summary"], dict) or not isinstance(plan["clusters"], list):
        raise BatchReviewError("summary must be an object and clusters must be an array")
    ids = [decision.get("id") for decision in plan["decisions"]]
    if any(not identifier for identifier in ids) or len(ids) != len(set(ids)):
        raise BatchReviewError("Every decision must have a unique non-empty id")
    for decision in plan["decisions"]:
        if decision.get("status", "PROPOSED") not in DECISION_STATUSES | {"APPLIED", "ROLLED_BACK"}:
            raise BatchReviewError(f"Invalid decision status: {decision.get('status')}")


def save_plan(path: Path, plan: Dict[str, Any]) -> None:
    path = Path(path)
    if path.is_symlink():
        raise BatchReviewError(f"Refusing to write symlinked plan: {path}")
    validate_plan(plan)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    if temporary.is_symlink():
        raise BatchReviewError(f"Refusing to write through symlinked temp file: {temporary}")
    temporary.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def refresh_status(plan: Dict[str, Any]) -> str:
    if plan.get("status") in {"APPLIED", "ROLLED_BACK"}:
        return plan["status"]
    statuses = {decision.get("status", "PROPOSED") for decision in plan["decisions"]}
    if "REJECTED" in statuses:
        plan["status"] = "REJECTED"
    elif statuses and statuses <= {"APPROVED"}:
        plan["status"] = "APPROVED"
    else:
        plan["status"] = "PROPOSED"
    return plan["status"]


def list_decisions(plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    return sorted(plan["decisions"], key=lambda decision: decision["id"])


def set_decision_status(path: Path, decision_id: str, status: str, note: str = "") -> Dict[str, Any]:
    if status not in DECISION_STATUSES:
        raise BatchReviewError(f"Invalid decision status: {status}")
    plan = load_plan(path)
    if plan.get("status") in {"APPLIED", "ROLLED_BACK"}:
        raise BatchReviewError(f"Cannot review a {plan['status']} batch plan")
    for decision in plan["decisions"]:
        if decision["id"] == decision_id:
            decision["status"] = status
            decision["note"] = note
            refresh_status(plan)
            save_plan(path, plan)
            return decision
    raise BatchReviewError(f"Unknown decision: {decision_id}")


def approve_all(path: Path, note: str = "") -> Dict[str, Any]:
    plan = load_plan(path)
    if plan.get("status") in {"APPLIED", "ROLLED_BACK"}:
        raise BatchReviewError(f"Cannot review a {plan['status']} batch plan")
    for decision in plan["decisions"]:
        decision["status"] = "APPROVED"
        decision["note"] = note
    refresh_status(plan)
    save_plan(path, plan)
    return plan


def format_review(plan: Dict[str, Any], decision: Optional[Dict[str, Any]] = None) -> str:
    lines = [
        f"Strategy: {plan['strategy']}",
        f"Plan status: {refresh_status(plan)}",
        f"Clusters: {plan['summary'].get('clusters', len(plan['clusters']))}",
        f"Sources: {plan['summary'].get('files', len(plan['source_map']))}",
    ]
    if decision is None:
        for item in list_decisions(plan):
            lines.append(f"{item['id']} | {item.get('kind', 'DECISION')} | {item.get('status', 'PROPOSED')} | {item.get('question', '')}")
        return "\n".join(lines) + "\n"
    lines.extend([
        "",
        f"Decision: {decision['id']}",
        f"Kind: {decision.get('kind', 'DECISION')}",
        f"Status: {decision.get('status', 'PROPOSED')}",
        f"Question: {decision.get('question', '')}",
        f"Recommendation: {decision.get('recommended', 'REVIEW')}",
        f"Confidence: {decision.get('confidence', 'medium')}",
        f"Evidence: {decision.get('evidence', '')}",
    ])
    return "\n".join(lines) + "\n"
