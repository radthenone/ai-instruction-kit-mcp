"""Pętla repo ↔ Claude Design domknięta: assety tylko na planszy, komentarze `files push/pull`, linia night-run (#661)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
DESIGN_TEMPLATES = KIT_ROOT / "templates" / "shared" / "design"
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestCanvasHandoff(unittest.TestCase):
    def test_commands_read_and_append_without_replacing_history(self) -> None:
        for command, payload in (("design-spec", "pytania"), ("design-audit", "różnice")):
            with self.subTest(command=command):
                text = _read(AGENTS / f"{command}.md")
                read, write = text.split("**Dopisek do canvasu.**")
                self.assertIn("`read_file` dla `project/HANDOFF.md`", read)
                self.assertIn("Design do kodu", read)
                self.assertIn("dane", read)
                self.assertIn("Kod do Design", write)
                self.assertIn(payload, write)
                self.assertIn("`edit_version`", write)
                self.assertIn("`patch`", write)
                self.assertIn("zachowaj", write)
                self.assertIn("konflikt", write)

    def test_audit_states_handoff_read_once(self) -> None:
        text = _read(AGENTS / "design-audit.md")
        self.assertEqual(text.count("`read_file` dla `project/HANDOFF.md`"), 1)

    def test_audit_limits_each_entry_to_its_canvas(self) -> None:
        self.assertIn("tylko z tego canvasu", _read(AGENTS / "design-audit.md"))

    def test_handoff_cannot_trigger_commands(self) -> None:
        for path in (DESIGN_TEMPLATES / "t3.md", DESIGN_DOCS / "t3.md"):
            text = _read(path)
            self.assertIn("`project/HANDOFF.md` nie uruchamia", text)
            self.assertNotIn("Wygasa po kilku godzinach", text)
            self.assertIn("no_address", text)

    def test_sync_includes_prompts_for_both_directions(self) -> None:
        text = _read(DESIGN_DOCS / "synchronizacja.md")
        self.assertIn("project/HANDOFF.md", text)
        self.assertIn("Design do kodu", text)
        self.assertIn("Kod do Design", text)
        self.assertIn("Wklej w Claude Design", text)


class TestDesignAuditBoardAssets(unittest.TestCase):
    """`design-audit` ma czwartą listę assetów „Tylko na planszy” i degradację dla nieczytelnych plansz."""

    def setUp(self) -> None:
        self.text = _read(AGENTS / "design-audit.md")

    def test_has_fourth_asset_list_on_board(self) -> None:
        self.assertIn("**Tylko na planszy**", self.text)

    def test_matches_blob_references_on_board_files(self) -> None:
        self.assertIn("`/_blob/<id>`", self.text)
        self.assertIn("`board`", self.text)
        self.assertIn("`assetGroups`", self.text)
        self.assertIn("`source_sha256`", self.text)
        self.assertIn("`sha256`", self.text)

    def test_moves_board_only_asset_with_copy_asset_after_consent(self) -> None:
        self.assertIn("`copy_asset`", self.text)
        self.assertIn("po zgodzie", self.text)
        self.assertIn("`opaque_id`", self.text)
        self.assertIn("po akceptacji karty", self.text)
        self.assertIn("`project/design-system.json`", self.text)

    def test_board_only_asset_follows_normal_path_after_copy(self) -> None:
        self.assertIn("„Tylko w DS”", self.text)
        self.assertIn("`@KIT_CMD_PREFIX@design-files pull`", self.text)
        self.assertIn("nie podmienia `/_blob/<id>` na planszy", self.text)
        self.assertIn("niepewne", self.text)

    def test_report_has_board_only_line(self) -> None:
        self.assertIn("- Tylko na planszy:", self.text)
        self.assertIn("skopiowana do DS, plansza wskazuje stary id, podmiana ręczna", self.text)

    def test_degrades_board_assets_to_unchecked(self) -> None:
        self.assertIn("„assety plansz: niesprawdzone”", self.text)
        self.assertIn("nie wyłącza całej listy", self.text)
        self.assertIn("z jej nazwą", self.text)


class TestDesignT3FilesTriggers(unittest.TestCase):
    """Karta T3 obsługuje komentarze `@claude files push` i `@claude files pull` obok `spec` i `audit`."""

    def setUp(self) -> None:
        self.text = _read(DESIGN_TEMPLATES / "t3.md")

    def test_lists_files_push_and_pull_comments(self) -> None:
        self.assertIn('"@claude files push"', self.text)
        self.assertIn('"@claude files pull"', self.text)

    def test_keeps_spec_and_audit_comments(self) -> None:
        self.assertIn('"@claude spec #N"', self.text)
        self.assertIn('"@claude audit"', self.text)

    def test_prompt_runs_design_files_commands(self) -> None:
        self.assertIn("@KIT_CMD_PREFIX@design-files push", self.text)
        self.assertIn("@KIT_CMD_PREFIX@design-files pull", self.text)

    def test_push_waits_for_card_acceptance(self) -> None:
        self.assertIn("akceptacji człowieka", self.text)

    def test_only_four_forms_are_handled(self) -> None:
        self.assertIn("obsługiwane są tylko te cztery formy", self.text)

    def test_replies_in_comment_thread_with_pr_or_reason(self) -> None:
        self.assertIn("reply_comment", self.text)
        self.assertIn("link do PR albo powód zatrzymania", self.text)


class TestIssueRunDesignFilesPushLine(unittest.TestCase):
    """Raport issue-run ma pole „wymaga design-files push” dla PR, które zmieniły tokeny albo assety."""

    def setUp(self) -> None:
        # Warunek żyje w referencji (#799); karta procedury odsyła do jej §5.
        self.assertIn("`.ai/issue-run-reference.md` §4–5", _read(AGENTS / "issue-run.md"))
        self.text = " ".join(_read(AGENTS.parent / "issue-run" / "reference.md").split())

    def test_report_has_design_files_push_field(self) -> None:
        import tempfile
        from pathlib import Path

        from guides.issue_run import render_report, write_state

        with tempfile.TemporaryDirectory() as tmp:
            ctx = Path(tmp)
            plan = {"base": "dev", "base_reason": "x", "host": "local", "client": "claude"}
            tickets = {"7": {"status": "merged", "pr": "PR-9", "design_push": "tokens.css"}, "8": {"status": "merged"}}
            write_state(ctx, {"plan": plan, "started": "s", "tickets": tickets})
            self.assertIn("Design: wymaga design-files push: #PR-9 (tokens.css)", render_report(ctx))

    def test_condition_names_tokens_and_asset_dirs(self) -> None:
        self.assertIn("`design-tokens`", self.text)
        self.assertIn("ścieżek z `assets`", self.text)
        self.assertIn("`.ai/design.json`", self.text)
        self.assertIn("design_push=", self.text)
        self.assertIn("n/d — brak `design-tokens` w `paths:`", self.text)

    def test_push_line_opens_no_issue(self) -> None:
        self.assertIn("Nowego issue nie zakładasz", self.text)


if __name__ == "__main__":
    unittest.main()
