"""
`.claude/settings.json` należy do użytkownika — trzyma jego `permissions`, `env`
i własne hooki. Kit dokłada tam tylko swoje wpisy guardraili i tylko je zabiera.

Te testy pilnują obu stron kontraktu: instalacja niczego cudzego nie gubi, a prune
zostawia plik dokładnie w stanie sprzed instalacji.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from claude_settings import build_ponytail_matcher  # noqa: E402

SCRIPT = ROOT / "scripts" / "claude_settings.py"
TEMPLATE = ROOT / "templates" / "claude" / "settings.json"

USER_SETTINGS = {
    "permissions": {"allow": ["Read", "Grep"]},
    "env": {"MOJA_ZMIENNA": "1"},
    "hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": "moj-wlasny-skrypt.sh"}]}],
        "PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "moj-lint.sh"}]}
        ],
    },
}


def run(*args: str) -> None:
    """
    Uruchom `claude_settings.py` i podnieś wyjątek, gdy zwróci błąd.

    Args:
        *args: Argumenty skryptu (tryb, ścieżki).
    """
    subprocess.run([sys.executable, str(SCRIPT), *args], check=True, capture_output=True)


class ClaudeSettingsMergeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.target = Path(self._tmp.name) / "settings.json"

    def write_user_settings(self) -> None:
        self.target.write_text(json.dumps(USER_SETTINGS, indent=2), encoding="utf-8")

    def load(self) -> dict:
        return json.loads(self.target.read_text(encoding="utf-8"))

    def test_install_on_missing_file_creates_it(self) -> None:
        run("install", str(self.target), str(TEMPLATE))
        hooks = self.load()["hooks"]
        commands = [h["command"] for event in hooks.values() for e in event for h in e["hooks"]]
        for name in (
            "git-guard.mjs",
            "bash-guard.mjs",
            "sensitive-files-guard.mjs",
            "linters-guard.mjs",
            "rtk-check.mjs",
            "subagent-remote-guard.mjs",
            "read-range-guard.mjs",
        ):
            self.assertTrue(any(name in c for c in commands), name)
        self.assertIn("PostToolUse", hooks)
        self.assertIn("SessionStart", hooks)

    def test_install_prunes_guards_v1_entries(self) -> None:
        """Workspace bootstrapowany przed Guards v2 ma stare wpisy — reinstalacja je zabiera."""
        legacy = {
            "hooks": {
                "PreToolUse": [
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": "node invoke-hook.js gate-destructive.sh"}]},
                    {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "node gate-file-writes.mjs"}]},
                ]
            }
        }
        self.target.write_text(json.dumps(legacy), encoding="utf-8")
        run("install", str(self.target), str(TEMPLATE))
        commands = [h["command"] for event in self.load()["hooks"].values() for e in event for h in e["hooks"]]
        self.assertFalse(any("gate-" in c for c in commands), commands)

    def test_install_preserves_unrelated_user_config(self) -> None:
        self.write_user_settings()
        run("install", str(self.target), str(TEMPLATE))
        data = self.load()

        self.assertEqual(data["permissions"], USER_SETTINGS["permissions"])
        # Kit dokłada tylko MCP_TIMEOUT obok zmiennych użytkownika (matcher ponytaila
        # idzie do settings.local.json, poza gitem — #316).
        self.assertEqual(data["env"], {**USER_SETTINGS["env"], "MCP_TIMEOUT": "90000"})
        # Kit doklada swoj SessionStart (rtk-check) obok wpisu uzytkownika, nie zamiast.
        self.assertEqual(data["hooks"]["SessionStart"][0], USER_SETTINGS["hooks"]["SessionStart"][0])
        self.assertTrue(any("rtk-check.mjs" in h["command"] for e in data["hooks"]["SessionStart"] for h in e["hooks"]))

        user_commands = [
            h["command"] for e in data["hooks"]["PreToolUse"] for h in e["hooks"]
        ]
        self.assertIn("moj-lint.sh", user_commands)

    def test_reinstall_does_not_duplicate_kit_entries(self) -> None:
        self.write_user_settings()
        run("install", str(self.target), str(TEMPLATE))
        first = self.load()["hooks"]["PreToolUse"]
        run("install", str(self.target), str(TEMPLATE))
        second = self.load()["hooks"]["PreToolUse"]
        self.assertEqual(len(first), len(second))

    def test_prune_restores_original_user_settings(self) -> None:
        self.write_user_settings()
        before = self.load()
        run("install", str(self.target), str(TEMPLATE))
        run("prune", str(self.target))
        self.assertEqual(self.load(), before)

    def test_prune_removes_file_when_only_kit_entries_remain(self) -> None:
        run("install", str(self.target), str(TEMPLATE))
        self.assertTrue(self.target.is_file())
        run("prune", str(self.target))
        self.assertFalse(self.target.exists())

    def test_install_enables_superpowers_marketplace(self) -> None:
        """Claude Code sam proponuje Superpowers przy otwarciu repo (#122)."""
        run("install", str(self.target), str(TEMPLATE))
        data = self.load()
        self.assertEqual(
            data["extraKnownMarketplaces"]["superpowers-marketplace"]["source"]["repo"],
            "obra/superpowers-marketplace",
        )
        self.assertIs(data["enabledPlugins"]["superpowers@superpowers-marketplace"], True)

    def test_plugin_keys_keep_user_entries_and_do_not_duplicate(self) -> None:
        user = {
            "enabledPlugins": {"moj@moj-market": True, "superpowers@superpowers-marketplace": False},
            "extraKnownMarketplaces": {"moj-market": {"source": {"source": "github", "repo": "ja/moj"}}},
        }
        self.target.write_text(json.dumps(user), encoding="utf-8")
        run("install", str(self.target), str(TEMPLATE))
        run("install", str(self.target), str(TEMPLATE))
        data = self.load()
        # Wyłączony przez użytkownika plugin zostaje wyłączony.
        self.assertIs(data["enabledPlugins"]["superpowers@superpowers-marketplace"], False)
        self.assertIs(data["enabledPlugins"]["moj@moj-market"], True)
        self.assertEqual(
            set(data["extraKnownMarketplaces"]), {"moj-market", "superpowers-marketplace"}
        )
        run("prune", str(self.target))
        self.assertEqual(self.load(), user)

    def test_install_sets_mcp_startup_timeout(self) -> None:
        """Zimny cache uvx buduje guides-mcp dłużej niż domyślne 30 s startu MCP (#133)."""
        run("install", str(self.target), str(TEMPLATE))
        self.assertEqual(self.load()["env"]["MCP_TIMEOUT"], "90000")
        user = {"env": {"MCP_TIMEOUT": "120000", "FOO": "1"}}
        self.target.write_text(json.dumps(user), encoding="utf-8")
        run("install", str(self.target), str(TEMPLATE))
        self.assertEqual(self.load()["env"]["MCP_TIMEOUT"], "120000")
        self.assertEqual(self.load()["env"]["FOO"], "1")
        run("prune", str(self.target))
        self.assertEqual(self.load(), user)

    def test_install_does_not_write_ponytail_matcher_to_tracked_settings(self) -> None:
        """Matcher ponytaila nie trafia do `.claude/settings.json` w gicie (#316)."""
        run("install", str(self.target), str(TEMPLATE))
        self.assertNotIn("PONYTAIL_SUBAGENT_MATCHER", self.load()["env"])

    def test_install_and_prune_drop_kit_matcher_but_keep_manual_one(self) -> None:
        """Stara wartość kita w settings.json znika przy reload i prune, ręczna zostaje (#316)."""
        kit_value = {"env": {"PONYTAIL_SUBAGENT_MATCHER": build_ponytail_matcher(), "INNA": "2"}}
        stale = {"env": {"PONYTAIL_SUBAGENT_MATCHER": "^(?!(?:git-commit|git-end)$).*", "INNA": "2"}}
        for legacy in (kit_value, stale):
            self.target.write_text(json.dumps(legacy), encoding="utf-8")
            run("install", str(self.target), str(TEMPLATE))
            self.assertNotIn("PONYTAIL_SUBAGENT_MATCHER", self.load()["env"])
            self.assertEqual(self.load()["env"]["INNA"], "2")
            self.target.write_text(json.dumps(legacy), encoding="utf-8")
            run("prune", str(self.target))
            self.assertEqual(self.load(), {"env": {"INNA": "2"}})

        user = {"env": {"PONYTAIL_SUBAGENT_MATCHER": "^custom-agent$", "INNA": "2"}}
        self.target.write_text(json.dumps(user), encoding="utf-8")
        run("install", str(self.target), str(TEMPLATE))
        self.assertEqual(self.load()["env"]["PONYTAIL_SUBAGENT_MATCHER"], "^custom-agent$")
        run("prune", str(self.target))
        self.assertEqual(self.load(), user)

    def test_unreadable_settings_do_not_abort_install(self) -> None:
        # Uszkodzony JSON nie może wywalić bootstrapu — kit zaczyna od pustego stanu.
        self.target.write_text("{ to nie jest json", encoding="utf-8")
        run("install", str(self.target), str(TEMPLATE))
        self.assertIn("PreToolUse", self.load()["hooks"])


if __name__ == "__main__":
    unittest.main()
