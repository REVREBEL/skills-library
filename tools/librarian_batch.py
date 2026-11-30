#!/usr/bin/env python3
"""Create an adaptive, proposal-only Librarian batch plan."""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_library.batch_planner import build_batch_plan, render_batch_summary, write_batch_plan
from skill_library.intake_inventory import InventoryError, build_inventory


def main():
    parser = argparse.ArgumentParser(description="Plan an adaptive Librarian batch reorganization without applying it")
    parser.add_argument("--intake", type=Path, default=REPO_ROOT / "test-intake")
    parser.add_argument("--library", type=Path, default=REPO_ROOT / "library")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "test-library")
    args = parser.parse_args()

    try:
        inventory = build_inventory(args.intake)
        plan = build_batch_plan(inventory, args.intake, args.library)
        destination = write_batch_plan(plan, args.intake, args.output_dir)
    except (InventoryError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(render_batch_summary(plan), end="")
    print(f"\nPlan: {destination}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
