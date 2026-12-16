"""Wersja pakietu: jedyne źródło to `pyproject.toml` (#703).

`guides.__version__` bierze wartość z metadanych dystrybucji, a gdy pakiet
nie jest zainstalowany jako dystrybucja — z `pyproject.toml` w drzewie
katalogów. Bez ręcznego duplikatu wersji w `src/guides/__init__.py`.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import guides

# `guides.__init__` to metoda modułu, nie submodule — bierz moduł z sys.modules.
guides_init = sys.modules["guides"]

KIT_ROOT = Path(__file__).resolve().parents[1]


class TestPackageVersion(unittest.TestCase):
    def test_version_matches_pyproject(self) -> None:
        import tomllib

        data = tomllib.loads((KIT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(guides.__version__, data["project"]["version"])

    def test_fallback_reads_pyproject_when_distribution_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "guides-mcp"\nversion = "9.9.9"\n', encoding="utf-8"
            )
            nested = root / "src" / "guides"
            nested.mkdir(parents=True)
            with mock.patch.object(
                guides_init.metadata, "version", side_effect=guides_init.metadata.PackageNotFoundError("guides-mcp")
            ):
                self.assertEqual(guides_init._resolve_version(nested), "9.9.9")

    def test_fallback_unknown_when_no_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                guides_init.metadata, "version", side_effect=guides_init.metadata.PackageNotFoundError("guides-mcp")
            ):
                self.assertEqual(guides_init._resolve_version(Path(tmp)), "0.0.0+unknown")


if __name__ == "__main__":
    unittest.main()
