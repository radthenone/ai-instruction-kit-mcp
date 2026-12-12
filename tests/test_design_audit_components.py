"""`design-audit` czyta komponenty DS z `project/components/*`, indeks tylko uzupełnia (#668)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
STALE_WARNING = "indeks DS nieaktualny: <komponenty>, zapisz DS na stronie"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestDesignAuditDsComponents(unittest.TestCase):
    """Lista komponentów DS pochodzi z katalogu, a rozjazd z indeksem idzie do ostrzeżenia w nagłówku."""

    def setUp(self) -> None:
        self.text = _read(AGENTS / "design-audit.md")

    def test_reads_ds_components_from_project_components(self) -> None:
        self.assertIn("`project/components/*`", self.text)

    def test_index_is_only_supplement(self) -> None:
        self.assertIn("`meta.components`", self.text)
        self.assertIn("`project/api/components/*`", self.text)
        self.assertIn("są tylko uzupełnieniem tej listy", self.text)

    def test_component_in_ds_is_not_missing_in_design_when_index_is_stale(self) -> None:
        self.assertIn("nawet gdy indeks DS jest nieaktualny", self.text)

    def test_stale_index_warning_sits_under_sync_line_in_report_header(self) -> None:
        lines = self.text.splitlines()
        sync = next(i for i, line in enumerate(lines) if line.startswith("   - Sync:"))
        self.assertIn(STALE_WARNING, lines[sync + 1])


if __name__ == "__main__":
    unittest.main()
