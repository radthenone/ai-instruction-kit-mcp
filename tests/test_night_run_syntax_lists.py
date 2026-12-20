"""Testy listy składni celu nocy po #736: forma target z jawnym modelem.

Kryteria ukończenia:
- Każda z czterech list składni (night-run, night-run-ticket, wave-run, docs night-run)
  wymienia formę `target <klient>.<tier> <model>[@poziom]`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
FORM = "target <klient>.<tier> <model>[@poziom]"
SYNTAX_LISTS = (
    (KIT_ROOT / "templates" / "shared" / "agents" / "night-run.md", "Składnia `krok: wartość`"),
    (
        KIT_ROOT / "templates" / "shared" / "agents" / "night-run-ticket.md",
        "Jawna forma `<komenda>: model <nazwa>`",
    ),
    (
        KIT_ROOT / "templates" / "shared" / "agents" / "wave-run.md",
        "Opcjonalne nadpisania mają tę samą składnię",
    ),
    (
        KIT_ROOT / "website" / "docs" / "komendy" / "night-run.md",
        "| `<krok\\|skill>: target <klient>.<tier> <model>",
    ),
)


def _line_with(text: str, needle: str) -> str:
    """Zwróć pierwszy wiersz tekstu zawierający needle albo pusty napis.

    Args:
        text: Treść pliku.
        needle: Fragment szukanego wiersza.

    Returns:
        Pierwszy pasujący wiersz albo pusty napis, gdy brak dopasowania.
    """
    return next((line for line in text.splitlines() if needle in line), "")


class TestExplicitModelTargetFormInSyntaxLists(unittest.TestCase):
    def test_each_syntax_list_names_form_with_model(self) -> None:
        """#736: każda z czterech list składni wymienia formę target z jawnym modelem."""
        for path, anchor in SYNTAX_LISTS:
            with self.subTest(file=path.relative_to(KIT_ROOT).as_posix()):
                line = _line_with(path.read_text(encoding="utf-8"), anchor)
                self.assertIn(FORM, line)


if __name__ == "__main__":
    unittest.main()
