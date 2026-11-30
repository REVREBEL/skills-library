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

from skill_library.intake_inventory import (
    InventoryError,
    build_inventory,
    write_inventory_artifacts,
)


class TestIntakeInventory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.intake = self.root / "test-intake"
        self.library = self.root / "test-library"
        self.output = self.root / "artifacts"
        self.skill_a = self.intake / "skill-a"
        self.skill_b = self.intake / "skill-b"
        self.skill_a.mkdir(parents=True)
        self.skill_b.mkdir(parents=True)
        body = "\n".join(f"Instruction {index}" for index in range(100))
        (self.skill_a / "SKILL.md").write_text(
            '---\nname: "skill-a"\ndescription: "Skill A description. Use when testing inventory."\n'
            'risk: "low"\nsource: "test"\nlicense: "MIT"\n---\n' + body + "\n",
            encoding="utf-8",
        )
        (self.skill_a / "references").mkdir()
        (self.skill_a / "references" / "guide.md").write_text("# Guide\n", encoding="utf-8")
        (self.skill_b / "SKILL.md").write_text(
            '---\nname: "skill-b"\ndescription: "Skill B description. Use when testing inventory."\n'
            'risk: "low"\nsource: "test"\nlicense: "MIT"\n---\n# Skill B\n',
            encoding="utf-8",
        )
        (self.skill_b / "scripts").mkdir()
        (self.skill_b / "scripts" / "run.py").write_text("print('run')\n", encoding="utf-8")
        (self.intake / ".DS_Store").write_text("metadata", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_inventory_reads_full_bodies_and_hashes_every_substantive_file(self):
        inventory = build_inventory(self.intake)
        self.assertEqual(inventory["summary"]["skills"], 2)
        self.assertEqual(inventory["summary"]["files"], 4)
        self.assertEqual(inventory["summary"]["excluded_metadata_files"], 1)
        skill_a = next(skill for skill in inventory["skills"] if skill["name"] == "skill-a")
        self.assertEqual(skill_a["body_lines"], 100)
        records = {record["path"]: record for record in inventory["files"]}
        expected_hash = hashlib.sha256((self.skill_a / "references" / "guide.md").read_bytes()).hexdigest()
        self.assertEqual(records["skill-a/references/guide.md"]["sha256"], expected_hash)
        self.assertEqual(records["skill-b/scripts/run.py"]["kind"], "script")

    def test_artifacts_map_returned_skills_without_changing_sources(self):
        self.library.mkdir()
        (self.library / "runtime-manifest.json").write_text(
            json.dumps({
                "version": "1.0",
                "skills": {
                    "skill-a": {
                        "canonical_path": "data-and-ai/skill-a",
                        "source": str(self.skill_a),
                    }
                },
            }),
            encoding="utf-8",
        )
        before = {
            path.relative_to(self.intake).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.intake.rglob("*") if path.is_file()
        }
        inventory, mapping = write_inventory_artifacts(self.intake, self.output, self.library)
        after = {
            path.relative_to(self.intake).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.intake.rglob("*") if path.is_file()
        }
        self.assertEqual(before, after)
        self.assertEqual(inventory["summary"]["skills"], 2)
        self.assertEqual(
            mapping,
            "SUBMITTED -> RETURNED\n\nskill-a -> data-and-ai/skill-a\nskill-b -> (none)\n",
        )
        self.assertTrue((self.output / "intake-inventory.json").exists())
        self.assertEqual((self.output / "submitted-vs-returned.txt").read_text(encoding="utf-8"), mapping)

    def test_symlinked_resource_is_rejected(self):
        outside = self.root / "outside.md"
        outside.write_text("outside\n", encoding="utf-8")
        (self.skill_a / "references" / "escape.md").symlink_to(outside)
        with self.assertRaises(InventoryError):
            build_inventory(self.intake)

    def test_directory_symlink_is_rejected(self):
        outside = self.root / "outside-directory"
        outside.mkdir()
        (outside / "guide.md").write_text("# Outside\n", encoding="utf-8")
        (self.skill_a / "references" / "linked").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(InventoryError):
            build_inventory(self.intake)

    def test_dangling_symlink_is_rejected(self):
        (self.skill_a / "references" / "missing.md").symlink_to(self.root / "does-not-exist.md")
        with self.assertRaises(InventoryError):
            build_inventory(self.intake)

    def test_output_inside_intake_is_rejected_without_changing_sources(self):
        sentinel = self.skill_a / "intake-inventory.json"
        sentinel.write_text("keep", encoding="utf-8")
        before = sentinel.read_bytes()
        with self.assertRaises(InventoryError):
            write_inventory_artifacts(self.intake, self.skill_a, self.library)
        self.assertEqual(sentinel.read_bytes(), before)

        fresh_output = self.intake / "artifacts"
        with self.assertRaises(InventoryError):
            write_inventory_artifacts(self.intake, fresh_output, self.library)
        self.assertFalse(fresh_output.exists())

    def test_symlinked_output_file_cannot_overwrite_intake(self):
        self.output.mkdir()
        source = self.skill_a / "SKILL.md"
        before = source.read_bytes()
        (self.output / "intake-inventory.json").symlink_to(source)
        with self.assertRaises(InventoryError):
            write_inventory_artifacts(self.intake, self.output, self.library)
        self.assertEqual(source.read_bytes(), before)

    def test_cli_prints_compact_mapping(self):
        result = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "tools" / "librarian_inventory.py"),
                "--intake", str(self.intake),
                "--library", str(self.library),
                "--output-dir", str(self.output),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Inventoried 2 skills / 4 files", result.stdout)
        self.assertIn("skill-a -> (none)", result.stdout)
        self.assertIn("skill-b -> (none)", result.stdout)


if __name__ == "__main__":
    unittest.main()
