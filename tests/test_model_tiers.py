"""Model tiers agentów (#168, #515): `model-tier:` w template, `targets:` i `agents:` w Profilu."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT / "scripts"))

from model_tiers import (  # noqa: E402
    TIERS,
    ProfileError,
    apply_models,
    main,
    parse_profile,
    parse_target_chains,
    resolve_chain,
    resolve_target,
    sync_agents,
    template_tiers,
)

AGENTS_DIR = KIT_ROOT / "templates" / "shared" / "agents"
TEMPLATE = {"git-start": "light", "cleanup": "light", "create-task": "standard", "night-run": "heavy"}

FOUR_CLIENTS = """\
targets:
  claude:
    light:
      providerInstanceId: claudeAgent
      model: claude-haiku-5-5
      options: [{ id: effort, value: low }]
    standard:
      providerInstanceId: claudeAgent
      model: claude-sonnet-5-5
      options: [{ id: effort, value: medium }]
    heavy:
      providerInstanceId: claudeAgent
      model: claude-opus-5-5
    takeover:
      providerInstanceId: claudeAgent
      model: claude-haiku-5-5
      options: [{ id: effort, value: low }]
  codex:
    light:
      providerInstanceId: codex
      model: gpt-5.5-mini
      options: [{ id: reasoningEffort, value: low }]
    standard:
      providerInstanceId: codex
      model: gpt-5.5
      options: [{ id: reasoningEffort, value: medium }]
    heavy:
      providerInstanceId: codex
      model: gpt-5.5
      options: [{ id: reasoningEffort, value: high }]
    takeover:
      providerInstanceId: codex
      model: gpt-5.5-mini
  antigravity:
    light:
      providerInstanceId: antigravity
      model: gemini-3.8-flash
      options: [{ id: thought_level, value: low }]
    standard:
      providerInstanceId: antigravity
      model: gemini-3.8-flash
      options: [{ id: thought_level, value: high }]
    heavy:
      providerInstanceId: antigravity
      model: gemini-3.8-flash
    takeover:
      providerInstanceId: antigravity
      model: gemini-3.8-flash
  opencode:
    light:
      providerInstanceId: opencode
      model: opencode/deepseek-v4.1-flash-free
    standard:
      providerInstanceId: opencode
      model: opencode/deepseek-v4.1-flash-free
      options: [{ id: variant, value: high }]
    heavy:
      providerInstanceId: opencode
      model: opencode/deepseek-v4.1-flash-free
    takeover:
      providerInstanceId: opencode
      model: opencode/deepseek-v4.1-flash-free
"""


class TestTemplates(unittest.TestCase):
    def test_every_agent_template_has_valid_model_tier(self) -> None:
        tiers = template_tiers(AGENTS_DIR)
        names = {path.stem for path in AGENTS_DIR.glob("*.md")}
        self.assertEqual(set(tiers), names)
        for name, tier in tiers.items():
            with self.subTest(agent=name):
                self.assertIn(tier, TIERS)

    def test_profile_template_parses_without_active_targets(self) -> None:
        """Przykład `targets:` w szablonie Profilu jest zakomentowany — parser nie widzi go jako wpisu."""
        text = (KIT_ROOT / "templates" / "project.profile.yaml").read_text(encoding="utf-8")
        self.assertEqual(parse_profile(text), ({}, None))


class TestDefaultModelTiers(unittest.TestCase):
    """Domyślne model tiers z templates (#516, #775): `review-*` heavy poza bugbot/edge, `night-run` standard."""

    def test_sync_on_empty_profile_writes_default_tiers(self) -> None:
        """Sync na pustym Profilu: heavy dla `review-*` i `create-prompt`, standard dla tanich review (bugbot, edge) i `night-run`."""
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "project.profile.yaml"
            profile.write_text("", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                code = main(["model_tiers.py", "sync", str(profile), str(AGENTS_DIR)])
            agents = parse_profile(profile.read_text(encoding="utf-8"))[1] or {}
        self.assertEqual(code, 0)
        heavy = set(agents.get("heavy", []))
        self.assertEqual(
            heavy,
            {
                "create-prompt",
                "review-architecture",
                "review-backend",
                "review-frontend",
                "review-security",
                "review-tests",
                "review-ui",
            },
        )
        cheap = {"review-council", "review-bugbot", "review-edge"}
        self.assertLessEqual({path.stem for path in AGENTS_DIR.glob("review-*.md") if path.stem not in cheap}, heavy)
        self.assertLessEqual(cheap, set(agents.get("standard", [])))
        self.assertIn("night-run", agents.get("standard", []))


class TestSyncExternalReviewers(unittest.TestCase):
    def test_sync_keeps_external_review_skill_without_report(self) -> None:
        """Skill zewnętrzny review (#775) zostaje w `agents:` i nie trafia do raportu reloadu."""
        text, _ = sync_agents("", template_tiers(AGENTS_DIR))
        text = text.replace("  heavy: ", "  heavy: open-code-review-delegate,", 1)
        synced, report = sync_agents(text, template_tiers(AGENTS_DIR))
        self.assertEqual(report, [])
        self.assertIn("open-code-review-delegate", (parse_profile(synced)[1] or {})["heavy"])


class TestParseTargets(unittest.TestCase):
    def test_reads_four_clients_with_three_tiers_and_skips_retired_takeover(self) -> None:
        targets, _ = parse_profile(FOUR_CLIENTS)
        self.assertEqual(set(targets), {"claude", "codex", "antigravity", "opencode"})
        for client in targets:
            with self.subTest(client=client):
                self.assertEqual(set(targets[client]), {"light", "standard", "heavy"})

    def test_codex_entry_keeps_provider_model_and_options(self) -> None:
        targets, _ = parse_profile(FOUR_CLIENTS)
        self.assertEqual(
            targets["codex"]["standard"],
            {
                "providerInstanceId": "codex",
                "model": "gpt-5.5",
                "options": [{"id": "reasoningEffort", "value": "medium"}],
            },
        )

    def test_entry_without_options_has_empty_options_list(self) -> None:
        targets, _ = parse_profile(FOUR_CLIENTS)
        self.assertEqual(targets["claude"]["heavy"]["options"], [])

    def test_retired_takeover_is_skipped_not_copied(self) -> None:
        text = (
            "targets:\n  codex:\n    standard:\n      providerInstanceId: codex\n      model: gpt-5.5\n"
            "    takeover:\n      providerInstanceId: codex\n      model: gpt-5.5-mini\n"
        )
        targets, _ = parse_profile(text)
        self.assertEqual(set(targets["codex"]), {"standard"})
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    takeover:\n      providerInstanceId: claudeAgent\n")
        self.assertIn("takeover", str(ctx.exception))

    def test_quoted_option_id_and_value_are_read(self) -> None:
        targets, _ = parse_profile(
            'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n'
            '      options: [{ id: "effort", value: "low" }]\n'
            '    standard:\n      providerInstanceId: claudeAgent\n      model: m\n'
        )
        self.assertEqual(targets["claude"]["light"]["options"], [{"id": "effort", "value": "low"}])

    def test_duplicate_client_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "  codex:\n    light:\n      providerInstanceId: codex\n"
            "  claude:\n    heavy:\n      providerInstanceId: claudeAgent\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("zdublowany", str(ctx.exception))
        self.assertIn("targets.claude", str(ctx.exception))

    def test_duplicate_tier_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "    light:\n      providerInstanceId: claudeAgent\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("targets.claude.light", str(ctx.exception))

    def test_duplicate_field_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      model: claude-haiku-5-5\n      model: claude-sonnet-5-5\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("targets.claude.light.model", str(ctx.exception))

    def test_duplicate_option_id_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options: [{ id: effort, value: low }, { id: effort, value: high }]\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("effort", str(ctx.exception))

    def test_empty_quoted_provider_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    light:\n      providerInstanceId: ''\n")
        self.assertIn("providerInstanceId", str(ctx.exception))

    def test_empty_quoted_model_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: ""\n'
            )
        self.assertIn("bez modelu", str(ctx.exception))

    def test_tab_indentation_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n\tclaude:\n\t\tlight:\n\t\t\tproviderInstanceId: claudeAgent\n")
        self.assertIn("tabulator", str(ctx.exception))

    def test_two_top_level_targets_blocks_are_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "name: x\n"
            "targets:\n  codex:\n    light:\n      providerInstanceId: codex\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("targets:", str(ctx.exception))
        self.assertIn("zdublowany", str(ctx.exception))

    def test_nested_block_under_scalar_field_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "          model: claude-haiku-5-5\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("targets.claude.light.providerInstanceId", str(ctx.exception))

    def test_options_without_comma_between_items_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options: [{ id: effort, value: low } { id: variant, value: high }]\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("rozdziel przecinkiem", str(ctx.exception))

    def test_options_trailing_comma_is_accepted(self) -> None:
        targets, _ = parse_profile(
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options: [{ id: effort, value: low },]\n"
            "    standard:\n      providerInstanceId: claudeAgent\n      model: m\n"
        )
        self.assertEqual(targets["claude"]["light"]["options"], [{"id": "effort", "value": "low"}])

    def test_multiline_options_list_gets_inline_hint(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options: [\n        { id: effort, value: low }\n      ]\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("inline", str(ctx.exception))

    def test_agents_whole_value_in_quotes_is_read(self) -> None:
        _, agents = parse_profile('agents:\n  light: "git-start,cleanup"\n')
        assert agents is not None
        self.assertEqual(agents["light"], ["git-start", "cleanup"])

    def test_client_without_standard_is_valid(self) -> None:
        targets, _ = parse_profile(
            "targets:\n  claude:\n    heavy:\n      providerInstanceId: claudeAgent\n      model: claude-opus-5-5\n"
        )
        self.assertEqual(set(targets["claude"]), {"heavy"})

    def test_empty_agents_tier_is_error_but_explicit_list_is_kept(self) -> None:
        for raw in ('""', '",,,"', ""):
            with self.subTest(raw=raw), self.assertRaises(ProfileError):
                parse_profile(f"agents:\n  light: {raw}\n")
        for raw in ("[]", "[ ]"):
            with self.subTest(raw=raw):
                _, agents = parse_profile(f"agents:\n  light: {raw}\n")
                assert agents is not None
                self.assertEqual(agents["light"], [])

    def test_empty_client_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n")
        self.assertIn("targets.claude", str(ctx.exception))

    def test_options_block_list_gets_inline_hint_at_once(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options:\n        - id: effort\n          value: low\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("inline", str(ctx.exception))
        self.assertNotIn("skalarną", str(ctx.exception))

    def test_sibling_indent_mismatch_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "     model: claude-haiku-5-5\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("rodzeństwo", str(ctx.exception))

    def test_options_with_bad_tail_fails_fast(self) -> None:
        """Błędny ogon listy opcji nie może zawiesić parsera (regresja: wykładniczy backtracking)."""
        body = "{ id: effort, value: low }," * 30 + " x"
        started = time.monotonic()
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                f"targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      options: [{body}]\n"
            )
        self.assertIn("rozdziel przecinkiem", str(ctx.exception))
        self.assertLess(time.monotonic() - started, 2.0)

    def test_options_whitespace_tail_fails_fast(self) -> None:
        """Białe znaki po poprawnym wpisie, przed błędnym końcem listy, nie mogą zawiesić parsera (kwadratowy backtracking)."""
        text = "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      options: ["
        started = time.monotonic()
        with self.assertRaises(ProfileError):
            parse_profile(text + "{ id: a, value: b }" + " " * 30000 + "x]\n")
        self.assertLess(time.monotonic() - started, 2.0)

    def test_unclosed_quote_in_option_is_error(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            '      options: [{ id: effort, value: "low }]\n'
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("cytowanie", str(ctx.exception))

    def test_unclosed_quote_in_model_is_error(self) -> None:
        text = 'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "claude-haiku-5-5\n'
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("cytowanie", str(ctx.exception))

    def test_unclosed_quote_in_option_names_options_path(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            '      options: [{ id: effort, value: "low }]\n'
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("targets.claude.light.options", str(ctx.exception))

    def test_quote_inside_quoted_value_is_error(self) -> None:
        text = 'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "a"b"\n'
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("cytowanie", str(ctx.exception))

    def test_hash_inside_quoted_value_is_kept(self) -> None:
        targets, _ = parse_profile(
            'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "a #b"\n    standard:\n      providerInstanceId: claudeAgent\n      model: m\n'
        )
        self.assertEqual(targets["claude"]["light"]["model"], "a #b")

    def test_unclosed_quote_in_agents_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile('agents:\n  light: "git-start\n')
        self.assertIn("cytowanie", str(ctx.exception))

    def test_doubled_apostrophe_in_single_quoted_value_is_kept(self) -> None:
        targets, _ = parse_profile(
            "targets:\n  claude:\n    light:\n      providerInstanceId: 'Claude d''Alice'\n    standard:\n      providerInstanceId: claudeAgent\n      model: m\n"
        )
        self.assertEqual(targets["claude"]["light"]["providerInstanceId"], "Claude d'Alice")

    def test_agents_list_items_quotes_are_checked(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile('agents:\n  light: ["git-start", "cleanup]\n')
        self.assertIn("cytowanie", str(ctx.exception))

    def test_double_quoted_backslash_is_unescaped(self) -> None:
        targets, _ = parse_profile(
            'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "a\\\\"\n    standard:\n      providerInstanceId: claudeAgent\n      model: m\n'
        )
        self.assertEqual(targets["claude"]["light"]["model"], "a\\")

    def test_escaped_quote_does_not_start_comment(self) -> None:
        targets, _ = parse_profile(
            'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "a\\" # c"\n    standard:\n      providerInstanceId: claudeAgent\n      model: m\n'
        )
        self.assertEqual(targets["claude"]["light"]["model"], 'a" # c')

    def test_unclosed_double_quote_with_trailing_backslash_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "ab\\"\n'
            )
        self.assertIn("escape", str(ctx.exception))

    def test_unknown_escape_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model: "a\\tb"\n'
            )
        self.assertIn("escape", str(ctx.exception))

    def test_empty_agent_name_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile('agents:\n  light: [""]\n')
        self.assertIn("pust", str(ctx.exception))

    def test_unbalanced_brackets_in_agents_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  light: [a]]\n")
        self.assertIn("nawias", str(ctx.exception))

    def test_empty_option_id_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                'targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n'
                '      options: [{ id: "", value: low }]\n'
            )
        self.assertIn("pust", str(ctx.exception))

    def test_whole_value_quoted_agents_list_is_split(self) -> None:
        for text in (
            'agents:\n  light: "git-start,cleanup"\n',
            "agents:\n  light: git-start,cleanup\n",
            'agents:\n  light: ["git-start", "cleanup"]\n',
        ):
            with self.subTest(text=text):
                _, agents = parse_profile(text)
                self.assertEqual(agents, {"light": ["git-start", "cleanup"]})

    def test_missing_blocks_parse_as_empty(self) -> None:
        self.assertEqual(parse_profile("name: app\n"), ({}, None))

    def test_unknown_client_is_error_with_allowed_list(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  gemini:\n    light:\n      providerInstanceId: x\n")
        self.assertIn("targets.gemini", str(ctx.exception))
        self.assertIn("claude, codex, antigravity, opencode", str(ctx.exception))

    def test_unknown_tier_is_error_with_allowed_list(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    fast:\n      providerInstanceId: claudeAgent\n")
        self.assertIn("targets.claude.fast", str(ctx.exception))
        self.assertIn("Dozwolone: tiny, light, standard, heavy, ultra.", str(ctx.exception))

    def test_list_at_tier_key_indent_gets_indent_hint(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  opencode:\n    standard:\n    - providerInstanceId: x\n")
        self.assertIn("targets.opencode.standard", str(ctx.exception))
        self.assertIn("wcięta głębiej", str(ctx.exception))
        self.assertNotIn("miesza pola", str(ctx.exception))

    def test_list_under_client_key_keeps_old_message(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  opencode:\n  - providerInstanceId: x\n")
        self.assertNotIn("wcięta głębiej", str(ctx.exception))

    def test_list_indented_under_tier_key_is_accepted(self) -> None:
        parse_profile("targets:\n  opencode:\n    standard:\n      - providerInstanceId: x\n")

    def test_entry_without_provider_instance_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    light:\n      model: claude-haiku-5-5\n")
        self.assertIn("providerInstanceId", str(ctx.exception))

    def test_empty_model_is_error_not_silent(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      model:\n")
        self.assertIn("targets.claude.light.model", str(ctx.exception))
        self.assertIn("bez modelu", str(ctx.exception))

    def test_unknown_field_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(
                "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      temperature: 0.2\n"
            )
        self.assertIn("temperature", str(ctx.exception))

    def test_options_must_be_inline_list(self) -> None:
        text = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      options:\n        - { id: effort, value: low }\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_profile(text)
        self.assertIn("inline", str(ctx.exception))

    def test_empty_options_list_is_empty(self) -> None:
        targets, _ = parse_profile(
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n      options: []\n    standard:\n      providerInstanceId: claudeAgent\n      model: m\n"
        )
        self.assertEqual(targets["claude"]["light"]["options"], [])

    def test_inline_targets_block_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets: {claude: {light: haiku}}\n")
        self.assertIn("blokiem", str(ctx.exception))

    def test_tier_with_plain_value_instead_of_fields_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude:\n    light: haiku\n")
        self.assertIn("targets.claude.light", str(ctx.exception))

    def test_client_with_plain_value_instead_of_tiers_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("targets:\n  claude: haiku\n")
        self.assertIn("targets.claude", str(ctx.exception))


class TestRetiredKeys(unittest.TestCase):
    """Stare klucze `models:` i `t3.targets` są twardym błędem z instrukcją migracji (ADR-0018)."""

    def test_models_key_is_hard_error_with_migration_hint(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("models:\n  claude:\n    light: haiku\n")
        self.assertIn("models:", str(ctx.exception))
        self.assertIn("targets:", str(ctx.exception))

    def test_t3_key_is_hard_error_with_migration_hint(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("t3:\n  targets:\n    claude:\n      light: haiku\n")
        self.assertIn("t3:", str(ctx.exception))
        self.assertIn("targets:", str(ctx.exception))

    def test_sync_stops_on_models_key_and_keeps_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "project.profile.yaml"
            original = "models:\n  claude:\n    light: haiku\n"
            profile.write_text(original, encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = main(["model_tiers.py", "sync", str(profile), str(AGENTS_DIR)])
            self.assertEqual(profile.read_text(encoding="utf-8"), original)
        self.assertEqual(code, 1)
        self.assertIn("models:", err.getvalue())


class TestParseAgents(unittest.TestCase):
    def test_unknown_tier_in_agents_is_error_with_hint(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  medium: git-start\n")
        message = str(ctx.exception)
        self.assertIn("medium", message)
        self.assertIn("tiny, light, standard, heavy, ultra", message)

    def test_agent_in_two_tiers_is_error_with_hint(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  light: git-start\n  heavy: git-start\n")
        message = str(ctx.exception)
        self.assertIn("git-start", message)
        self.assertIn("light", message)
        self.assertIn("heavy", message)

    def test_block_list_in_agents_is_error_with_supported_form(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  light:\n    - cleanup\n")
        self.assertIn("po przecinku", str(ctx.exception))

    def test_two_top_level_agents_blocks_are_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  light: git-start\nx: 1\nagents:\n  light: cleanup\n")
        self.assertIn("agents:", str(ctx.exception))
        self.assertIn("zdublowany", str(ctx.exception))

    def test_duplicate_agents_tier_is_error(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            parse_profile("agents:\n  light: git-start\n  light: cleanup\n")
        self.assertIn("agents.light", str(ctx.exception))

    def test_comment_at_column_zero_inside_block_is_skipped(self) -> None:
        _, agents = parse_profile("agents:\n# moje\n  light: cleanup\nx: 1\n")
        self.assertEqual(agents, {"light": ["cleanup"]})


class TestResolveTarget(unittest.TestCase):
    TARGETS = {
        "claude": {
            "light": {
                "providerInstanceId": "claudeAgent",
                "model": "claude-haiku-5-5",
                "options": [{"id": "effort", "value": "low"}],
            }
        }
    }

    def test_ref_returns_target_object(self) -> None:
        self.assertEqual(resolve_target({"target": "claude.light"}, self.TARGETS), self.TARGETS["claude"]["light"])

    def test_ref_with_model_override_keeps_provider_and_options(self) -> None:
        resolved = resolve_target({"target": "claude.light", "model": "claude-sonnet-5-5"}, self.TARGETS)
        self.assertEqual(resolved["model"], "claude-sonnet-5-5")
        self.assertEqual(resolved["providerInstanceId"], "claudeAgent")
        self.assertEqual(resolved["options"], [{"id": "effort", "value": "low"}])

    def test_ref_with_options_override_keeps_model(self) -> None:
        resolved = resolve_target({"target": "claude.light", "options": [{"id": "effort", "value": "max"}]}, self.TARGETS)
        self.assertEqual(resolved["options"], [{"id": "effort", "value": "max"}])
        self.assertEqual(resolved["model"], "claude-haiku-5-5")

    def test_override_does_not_change_targets(self) -> None:
        resolve_target({"target": "claude.light", "model": "claude-sonnet-5-5"}, self.TARGETS)
        self.assertEqual(self.TARGETS["claude"]["light"]["model"], "claude-haiku-5-5")

    def test_full_entry_is_used_as_is(self) -> None:
        entry = {"providerInstanceId": "codex", "model": "gpt-5.5", "options": []}
        self.assertEqual(resolve_target(entry, {}), entry)

    def test_unknown_ref_is_error_naming_the_ref(self) -> None:
        with self.assertRaises(ProfileError) as ctx:
            resolve_target({"target": "claude.ultra"}, self.TARGETS)
        self.assertIn("claude.ultra", str(ctx.exception))

    def test_entry_without_ref_or_provider_is_error(self) -> None:
        with self.assertRaises(ProfileError):
            resolve_target({"model": "claude-haiku-5-5"}, self.TARGETS)


class TestTargetChains(unittest.TestCase):
    """Łańcuch zapasowy w tierze: lista wpisów, pierwszy domyślny, jawny model na początku (#729)."""

    CHAIN = (
        "targets:\n  opencode:\n    standard:\n"
        "      - providerInstanceId: opencode\n"
        "        model: nvidia/moonshotai/kimi-k3.1-pro\n"
        "        options: [{ id: variant, value: max }]\n"
        "      - providerInstanceId: opencode\n"
        "        model: nvidia/qwen/qwen4-35b-a3b\n"
    )

    def test_list_tier_keeps_every_entry_in_order(self) -> None:
        chain = parse_target_chains(self.CHAIN)["opencode"]["standard"]
        self.assertEqual(
            [(entry["model"], entry["options"]) for entry in chain],
            [
                ("nvidia/moonshotai/kimi-k3.1-pro", [{"id": "variant", "value": "max"}]),
                ("nvidia/qwen/qwen4-35b-a3b", []),
            ],
        )

    def test_single_entry_is_chain_of_one(self) -> None:
        text = "targets:\n  codex:\n    standard:\n      providerInstanceId: codex\n      model: gpt-5.5\n"
        chain = parse_target_chains(text)["codex"]["standard"]
        self.assertEqual(
            chain, [{"providerInstanceId": "codex", "model": "gpt-5.5", "options": []}]
        )

    def test_parse_profile_and_resolve_target_use_first_entry(self) -> None:
        targets, _ = parse_profile(self.CHAIN)
        self.assertEqual(
            targets["opencode"]["standard"]["model"], "nvidia/moonshotai/kimi-k3.1-pro"
        )
        resolved = resolve_target({"target": "opencode.standard"}, targets)
        self.assertEqual(resolved["model"], "nvidia/moonshotai/kimi-k3.1-pro")

    def test_resolve_chain_without_override_returns_whole_chain(self) -> None:
        chains = parse_target_chains(self.CHAIN)
        chain = resolve_chain({"target": "opencode.standard"}, chains)
        self.assertEqual(
            [entry["model"] for entry in chain],
            ["nvidia/moonshotai/kimi-k3.1-pro", "nvidia/qwen/qwen4-35b-a3b"],
        )

    def test_model_override_goes_first_and_tier_chain_is_fallback(self) -> None:
        chains = parse_target_chains(self.CHAIN)
        chain = resolve_chain(
            {"target": "opencode.standard", "model": "nvidia/other/model"}, chains
        )
        self.assertEqual(
            [(entry["providerInstanceId"], entry["model"]) for entry in chain],
            [
                ("opencode", "nvidia/other/model"),
                ("opencode", "nvidia/moonshotai/kimi-k3.1-pro"),
                ("opencode", "nvidia/qwen/qwen4-35b-a3b"),
            ],
        )

    def test_override_model_already_in_chain_is_not_repeated(self) -> None:
        chains = parse_target_chains(self.CHAIN)
        chain = resolve_chain(
            {"target": "opencode.standard", "model": "nvidia/qwen/qwen4-35b-a3b"}, chains
        )
        self.assertEqual(
            [entry["model"] for entry in chain],
            ["nvidia/qwen/qwen4-35b-a3b", "nvidia/moonshotai/kimi-k3.1-pro"],
        )

    def test_bad_entry_in_list_names_index_path(self) -> None:
        text = (
            "targets:\n  opencode:\n    standard:\n"
            "      - providerInstanceId: opencode\n        model: m1\n"
            "      - model: m2\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_target_chains(text)
        self.assertIn("targets.opencode.standard[1]", str(ctx.exception))

    def test_mixing_fields_and_list_items_is_error(self) -> None:
        text = (
            "targets:\n  opencode:\n    standard:\n      providerInstanceId: opencode\n"
            "      - providerInstanceId: opencode\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_target_chains(text)
        self.assertIn("miesza pola", str(ctx.exception))

    def test_duplicate_pair_in_list_is_error_even_if_options_differ(self) -> None:
        text = (
            "targets:\n  opencode:\n    standard:\n"
            "      - providerInstanceId: opencode\n        model: m1\n"
            "        options: [{ id: effort, value: max }]\n"
            "      - providerInstanceId: opencode\n        model: m1\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_target_chains(text)
        self.assertIn("targets.opencode.standard[1]", str(ctx.exception))

    def test_list_directly_under_client_is_error(self) -> None:
        text = "targets:\n  opencode:\n    - providerInstanceId: opencode\n"
        with self.assertRaises(ProfileError):
            parse_target_chains(text)

    def test_inline_flow_entry_is_error_with_block_hint(self) -> None:
        """Wpis `- { … }` (forma z body #794) daje jasny błąd z formą blokową, nie „nieznane pole `{ …`”."""
        text = (
            "targets:\n  opencode:\n    standard:\n"
            "      - { providerInstanceId: opencode, model: m1 }\n"
        )
        with self.assertRaises(ProfileError) as ctx:
            parse_target_chains(text)
        self.assertIn("targets.opencode.standard[0]", str(ctx.exception))
        self.assertIn("- providerInstanceId:", str(ctx.exception))


class TestKitProfileOpencodeChains(unittest.TestCase):
    """Profil kita: listy `targets.opencode.*` z darmowych modeli oznaczonych gwiazdką (#794)."""

    def setUp(self) -> None:
        text = (KIT_ROOT / ".ai" / "project.profile.yaml").read_text(encoding="utf-8")
        self.chains = parse_target_chains(text)["opencode"]

    def test_every_tier_has_fallback(self) -> None:
        for tier in self.chains:
            with self.subTest(tier=tier):
                self.assertGreater(len(self.chains[tier]), 1)
                self.assertEqual({e["providerInstanceId"] for e in self.chains[tier]}, {"opencode"})

    def test_chain_heads(self) -> None:
        heads = {tier: self.chains[tier][0]["model"] for tier in self.chains}
        self.assertEqual(
            heads,
            {
                "light": "opencode/hy4-flash-free",
                "standard": "opencode/deepseek-v4.1-flash-free",
                "heavy": "nvidia/moonshotai/kimi-k3.1-pro",
            },
        )

    def test_variant_only_on_deepseek_flash(self) -> None:
        for tier in self.chains:
            for entry in self.chains[tier]:
                with self.subTest(tier=tier, model=entry["model"]):
                    expected = (
                        [{"id": "variant", "value": "high"}]
                        if entry["model"] == "opencode/deepseek-v4.1-flash-free"
                        else []
                    )
                    self.assertEqual(entry["options"], expected)


class TestChainTemplatesAndDocs(unittest.TestCase):
    """Szablony i strony kita opisują łańcuch zapasowy zgodnie z parserem (#729)."""

    DOCS = KIT_ROOT / "website" / "docs"

    def test_issue_run_template_names_fallback_and_report_model(self) -> None:
        text = " ".join((AGENTS_DIR / "issue-run.md").read_text(encoding="utf-8").split())
        self.assertIn("--role fallback", text)
        self.assertIn("model, który faktycznie pracował", text)

    def test_command_pages_have_examples_section(self) -> None:
        for page in (
            "komendy/issue-run.md",
            "komendy/wave-run.md",
            "komendy/praca-nocna-i-headless.md",
        ):
            with self.subTest(page=page):
                text = (self.DOCS / page).read_text(encoding="utf-8")
                self.assertRegex(text, r"(?m)^## Przykłady$")

    def test_profile_docs_show_list_form_of_tier(self) -> None:
        for page in ("konfiguracja/modele-agentow.md", "konfiguracja/profil.md"):
            with self.subTest(page=page):
                text = (self.DOCS / page).read_text(encoding="utf-8")
                self.assertIn("- providerInstanceId:", text)


class TestOptionalTiers(unittest.TestCase):
    """Tiery `tiny` i `ultra` (#814): własny wpis albo zapas `light` / `heavy`."""

    AGENTS = "agents:\n  tiny: git-start\n  ultra: review-security\n"

    def _applied(self, tiers: list[str]) -> dict[str, str]:
        targets = "targets:\n  claude:\n" + "".join(
            f"    {tier}:\n      providerInstanceId: claudeAgent\n      model: m-{tier}\n"
            f"      options: [{{ id: effort, value: e-{tier} }}]\n"
            for tier in tiers
        )
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("git-start", "review-security"):
                (Path(tmp) / f"{name}.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
            apply_models("claude", self.AGENTS + targets, Path(tmp))
            chains = parse_target_chains(targets)
            for ref, tier in (("tiny", "light"), ("ultra", "heavy")):
                expected = f"m-{ref if ref in tiers else tier}"
                self.assertEqual(resolve_chain({"target": f"claude.{ref}"}, chains)[0]["model"], expected)
            return {path.stem: path.read_text(encoding="utf-8") for path in Path(tmp).glob("*.md")}

    def test_three_tier_profile_falls_back_to_neighbours(self) -> None:
        files = self._applied(["light", "standard", "heavy"])
        self.assertIn("model: m-light\neffort: e-light\n", files["git-start"])
        self.assertIn("model: m-heavy\neffort: e-heavy\n", files["review-security"])

    def test_five_tier_profile_uses_own_entries(self) -> None:
        files = self._applied(list(TIERS))
        self.assertIn("model: m-tiny\neffort: e-tiny\n", files["git-start"])
        self.assertIn("model: m-ultra\neffort: e-ultra\n", files["review-security"])


class TestApplyModels(unittest.TestCase):
    def _agent(self, root: Path, name: str) -> Path:
        path = root / f"{name}.md"
        path.write_text(f"---\nname: {name}\ndescription: d\n---\n\nbody\n", encoding="utf-8")
        return path

    def test_claude_apply_writes_model_and_effort_for_mapped_tier(self) -> None:
        profile = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      model: claude-haiku-5-5\n      options: [{ id: effort, value: low }]\n"
            "    standard:\n      providerInstanceId: claudeAgent\n      model: claude-haiku-5-5\n"
            "agents:\n  light: git-start\n  heavy: night-run\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            start, night = self._agent(root, "git-start"), self._agent(root, "night-run")
            before = night.read_text(encoding="utf-8")
            apply_models("claude", profile, root)
            self.assertEqual(
                start.read_text(encoding="utf-8"),
                "---\nname: git-start\ndescription: d\nmodel: claude-haiku-5-5\neffort: low\n---\n\nbody\n",
            )
            self.assertEqual(night.read_text(encoding="utf-8"), before)

    def test_claude_plugin_apply_touches_only_forked_skills(self) -> None:
        profile = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      model: claude-haiku-5-5\n      options: [{ id: effort, value: low }]\n"
            "    standard:\n      providerInstanceId: claudeAgent\n      model: claude-haiku-5-5\n"
            "agents:\n  light: git-start,pr-stats\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            skills = {name: Path(tmp) / "skills" / name / "SKILL.md" for name in ("git-start", "pr-stats")}
            for name, path in skills.items():
                path.parent.mkdir(parents=True)
                fork = "context: fork\n" if name == "pr-stats" else ""
                path.write_text(f"---\nname: {name}\n{fork}---\n\ncontext: fork\n", encoding="utf-8")
            apply_models("claude", profile, Path(tmp))
            frontmatter = skills["pr-stats"].read_text(encoding="utf-8").split("---")[1]
            self.assertIn("\nmodel: claude-haiku-5-5\neffort: low\n", frontmatter)
            self.assertNotIn("model:", skills["git-start"].read_text(encoding="utf-8"))

    def test_claude_apply_without_effort_option_writes_only_model(self) -> None:
        profile = (
            "targets:\n  claude:\n    light:\n      providerInstanceId: claudeAgent\n"
            "      model: claude-haiku-5-5\n"
            "    standard:\n      providerInstanceId: claudeAgent\n      model: claude-haiku-5-5\n"
            "agents:\n  light: git-start\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            start = self._agent(Path(tmp), "git-start")
            apply_models("claude", profile, Path(tmp))
            self.assertEqual(
                start.read_text(encoding="utf-8"),
                "---\nname: git-start\ndescription: d\nmodel: claude-haiku-5-5\n---\n\nbody\n",
            )

    def test_opencode_apply_writes_plain_model_without_variant(self) -> None:
        """OpenCode: `model:` z `targets.opencode`, bez sufiksu, gdy nie ma opcji `variant` (ADR-0018)."""
        profile = (
            "targets:\n  opencode:\n    light:\n      providerInstanceId: opencode\n"
            "      model: anthropic/claude-haiku-5-5\n"
            "    standard:\n      providerInstanceId: opencode\n      model: anthropic/claude-haiku-5-5\n"
            "agents:\n  light: git-start\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            start = self._agent(Path(tmp), "git-start")
            apply_models("opencode", profile, Path(tmp))
            self.assertEqual(
                start.read_text(encoding="utf-8"),
                "---\nname: git-start\ndescription: d\nmodel: anthropic/claude-haiku-5-5\n---\n\nbody\n",
            )

    def test_opencode_variant_becomes_model_suffix(self) -> None:
        """OpenCode bierze wariant jako sufiks nazwy modelu: `model: provider/model#variant`."""
        profile = (
            "targets:\n  opencode:\n    light:\n      providerInstanceId: opencode\n"
            "      model: opencode/glm-5.3-flash-free\n"
            "      options: [{ id: variant, value: high }]\n"
            "    standard:\n      providerInstanceId: opencode\n      model: opencode/glm-5.3-flash-free\n"
            "agents:\n  light: git-start\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            start = self._agent(Path(tmp), "git-start")
            apply_models("opencode", profile, Path(tmp))
            self.assertEqual(
                start.read_text(encoding="utf-8"),
                "---\nname: git-start\ndescription: d\nmodel: opencode/glm-5.3-flash-free#high\n---\n\nbody\n",
            )


if __name__ == "__main__":
    unittest.main()
