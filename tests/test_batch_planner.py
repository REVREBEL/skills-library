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

from skill_library.batch_planner import build_batch_plan, render_batch_summary, write_batch_plan
from skill_library.intake_inventory import InventoryError, build_inventory


def write_skill(intake: Path, directory: str, name: str, description: str, body: str) -> Path:
    skill_dir = intake / directory
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f'---\nname: "{name}"\ndescription: "{description}"\nrisk: "low"\nsource: "test"\nlicense: "MIT"\n---\n{body}\n',
        encoding="utf-8",
    )
    return skill_dir


class TestAdaptiveBatchPlanner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.intake = self.root / "intake"
        self.intake.mkdir()
        self.library = self.root / "library"
        self.output = self.root / "artifacts"

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self):
        inventory = build_inventory(self.intake)
        return build_batch_plan(inventory, self.intake, self.library)

    def test_database_batch_consolidates_and_preserves_resources(self):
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

        plan = self.plan()
        self.assertEqual(plan["strategy"], "CONSOLIDATE")
        self.assertEqual(plan["clusters"][0]["master_path"], "data-and-ai/databases")
        self.assertTrue(plan["summary"]["all_sources_accounted"])
        destinations = {entry["source"]: entry["destination"] for entry in plan["source_map"]}
        self.assertEqual(destinations["database/SKILL.md"], "data-and-ai/databases/SKILL.md")
        self.assertEqual(
            destinations["database-architect/SKILL.md"],
            "data-and-ai/databases/references/architecture.md",
        )
        self.assertEqual(
            destinations["database-design/database-selection.md"],
            "data-and-ai/databases/references/database-selection.md",
        )
        self.assertEqual(plan["decisions"][0]["kind"], "MASTER_CREATION")

    def test_multiple_domains_choose_cluster_and_route(self):
        for name in ("ui-accessibility", "ui-usability", "ui-navigation"):
            write_skill(
                self.intake, name, name,
                f"UI UX interface {name}. Use when designing accessible interfaces.",
                "# UI UX\n\nDesign accessible interface interaction, navigation, usability and forms.",
            )
        for name in ("brand-audit", "brand-guidelines", "brand-identity"):
            write_skill(
                self.intake, name, name,
                f"Brand identity {name}. Use when managing brand systems.",
                "# Brand\n\nManage brand identity, brand guidelines, logos and brand strategy.",
            )

        plan = self.plan()
        self.assertEqual(plan["strategy"], "CLUSTER_AND_ROUTE")
        self.assertEqual(len(plan["clusters"]), 2)
        self.assertEqual({cluster["domain"] for cluster in plan["clusters"]}, {"ui-ux", "brand"})

    def test_exact_duplicates_choose_dedupe(self):
        body = "# Database\n\nDesign database schema and SQL indexes."
        write_skill(self.intake, "database-a", "database-a", "Database design. Use when designing databases.", body)
        write_skill(self.intake, "database-b", "database-b", "Database design. Use when designing databases.", body)
        plan = self.plan()
        self.assertEqual(plan["strategy"], "DEDUPE")
        actions = [entry["action"] for entry in plan["source_map"] if entry["source"].endswith("SKILL.md")]
        self.assertIn("KEEP_STANDALONE", actions)
        self.assertIn("ALIAS", actions)

    def test_single_skill_chooses_single(self):
        write_skill(self.intake, "single", "single", "Single capability. Use when testing single intake.", "# Single\n")
        plan = self.plan()
        self.assertEqual(plan["strategy"], "SINGLE")
        self.assertEqual(plan["summary"]["review_decisions"], 0)

    def test_broad_skill_requires_split_review(self):
        headings = "\n".join(f"## Facet {index}\nInstruction {index}" for index in range(12))
        body = "# Broad\n" + headings + "\n" + "\n".join(f"Detail {index}" for index in range(240))
        write_skill(self.intake, "broad", "broad", "Broad workflow. Use when testing broad intake.", body)
        plan = self.plan()
        self.assertEqual(plan["strategy"], "SPLIT")
        self.assertEqual(plan["decisions"][0]["kind"], "SPLIT_BOUNDARY")

    def test_orphan_resources_are_accounted(self):
        write_skill(
            self.intake, "ui-accessibility", "ui-accessibility",
            "UI accessibility. Use when auditing interfaces.",
            "# UI Accessibility\n\nAudit accessible interface usability.",
        )
        orphan = self.intake / "frontend-ui-engineering" / "references" / "accessibility-checklist.md"
        orphan.parent.mkdir(parents=True)
        orphan.write_text("# Accessibility Checklist\n", encoding="utf-8")
        plan = self.plan()
        self.assertTrue(plan["summary"]["all_sources_accounted"])
        self.assertIn("frontend-ui-engineering/references/accessibility-checklist.md", {
            entry["source"] for entry in plan["source_map"]
        })

    def test_canonical_name_match_chooses_reconcile(self):
        canonical = self.library / "data-and-ai" / "existing"
        canonical.mkdir(parents=True)
        (canonical / "SKILL.md").write_text(
            '---\nname: "existing"\ndescription: "Existing. Use when testing reconcile."\n---\n# Existing\n',
            encoding="utf-8",
        )
        write_skill(self.intake, "existing", "existing", "Existing. Use when testing reconcile.", "# Existing\n")
        plan = self.plan()
        self.assertEqual(plan["strategy"], "RECONCILE")
        self.assertEqual(plan["decisions"][0]["kind"], "CANONICAL_RECONCILIATION")

    def test_plan_is_deterministic(self):
        write_skill(self.intake, "one", "one", "One. Use when testing determinism.", "# One\n")
        first = self.plan()
        second = self.plan()
        self.assertEqual(first, second)
        self.assertIn("STRATEGY: SINGLE", render_batch_summary(first))

    def test_output_inside_intake_is_rejected(self):
        write_skill(self.intake, "one", "one", "One. Use when testing output safety.", "# One\n")
        plan = self.plan()
        with self.assertRaises(InventoryError):
            write_batch_plan(plan, self.intake, self.intake)
        self.assertFalse((self.intake / "batch-plan.json").exists())

    def test_cli_writes_plan_and_prints_compact_summary(self):
        write_skill(self.intake, "one", "one", "One. Use when testing CLI.", "# One\n")
        result = subprocess.run(
            [
                sys.executable, str(REPO_ROOT / "tools" / "librarian_batch.py"),
                "--intake", str(self.intake), "--library", str(self.library),
                "--output-dir", str(self.output),
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STRATEGY: SINGLE", result.stdout)
        self.assertTrue((self.output / "batch-plan.json").exists())


if __name__ == "__main__":
    unittest.main()
