#!/usr/bin/env python3
"""Inventory a Librarian intake batch without running AI or changing skills."""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_library.intake_inventory import InventoryError, write_inventory_artifacts


def main():
    parser = argparse.ArgumentParser(description="Create a deterministic intake inventory and submitted-to-returned map")
    parser.add_argument("--intake", type=Path, default=REPO_ROOT / "test-intake")
    parser.add_argument("--library", type=Path, default=REPO_ROOT / "test-library")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "test-library")
    args = parser.parse_args()

    try:
        inventory, mapping = write_inventory_artifacts(args.intake, args.output_dir, args.library)
    except (InventoryError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    summary = inventory["summary"]
    print(f"Inventoried {summary['skills']} skills / {summary['files']} files")
    print()
    print(mapping, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
