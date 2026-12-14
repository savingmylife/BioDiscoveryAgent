from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from biodiscovery.core.skills import Skills


class SkillLayoutTest(TestCase):
    def write_skill(self, path):
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(
            f"---\nname: {path.name}\ndescription: Fixture description.\n---\nExample.\n", encoding="utf-8")
        (path / "scripts").mkdir()
        (path / "scripts" / "main.R").write_text('cat("fixture")\n', encoding="utf-8")

    def test_mixed_layout_keeps_skill_names_and_snapshot_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "skills"
            self.write_skill(root / "flat")
            self.write_skill(root / "category" / "nested")
            self.write_skill(root / "flat" / "unindexed-child")
            self.write_skill(root / ".hidden" / "hidden-skill")
            self.write_skill(Path(directory) / "outside" / "external")
            (root / "alias").symlink_to(Path(directory) / "outside", target_is_directory=True)
            index = Skills(root)
            self.assertEqual(set(index.index), {"flat", "nested"})
            self.assertEqual(index.resources("nested"), ["scripts/main.R"])
            part = index.resource("nested", "scripts/main.R", offset=4, limit=3)
            self.assertEqual(part["text"], '"fi')
            self.assertTrue(part["truncated"])
            snapshot = Path(directory) / "snapshot"
            hashes = index.snapshot_scripts(snapshot)
            self.assertIn("nested/scripts/main.R", hashes)
            self.assertEqual(hashes["nested/scripts/main.R"],
                             sha256((snapshot / "nested/scripts/main.R").read_bytes()).hexdigest())

    def test_duplicate_name_fails_before_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_skill(root / "flat")
            self.write_skill(root / "category" / "flat")
            with self.assertRaisesRegex(ValueError, "Duplicate skill name flat"):
                Skills(root)

    def test_run_snapshot_reads_the_guide_matching_the_scripts(self):
        with TemporaryDirectory() as directory:
            root, archive = Path(directory) / "source", Path(directory) / "archive"
            self.write_skill(root / "category" / "nested")
            guide = root / "category" / "nested" / "SKILL.md"
            assets = guide.parent / "references"
            assets.mkdir()
            (assets / "method.md").write_text("Original reference.", encoding="utf-8")
            checksums = Skills(root).snapshot_scripts(archive, include_guides=True)
            original = guide.read_text()
            guide.write_text(original.replace("Example.", "Changed later."), encoding="utf-8")
            (assets / "method.md").write_text("Changed later.", encoding="utf-8")
            frozen = Skills(archive)
            self.assertEqual(frozen.resource("nested", "SKILL.md")["text"], original)
            self.assertEqual(frozen.resource("nested", "references/method.md")["text"], "Original reference.")
            self.assertEqual(len(checksums), 3)

    def test_replaced_category_cannot_redirect_a_resource_read(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            category = root / "category"
            self.write_skill(category / "nested")
            index = Skills(root)
            category.rename(root / "other")
            category.symlink_to(root / "other", target_is_directory=True)
            with self.assertRaises(OSError):
                index.resource("nested", "scripts/main.R")

    def test_workspace_library_has_all_categories(self):
        index = Skills()
        self.assertEqual(len(index.index), 24)
        categories = {path.parent.parent.name for path in index.paths.values()}
        self.assertEqual(categories, {"data-understanding", "cellular-heterogeneity", "transcriptional-function",
                                      "cell-fate-dynamics", "communication-regulation",
                                      "spatial-microenvironment", "visualization"})

    def test_workspace_guides_preserve_operations_and_reference_links(self):
        import re

        from biodiscovery.core.skill_calls import catalog, signatures

        skills = Skills()
        scripts = [f"{name}/{path}" for name in skills.index for path in skills.resources(name)
                   if skills.is_r_script(path)]
        operations = catalog(skills, scripts)
        listed = set()
        for name, description in skills.index.items():
            with self.subTest(name=name):
                guide = skills.resource(name, "SKILL.md", limit=16_000)
                self.assertFalse(guide["truncated"])
                self.assertTrue(description.strip())
                self.assertNotIn("source(", guide["text"])
                self.assertNotIn("output-schema.md", guide["text"])
                for reference in re.findall(r"\]\((references/[^)]+)\)", guide["text"]):
                    self.assertIn(reference, skills.resources(name))
                skill_operations = signatures(skills, operations, name)
                if name == "literature-investigation":
                    self.assertFalse(skill_operations)
                    continue
                self.assertTrue(skill_operations)
                listed.update(skill_operations)
        self.assertEqual(listed, set(operations))
        self.assertEqual(len(listed), 181)
