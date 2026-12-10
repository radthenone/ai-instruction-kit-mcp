"""Assety design systemu w `.ai/design.json`: pole `assets`, parowanie po `source_sha256`, trzy listy audytu (#653)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
MODULE = KIT_ROOT / "modules" / "architecture" / "design-link.md"
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestDesignLinkModuleAssets(unittest.TestCase):
    """`arch:design-link` opisuje pole `assets`, parowanie po `source_sha256` i regułę kierunku."""

    def test_describes_assets_field_and_key_format(self) -> None:
        text = _read(MODULE)
        self.assertIn("`assets`", text)
        self.assertIn("`assets/<Grupa>/<nazwa>`", text)

    def test_pairs_by_source_sha256(self) -> None:
        self.assertIn("`source_sha256`", _read(MODULE))

    def test_states_direction_rule(self) -> None:
        self.assertIn("Reguła kierunku: źródłem assetów jest repo", _read(MODULE))

    def test_design_link_is_the_writer_of_assets(self) -> None:
        rows = [line for line in _read(MODULE).splitlines() if line.startswith("| `assets` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("`design-link`", rows[0])


class TestDesignAssetTemplates(unittest.TestCase):
    """Szablony `design-link` i `design-audit` parują assety po sha256 i raportują trzy listy."""

    def test_design_link_pairs_by_sha256(self) -> None:
        text = _read(AGENTS / "design-link.md")
        self.assertIn("po `source_sha256`", text)

    def test_design_audit_has_three_asset_lists(self) -> None:
        text = _read(AGENTS / "design-audit.md")
        self.assertIn("`source_sha256`", text)
        for heading in ("Tylko w DS", "Tylko w repo", "Różny sha256"):
            self.assertIn(heading, text)

    def test_design_audit_marks_unreadable_assets_as_unchecked(self) -> None:
        self.assertIn("assety: niesprawdzone", _read(AGENTS / "design-audit.md"))


class TestDesignAssetDocs(unittest.TestCase):
    """Strona docs opisuje pole `assets` i zapis przez `design-link`."""

    def test_design_json_documents_assets(self) -> None:
        text = _read(DESIGN_DOCS / "design-json.md")
        self.assertIn("`assets/<Grupa>/<nazwa>`", text)
        self.assertIn("`source_sha256`", text)

    def test_komendy_lists_assets_as_written_by_design_link(self) -> None:
        self.assertIn("`assets`", _read(DESIGN_DOCS / "komendy.md"))


class TestDesignAssetReviewFixes(unittest.TestCase):
    """Poprawki po review #653: kierunek w docs, degradacja `list_assets`, listy ścieżek, pominięcie assetów."""

    def test_design_json_states_direction_rule(self) -> None:
        text = _read(DESIGN_DOCS / "design-json.md")
        self.assertIn("źródłem assetów jest repo", text)
        self.assertIn('"editing": "code"', text)

    def test_komendy_points_to_direction_rule(self) -> None:
        self.assertIn("źródłem assetów jest repo", _read(DESIGN_DOCS / "komendy.md"))

    def test_design_audit_degrades_when_list_assets_fails(self) -> None:
        self.assertIn("przy błędzie albo braku dostępu do `list_assets`", _read(AGENTS / "design-audit.md"))

    def test_design_audit_compares_each_path_of_a_list(self) -> None:
        self.assertIn("każda ścieżka osobno", _read(AGENTS / "design-audit.md"))

    def test_design_link_skips_assets_instead_of_failing(self) -> None:
        text = _read(AGENTS / "design-link.md")
        self.assertIn("pomijasz pary assetów", text)
        requirements = next(line for line in text.splitlines() if line.startswith("Wymaga klienta Claude"))
        self.assertNotIn("list_assets", requirements)

    def test_design_link_asks_for_asset_dirs_on_card(self) -> None:
        self.assertIn("pokazanych na karcie do korekty", _read(AGENTS / "design-link.md"))


if __name__ == "__main__":
    unittest.main()
