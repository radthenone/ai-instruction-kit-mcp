"""Ścieżki projektu z `paths:` Profilu i migracja `## Ścieżki` z overlayu (#777)."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import server
from guides.bugbot_md import main as render_main
from guides.project_paths import (
    effective_paths,
    main as migrate_main,
    migrate_overlay_paths,
    parse_paths,
    profile_path_entries,
    profile_paths,
)

KIT_ROOT = Path(__file__).resolve().parents[1]
KIT_TEMPLATE = KIT_ROOT / "templates" / "cursor" / "BUGBOT.md"

PROFILE = "name: app  # nazwa\nbackend: django\nweb: react\nmobile: none\n"
OVERLAY = """\
# Overlay

base: dev

## Ścieżki

- backend: `api/` — kod API
- web: `apps/web/`
- codegen-output: `packages/api/gen/`

## Komendy

- lint: `task lint`
"""


class TestParsePaths(unittest.TestCase):
    def test_keys_are_lowercased_and_alias_is_expanded(self) -> None:
        self.assertEqual(
            parse_paths({"Taskfile": "Taskfile.yml", "codegen-output": " gen/ "}),
            {"taskfile": "Taskfile.yml", "codegen-output": "gen/", "api-generated": "gen/"},
        )

    def test_invalid_values_name_the_key(self) -> None:
        for raw, needle in (
            ("backend/", "`paths`"),
            (["backend/"], "`paths`"),
            ({"web": ""}, "`paths.web`"),
            ({"web": None}, "`paths.web`"),
            ({"web": ["a"]}, "`paths.web`"),
            ({"web": "a\nb"}, "`paths.web`"),
            ({1: "a/"}, "`1`"),
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, needle):
                parse_paths(raw)

    def test_profile_without_paths_is_empty(self) -> None:
        self.assertEqual(profile_paths(PROFILE), {})
        self.assertEqual(profile_paths(PROFILE + "paths:\n"), {})

    def test_entries_carry_line_numbers(self) -> None:
        text = PROFILE + "paths:\n  # kod\n  backend: api/\n"

        self.assertEqual(profile_path_entries(text), [(7, "backend", "api/")])

    def test_entries_merged_by_yaml_anchor_do_not_crash(self) -> None:
        nested = "base: &b\n  web: w/\npaths:\n  <<: *b\n  backend: a/\n"
        root = "base: &b\n  paths:\n    web: w/\n<<: *b\n"

        self.assertEqual(
            sorted(profile_path_entries(nested)), [(3, "web", "w/"), (5, "backend", "a/")]
        )
        self.assertEqual(profile_path_entries(root), [(1, "web", "w/")])

    def test_profile_wins_over_legacy_overlay(self) -> None:
        paths = effective_paths(PROFILE + "paths:\n  backend: server/\n", OVERLAY)

        self.assertEqual(paths["backend"], "server/")
        self.assertEqual(paths["web"], "apps/web/")


class TestMigration(unittest.TestCase):
    def test_section_moves_to_profile(self) -> None:
        result = migrate_overlay_paths(PROFILE, OVERLAY)

        self.assertTrue(result.profile.startswith(PROFILE))
        self.assertIn("  backend: api/  # kod API\n", result.profile)
        self.assertEqual(profile_paths(result.profile), effective_paths(PROFILE, OVERLAY))
        self.assertNotIn("## Ścieżki", result.overlay)
        self.assertIn("base: dev\n", result.overlay)
        self.assertIn("## Komendy\n\n- lint: `task lint`\n", result.overlay)
        self.assertEqual(result.kept, [])

    def test_second_run_changes_nothing(self) -> None:
        first = migrate_overlay_paths(PROFILE, OVERLAY)
        second = migrate_overlay_paths(first.profile, first.overlay)

        self.assertEqual((second.profile, second.overlay), (first.profile, first.overlay))
        self.assertEqual((second.moved, second.kept), ([], []))

    def test_crlf_is_preserved(self) -> None:
        result = migrate_overlay_paths(PROFILE.replace("\n", "\r\n"), OVERLAY.replace("\n", "\r\n"))

        for text in (result.profile, result.overlay):
            self.assertEqual(text.count("\n"), text.count("\r\n"))
        self.assertEqual(profile_paths(result.profile)["backend"], "api/")

    def test_existing_block_is_extended_and_conflict_stays(self) -> None:
        profile = "paths:\n  backend: server/\n\nweb: react\n"

        result = migrate_overlay_paths(profile, OVERLAY)

        paths = profile_paths(result.profile)
        self.assertEqual((paths["backend"], paths["web"]), ("server/", "apps/web/"))
        self.assertEqual(result.kept, ["backend"])
        self.assertIn("## Ścieżki\n", result.overlay)
        self.assertIn("- backend: `api/` — kod API\n", result.overlay)
        self.assertNotIn("- web:", result.overlay)

    def test_flow_style_block_leaves_both_files(self) -> None:
        profile = "paths: {backend: api/}\n"

        result = migrate_overlay_paths(profile, OVERLAY)

        self.assertEqual((result.profile, result.overlay), (profile, OVERLAY))
        self.assertIn("web", result.kept)

    def test_user_prose_survives_and_template_text_goes(self) -> None:
        overlay = (
            "## Ścieżki\n\n"
            "Katalog kodu każdego Tieru — moduły Stacków odwołują się do tych kluczy zamiast zakładać\n"
            "\n- backend: `api/`\n\nWspólne typy leżą w dwóch miejscach.\n"
        )

        result = migrate_overlay_paths(PROFILE, overlay)

        self.assertIn("Wspólne typy leżą w dwóch miejscach.", result.overlay)
        self.assertNotIn("Katalog kodu każdego Tieru", result.overlay)
        self.assertNotIn("## Ścieżki", result.overlay)

    def test_value_needing_quotes_round_trips(self) -> None:
        result = migrate_overlay_paths(PROFILE, "## Ścieżki\n\n- web: `**/web`\n- ui: `yes`\n")

        self.assertEqual(profile_paths(result.profile), {"web": "**/web", "ui": "yes"})

    def test_empty_block_with_quoted_key_or_bom_is_filled(self) -> None:
        for profile in ('name: x\n"paths":\nbackend: none\n', "\ufeffpaths:\nbackend: none\n"):
            with self.subTest(profile=profile):
                result = migrate_overlay_paths(profile, OVERLAY)

                self.assertEqual(profile_paths(result.profile)["backend"], "api/")
                self.assertEqual(result.kept, [])

    def test_entries_that_are_not_clear_paths_stay_in_overlay(self) -> None:
        overlay = (
            "## Ścieżki\n\n- backend: `api/`\n- testy: `uv run pytest`\n- Uwaga: x\n\n"
            "```md\n- web: `przyklad/`\n```\n\n<!--\n- ui: `stare/`\n-->\n"
        )

        result = migrate_overlay_paths(PROFILE, overlay)

        self.assertEqual(profile_paths(result.profile), {"backend": "api/"})
        self.assertEqual(result.kept, ["testy", "uwaga", "web", "ui"])
        self.assertEqual(result.overlay, overlay.replace("- backend: `api/`\n", ""))

    def test_explicit_key_beats_alias_across_migration(self) -> None:
        overlay = "## Ścieżki\n\n- codegen-output: `gen/`\n- api-generated: web/my api/ — opis\n"

        result = migrate_overlay_paths(PROFILE, overlay)

        self.assertEqual(effective_paths(PROFILE, overlay)["api-generated"], "web/my api/")
        self.assertEqual(
            effective_paths(result.profile, result.overlay), effective_paths(PROFILE, overlay)
        )


class TestScripts(unittest.TestCase):
    def _render(self, workspace: Path) -> str:
        """
        Wyrenderuj `BUGBOT.md` z plików projektu tak jak reload.

        Args:
            workspace: Katalog projektu z `.ai/`.

        Returns:
            str: Treść `BUGBOT.md`.
        """
        dest = workspace / "BUGBOT.md"
        env = {
            "SRC": str(KIT_TEMPLATE),
            "DEST": str(dest),
            "TIERS": "backend client",
            "PROFILE": str(workspace / ".ai" / "project.profile.yaml"),
            "OVERLAY": str(workspace / ".ai" / "project.md"),
        }
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(render_main(), 0)
        return dest.read_text(encoding="utf-8")

    def test_bugbot_is_identical_before_and_after_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            profile = workspace / ".ai" / "project.profile.yaml"
            overlay = workspace / ".ai" / "project.md"
            profile.write_text(PROFILE, encoding="utf-8")
            overlay.write_text(OVERLAY, encoding="utf-8")
            before = self._render(workspace)
            (workspace / "BUGBOT.md").unlink()

            out = io.StringIO()
            env = {"PROFILE": str(profile), "OVERLAY": str(overlay)}
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                self.assertEqual(migrate_main(), 0)

            self.assertIn("przeniesione do `paths:`", out.getvalue())
            self.assertNotIn("## Ścieżki", overlay.read_text(encoding="utf-8"))
            after = self._render(workspace)
            self.assertEqual(after, before)
            self.assertIn("`api/`", after)
            self.assertIn("`packages/api/gen/`", after)

    def test_invalid_paths_stop_migration_without_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile, overlay = Path(tmp) / "p.yaml", Path(tmp) / "o.md"
            profile.write_text("paths: api/\n", encoding="utf-8")
            overlay.write_text(OVERLAY, encoding="utf-8")
            err = io.StringIO()
            env = {"PROFILE": str(profile), "OVERLAY": str(overlay)}

            with mock.patch.dict(os.environ, env), contextlib.redirect_stderr(err):
                self.assertEqual(migrate_main(), 1)

            self.assertIn("`paths`", err.getvalue())
            self.assertEqual(overlay.read_text(encoding="utf-8"), OVERLAY)


class TestWithoutYaml(unittest.TestCase):
    def test_profile_paths_stop_migration_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile, overlay = Path(tmp) / "p.yaml", Path(tmp) / "o.md"
            overlay.write_text(OVERLAY, encoding="utf-8")
            env = {"PROFILE": str(profile), "OVERLAY": str(overlay)}
            for text, code in (("paths:\n  web: w/\n", 1), (PROFILE, 0)):
                profile.write_text(text, encoding="utf-8")
                with (
                    self.subTest(code=code),
                    mock.patch.dict(os.environ, env),
                    mock.patch.dict("sys.modules", {"yaml": None}),
                    contextlib.redirect_stderr(io.StringIO()),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(migrate_main(), code)
                self.assertEqual(overlay.read_text(encoding="utf-8"), OVERLAY)


class TestMcp(unittest.TestCase):
    def test_brief_and_named_bundle_list_profile_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                PROFILE + "paths:\n  backend: api/\n", encoding="utf-8"
            )
            with (
                mock.patch.object(server, "_kit_root", KIT_ROOT),
                mock.patch.object(server, "_workspace_root", workspace),
                mock.patch.object(server, "_language_override", None),
            ):
                brief = server._get_resolved().project_brief
                bundle = server.get_bundle("backend")

        line = "**Ścieżki (`paths:` w Profilu):** backend=`api/`"
        self.assertIn(line, brief)
        self.assertIn(line, bundle)


if __name__ == "__main__":
    unittest.main()
