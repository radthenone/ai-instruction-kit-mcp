"""Podpinanie istniejących speców `docs/design/<N>.md` w `design-link`, bez nadpisywania (#660)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
MODULE = KIT_ROOT / "modules" / "architecture" / "design-link.md"
DESIGN_LINK = KIT_ROOT / "templates" / "shared" / "agents" / "design-link.md"
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _spec_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| `screens.*.spec` |")]


class TestDesignLinkTemplateSpecs(unittest.TestCase):
    """Szablon `design-link` podpina istniejący spec po planszy i widoku, bez nadpisania."""

    def test_matches_existing_spec_files_by_board_and_view(self) -> None:
        text = _read(DESIGN_LINK)
        self.assertIn("docs/design/*.md", text)
        self.assertIn("linia `- Plansza:`", text)

    def test_card_proposes_spec_line(self) -> None:
        self.assertIn("+ screens.<ekran>.spec: N", _read(DESIGN_LINK))

    def test_does_not_overwrite_existing_spec(self) -> None:
        self.assertIn("istniejącego `spec` nie nadpisujesz", _read(DESIGN_LINK))

    def test_spec_matching_several_screens_waits_for_choice(self) -> None:
        self.assertIn(
            "Ten sam plik pasuje do więcej niż jednego ekranu (ta sama plansza i widok w kilku canvasach)"
            " → wypisujesz wszystkie trafione ekrany i czekasz na wybór; nie przypisujesz go automatycznie.",
            _read(DESIGN_LINK),
        )

    def test_issue_state_does_not_block_linking(self) -> None:
        self.assertIn("Stan issue (otwarte albo zamknięte) nie blokuje podpięcia.", _read(DESIGN_LINK))

    def test_links_existing_file_and_never_creates_spec(self) -> None:
        self.assertIn("nowego speca nie tworzysz", _read(DESIGN_LINK))

    def test_repeat_run_fills_only_missing_spec_field(self) -> None:
        self.assertIn("brakujące pole `spec` istniejącego ekranu", _read(DESIGN_LINK))


class TestDesignLinkModuleSpecs(unittest.TestCase):
    """Moduł `arch:design-link` wskazuje obu zapisujących dla `screens.*.spec`."""

    def test_spec_row_names_design_spec_and_design_link(self) -> None:
        rows = _spec_rows(_read(MODULE))
        self.assertEqual(len(rows), 1)
        self.assertIn("`design-spec`", rows[0])
        self.assertIn("`design-link`", rows[0])

    def test_design_link_writes_only_attached_existing_file(self) -> None:
        rows = _spec_rows(_read(MODULE))
        self.assertIn("tylko podpięcie istniejącego", rows[0])
        self.assertIn("nie nadpisuje istniejącego `spec`", rows[0])


class TestDesignLinkSpecDocs(unittest.TestCase):
    """Strona docs opisuje podpinanie istniejących speców przez `design-link`."""

    def test_design_json_documents_attaching_existing_spec(self) -> None:
        self.assertIn("podpięcie istniejącego speca", _read(DESIGN_DOCS / "design-json.md"))

    def test_komendy_describes_design_link_spec_attach(self) -> None:
        text = _read(DESIGN_DOCS / "komendy.md")
        self.assertIn("Podpina istniejące spece", text)
        self.assertIn("Nie nadpisuje istniejącego `spec`", text)

    def test_proces_names_design_link_as_spec_writer(self) -> None:
        self.assertIn("`design-link` ustawia `screens.*.spec` dla istniejących speców", _read(DESIGN_DOCS / "proces.md"))


if __name__ == "__main__":
    unittest.main()
