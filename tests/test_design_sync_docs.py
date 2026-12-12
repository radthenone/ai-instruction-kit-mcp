"""Strona docs designu opisuje komentarze `files push/pull`, assety tylko na planszy i linię night-run (#661)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"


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


if __name__ == "__main__":
    unittest.main()
