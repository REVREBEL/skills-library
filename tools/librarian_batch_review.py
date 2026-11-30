#!/usr/bin/env python3
"""Review and approve adaptive Librarian batch plans."""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_library.batch_review import (
    BatchReviewError,
    approve_all,
    format_review,
    load_plan,
    set_decision_status,
)


def main():
    parser = argparse.ArgumentParser(description="Review a Librarian batch plan without applying it")
    parser.add_argument("--plan", type=Path, default=REPO_ROOT / "test-library" / "batch-plan.json")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("decision_id", nargs="?")
    for command in ("approve", "reject"):
        decision = sub.add_parser(command)
        decision.add_argument("decision_id")
        decision.add_argument("--note", default="")
    approve = sub.add_parser("approve-all")
    approve.add_argument("--note", default="")
    args = parser.parse_args()

    try:
        if args.command == "list":
            print(format_review(load_plan(args.plan)), end="")
            return 0
        if args.command == "show":
            plan = load_plan(args.plan)
            decision = next((item for item in plan["decisions"] if item["id"] == args.decision_id), None)
            if args.decision_id and decision is None:
                raise BatchReviewError(f"Unknown decision: {args.decision_id}")
            print(format_review(plan, decision), end="")
            return 0
        if args.command == "approve-all":
            plan = approve_all(args.plan, args.note)
            print(f"Plan status: {plan['status']}")
            return 0
        status = "APPROVED" if args.command == "approve" else "REJECTED"
        decision = set_decision_status(args.plan, args.decision_id, status, args.note)
        print(f"{decision['id']}: {decision['status']}")
        return 0
    except (BatchReviewError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
