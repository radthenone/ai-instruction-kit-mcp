"""Smoke testy CLI / zależności MCP (linia mcp 2.x, MCPServer)."""

from __future__ import annotations

import importlib.metadata
import unittest
from pathlib import Path

from guides.manifest import find_kit_root, load_manifest


class TestMcpCompat(unittest.TestCase):
    """Kompatybilność z linią MCP Python SDK 2.x (MCPServer)."""

    def test_mcp_major_is_two(self) -> None:
        """Zainstalowany mcp musi być 2.x — guides.server używa MCPServer."""
        version = importlib.metadata.version("mcp")
        major = int(version.split(".", maxsplit=1)[0])
        self.assertEqual(major, 2, msg=f"Oczekiwano mcp 2.x, jest {version}")

    def test_mcpserver_import(self) -> None:
        """Import ścieżki używanej przez guides.server."""
        from mcp.server.mcpserver import MCPServer

        self.assertTrue(callable(MCPServer))


class TestWorkspaceDiscovery(unittest.TestCase):
    """Wykrywanie kit root i profilu workspace'u."""

    def test_find_kit_root_has_manifest(self) -> None:
        """Kit root zawiera manifest.yaml z sekcjami tiers i bundles."""
        root = find_kit_root(Path(__file__))
        manifest = load_manifest(root)
        self.assertIn("backend", manifest.mappings.tiers)
        self.assertIn("backend", manifest.bundles)


if __name__ == "__main__":
    unittest.main()
