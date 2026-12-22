"""Komendy Claude Code jako plugin skills-dir ``kit-ai`` (#526).

Plugin ląduje w ``.claude/skills/kit-ai/``: manifest ``.claude-plugin/plugin.json``
bez pola ``version`` i ``skills/<nazwa>/SKILL.md`` dla każdej komendy kita.
Wywołanie ``/kit-ai:<nazwa>``; zewnętrzne skille (``/tdd``, ``/grill-me``) zostają
bez prefiksu, bo nie mają placeholdera prefiksu.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from _shell import is_ci, resolve_bash
from guides.bootstrap import run_bootstrap
from guides.doctor import _command_names

KIT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = KIT_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    # render_agent_commands.py importuje command_prefix; w bootstrapie robi to bash.
    sys.path.insert(0, str(SCRIPTS))
PLUGIN_DIR = ".claude/skills/kit-ai"
SKILLS_DIR = f"{PLUGIN_DIR}/skills"
PROFILE = """name: plugin-test
language: pl
clients: claude,opencode
backend: django
web: react
mobile: none
"""


def _load_script(name: str):
    """Załaduj skrypt z ``scripts/`` jako moduł, bez zmiany sys.path."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _install(workspace: Path, *, skip_agents: bool = False) -> None:
    """Zainstaluj kit w ``workspace`` z Profilu z oboma Tierami."""
    (workspace / ".ai").mkdir(parents=True, exist_ok=True)
    (workspace / ".ai" / "project.profile.yaml").write_text(PROFILE, encoding="utf-8")
    run_bootstrap(
        target=workspace,
        kit_root=KIT_ROOT,
        clients="claude,opencode",
        skip_agents=skip_agents,
    )


def _requires_bash(test):
    """Test puszcza bootstrap, który wymaga bash. Bez bash: pomiń lokalnie, w CI błąd."""

    @functools.wraps(test)
    def wrapper(self):
        if resolve_bash() is None:
            if is_ci():
                self.fail("brak bash w CI — test instalacji nie może być pominięty")
            raise unittest.SkipTest("brak bash — pomijam test instalacji")
        return test(self)

    return wrapper


class TestClaudePluginSkills(unittest.TestCase):
    """Plugin ``kit-ai``: manifest, skille komend i migracja starych komend."""

    @_requires_bash
    def test_every_shared_command_is_a_plugin_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)

            plugin = workspace / PLUGIN_DIR
            manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], "kit-ai")
            self.assertNotIn("version", manifest)

            expected = {path.stem for path in (KIT_ROOT / "templates" / "shared" / "agents").glob("*.md")}
            installed = {path.parent.name for path in (plugin / "skills").glob("*/SKILL.md")}
            self.assertEqual(installed, expected)

            for name in sorted(installed):
                text = (plugin / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
                front = text.split("---")[1]
                with self.subTest(skill=name):
                    self.assertIn(f"\nname: {name}\n", front)
                    self.assertIn("description:", front)
                    self.assertNotIn("readonly:", front)

    def test_frontmatter_keeps_disable_model_invocation_and_drops_readonly(self) -> None:
        module = _load_script("render_agent_commands")
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src"
            src_dir.mkdir()
            (src_dir / "demo.md").write_text(
                "---\nname: demo\ndescription: Demo\nreadonly: true\n"
                "disable-model-invocation: true\n---\n\n"
                "Uruchom @KIT_CMD_PREFIX@git-start albo /tdd.\n",
                encoding="utf-8",
            )
            dest_dir = Path(tmp) / "plugin"
            rc = module.main(["render_agent_commands.py", "claude", str(src_dir), str(dest_dir)])
            self.assertEqual(rc, 0)

            text = (dest_dir / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("name: demo", text)
            self.assertIn("disable-model-invocation: true", text)
            self.assertNotIn("readonly:", text)
            self.assertIn("/kit-ai:git-start", text)
            self.assertIn("/tdd", text)
            self.assertNotIn("@KIT_", text)

    def test_only_stats_skills_are_forked_and_only_for_claude(self) -> None:
        module = _load_script("render_agent_commands")
        agents = KIT_ROOT / "templates" / "shared" / "agents"
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("claude", "opencode", "vscode", "kilo"):
                self.assertEqual(module.main(["render", fmt, str(agents), str(Path(tmp) / fmt)]), 0)
            forked = {
                path.parent.name
                for path in (Path(tmp) / "claude" / "skills").glob("*/SKILL.md")
                if "\ncontext: fork\nbackground: false\n" in path.read_text(encoding="utf-8").split("---")[1]
            }
            self.assertEqual(forked, {"issue-stats", "pr-stats"})
            for fmt in ("opencode", "vscode", "kilo"):
                for path in (Path(tmp) / fmt).rglob("*.md"):
                    self.assertNotIn("context: fork", path.read_text(encoding="utf-8"), path)

    def test_parse_frontmatter_folds_multiline_description(self) -> None:
        module = _load_script("render_agent_commands")
        parse_frontmatter = module.parse_frontmatter
        render_claude = module.render_claude

        # Wariant description: >- z dwiema wciętymi liniami
        text_folded = (
            "---\n"
            "name: test-agent\n"
            "description: >-\n"
            "  Pierwsza linia opisu.\n"
            "  Druga linia opisu.\n"
            "---\n\n"
            "Treść promptu.\n"
        )
        meta, body = parse_frontmatter(text_folded)
        self.assertEqual(meta.get("name"), "test-agent")
        self.assertEqual(meta.get("description"), "Pierwsza linia opisu. Druga linia opisu.")
        rendered = render_claude(meta, body)
        self.assertIn('description: "Pierwsza linia opisu. Druga linia opisu."', rendered)
        self.assertNotIn(">-", rendered)
        self.assertEqual(meta.get("name"), "test-agent")

        # Wariant description: |
        text_literal = (
            "---\n"
            "name: test-literal\n"
            "description: |\n"
            "  Pierwsza linia dosłowna.\n"
            "  Druga linia dosłowna.\n"
            "---\n\n"
            "Treść promptu.\n"
        )
        meta_lit, body_lit = parse_frontmatter(text_literal)
        self.assertEqual(meta_lit.get("name"), "test-literal")
        self.assertEqual(meta_lit.get("description"), "Pierwsza linia dosłowna. Druga linia dosłowna.")
        rendered_lit = render_claude(meta_lit, body_lit)
        self.assertIn('description: "Pierwsza linia dosłowna. Druga linia dosłowna."', rendered_lit)
        self.assertNotIn("|", rendered_lit.split("---")[1])
        self.assertEqual(meta_lit.get("name"), "test-literal")

    def test_render_claude_description_survives_yaml_parse(self) -> None:
        # Regresja: niecytowany `: ` i ` #N` ucinały opis w frontmatterze SKILL.md.
        module = _load_script("render_agent_commands")
        description = "Użyj gdy: potrzebujesz pomocy (Closes #N). Wywołuj jako /git-end."
        meta = {"name": "demo", "description": description, "disable-model-invocation": "true"}
        rendered = module.render_claude(meta, "Treść promptu.\n")
        front = rendered.split("---\n")[1]
        parsed = yaml.safe_load(front)
        self.assertEqual(parsed["description"], description)
        self.assertIs(parsed["disable-model-invocation"], True)

    def test_kit_ai_refs_point_to_plugin_commands(self) -> None:
        # /kit-ai:<nazwa> wskazuje tylko komendę pluginu (templates/shared/agents).
        # Skille spoza pluginu (np. kit-retro) mają gołą nazwę, więc nie niosą tego prefiksu.
        names = {path.stem for path in (KIT_ROOT / "templates/shared/agents").glob("*.md")}
        pattern = re.compile(r"/kit-ai:([a-z0-9]+(?:-[a-z0-9]+)*)(?![a-z0-9*<-])")
        paths = [
            *(KIT_ROOT / SKILLS_DIR).glob("*/SKILL.md"),
            *(KIT_ROOT / ".claude/skills").glob("*/SKILL.md"),
            *(KIT_ROOT / ".claude/agents").glob("*.md"),
        ]
        for path in paths:
            for ref in pattern.findall(path.read_text(encoding="utf-8")):
                self.assertIn(ref, names, msg=f"{path.parent.name}/{path.name}: /kit-ai:{ref} bez odpowiednika")

    @_requires_bash
    def test_headless_skill_has_host_substituted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)
            text = (workspace / SKILLS_DIR / "headless" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("--host claude ", text)
            self.assertNotIn("@KIT_HOST@", text)

    @_requires_bash
    def test_tier_change_removes_plugin_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)
            self.assertTrue((workspace / SKILLS_DIR / "review-backend" / "SKILL.md").is_file())

            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text(
                profile.read_text(encoding="utf-8")
                .replace("backend: django", "backend: none")
                .replace("web: react", "web: none"),
                encoding="utf-8",
            )
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,opencode")

            self.assertFalse((workspace / SKILLS_DIR / "review-backend").exists())
            self.assertFalse((workspace / SKILLS_DIR / "review-frontend").exists())
            self.assertTrue((workspace / SKILLS_DIR / "git-start" / "SKILL.md").is_file())

    @_requires_bash
    def test_skip_agents_generates_no_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace, skip_agents=True)
            self.assertFalse((workspace / PLUGIN_DIR).exists())

    @_requires_bash
    def test_remove_deletes_plugin_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)
            self.assertTrue((workspace / PLUGIN_DIR).is_dir())

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,opencode", remove=True)
            self.assertFalse((workspace / PLUGIN_DIR).exists())

    @_requires_bash
    def test_reload_removes_legacy_commands_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            cmd_dir = workspace / ".claude" / "commands"
            cmd_dir.mkdir(parents=True)
            git_start = cmd_dir / "git-start.md"
            git_start.write_text("stara komenda\n", encoding="utf-8")
            review_be = cmd_dir / "review-backend.md"
            review_be.write_text("stara komenda\n", encoding="utf-8")
            mine = cmd_dir / "mine.md"
            mine.write_text("moja komenda\n", encoding="utf-8")

            _install(workspace)
            self.assertFalse(git_start.exists())
            self.assertFalse(review_be.exists())
            self.assertTrue(mine.exists())
            self.assertTrue(cmd_dir.is_dir())

    @_requires_bash
    def test_remove_cleans_legacy_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)
            cmd_dir = workspace / ".claude" / "commands"
            cmd_dir.mkdir(parents=True, exist_ok=True)
            git_start = cmd_dir / "git-start.md"
            git_start.write_text("stara komenda\n", encoding="utf-8")
            review_ui = cmd_dir / "review-ui.md"
            review_ui.write_text("stara komenda\n", encoding="utf-8")
            mine = cmd_dir / "mine.md"
            mine.write_text("moja komenda\n", encoding="utf-8")

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,opencode", remove=True)
            self.assertFalse(git_start.exists())
            self.assertFalse(review_ui.exists())
            self.assertTrue(mine.exists())
            self.assertTrue(cmd_dir.is_dir())

    @_requires_bash
    def test_reload_prunes_orphan_plugin_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _install(workspace)

            orphan_dir = workspace / SKILLS_DIR / "stary-agent"
            orphan_dir.mkdir(parents=True)
            (orphan_dir / "SKILL.md").write_text("orphan\n", encoding="utf-8")

            custom_skill_dir = workspace / ".claude" / "skills" / "moj-skill"
            custom_skill_dir.mkdir(parents=True)
            (custom_skill_dir / "SKILL.md").write_text("custom\n", encoding="utf-8")

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,opencode")
            self.assertFalse(orphan_dir.exists())
            self.assertTrue(custom_skill_dir.is_dir())
            self.assertTrue((custom_skill_dir / "SKILL.md").is_file())


class TestClaudePluginDiscovery(unittest.TestCase):
    """Doctor i kit_status znają ścieżkę pluginu."""

    def test_doctor_lists_plugin_skills_as_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            skill = workspace / SKILLS_DIR / "git-start" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\nname: git-start\ndescription: Start\n---\n", encoding="utf-8")

            names = _command_names(workspace, {"claude"}, is_kit=False)
            self.assertIn("git-start", names)


if __name__ == "__main__":
    unittest.main()
