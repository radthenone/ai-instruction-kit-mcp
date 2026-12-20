"""Instrukcje serwera MCP niosą wartości z Profilu (#307)."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import get_version, server

KIT_ROOT = Path(__file__).resolve().parents[1]


class TestServerInstructions(unittest.TestCase):
    """Po starcie MCP instructions mówią język, bazę, Tiery i codegen bez wywołań narzędzi."""

    def test_instructions_carry_project_brief(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: instructions-app\nlanguage: pl\nclients: claude\n"
                "backend: fastapi\nweb: react\nmobile: none\ncodegen: orval\n",
                encoding="utf-8",
            )
            (workspace / ".ai" / "project.md").write_text(
                "# Overlay\n\nbase: dev\n", encoding="utf-8"
            )
            saved = server._kit_root, server._workspace_root, server._language_override
            server._kit_root, server._workspace_root, server._language_override = (
                KIT_ROOT,
                workspace,
                None,
            )
            try:
                resolved = server._get_resolved()
            finally:
                server._kit_root, server._workspace_root, server._language_override = saved

        text = server.build_instructions(resolved)

        self.assertIn("`pl`", text)
        self.assertIn("`dev`", text)
        self.assertIn("backend=`fastapi`", text)
        self.assertIn("`orval`", text)
        self.assertIn("get_bundle", text)
        self.assertIn("`claude`", text)
        self.assertNotIn("Użyj get_language", text)
        self.assertNotIn("Użyj get_language", server._STATIC_INSTRUCTIONS)

        saved_instructions = server.mcp._lowlevel_server.instructions
        try:
            server._set_instructions(text)
            options = server.mcp._lowlevel_server.create_initialization_options()
        finally:
            server.mcp._lowlevel_server.instructions = saved_instructions
        self.assertEqual(options.instructions, text)

    def test_instruction_failure_is_logged_to_stderr(self) -> None:
        """Błąd prywatnego API ``mcp`` nie ginie po cichu, a stdout (kanał MCP) zostaje czysty."""
        stderr, stdout = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(server, "_get_resolved"),
            mock.patch.object(server, "build_instructions", return_value="x"),
            mock.patch.object(server, "_set_instructions", side_effect=AttributeError("instructions")),
            contextlib.redirect_stderr(stderr),
            contextlib.redirect_stdout(stdout),
        ):
            server._apply_profile_instructions()

        self.assertIn("AttributeError", stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")

        with (
            mock.patch.object(server, "_get_resolved"),
            mock.patch.object(server, "build_instructions", return_value="x"),
            mock.patch.object(server, "_set_instructions", side_effect=AttributeError("instructions")),
            self.assertLogs("guides.server", level="WARNING") as logs,
        ):
            server._apply_profile_instructions()

        self.assertTrue(any("AttributeError" in msg for msg in logs.output))

    def test_version_flag_prints_to_stdout(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as ctx,
        ):
            server.main(["--version"])

        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(get_version(), stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_instructions_with_client_codegraph(self) -> None:
        """Instrukcje niosą sekcję codegraph tylko dla dopasowanego klienta (#365)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: cg-instructions-app\nlanguage: pl\nclients: all\n"
                "codegraph_clients:\n  - claude\n",
                encoding="utf-8",
            )
            saved = server._kit_root, server._workspace_root, server._language_override, server._client
            try:
                server._kit_root, server._workspace_root, server._language_override = KIT_ROOT, workspace, None

                # Dla klienta claude sekcja jest
                server._client = "claude"
                resolved_claude = server._get_resolved()
                self.assertIn("### CodeGraph", resolved_claude.project_brief)

                # Dla klienta cursor sekcji nie ma
                server._client = "cursor"
                resolved_cursor = server._get_resolved()
                self.assertNotIn("CodeGraph", resolved_cursor.project_brief)

                # Bez klienta sekcji nie ma
                server._client = None
                resolved_none = server._get_resolved()
                self.assertNotIn("CodeGraph", resolved_none.project_brief)
            finally:
                server._kit_root, server._workspace_root, server._language_override, server._client = saved


if __name__ == "__main__":
    unittest.main()
