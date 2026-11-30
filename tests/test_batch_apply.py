import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_library.batch_apply import (
    BatchApplyError,
    apply_batch_plan,
    preflight_batch_plan,
    rollback_batch,
)
from skill_library.batch_planner import build_batch_plan, write_batch_plan
from skill_library.batch_review import approve_all, load_plan
from skill_library.intake_inventory import build_inventory


def write_skill(intake: Path, directory: str, name: str, description: str, body: str) -> Path:
    skill_dir = intake / directory
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f'---\nname: "{name}"\ndescription: "{description}"\nrisk: "low"\nsource: "test"\nlicense: "MIT"\n---\n{body}\n',
        encoding="utf-8",
    )
    return skill_dir


class TestBatchApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.intake = self.root / "intake"
        self.library = self.root / "test-library"
        self.real_library = self.root / "library"
        self.output = self.root / "artifacts"
        self.snapshots = self.root / "snapshots"
        self.intake.mkdir()
        self.library.mkdir()
        self.real_library.mkdir()
        (self.library / "runtime-manifest.json").write_text(
            json.dumps({"version": "1.0", "skills": {}}), encoding="utf-8",
        )
        (self.library / "change-ledger.jsonl").write_text("", encoding="utf-8")
        write_skill(
            self.intake, "database", "database",
            "Database workflow. Use when working with databases.",
            "# Database Workflow Bundle\n\n## Phase 1\nDesign database schema.\n## Phase 2\nRun SQL migrations.",
        )
        write_skill(
            self.intake, "database-architect", "database-architect",
            "Database architecture. Use when designing database systems.",
            "# Database Architect\n\nDesign database architecture, SQL schema, indexes and migrations.",
        )
        design = write_skill(
            self.intake, "database-design", "database-design",
            "Database schema design. Use when designing database tables.",
            "# Database Design\n\nDesign database schema, SQL indexes, ORM migrations and queries.",
        )
        (design / "database-selection.md").write_text("# Database Selection\n", encoding="utf-8")
        inventory = build_inventory(self.intake)
        self.plan = build_batch_plan(inventory, self.intake, self.real_library)
        self.plan_path = write_batch_plan(self.plan, self.intake, self.output)

    def tearDown(self):
        self.tmp.cleanup()

    def source_hashes(self):
        return {
            path.relative_to(self.intake).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.intake.rglob("*") if path.is_file()
        }

    def test_apply_materializes_master_references_resources_and_rollback(self):
        before = self.source_hashes()
        approve_all(self.plan_path)
        plan, intake, library, info = preflight_batch_plan(
            self.plan_path, self.library, self.real_library,
        )
        self.assertEqual(info["strategy"], "CONSOLIDATE")
        snapshot = apply_batch_plan(self.plan_path, self.library, self.real_library, self.snapshots)
        master = self.library / "data-and-ai" / "databases" / "SKILL.md"
        architecture = self.library / "data-and-ai" / "databases" / "references" / "architecture.md"
        resource = self.library / "data-and-ai" / "databases" / "references" / "database-selection.md"
        self.assertTrue(master.exists())
        self.assertTrue(architecture.exists())
        self.assertTrue(resource.exists())
        self.assertIn('canonical_id: "data-and-ai:databases"', master.read_text(encoding="utf-8"))
        self.assertIn("## Bundled references", master.read_text(encoding="utf-8"))
        self.assertIn("(references/architecture.md)", master.read_text(encoding="utf-8"))
        self.assertIn("Database Architect", architecture.read_text(encoding="utf-8"))
        self.assertEqual(self.source_hashes(), before)
        manifest = json.loads((self.library / "runtime-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["skills"]["databases"]["canonical_path"], "data-and-ai/databases")
        self.assertEqual(manifest["skills"]["databases"]["subcategory"], "")
        self.assertIn("LIBRARIAN_BATCH_APPLY", (self.library / "change-ledger.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(load_plan(self.plan_path)["status"], "APPLIED")
        self.assertTrue((self.library / "batch-source-reconciliation.json").exists())

        rollback_batch(snapshot.name, self.library, self.snapshots)
        self.assertFalse(master.exists())
        self.assertEqual(load_plan(self.plan_path)["status"], "ROLLED_BACK")
        self.assertEqual(self.source_hashes(), before)

    def test_unapproved_plan_is_blocked(self):
        with self.assertRaises(BatchApplyError):
            apply_batch_plan(self.plan_path, self.library, self.real_library, self.snapshots)
        self.assertFalse((self.library / "data-and-ai" / "databases").exists())

    def test_changed_source_is_blocked(self):
        approve_all(self.plan_path)
        (self.intake / "database-architect" / "SKILL.md").write_text("# Changed\n", encoding="utf-8")
        with self.assertRaises(BatchApplyError):
            preflight_batch_plan(self.plan_path, self.library, self.real_library)

    def test_real_library_is_rejected(self):
        approve_all(self.plan_path)
        with self.assertRaises(ValueError):
            preflight_batch_plan(self.plan_path, self.real_library, self.real_library)

    def test_existing_destination_is_blocked(self):
        approve_all(self.plan_path)
        destination = self.library / "data-and-ai" / "databases" / "SKILL.md"
        destination.parent.mkdir(parents=True)
        destination.write_text("keep", encoding="utf-8")
        with self.assertRaises(BatchApplyError):
            preflight_batch_plan(self.plan_path, self.library, self.real_library)
        self.assertEqual(destination.read_text(encoding="utf-8"), "keep")

    def test_unsupported_action_is_blocked(self):
        approve_all(self.plan_path)
        plan = load_plan(self.plan_path)
        plan["source_map"][0]["action"] = "SPLIT"
        self.plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
        with self.assertRaises(BatchApplyError):
            preflight_batch_plan(self.plan_path, self.library, self.real_library)

    def test_review_cli_approves_all(self):
        result = subprocess.run(
            [
                sys.executable, str(REPO_ROOT / "tools" / "librarian_batch_review.py"),
                "--plan", str(self.plan_path), "approve-all", "--note", "approved for test",
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Plan status: APPROVED", result.stdout)
        self.assertEqual(load_plan(self.plan_path)["status"], "APPROVED")

    def test_apply_cli_materializes_approved_plan(self):
        approve_all(self.plan_path)
        result = subprocess.run(
            [
                sys.executable, str(REPO_ROOT / "tools" / "librarian_batch_apply.py"),
                "--plan", str(self.plan_path), "--library", str(self.library),
                "--snapshots", str(self.snapshots), "apply",
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("APPLIED batch plan", result.stdout)
        self.assertTrue((self.library / "data-and-ai" / "databases" / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main()
