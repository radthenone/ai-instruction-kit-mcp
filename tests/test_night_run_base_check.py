"""Kontrola zielonej bazy night-run: `headSha` z CI musi być HEAD bazy (#411).

Push na `dev` nie uruchamia `ci.yml`, więc `gh run list --branch dev` czyta stary,
zielony run z innego commita. Seam: tekst szablonu `templates/shared/agents/night-run.md`
(krok „Baza zielona”), parytet kopii pilnuje `test_generated_artifacts.py`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "night-run.md"
T3_CARD = KIT_ROOT / "templates" / "shared" / "night-run" / "t3.md"


def _section(text: str, start: str, end: str) -> str:
    """Zwraca fragment szablonu między znacznikami, z normalizacją białych znaków."""
    return " ".join(text.split(start, 1)[1].split(end, 1)[0].split())


class TestNightRunBaseCheck(unittest.TestCase):
    def setUp(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        self.section = _section(text, "### 3. Baza zielona", "### 4. Kolejka")

    def test_ci_run_head_sha_is_compared_with_base_head(self) -> None:
        self.assertIn("Porównaj `headSha` z `git rev-parse origin/$BASE`", self.section)

    def test_red_halts_only_when_head_sha_matches_base(self) -> None:
        self.assertIn("Zgodne (run na HEAD bazy): czerwony → **halt** (przypadek C)", self.section)
        # Stary czerwony run z innego commita nie może blokować nocy (na dev nic go nie odświeży).
        self.assertNotIn("Czerwony → **halt**", self.section)

    def test_mismatched_head_sha_falls_back_to_fast_gates_not_halt(self) -> None:
        self.assertIn("Różne (run z innego commita", self.section)
        self.assertIn("ani zielony, ani czerwony nie rozstrzyga → bramki szybkie na `origin/$BASE`", self.section)


class TestNightRunReturnToBase(unittest.TestCase):
    def test_orchestrator_returns_to_base_before_first_ticket(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        section = _section(text, "### 1. Gałąź bazowa", "### 2. Bramki jakości")
        self.assertIn("Przed pierwszym ticketem", section)
        self.assertIn("git fetch origin", section)
        self.assertIn("git switch --detach origin/$BASE", section)
        self.assertIn("git status --porcelain", section)
        self.assertIn("git checkout $BASE && git pull --ff-only", section)

    def test_return_to_base_stops_on_error(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        section = _section(text, "### 1. Gałąź bazowa", "### 2. Bramki jakości")
        self.assertIn("Błąd któregokolwiek kroku albo niepusty status → needs-human na starcie nocy", section)


class TestT3CardBaseCheck(unittest.TestCase):
    def setUp(self) -> None:
        text = T3_CARD.read_text(encoding="utf-8")
        self.section = _section(text, "## 1. Sesja ticketu", "Orkiestrator nocy uruchamia sesję")

    def test_base_checked_before_first_delegate_task(self) -> None:
        self.assertIn("Przed pierwszym `delegate_task`", self.section)
        self.assertIn("`git merge-base --is-ancestor origin/<BASE> HEAD` zwraca 0", self.section)
        self.assertIn("HEAD równa się `origin/<BASE>`", self.section)
        self.assertIn("`git fetch origin` (błąd fetch → needs-human)", self.section)
        self.assertIn("(po powrocie do bazy, Start nocy §1)", self.section)
        self.assertIn("needs-human na starcie nocy, żaden ticket nie startuje, NIGHT-RUN REPORT, koniec", self.section)


if __name__ == "__main__":
    unittest.main()
