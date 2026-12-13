"""Samouczek na stronie kita: pozycja w nawigacji zaraz po „Start”, strony i zasady pisania (#675).

Każda strona w `website/docs/samouczek/` ma etykiety kroku, a każda komenda `/kit-ai:…` linkuje do opisu komend.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
DOCS = KIT_ROOT / "website" / "docs"
TUTORIAL_DIR = DOCS / "samouczek"
HOME_PAGE = DOCS / "index.md"
NAV_FILE = KIT_ROOT / "website" / "zensical.toml"
RULE_LABELS = ("Dlaczego tak", "Czemu nie inaczej", "Co zapamiętać")
COMMAND_RE = re.compile(r"/kit-ai:[a-z][a-z0-9-]*")
# Link markdown do opisu komend: `komendy/…` albo `design/komendy.md`.
KOMENDY_LINK_RE = re.compile(r"\]\([^)]*(?:komendy/|design/komendy\.md)[^)]*\)")
# Komendy kita bez przedrostka klienta. Wbudowany `/design-sync` jest wyjątkiem.
UNPREFIXED_KIT_RE = re.compile(
    r"(?<=[\s`(])/(?:kit-project-|design-(?!sync\b)|night-run\b|git-|review-|create-"
    r"|teacher-|subagent-|headless\b|issue-stats\b|pr-stats\b|cleanup\b)"
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tutorial_pages() -> list[Path]:
    return sorted(TUTORIAL_DIR.glob("*.md"))


class TestTutorialNav(unittest.TestCase):
    """Sekcja „Samouczek” w nawigacji stoi zaraz po „Start” i zawiera obie strony."""

    def test_tutorial_section_sits_between_start_and_concepts(self) -> None:
        nav = _read(NAV_FILE)
        self.assertLess(nav.index('"Start"'), nav.index('"Samouczek"'))
        self.assertLess(nav.index('"Samouczek"'), nav.index('"Koncepcja"'))

    def test_tutorial_section_lists_both_pages(self) -> None:
        nav = _read(NAV_FILE)
        section = nav[nav.index('"Samouczek"') : nav.index('"Koncepcja"')]
        self.assertIn('"samouczek/index.md"', section)
        self.assertIn('"samouczek/projekt.md"', section)


class TestTutorialPages(unittest.TestCase):
    """Strony samouczka istnieją, mają etykiety kroku i linkują opisy komend."""

    def test_index_and_project_pages_exist(self) -> None:
        self.assertTrue((TUTORIAL_DIR / "index.md").is_file())
        self.assertTrue((TUTORIAL_DIR / "projekt.md").is_file())

    def test_every_page_has_rule_labels(self) -> None:
        pages = _tutorial_pages()
        self.assertTrue(pages)
        for page in pages:
            text = _read(page)
            for label in RULE_LABELS:
                self.assertIn(label, text, f"{page.name}: brak etykiety „{label}”")

    def test_page_using_commands_links_command_pages(self) -> None:
        for page in _tutorial_pages():
            text = _read(page)
            if COMMAND_RE.search(text):
                self.assertIsNotNone(KOMENDY_LINK_RE.search(text), page.name)

    def test_pages_prefix_kit_commands(self) -> None:
        for page in _tutorial_pages():
            self.assertIsNone(UNPREFIXED_KIT_RE.search(_read(page)), page.name)

    def test_index_explains_how_to_read_tutorial(self) -> None:
        self.assertIn("Jak czytać samouczek", _read(TUTORIAL_DIR / "index.md"))


class TestProjectPage(unittest.TestCase):
    """Strona „Projekt” prowadzi przez konfigurację Lumen w T3 i pokazuje układ kroku."""

    def test_project_page_covers_setup_commands_and_files(self) -> None:
        text = _read(TUTORIAL_DIR / "projekt.md")
        for needle in (
            "/kit-ai:kit-project-begin",
            ".ai/project.profile.yaml",
            "design-tokens",
            "/kit-ai:design-link",
        ):
            self.assertIn(needle, text)

    def test_project_page_steps_use_step_layout(self) -> None:
        text = _read(TUTORIAL_DIR / "projekt.md")
        for label in ("Co robisz", "Co się dzieje", "Więcej"):
            self.assertIn(label, text)


class TestHomeLinksTutorial(unittest.TestCase):
    """Strona główna kita ma przycisk do samouczka i punkt w mapie dokumentacji."""

    def test_home_has_tutorial_button(self) -> None:
        text = _read(HOME_PAGE)
        self.assertIn("Zobacz kit w akcji", text)
        self.assertIn("samouczek/", text)

    def test_home_documentation_map_lists_tutorial(self) -> None:
        text = _read(HOME_PAGE)
        doc_map = text[text.index("## Mapa dokumentacji") : text.index("## Co dostajesz")]
        self.assertIn("Samouczek", doc_map)
        self.assertIn("samouczek/", doc_map)


if __name__ == "__main__":
    unittest.main()
