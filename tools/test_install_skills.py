"""Tests for skills.extra_links handling in install.sh."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ENGINE_DIR = Path(__file__).resolve().parent.parent
INSTALL_SH = ENGINE_DIR / "install.sh"


class TestInstallSkillsExtraLinks(unittest.TestCase):
    def _write_skill(self, base: Path, name: str) -> Path:
        skill_dir = base / "skills" / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Test skill for {name}.\n---\n",
            encoding="utf-8",
        )
        return skill_dir

    def _run_install(self, home_dir: Path, data_dir: Path) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["HOME"] = str(home_dir)
        env["CODEX_HOME"] = str(home_dir / ".codex")
        env.pop("BRAIN_EXTRA_SKILLS", None)
        env.pop("BRAIN_SKILL_MODE", None)
        env.pop("BRAIN_ENGINE_DIR", None)
        env.pop("BRAIN_DATA_DIR", None)
        return subprocess.run(
            ["bash", str(INSTALL_SH), "--data-dir", str(data_dir), "--skills-only"],
            cwd=str(ENGINE_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

    def test_links_extra_skills_and_unlinks_when_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home_dir = tmp_path / "home"
            data_dir = tmp_path / "data"
            (home_dir / ".gemini" / "config" / "skills").mkdir(parents=True, exist_ok=True)
            data_dir.mkdir(parents=True, exist_ok=True)

            listed_skill = self._write_skill(data_dir, "alpha-skill")
            self._write_skill(data_dir, "beta-skill")

            foreign_target = tmp_path / "foreign-skill"
            foreign_target.mkdir()
            foreign_link = home_dir / ".gemini" / "config" / "skills" / "foreign-skill"
            foreign_link.symlink_to(foreign_target)

            cfg_path = data_dir / "brain.config.json"
            cfg_path.write_text(
                json.dumps({"schema_version": 1, "skills": {"extra_links": ["alpha-skill"]}}),
                encoding="utf-8",
            )

            self._run_install(home_dir, data_dir)

            client_dirs = [
                home_dir / ".codex" / "skills",
                home_dir / ".claude" / "skills",
                home_dir / ".dsh" / "skills",
                home_dir / ".gemini" / "config" / "skills",
            ]
            for cdir in client_dirs:
                alpha_link = cdir / "alpha-skill"
                self.assertTrue(alpha_link.is_symlink(), f"missing symlink in {cdir}")
                self.assertEqual(os.path.realpath(alpha_link), os.path.realpath(listed_skill))
                self.assertFalse((cdir / "beta-skill").exists(), f"unexpected link in {cdir}")

            # Idempotent second run keeps alpha-skill and foreign symlink intact.
            self._run_install(home_dir, data_dir)
            self.assertTrue((home_dir / ".codex" / "skills" / "alpha-skill").is_symlink())
            self.assertTrue(foreign_link.is_symlink())
            self.assertEqual(os.path.realpath(foreign_link), os.path.realpath(foreign_target))

            # Removing alpha-skill from extra_links unlinks managed symlinks while preserving foreign links.
            cfg_path.write_text(
                json.dumps({"schema_version": 1, "skills": {"extra_links": []}}),
                encoding="utf-8",
            )
            self._run_install(home_dir, data_dir)
            for cdir in client_dirs:
                self.assertFalse((cdir / "alpha-skill").exists())
            self.assertTrue(foreign_link.is_symlink())
            self.assertEqual(os.path.realpath(foreign_link), os.path.realpath(foreign_target))

    def test_missing_or_malformed_config_degrades_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home_dir = tmp_path / "home"
            data_dir = tmp_path / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            self._write_skill(data_dir, "alpha-skill")

            # Missing brain.config.json should succeed without linking optional skills.
            self._run_install(home_dir, data_dir)
            self.assertFalse((home_dir / ".codex" / "skills" / "alpha-skill").exists())

            # Malformed brain.config.json should also succeed gracefully.
            (data_dir / "brain.config.json").write_text("{bad json", encoding="utf-8")
            self._run_install(home_dir, data_dir)
            self.assertFalse((home_dir / ".codex" / "skills" / "alpha-skill").exists())

            # Config without skills key should succeed gracefully.
            (data_dir / "brain.config.json").write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
            self._run_install(home_dir, data_dir)
            self.assertFalse((home_dir / ".codex" / "skills" / "alpha-skill").exists())


if __name__ == "__main__":
    unittest.main()
