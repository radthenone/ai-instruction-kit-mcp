"""Testy weryfikujące reguły briefu kita: get_overlay, docstringi, Host i klasyfikację (#324, #355)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from guides import server
from guides.host_profile import detect_host_profile

KIT_ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


class TestKitBrief(unittest.TestCase):
    """Brief i instrukcje MCP zawierają wymóg get_overlay, regułę docstringów i Host (#324, #355)."""

    def _build_test_resolved(self, workspace: Path, language: str = "pl"):
        """
        Zbuduj rozwiązany profil dla testowego workspace'u.

        Args:
            workspace: Ścieżka katalogu roboczego testu.
            language: Język projektu (domyślnie pl).

        Returns:
            ResolvedProfile: Rozwiązany profil workspace'u.
        """
        ai_dir = workspace / ".ai"
        ai_dir.mkdir(parents=True, exist_ok=True)
        (ai_dir / "project.profile.yaml").write_text(
            f"name: brief-test-app\nlanguage: {language}\nclients: claude\n"
            "backend: fastapi\nweb: react\nmobile: none\ncodegen: orval\n",
            encoding="utf-8",
        )
        (ai_dir / "project.md").write_text("# Overlay\n\nbase: dev\n", encoding="utf-8")

        saved = server._kit_root, server._workspace_root, server._language_override
        server._kit_root, server._workspace_root, server._language_override = (
            KIT_ROOT,
            workspace,
            None,
        )
        try:
            return server._get_resolved()
        finally:
            server._kit_root, server._workspace_root, server._language_override = saved

    def test_mcp_instructions_contain_overlay_docstring_and_host_rules(self) -> None:
        """Instrukcje MCP zawierają regułę get_overlay, format docstringów, Host i klasyfikację (#324)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            resolved = self._build_test_resolved(workspace)

        instructions = server.build_instructions(resolved)

        self.assertRegex(instructions, r"Zadanie kodowe:\*\*.*plików projektu.*kod, testy")
        self.assertRegex(instructions, r"Zadanie proceduralne:\*\*.*git-\*.*review-\*.*issue-run")

        self.assertRegex(instructions, r"pierwszą edycją.*get_overlay")
        self.assertRegex(instructions, r"`get_bundle` gdy brief wskazuje moduł")
        self.assertRegex(instructions, r"Bez wywołań MCP:\*\*.*pytania o język")

        self.assertRegex(instructions, r"Docstringi:\*\*.*Args/Returns")

        expected_host = detect_host_profile()
        self.assertIn(f"- **Host:** `{expected_host}`", instructions)

        self.assertIn("lockfile-only", instructions)
        self.assertIn("VPS", instructions)
        self.assertIn("po polsku", instructions)

    def test_mcp_instructions_en_contain_english_brief_rules(self) -> None:
        """Instrukcje MCP dla language: en zawierają angielskie reguły briefu (#355)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            resolved = self._build_test_resolved(workspace, language="en")

        instructions = server.build_instructions(resolved)

        self.assertIn("## Task classification and MCP rules (#307, #324)", instructions)
        self.assertRegex(instructions, r"Coding task:\*\*.*project files.*code, tests")
        self.assertRegex(instructions, r"Procedural task:\*\*.*git-\*.*review-\*.*issue-run")
        self.assertIn("get_overlay", instructions)
        self.assertIn("in English", instructions)
        self.assertNotIn("Zadanie kodowe", instructions)
        self.assertNotIn("po polsku", instructions)

    def test_language_reminder_contains_overlay_docstring_and_host_rules(self) -> None:
        """Hook language-reminder.mjs wypisuje regułę get_overlay, docstringi, Host i klasyfikację (#324)."""
        if not NODE:
            self.skipTest("Brak środowiska node do uruchomienia hooka language-reminder.mjs")

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            ai_dir = workspace / ".ai"
            ai_dir.mkdir(parents=True, exist_ok=True)
            (ai_dir / "project.profile.yaml").write_text(
                "name: hook-test-app\nlanguage: pl\nclients: claude\n",
                encoding="utf-8",
            )
            (ai_dir / "project.md").write_text("# Overlay\n\nbase: dev\n", encoding="utf-8")

            # Hook importuje ./host-profile.mjs obok siebie — jak po Bootstrapie (.claude/hooks/).
            hooks = workspace / ".claude" / "hooks"
            hooks.mkdir(parents=True)
            shutil.copy(KIT_ROOT / "templates" / "shared" / "guards" / "host-profile.mjs", hooks / "host-profile.mjs")
            hook_path = hooks / "language-reminder.mjs"
            shutil.copy(KIT_ROOT / "templates" / "claude" / "language-reminder.mjs", hook_path)
            env = {
                **os.environ,
                "CLAUDE_PROJECT_DIR": str(workspace),
                "KIT_HOST_PROFILE": "vps",
            }
            proc = subprocess.run(
                [NODE, str(hook_path)],
                cwd=str(workspace),
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        output = proc.stdout

        # Weryfikacja wymaganych elementów w wyjściu hooka
        self.assertIn("Host: `vps`", output)
        self.assertIn("get_overlay", output)
        self.assertIn("Args/Returns", output)
        self.assertIn("plików projektu", output)
        self.assertIn("git-*", output)
        self.assertIn("lockfile-only", output)

    def test_command_mapping_table_includes_only_active_clients(self) -> None:
        """Tabela mapowania w kit:brief zawiera tylko klientów aktywnych w --clients (#532)."""
        from guides.resolver import render_project_brief

        brief = render_project_brief(
            name="test-app",
            language="pl",
            codegen="none",
            tiers={"backend": "none", "web": "none", "mobile": "none"},
            clients="claude,codex,antigravity,opencode,vscode",
            profile_path=Path("/tmp/.ai/project.profile.yaml"),
            workspace_root=Path("/tmp"),
            overlay_content="# Overlay\n\nbase: dev\n",
            bundle_names=(),
            module_ids=(),
        )
        self.assertIn("### Mapowanie komend kita", brief)
        self.assertIn("| `claude` | `/kit-ai:<komenda>` |", brief)
        self.assertIn("| `codex` | `$kit-ai:<komenda>` | w T3: `/skill:kit-ai:<komenda>` |", brief)
        self.assertIn("| `antigravity` | `/kit-ai:<komenda>` | w T3: `/skill:kit-ai:<komenda>` |", brief)
        self.assertIn("| `opencode` | `/kit-ai/<komenda>` |", brief)
        self.assertIn("| `vscode` | `/<komenda>` | odłożony (#522) |", brief)
        self.assertNotIn("| `cursor` |", brief)
        self.assertNotIn("| `kiro` |", brief)
        self.assertNotIn("| `kilo` |", brief)

    def test_coderabbit_trigger_rule_only_with_integration(self) -> None:
        """Reguła wyzwalacza CodeRabbit trafia do kit:brief tylko z `coderabbit` w integrations (#578)."""
        from guides.resolver import render_project_brief

        def brief(integrations: tuple[str, ...]) -> str:
            return render_project_brief(
                name="test-app",
                language="pl",
                codegen="none",
                tiers={"backend": "none", "web": "none", "mobile": "none"},
                clients="claude",
                profile_path=Path("/tmp/.ai/project.profile.yaml"),
                workspace_root=Path("/tmp"),
                overlay_content="# Overlay\n\nbase: dev\n",
                bundle_names=(),
                module_ids=(),
                integrations=integrations,
            )

        self.assertIn("`@coderabbitai full review`", brief(("orca", "coderabbit")))
        self.assertNotIn("@coderabbitai", brief(("orca",)))
        self.assertNotIn("@coderabbitai", brief(()))

    def test_agents_and_bugbot_have_no_bare_kit_slash_commands(self) -> None:
        """AGENTS.md i BUGBOT.md nie zawierają gołych /<nazwa kita> poza tabelą mapowania (#532)."""
        import re
        from guides.bugbot_md import render as render_bugbot

        bare_re = re.compile(
            r"(?<![A-Za-z0-9_.\-/])/(?:git-|review-|create-task|create-skill|"
            r"kit-project-|teacher-|subagent-|night-run|issue-run|wave-run|headless|cleanup|issue-stats|pr-stats|compact)"
        )

        agents_template = (KIT_ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIsNone(bare_re.search(agents_template), "Gołe /<nazwa kita> w templates/AGENTS.md")

        bugbot_template = (KIT_ROOT / "templates" / "cursor" / "BUGBOT.md").read_text(encoding="utf-8")
        rendered_bugbot = render_bugbot(bugbot_template, "backend client")
        self.assertIsNone(bare_re.search(rendered_bugbot), "Gołe /<nazwa kita> w wyrenderowanym BUGBOT.md")


if __name__ == "__main__":
    unittest.main()
