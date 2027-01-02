"""Testy deklaracji i wykrywania silników oraz narzędzi do gier (#898)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from guides.resolver import resolve_workspace_profile
from guides.tools import (
    KNOWN_TOOLS,
    check_tools_report,
    detect_issue_tools,
    parse_tools,
    resolve_tool_executable,
)

KIT_ROOT = Path(__file__).resolve().parents[1]


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class TestParseTools(unittest.TestCase):
    def test_known_tools_single_source(self) -> None:
        self.assertEqual(KNOWN_TOOLS, ("blender", "godot", "unity"))

    def test_empty_or_absent_tools(self) -> None:
        self.assertEqual(parse_tools(None).tools, {})
        self.assertEqual(parse_tools({}).warnings, ())
        self.assertEqual(parse_tools({"tools": None}).tools, {})

    def test_valid_tools_modes(self) -> None:
        parsed = parse_tools(
            {
                "tools": {
                    "blender": {"run": "ask"},
                    "godot": {"run": "local"},
                    "unity": {"run": "cloud"},
                }
            }
        )
        self.assertEqual(parsed.tools, {"blender": "ask", "godot": "local", "unity": "cloud"})
        self.assertEqual(parsed.warnings, ())

    def test_game_engine_and_editors_default_to_ask(self) -> None:
        parsed = parse_tools({"game": {"engine": "godot", "editors": ["blender", "unknown-editor"]}})
        self.assertEqual(parsed.tools, {"godot": "ask", "blender": "ask"})
        self.assertEqual(parsed.warnings, ())

    def test_explicit_tools_override_game_defaults(self) -> None:
        parsed = parse_tools(
            {
                "game": {"engine": "godot", "editors": ["blender"]},
                "tools": {"godot": {"run": "cloud"}},
            }
        )
        self.assertEqual(parsed.tools, {"godot": "cloud", "blender": "ask"})
        self.assertEqual(parsed.warnings, ())

    def test_non_tool_game_engine_does_not_warn(self) -> None:
        parsed = parse_tools({"game": {"engine": "web"}})
        self.assertEqual(parsed.tools, {})
        self.assertEqual(parsed.warnings, ())

    def test_unknown_tool_and_invalid_values_warn(self) -> None:
        parsed = parse_tools(
            {
                "tools": {
                    "unreal": {"run": "local"},
                    "blender": {"run": "hybrid"},
                    "godot": {"run": True},
                    "unity": "cloud",
                }
            }
        )
        self.assertEqual(parsed.tools, {"blender": "ask", "godot": "ask"})
        self.assertEqual(len(parsed.warnings), 4)
        self.assertTrue(any("unreal" in w for w in parsed.warnings))
        self.assertTrue(any("hybrid" in w for w in parsed.warnings))
        self.assertTrue(any("True" in w for w in parsed.warnings))
        self.assertTrue(any("tools.unity" in w for w in parsed.warnings))

    def test_tools_non_mapping_warns(self) -> None:
        parsed = parse_tools({"tools": ["blender"]})
        self.assertEqual(parsed.tools, {})
        self.assertEqual(len(parsed.warnings), 1)

    def test_missing_run_defaults_to_ask(self) -> None:
        parsed = parse_tools({"tools": {"blender": {}, "godot": None}})
        self.assertEqual(parsed.tools, {"blender": "ask", "godot": "ask"})
        self.assertEqual(parsed.warnings, ())


class TestResolveToolExecutable(unittest.TestCase):
    def test_prefers_env_var_and_reads_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "My Blender" / "blender.exe"
            exe.parent.mkdir(parents=True)
            exe.write_text("", encoding="utf-8")
            calls: list[list[str]] = []
            seen_kwargs: list[dict[str, object]] = []

            def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                seen_kwargs.append(kwargs)
                return _completed("Blender 5.3.1\nbuild date: 2026-12-01\n")

            probe = resolve_tool_executable(
                "blender",
                env={"BLENDER_PATH": str(exe)},
                which=lambda _name: "/usr/bin/blender",
                run=fake_run,
            )
            self.assertEqual(probe.status, "ok")
            self.assertEqual(probe.path, os.path.abspath(str(exe)))
            self.assertEqual(probe.version, "Blender 5.3.1")
            self.assertEqual(calls, [[os.path.abspath(str(exe)), "--version"]])
            self.assertEqual(seen_kwargs[0].get("encoding"), "utf-8")
            self.assertEqual(seen_kwargs[0].get("errors"), "replace")

    def test_env_var_symlink_is_not_dereferenced(self) -> None:
        if os.name == "nt":
            self.skipTest("symlink bez uprawnień administratora na Windows")
        with tempfile.TemporaryDirectory() as tmp:
            real_exe = Path(tmp) / "real-tool"
            real_exe.write_text("", encoding="utf-8")
            shim = Path(tmp) / "blender"
            shim.symlink_to(real_exe)
            calls: list[list[str]] = []

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return _completed("Blender 5.3.1\n")

            probe = resolve_tool_executable("blender", env={"BLENDER_PATH": str(shim)}, run=fake_run)
            self.assertEqual(probe.status, "ok")
            self.assertEqual(probe.path, os.path.abspath(str(shim)))
            self.assertNotEqual(probe.path, os.path.realpath(str(shim)))
            self.assertEqual(calls, [[os.path.abspath(str(shim)), "--version"]])

    def test_non_utf8_output_does_not_raise(self) -> None:
        import stat

        if os.name == "nt":
            self.skipTest("skrypt /bin/sh tylko na POSIX")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "blender"
            exe.write_text("#!/bin/sh\nprintf 'Blender 5.3 \\377\\n'\n", encoding="utf-8")
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
            probe = resolve_tool_executable("blender", env={"BLENDER_PATH": str(exe)})
            self.assertEqual(probe.status, "ok")
            self.assertIn("Blender 5.3", probe.version or "")
            self.assertIn("\ufffd", probe.version or "")

    def test_missing_env_var_does_not_fall_back_to_path(self) -> None:
        probe = resolve_tool_executable(
            "godot",
            env={"GODOT_PATH": "/nonexistent/godot"},
            which=lambda _name: "/usr/bin/godot",
            run=lambda *_a, **_kw: self.fail("nie wolno uruchamiać wersji z PATH"),
        )
        self.assertEqual(probe.status, "missing_env")
        self.assertIn("GODOT_PATH", probe.warning or "")
        self.assertIn("PATH", probe.warning or "")

    def test_falls_back_to_path_candidates_when_env_unset(self) -> None:
        def fake_which(name: str) -> str | None:
            return "/usr/local/bin/godot4" if name == "godot4" else None

        probe = resolve_tool_executable(
            "godot",
            env={},
            which=fake_which,
            run=lambda *_a, **_kw: _completed("4.3.stable.official\n"),
        )
        self.assertEqual(probe.status, "ok")
        self.assertEqual(probe.path, "/usr/local/bin/godot4")
        self.assertEqual(probe.version, "4.3.stable.official")

    def test_missing_binary_returns_warning(self) -> None:
        probe = resolve_tool_executable("unity", env={}, which=lambda _n: None)
        self.assertEqual(probe.status, "missing")
        self.assertIn("UNITY_PATH", probe.warning or "")

    def test_version_timeout_or_error_warns_without_raising(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "blender"
            exe.write_text("", encoding="utf-8")

            def timeout_run(*_a: object, **_kw: object) -> subprocess.CompletedProcess[str]:
                raise subprocess.TimeoutExpired(cmd=str(exe), timeout=10)

            probe = resolve_tool_executable("blender", env={"BLENDER_PATH": str(exe)}, run=timeout_run)
            self.assertEqual(probe.status, "version_error")
            self.assertIn("limit czasu", probe.warning or "")

            probe_err = resolve_tool_executable(
                "blender",
                env={"BLENDER_PATH": str(exe)},
                run=lambda *_a, **_kw: _completed(stderr="broken", returncode=1),
            )
            self.assertEqual(probe_err.status, "version_error")
            self.assertIn("broken", probe_err.warning or "")

    def test_check_tools_report_formats_ok_and_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "blender"
            exe.write_text("", encoding="utf-8")
            lines = check_tools_report(
                {"tools": {"blender": {"run": "local"}, "godot": {"run": "cloud"}, "bogus": {"run": "ask"}}},
                env={"BLENDER_PATH": str(exe)},
                which=lambda _n: None,
                run=lambda *_a, **_kw: _completed("Blender 5.3.1\n"),
            )
            self.assertTrue(any("OSTRZEŻENIE" in line and "bogus" in line for line in lines))
            self.assertTrue(any("blender (local): Blender 5.3.1" in line for line in lines))
            self.assertTrue(any("OSTRZEŻENIE" in line and "godot" in line for line in lines))


class TestDetectIssueTools(unittest.TestCase):
    def test_detects_by_label_and_text_with_polish_inflection(self) -> None:
        self.assertEqual(detect_issue_tools("Export crate", "Run Blender headless"), ["blender"])
        self.assertEqual(detect_issue_tools("Build", "Wyrenderuj w Blenderze i odpal Godota"), ["blender", "godot"])
        self.assertEqual(detect_issue_tools("Scene", "No keyword here", labels=["tool:unity"]), ["unity"])
        self.assertEqual(detect_issue_tools("Docs", "Community update"), [])

    def test_detects_godot_locative_and_skips_out_of_scope_section(self) -> None:
        self.assertEqual(detect_issue_tools("UI", "Sprawdź scenę w Godocie"), ["godot"])
        body = (
            "## Zakres\n"
            "- Poprawka eksportu.\n"
            "## Poza zakresem\n"
            "- Unity, Blender, Godot.\n"
            "## Kryteria akceptacji\n"
            "- [ ] Działa.\n"
        )
        self.assertEqual(detect_issue_tools("Docs", body), [])

    def test_detect_issue_tools_skips_english_out_of_scope_and_ignores_code_fences(self) -> None:
        body_en = (
            "## Scope\n"
            "- Update docs.\n"
            "## Out of scope ###\n"
            "- Blender, Godot, Unity.\n"
            "## Acceptance criteria\n"
            "- [ ] Done.\n"
        )
        self.assertEqual(detect_issue_tools("Docs", body_en), [])
        body_fence = (
            "```markdown\n"
            "## Poza zakresem\n"
            "```\n"
            "- Run Blender headless.\n"
        )
        self.assertEqual(detect_issue_tools("Mesh", body_fence), ["blender"])
        body_inside_out_of_scope = (
            "## Poza zakresem\n"
            "```markdown\n"
            "## Kryteria\n"
            "```\n"
            "- Godot, Unity.\n"
            "## Kryteria\n"
            "- Plain docs.\n"
        )
        self.assertEqual(detect_issue_tools("Docs", body_inside_out_of_scope), [])


class TestResolverTools(unittest.TestCase):
    def test_resolver_exposes_tools_and_warnings_only_when_declared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".ai").mkdir()
            (ws / ".ai" / "project.profile.yaml").write_text(
                "name: g\nlanguage: pl\nbackend: none\nweb: none\nmobile: none\ncodegen: none\n"
                "tools:\n  blender: { run: local }\n  unknown: { run: ask }\n",
                encoding="utf-8",
            )
            resolved = resolve_workspace_profile(workspace_root=ws, kit_root=KIT_ROOT)
            self.assertEqual(resolved.tools, (("blender", "local"),))
            self.assertEqual(len(resolved.tool_warnings), 1)
            self.assertIn("## Narzędzia", resolved.index_markdown)
            self.assertIn("## Ostrzeżenia narzędzi", resolved.index_markdown)


if __name__ == "__main__":
    unittest.main()
