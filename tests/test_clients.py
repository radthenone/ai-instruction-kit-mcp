"""Testy parsowania ``--clients`` / ``GUIDES_CLIENTS``."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import server
from guides.clients import (
    KNOWN_CLIENTS,
    RETIRED_CLIENTS,
    _warn_retired,
    active_client_id,
    expand_clients,
    format_clients_arg,
    normalize_client_id,
    parse_clients,
    parse_codegraph_clients,
    profile_clients_arg,
)

KIT_ROOT = Path(__file__).resolve().parents[1]
# Lista z `.mcp.json` projektu sprzed wycofania klientów (#699).
LEGACY_LIST = "claude,codex,vscode,antigravity,opencode"


class TestClientsParse(unittest.TestCase):
    """Normalizacja listy klientów AI."""

    def test_default_all(self) -> None:
        """Brak wartości → all."""
        self.assertEqual(parse_clients(None), ["all"])
        self.assertEqual(parse_clients(""), ["all"])
        self.assertEqual(parse_clients("all"), ["all"])

    def test_single_client(self) -> None:
        """Pojedynczy klient."""
        self.assertEqual(parse_clients("codex"), ["codex"])

    def test_alias_agy(self) -> None:
        """Alias agy → antigravity."""
        self.assertEqual(parse_clients("agy"), ["antigravity"])
        self.assertEqual(normalize_client_id("AGY"), "antigravity")

    def test_list_stable_order(self) -> None:
        """Kolejność jak w KNOWN_CLIENTS, nie jak w wejściu."""
        self.assertEqual(
            parse_clients("antigravity,codex,claude"),
            ["claude", "codex", "antigravity"],
        )

    def test_expand_all(self) -> None:
        """all → pełna lista."""
        self.assertEqual(expand_clients(["all"]), list(KNOWN_CLIENTS))

    def test_format_flag(self) -> None:
        """Format do mcp.json."""
        self.assertEqual(format_clients_arg(["all"]), "all")
        self.assertEqual(format_clients_arg(["claude", "codex"]), "claude,codex")

    def test_unknown_raises(self) -> None:
        """Nieznany id → ValueError."""
        with self.assertRaises(ValueError):
            parse_clients("anthropic")

    def test_server_source_registers_clients(self) -> None:
        """Kod serwera rejestruje ``--clients`` i tool ``get_clients``."""
        from pathlib import Path

        src = (Path(__file__).resolve().parents[1] / "src" / "guides" / "server.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"--clients"', src)
        self.assertIn("def get_clients", src)
        self.assertIn("GUIDES_CLIENTS", src)
        self.assertIn('"--client"', src)
        self.assertIn("GUIDES_CLIENT", src)




class TestRetiredClients(unittest.TestCase):
    """Wycofani klienci (#699) są pomijani z ostrzeżeniem, nigdy błędem."""

    def setUp(self) -> None:
        _warn_retired.cache_clear()
        self.addCleanup(_warn_retired.cache_clear)

    def test_legacy_list_drops_retired_with_warning(self) -> None:
        with self.assertLogs("guides.clients", "WARNING") as logs:
            self.assertEqual(parse_clients(LEGACY_LIST), list(KNOWN_CLIENTS))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("vscode", logs.output[0])

    def test_every_retired_name_is_skipped(self) -> None:
        for name in sorted(RETIRED_CLIENTS):
            with self.subTest(name=name), self.assertLogs("guides.clients", "WARNING"):
                self.assertIsNone(active_client_id(name.upper()))

    def test_only_retired_gives_empty_list_not_all(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"):
            clients = parse_clients("cursor, kiro")
        self.assertEqual(clients, [])
        self.assertEqual(format_clients_arg(clients), "none")
        self.assertEqual(parse_clients("none"), [])

    def test_profile_values_with_retired_clients(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"):
            self.assertEqual(profile_clients_arg(["claude", "vscode"]), "claude")
            self.assertEqual(profile_clients_arg("kilo"), "none")
        self.assertEqual(profile_clients_arg(None), "all")

    def test_unknown_client_next_to_retired_still_raises(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"), self.assertRaises(ValueError):
            parse_clients("vscode,anthropic")


class TestServerStartWithRetiredClients(unittest.TestCase):
    """Serwer MCP startuje ze starą listą klientów w argumentach, env i Profilu (#699)."""

    STATE = (
        "_kit_root",
        "_workspace_root",
        "_extra_overlays",
        "_language_override",
        "_clients",
        "_client",
        "_legacy_config",
    )

    def setUp(self) -> None:
        for name in self.STATE:
            self.addCleanup(setattr, server, name, getattr(server, name))
        _warn_retired.cache_clear()
        self.addCleanup(_warn_retired.cache_clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)

    def _start(self, *args: str, env: dict[str, str] | None = None) -> None:
        """Uruchom ``server.main`` bez pętli MCP i sprawdź, że dotarł do ``mcp.run``."""
        clean = {key: value for key, value in os.environ.items() if not key.startswith("GUIDES_")}
        base = ["--workspace", str(self.workspace), "--kit-root", str(KIT_ROOT)]
        with (
            mock.patch.dict(os.environ, {**clean, **(env or {})}, clear=True),
            mock.patch.object(server, "_apply_profile_instructions"),
            mock.patch.object(server, "_register_bundle_resources"),
            mock.patch.object(server.mcp, "run") as run,
        ):
            server.main([*base, *args])
        run.assert_called_once()

    def test_legacy_clients_argument(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"):
            self._start("--clients", LEGACY_LIST, "--client", "vscode")
        self.assertEqual(server._clients, list(KNOWN_CLIENTS))
        self.assertIsNone(server._client)

    def test_only_retired_clients_argument(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"):
            self._start("--clients", "vscode,cursor")
        self.assertEqual(server._clients, [])

    def test_retired_clients_from_env(self) -> None:
        with self.assertLogs("guides.clients", "WARNING"):
            self._start(env={"GUIDES_CLIENTS": "claude,kiro", "GUIDES_CLIENT": "cursor"})
        self.assertEqual(server._clients, ["claude"])
        self.assertIsNone(server._client)

    def test_retired_clients_in_profile(self) -> None:
        from guides.resolver import resolve_workspace_profile

        profile = self.workspace / ".ai" / "project.profile.yaml"
        profile.parent.mkdir()
        for clients in (LEGACY_LIST, "cursor"):
            with self.subTest(clients=clients):
                profile.write_text(f"name: legacy\nclients: {clients}\n", encoding="utf-8")
                resolved = resolve_workspace_profile(self.workspace, kit_root=KIT_ROOT)
                self.assertNotIn("| `vscode` |", resolved.project_brief)
                self.assertNotIn("| `cursor` |", resolved.project_brief)


class TestCodegraphClientsParse(unittest.TestCase):
    """Normalizacja listy codegraph_clients z Profilu (#365)."""

    def test_empty_or_none(self) -> None:
        self.assertEqual(parse_codegraph_clients(None), set())
        self.assertEqual(parse_codegraph_clients(""), set())
        self.assertEqual(parse_codegraph_clients([]), set())

    def test_list_of_clients(self) -> None:
        self.assertEqual(
            parse_codegraph_clients(["claude", "codex"]),
            {"claude", "codex"},
        )

    def test_comma_separated_string(self) -> None:
        self.assertEqual(
            parse_codegraph_clients("claude, codex"),
            {"claude", "codex"},
        )

    def test_alias_normalization(self) -> None:
        self.assertEqual(
            parse_codegraph_clients(["copilot", "agy"]),
            {"antigravity"},
        )

    def test_all_expands_to_all_known(self) -> None:
        self.assertEqual(
            parse_codegraph_clients("all"),
            set(KNOWN_CLIENTS),
        )

    def test_invalid_client_returns_empty_set(self) -> None:
        self.assertEqual(
            parse_codegraph_clients("not-a-client"),
            set(),
        )

if __name__ == "__main__":
    unittest.main()
