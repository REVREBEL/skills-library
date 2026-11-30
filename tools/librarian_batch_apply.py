#!/usr/bin/env python3
"""Preflight, apply, and roll back approved Librarian batch plans."""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_library.batch_apply import (
    BatchApplyError,
    apply_batch_plan,
    preflight_batch_plan,
    rollback_batch,
)


def main():
    parser = argparse.ArgumentParser(description="Controlled apply for approved Librarian batch plans")
    parser.add_argument("--plan", type=Path, default=REPO_ROOT / "test-library" / "batch-plan.json")
    parser.add_argument("--library", type=Path, default=REPO_ROOT / "test-library")
    parser.add_argument("--snapshots", type=Path, default=REPO_ROOT / "test-library-snapshots")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan")
    sub.add_parser("apply")
    rollback = sub.add_parser("rollback")
    rollback.add_argument("snapshot_id")
    sub.add_parser("snapshots")
    args = parser.parse_args()

    try:
        if args.command == "plan":
            _, _, _, info = preflight_batch_plan(args.plan, args.library, REPO_ROOT / "library")
            print(
                f"READY: {info['strategy']} | {info['skills']} skills | {info['files']} files | "
                f"{info['clusters']} clusters | {info['decisions']} approved decisions"
            )
            return 0
        if args.command == "apply":
            snapshot = apply_batch_plan(args.plan, args.library, REPO_ROOT / "library", args.snapshots)
            print(f"APPLIED batch plan (snapshot {snapshot.name})")
            return 0
        if args.command == "rollback":
            plan = rollback_batch(args.snapshot_id, args.library, args.snapshots)
            print(f"ROLLED BACK batch plan: {plan['status']}")
            return 0
        if not args.snapshots.exists():
            print("No snapshots found.")
            return 0
        for snapshot in sorted(args.snapshots.iterdir()):
            if snapshot.is_dir() and (snapshot / "metadata.json").exists():
                print(snapshot.name)
        return 0
    except (BatchApplyError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
