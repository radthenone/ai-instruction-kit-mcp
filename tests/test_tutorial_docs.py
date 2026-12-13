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


NEW_IDEA_PAGE = TUTORIAL_DIR / "nowy-pomysl.md"
NEW_IDEA_COMMANDS = (
    "/grill-me",
    "/kit-ai:create-task --split",
    "/kit-ai:design-spec",
    "/kit-ai:git-start",
    "/kit-ai:night-run",
    "/goal",
)
# Komendy spoza kita linkują do narzędzi zewnętrznych, nie do opisu komend kita.
EXTERNAL_COMMANDS = ("/grill-me", "/tdd", "/goal")
NEW_IDEA_CONCEPTS = (
    "Design: teraz",
    "design: layout",
    "ready-for-human",
    "blocked_by",
    "needs-local",
    "Poza zakresem",
    "NIGHT-RUN REPORT",
)


def _links_to(text: str, name: str, target_re: str) -> bool:
    """Czy tekst ma link markdown, którego tekst zawiera `name`, a cel pasuje do `target_re`."""
    pattern = r"\[[^\]]*" + re.escape(name) + r"[^\]]*\]\([^)]*" + target_re
    return re.search(pattern, text) is not None


class TestNewIdeaPage(unittest.TestCase):
    """Strona „Nowy pomysł” prowadzi od pomysłu do merge: ręcznie i agentowo (#676)."""

    def test_page_sits_in_tutorial_nav_section(self) -> None:
        self.assertTrue(NEW_IDEA_PAGE.is_file())
        nav = _read(NAV_FILE)
        section = nav[nav.index('"Samouczek"') : nav.index('"Koncepcja"')]
        self.assertIn('"samouczek/nowy-pomysl.md"', section)

    def test_page_names_required_commands(self) -> None:
        text = _read(NEW_IDEA_PAGE)
        for needle in NEW_IDEA_COMMANDS:
            self.assertIn(needle, text)

    def test_page_has_manual_and_agentic_sections(self) -> None:
        text = _read(NEW_IDEA_PAGE)
        self.assertRegex(text, r"(?m)^## Ręcznie")
        self.assertRegex(text, r"(?m)^## Agentowo")

    def test_page_covers_split_design_and_night_run_concepts(self) -> None:
        text = _read(NEW_IDEA_PAGE)
        for needle in NEW_IDEA_CONCEPTS:
            self.assertIn(needle, text)

    def test_every_command_links_to_its_description(self) -> None:
        text = _read(NEW_IDEA_PAGE)
        commands = sorted(set(COMMAND_RE.findall(text)))
        self.assertTrue(commands)
        for command in commands:
            self.assertTrue(
                _links_to(text, command, r"(?:komendy/|design/komendy\.md)"),
                f"brak linku do opisu {command}",
            )

    def test_external_commands_link_to_tools_page(self) -> None:
        text = _read(NEW_IDEA_PAGE)
        for command in EXTERNAL_COMMANDS:
            self.assertTrue(
                _links_to(text, command, r"narzedzia-zewnetrzne\.md"),
                f"{command} bez linku do narzędzi zewnętrznych",
            )


FIX_PAGE = TUTORIAL_DIR / "poprawka.md"
FIX_CASES = ("Błąd", "Wygląd", "Zmiana decyzji")
FIX_COMMANDS = (
    "/diagnosing-bugs",
    "/kit-ai:create-task",
    "type: fix",
    "/tdd",
    "/kit-ai:night-run #",
    "/kit-ai:design-audit",
    "/kit-ai:design-files pull",
    "/kit-ai:design-files push",
    "visual: design",
    "visual: code",
    "design: tokens",
    "skipped: design: tokens",
    "/grill-me",
    "D<n>",
    "/kit-ai:kit-project-edit",
    "Odstępstwa od modułów",
    "create-task --split",
)
# Komendy spoza kita linkują do narzędzi zewnętrznych, nie do opisu komend kita.
FIX_EXTERNAL_COMMANDS = ("/diagnosing-bugs", "/tdd", "/grill-me")


class TestFixPage(unittest.TestCase):
    """Strona „Poprawka” pokazuje błąd, wygląd i zmianę decyzji: ręcznie i agentowo (#677)."""

    def test_page_sits_in_tutorial_nav_section(self) -> None:
        self.assertTrue(FIX_PAGE.is_file())
        nav = _read(NAV_FILE)
        section = nav[nav.index('"Samouczek"') : nav.index('"Koncepcja"')]
        self.assertIn('"samouczek/poprawka.md"', section)

    def test_index_lists_fix_page(self) -> None:
        self.assertIn("poprawka.md", _read(TUTORIAL_DIR / "index.md"))

    def test_page_has_heading_for_each_case(self) -> None:
        text = _read(FIX_PAGE)
        for case in FIX_CASES:
            self.assertRegex(text, rf"(?m)^### .*{case}", f"brak nagłówka dla „{case}”")

    def test_page_names_required_commands_and_concepts(self) -> None:
        text = _read(FIX_PAGE)
        for needle in FIX_COMMANDS:
            self.assertIn(needle, text)

    def test_page_has_manual_and_agentic_sections(self) -> None:
        text = _read(FIX_PAGE)
        self.assertRegex(text, r"(?m)^## Ręcznie")
        self.assertRegex(text, r"(?m)^## Agentowo")

    def test_every_kit_command_links_to_its_description(self) -> None:
        text = _read(FIX_PAGE)
        commands = sorted(set(COMMAND_RE.findall(text)))
        self.assertTrue(commands)
        for command in commands:
            self.assertTrue(
                _links_to(text, command, r"(?:komendy/|design/komendy\.md)"),
                f"brak linku do opisu {command}",
            )

    def test_external_commands_link_to_tools_page(self) -> None:
        text = _read(FIX_PAGE)
        for command in FIX_EXTERNAL_COMMANDS:
            self.assertTrue(
                _links_to(text, command, r"narzedzia-zewnetrzne\.md"),
                f"{command} bez linku do narzędzi zewnętrznych",
            )


LOGIN_PAGE = TUTORIAL_DIR / "logowanie.md"
LOGIN_NEEDLES = (
    "Niska pewność",
    "Nie dotyka auth",
    "ready-for-human",
    "skipped: ready-for-human",
    "needs-local",
    "needs-human",
    "MFA",
    "Context7",
    "/kit-ai:create-task --split",
    "/kit-ai:git-start",
    "/kit-ai:review-security",
    "/kit-ai:night-run",
)
# Komendy spoza kita linkują do narzędzi zewnętrznych, nie do opisu komend kita.
LOGIN_EXTERNAL_COMMANDS = ("/grill-me", "/tdd")


class TestLoginPage(unittest.TestCase):
    """Strona „Logowanie” pokazuje, jak kit prowadzi funkcję wrażliwą (auth): ręcznie i agentowo (#678)."""

    def test_page_sits_in_tutorial_nav_section(self) -> None:
        self.assertTrue(LOGIN_PAGE.is_file())
        nav = _read(NAV_FILE)
        section = nav[nav.index('"Samouczek"') : nav.index('"Koncepcja"')]
        self.assertIn('"samouczek/logowanie.md"', section)

    def test_index_lists_login_page(self) -> None:
        self.assertIn("logowanie.md", _read(TUTORIAL_DIR / "index.md"))

    def test_page_names_required_states_and_commands(self) -> None:
        text = _read(LOGIN_PAGE)
        for needle in LOGIN_NEEDLES:
            self.assertIn(needle, text)

    def test_page_has_manual_and_agentic_sections(self) -> None:
        text = _read(LOGIN_PAGE)
        self.assertRegex(text, r"(?m)^## Ręcznie")
        self.assertRegex(text, r"(?m)^## Agentowo")

    def test_every_command_links_to_its_description(self) -> None:
        text = _read(LOGIN_PAGE)
        commands = sorted(set(COMMAND_RE.findall(text)))
        self.assertTrue(commands)
        for command in commands:
            self.assertTrue(
                _links_to(text, command, r"(?:komendy/|design/komendy\.md)"),
                f"brak linku do opisu {command}",
            )

    def test_external_commands_link_to_tools_page(self) -> None:
        text = _read(LOGIN_PAGE)
        for command in LOGIN_EXTERNAL_COMMANDS:
            self.assertTrue(
                _links_to(text, command, r"narzedzia-zewnetrzne\.md"),
                f"{command} bez linku do narzędzi zewnętrznych",
            )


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
