"""Strona docs designu opisuje komentarze `files push/pull`, assety tylko na planszy i linię night-run (#661).

Strona „Synchronizacja”, nawigacja i prefiks `/kit-ai:` w przykładach komend (#662).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"
NAV_FILE = KIT_ROOT / "website" / "zensical.toml"
# Strony z przykładami komend kita: każda komenda z prefiksem klienta (`/kit-ai:…`).
PREFIXED_PAGES = ("przeglad.md", "proces.md", "synchronizacja.md")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestDesignSyncLoopDocs(unittest.TestCase):
    """Strona docs opisuje komentarze `files push/pull`, assety tylko na planszy i linię night-run."""

    def test_t3_docs_list_files_comments(self) -> None:
        text = _read(DESIGN_DOCS / "t3.md")
        self.assertIn("`@claude files push`", text)
        self.assertIn("`@claude files pull`", text)

    def test_commands_page_lists_board_only_assets(self) -> None:
        self.assertIn("Tylko na planszy", _read(DESIGN_DOCS / "komendy.md"))

    def test_commands_page_documents_design_files_push_line(self) -> None:
        self.assertIn("wymaga design-files push", _read(DESIGN_DOCS / "komendy.md"))

    def test_proces_diagram_shows_comment_trigger_loop(self) -> None:
        text = _read(DESIGN_DOCS / "proces.md")
        diagram = text[text.index("## Obie strony") : text.index("## Kroki")]
        self.assertIn("@claude files pull", diagram)


class TestDesignSyncPage(unittest.TestCase):
    """Strona „Synchronizacja” jest w nawigacji, linkuje sekcje komend i używa prefiksu kita."""

    def test_sync_page_is_in_nav(self) -> None:
        self.assertTrue((DESIGN_DOCS / "synchronizacja.md").is_file())
        self.assertIn('"design/synchronizacja.md"', _read(NAV_FILE))

    def test_sync_page_has_required_sections(self) -> None:
        text = _read(DESIGN_DOCS / "synchronizacja.md")
        for heading in (
            "# Synchronizacja",
            "## Sytuacja → komenda → gdzie",
            "## Stan DS",
            "## Czego kit nie robi",
        ):
            self.assertIn(heading, text)

    def test_sync_table_covers_required_situations(self) -> None:
        text = _read(DESIGN_DOCS / "synchronizacja.md")
        for situation in (
            "Nowy obraz w Design",
            "Nowy widok albo panel",
            "Zmiana tokenu w kodzie",
            "Zmiana tokenu w Design",
            "Przegląd",
        ):
            self.assertIn(situation, text)

    def test_sync_page_links_every_command_section(self) -> None:
        text = _read(DESIGN_DOCS / "synchronizacja.md")
        for anchor in ("design-link", "design-audit", "design-spec", "design-files", "design-sync"):
            self.assertIn(f"komendy.md#{anchor}", text)

    def test_design_pages_prefix_kit_commands(self) -> None:
        for name in PREFIXED_PAGES:
            text = _read(DESIGN_DOCS / name)
            # Wywołanie zaczyna się spacją, backtickiem albo nawiasem; ścieżka `project/design-system.json` nie.
            # `/design-sync` jest wbudowany w Claude Code, więc to jedyny dozwolony goły `/design-…`.
            self.assertIsNone(re.search(r"(?<=[\s`(])/design-(?!sync\b)", text), name)

    def test_przeglad_links_sync_page(self) -> None:
        self.assertIn("(synchronizacja.md)", _read(DESIGN_DOCS / "przeglad.md"))


if __name__ == "__main__":
    unittest.main()
