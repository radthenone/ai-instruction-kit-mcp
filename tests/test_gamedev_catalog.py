"""Testy katalogu dostawców gamedev i sekcji ``game:`` w Profilu (#920)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import yaml

from guides import server
from guides.gamedev_catalog import (
    load_gamedev_catalog,
    parse_game,
    tool_ids_missing_from_catalog,
)
from guides.manifest import load_manifest
from guides.questions import active_questions, render_catalog
from guides.resolver import resolve_workspace_profile
from guides.tools import KNOWN_TOOLS, parse_tools

KIT_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_STARTER_IDS = {
    "godot",
    "unity",
    "web",
    "blender",
    "polyfork",
    "quaternius",
    "kaykit",
    "kenney",
    "polyhaven",
    "freesound",
    "meshy",
    "tripo",
    "agent-sprite-forge",
    "pixellab",
    "retro-diffusion",
    "scenario",
    "sculta",
    "elevenlabs",
    "suno",
    "cascadeur",
    "mixamo",
}


class TestGamedevCatalogFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = load_gamedev_catalog(KIT_ROOT)

    def test_contains_all_starter_providers_including_sculta(self) -> None:
        self.assertLessEqual(EXPECTED_STARTER_IDS, set(self.catalog.providers))

    def test_known_tools_match_catalog_engines_and_editors(self) -> None:
        self.assertEqual(tool_ids_missing_from_catalog(self.catalog), ())
        for tool_id in KNOWN_TOOLS:
            entry = self.catalog.providers[tool_id]
            self.assertIn(entry.kind, ("engine", "editor"))

    def test_every_plan_has_license_url_and_checked_date(self) -> None:
        for provider in self.catalog.providers.values():
            self.assertTrue(provider.plans, provider.id)
            for plan in provider.plans:
                self.assertTrue(plan.license.strip(), f"{provider.id}/{plan.name}")
                self.assertTrue(plan.terms_url.startswith("https://"), f"{provider.id}/{plan.name}")
                self.assertRegex(plan.checked_at, r"^\d{4}-\d{2}-\d{2}$", f"{provider.id}/{plan.name}")

    def test_every_paid_and_freemium_has_free_alternative_or_explicit_note(self) -> None:
        for provider in self.catalog.providers.values():
            if provider.cost in ("paid", "freemium"):
                if provider.free_alternative is not None:
                    alt = self.catalog.providers[provider.free_alternative]
                    self.assertEqual(alt.cost, "free", f"{provider.id} -> {alt.id}")
                else:
                    self.assertTrue(provider.free_alternative_note, provider.id)

    def test_audio_entries_have_empty_dimensions_matching_all(self) -> None:
        for audio_id in ("freesound", "elevenlabs", "suno"):
            self.assertEqual(self.catalog.providers[audio_id].dimensions, (), audio_id)
        for dim in ("2d", "2.5d", "3d"):
            matched_ids = {p.id for p in self.catalog.filter(dimension=dim)}
            self.assertIn("freesound", matched_ids)
            self.assertIn("elevenlabs", matched_ids)

    def test_new_provider_requires_only_yaml_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom_path = Path(tmp) / "gamedev-providers.yaml"
            raw = yaml.safe_load((KIT_ROOT / "catalog" / "gamedev-providers.yaml").read_text("utf-8"))
            raw["providers"].append(
                {
                    "id": "custom-synth",
                    "name": "Custom Synth",
                    "kind": "generator",
                    "produces": ["audio"],
                    "dimensions": [],
                    "cost": "paid",
                    "free_alternative": None,
                    "free_alternative_note": "Brak darmowego odpowiednika.",
                    "runtime": False,
                    "access": [{"type": "api", "env": "CUSTOM_SYNTH_KEY"}],
                    "plans": [
                        {
                            "name": "pro",
                            "paid": True,
                            "license": "Commercial",
                            "commercial": True,
                            "public_repo": False,
                            "rights_after_cancel": "unverified",
                            "terms_url": "https://example.com/terms",
                            "checked_at": "2027-01-02",
                        }
                    ],
                }
            )
            custom_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
            loaded = load_gamedev_catalog(KIT_ROOT, catalog_path=custom_path)
            self.assertIn("custom-synth", loaded.providers)
            parsed = parse_game({"game": {"generators": ["custom-synth"]}}, loaded)
            assert parsed.game is not None
            self.assertEqual(parsed.game.generators, ("custom-synth",))
            # Wybór płatnego bez free_alternative daje ostrzeżenie.
            self.assertTrue(any("custom-synth" in w and "zamiennika" in w for w in parsed.warnings))

    def test_rejects_paid_without_free_alternative_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.yaml"
            bad.write_text(
                yaml.safe_dump(
                    {
                        "providers": [
                            {
                                "id": "oops",
                                "kind": "generator",
                                "produces": ["model"],
                                "dimensions": ["3d"],
                                "cost": "paid",
                                "runtime": False,
                                "access": [{"type": "browser"}],
                                "plans": [
                                    {
                                        "name": "pro",
                                        "paid": True,
                                        "license": "Commercial",
                                        "commercial": True,
                                        "public_repo": False,
                                        "rights_after_cancel": "unverified",
                                        "terms_url": "https://example.com/terms",
                                        "checked_at": "2027-01-02",
                                    }
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "free_alternative"):
                load_gamedev_catalog(KIT_ROOT, catalog_path=bad)

    def test_yaml_syntax_error_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "broken.yaml"
            bad.write_text("providers: [unclosed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "YAML"):
                load_gamedev_catalog(KIT_ROOT, catalog_path=bad)

    def test_pixellab_public_repo_and_retro_diffusion_note(self) -> None:
        pixellab = self.catalog.providers["pixellab"]
        for plan in pixellab.plans:
            self.assertEqual(plan.terms_url, "https://www.pixellab.ai/termsofservice")
            self.assertNotIn("wg podsumowania", plan.license)
            self.assertFalse(plan.public_repo)
        self.assertFalse(self.catalog.providers["agent-sprite-forge"].plans[0].public_repo)
        for plan in self.catalog.providers["cascadeur"].plans:
            self.assertFalse(plan.public_repo)
        self.assertTrue(self.catalog.providers["retro-diffusion"].free_alternative_note)

    def test_paid_plans_without_verified_source_mark_rights_after_cancel_unverified(self) -> None:
        for provider_id in ("meshy", "elevenlabs", "suno"):
            for plan in self.catalog.providers[provider_id].plans:
                if plan.paid:
                    self.assertEqual(
                        plan.rights_after_cancel,
                        "unverified",
                        f"{provider_id}/{plan.name}",
                    )
                    self.assertIn(
                        "niezweryfikowane",
                        (plan.notes or "").lower(),
                        f"{provider_id}/{plan.name}",
                    )


class TestGameProfileParsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = load_gamedev_catalog(KIT_ROOT)

    def test_profile_without_game_behaves_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: app\nweb: react\n", encoding="utf-8"
            )
            resolved = resolve_workspace_profile(workspace, KIT_ROOT)
            self.assertIsNone(resolved.game)
            self.assertEqual(resolved.game_warnings, ())
            self.assertNotIn("## Gra", resolved.index_markdown)
            self.assertNotIn("## Ostrzeżenia gry", resolved.index_markdown)

    def test_valid_game_profile_passes_and_feeds_tools_default_ask(self) -> None:
        profile_data = {
            "name": "my-game",
            "domains": ["gamedev"],
            "game": {
                "dimension": "3d",
                "engine": "godot",
                "editors": ["blender"],
                "assets": ["kenney", "freesound", "mixamo"],
                "generators": ["sculta", "elevenlabs"],
            },
        }
        parsed = parse_game(profile_data, self.catalog)
        self.assertEqual(parsed.warnings, ())
        assert parsed.game is not None
        self.assertEqual(parsed.game.dimension, "3d")
        self.assertEqual(parsed.game.engine, "godot")
        self.assertEqual(parsed.game.editors, ("blender",))
        self.assertEqual(parsed.game.assets, ("kenney", "freesound", "mixamo"))
        self.assertEqual(parsed.game.generators, ("sculta", "elevenlabs"))
        # Brak `tools:` oznacza `ask` dla silnika/edytora z `game:` (#898).
        self.assertEqual(parse_tools(profile_data).tools, {"godot": "ask", "blender": "ask"})

    def test_unknown_ids_dimension_and_no_alternative_warn(self) -> None:
        profile_data = {
            "game": {
                "dimension": "4d",
                "engine": "unreal",
                "editors": ["maya"],
                "assets": ["meshy"],
                "generators": ["suno", "nonexistent"],
            }
        }
        parsed = parse_game(profile_data, self.catalog)
        joined = "\n".join(parsed.warnings)
        self.assertIn("4d", joined)
        self.assertIn("unreal", joined)
        self.assertIn("maya", joined)
        self.assertIn("meshy", joined)
        self.assertIn("suno", joined)
        self.assertIn("zamiennika", joined)
        self.assertIn("nonexistent", joined)

    def test_duplicate_id_and_dimension_mismatch_warn_once(self) -> None:
        profile_data = {
            "game": {
                "dimension": "2d",
                "editors": ["blender"],
                "assets": ["missing-lib", "missing-lib"],
            }
        }
        parsed = parse_game(profile_data, self.catalog)
        missing_warnings = [w for w in parsed.warnings if "missing-lib" in w]
        self.assertEqual(len(missing_warnings), 1, parsed.warnings)
        self.assertTrue(any("blender" in w and "2d" in w for w in parsed.warnings), parsed.warnings)

    def test_resolver_exposes_game_and_warnings_in_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: g\ndomains: [gamedev]\ngame:\n  dimension: 2d\n  engine: web\n"
                "  assets: [kenney, freesound]\n  generators: [suno]\n",
                encoding="utf-8",
            )
            resolved = resolve_workspace_profile(workspace, KIT_ROOT)
            assert resolved.game is not None
            self.assertEqual(resolved.game.engine, "web")
            self.assertIn("## Gra", resolved.index_markdown)
            self.assertIn("`kenney`", resolved.index_markdown)
            self.assertIn("`suno`", resolved.index_markdown)
            self.assertIn("## Ostrzeżenia gry", resolved.index_markdown)


class TestGameQuestionsAndDetection(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = load_manifest(KIT_ROOT)

    def _detect(self, question_id: str, root: Path) -> str | None:
        question = self.manifest.questions[question_id]
        for signal in question.detect:
            for path in sorted(root.glob(signal.glob)):
                if not signal.pattern or re.search(signal.pattern, path.read_text("utf-8")):
                    return signal.value
        return None

    def test_game_questions_only_active_for_gamedev(self) -> None:
        expected = {
            "game-dimension",
            "game-engine",
            "game-editors",
            "game-assets",
            "game-assets-audio",
            "game-assets-animation",
            "game-generators",
            "game-generators-audio",
            "game-generators-animation",
        }
        non_game = {q.question_id for q in active_questions(self.manifest, {})}
        game = {q.question_id for q in active_questions(self.manifest, {"domains": ("gamedev",)})}
        self.assertEqual(expected & non_game, set())
        self.assertLessEqual(expected, game)

    def test_engine_detection_godot_unity_web(self) -> None:
        for rel, content, expected in (
            ("project.godot", "[application]\n", "godot"),
            ("ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 6000.0\n", "unity"),
            ("package.json", '{"dependencies": {"phaser": "^3.80.0"}}', "web"),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(content, encoding="utf-8")
                self.assertEqual(self._detect("game-engine", root), expected)

    def test_render_catalog_lists_audio_animation_and_paid_warning(self) -> None:
        out_2d = render_catalog(self.manifest, {"domains": ("gamedev",), "game.dimension": "2d"})
        self.assertIn("`game-editors`", out_2d)
        self.assertIn("`game-assets-audio`", out_2d)
        self.assertIn("`freesound`", out_2d)
        self.assertIn("`game-generators-audio`", out_2d)
        self.assertIn("`suno`", out_2d)
        self.assertIn("płatny bez darmowego zamiennika", out_2d)
        self.assertIn("`game-assets-animation`", out_2d)
        self.assertIn("`game-generators-animation`", out_2d)
        # W 2d `quaternius` (2.5d/3d) i `blender` (2.5d/3d) są odfiltrowane, a audio zostaje.
        assets_section = out_2d.split("`game-assets`")[1].split("\n## ")[0]
        self.assertIn("`kenney`", assets_section)
        self.assertNotIn("`quaternius`", assets_section)
        self.assertNotIn("`blender`", out_2d)
        self.assertIn("brak dostawców dla wymiaru `2d`", out_2d)
        self.assertIn("Zasada kosztu: domyślnie darmowe", out_2d)
        self.assertIn("suma wyborów ze wszystkich grup", out_2d)
        self.assertIn("zapis zmienia tylko id z grup pokazanych użytkownikowi", out_2d)
        self.assertIn("odznaczone w każdej pokazanej grupie, w której występuje", out_2d)
        self.assertIn("id spoza pokazanych grup zostają w liście bez zmian", out_2d)
        self.assertIn("klucz usuwasz albo zapisujesz `[]` dopiero, gdy po scaleniu nie zostało żadne id", out_2d)
        self.assertIn("(mapa `game:`) w `.ai/project.profile.yaml`:", out_2d)
        self.assertIn("grupy bez opcji pomijasz", out_2d)
        self.assertIn("pusta grupa nie czyści listy", out_2d)
        self.assertIn("niepusta lista z Profilu jest propozycją", out_2d)
        self.assertIn("- Domyślnie: brak", out_2d)

        out_3d = render_catalog(self.manifest, {"domains": ("gamedev",), "game.dimension": "3d"})
        self.assertIn("`blender`", out_3d)
        self.assertIn("`mixamo`", out_3d)
        self.assertIn("`cascadeur`", out_3d)

    def test_provider_appearing_in_two_groups_keeps_union_rule(self) -> None:
        out = render_catalog(self.manifest, {"domains": ("gamedev",), "game.dimension": "2d"})
        # `kenney` występuje jednocześnie w `game-assets` (model/sprite/texture) i `game-assets-audio` (audio).
        assets_section = out.split("`game-assets` —")[1].split("\n## ")[0]
        audio_section = out.split("`game-assets-audio` —")[1].split("\n## ")[0]
        self.assertIn("`kenney`", assets_section)
        self.assertIn("`kenney`", audio_section)
        for section in (assets_section, audio_section):
            self.assertIn("lista to suma wyborów ze wszystkich grup", section)
            self.assertIn("zapis zmienia tylko id z grup pokazanych użytkownikowi", section)
            self.assertIn("odznaczone w każdej pokazanej grupie, w której występuje", section)
            self.assertIn("id spoza pokazanych grup zostają w liście bez zmian", section)
            self.assertIn("klucz usuwasz albo zapisujesz `[]` dopiero, gdy po scaleniu nie zostało żadne id", section)
            self.assertIn("(mapa `game:`) w `.ai/project.profile.yaml`:", section)
            self.assertIn("pusta grupa nie czyści listy", section)

    def test_render_catalog_warns_when_catalog_fails_to_load(self) -> None:
        from unittest import mock

        with mock.patch("guides.questions.load_gamedev_catalog", side_effect=ValueError("uszkodzony YAML")):
            out = render_catalog(self.manifest, {"domains": ("gamedev",)})
        self.assertIn("Nie udało się wczytać katalogu dostawców: uszkodzony YAML", out)

    def test_list_questions_shows_current_game_values(self) -> None:
        saved = (server._kit_root, server._workspace_root)
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: t\ndomains: [gamedev]\ngame:\n  dimension: 3d\n  engine: godot\n"
                "  assets: [kenney, freesound]\n",
                encoding="utf-8",
            )
            server._kit_root, server._workspace_root = KIT_ROOT, workspace
            try:
                out = server.list_questions()
            finally:
                server._kit_root, server._workspace_root = saved
        self.assertIn("- Teraz w Profilu: `godot`", out)
        self.assertIn("- Teraz w Profilu: `[kenney, freesound]`", out)


if __name__ == "__main__":
    unittest.main()
