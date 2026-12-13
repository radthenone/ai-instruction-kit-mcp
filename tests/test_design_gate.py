"""Etykiety `design: *`, bloki agentów zależne od klienta i dokument przekazania sesji designu (#189)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from test_bootstrap import _BootstrapTestCase
from test_labels import FakeGh

from guides.bootstrap import run_bootstrap
from guides.labels import LABELS_REL_PATH, ensure_labels, read_label_set

KIT_ROOT = Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
BLOCK = re.compile(r"<!-- clients: claude -->\n(.*?)<!-- /clients -->", re.DOTALL)
HANDOFF = "docs/agents/design-handoff.md"
CLAUDE_ONLY = ("Claude Design", "claude.ai/design", "/design-sync")
DS_MODULE = KIT_ROOT / "modules" / "architecture" / "design-link.md"
DS_HANDOFF = KIT_ROOT / "templates" / "shared" / "docs" / "design-handoff.md"
DS_STATE_TEXTS = (DS_MODULE, AGENTS / "design-audit.md", DS_HANDOFF)
DESIGN_DOCS = tuple(sorted((KIT_ROOT / "website" / "docs" / "design").glob("*.md")))
DS_TEXTS = (*DS_STATE_TEXTS, AGENTS / "design-link.md", *DESIGN_DOCS)
DS_STATES = ('"editing": "code"', "meta.source", "meta.ref", "brak (DS edytowany ręcznie)")
FRESHNESS_CHAIN = re.compile(r"artifact\.json[^\n]*→[^\n]*meta\.ref[^\n]*→[^\n]*sync: nieznany")


def _profile(root: Path, *, clients: str, web: str = "none", mobile: str = "none") -> Path:
    (root / ".ai").mkdir(parents=True, exist_ok=True)
    (root / ".ai" / "project.profile.yaml").write_text(
        f"name: t\nclients: {clients}\nbackend: none\nweb: {web}\nmobile: {mobile}\n",
        encoding="utf-8",
    )
    return root


class TestDesignLabels(unittest.TestCase):
    def test_label_rows(self) -> None:
        rows = {lb.name: lb for lb in read_label_set(KIT_ROOT)}
        for name in ("design: layout", "design: tokens"):
            self.assertEqual(rows[name].when, "web,mobile", name)
        self.assertTrue((KIT_ROOT / LABELS_REL_PATH).is_file())

    def _created(self, **profile: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _profile(Path(tmp), **profile)
            gh = FakeGh([])
            ensure_labels(ws, KIT_ROOT, dry_run=False, run=gh)
            return [n for n in gh.created() if n.startswith("design: ")]

    def test_design_labels_need_claude_and_client_tier(self) -> None:
        both = ["design: layout", "design: tokens"]
        self.assertEqual(self._created(clients="claude,opencode", web="react"), both)
        self.assertEqual(self._created(clients="[claude, opencode]", mobile="expo"), both)
        self.assertEqual(self._created(clients="opencode", web="react"), [])
        self.assertEqual(self._created(clients="claude"), [])


class TestAgentBlocks(unittest.TestCase):
    def _text(self, name: str) -> str:
        return (AGENTS / name).read_text(encoding="utf-8")

    def test_night_run_filter_outside_and_follow_up_inside(self) -> None:
        text = self._text("night-run.md")
        outside = BLOCK.sub("", text)
        self.assertIn("skipped: design spec missing", outside)
        self.assertIn("skipped: design: tokens", outside)
        inside = "".join(BLOCK.findall(text))
        self.assertIn("refactor: design layout for", inside)

    def test_create_task_design_line_in_block(self) -> None:
        inside = "".join(BLOCK.findall(self._text("create-task.md")))
        self.assertIn("Design: teraz | później", inside)
        self.assertIn("design: tokens", inside)

    def test_blocks_are_balanced_and_flat(self) -> None:
        for path in AGENTS.glob("*.md"):
            depth = 0
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("<!-- clients:"):
                    depth += 1
                    self.assertEqual(depth, 1, f"{path.name}: zagnieżdżony blok")
                elif line == "<!-- /clients -->":
                    depth -= 1
                    self.assertEqual(depth, 0, f"{path.name}: zamknięcie bez otwarcia")
            self.assertEqual(depth, 0, f"{path.name}: niezamknięty blok")

    def test_claude_only_names_live_in_blocks(self) -> None:
        for path in AGENTS.glob("*.md"):
            outside = BLOCK.sub("", path.read_text(encoding="utf-8"))
            for name in CLAUDE_ONLY:
                self.assertNotIn(name, outside, path.name)


class TestDesignTokensPending(unittest.TestCase):
    """Bramka `skipped: design tokens pending (#M)`: spec na bazie czeka na otwarte issue tokenów (#625)."""

    def _rule(self) -> str:
        return BLOCK.sub("", (AGENTS / "night-run.md").read_text(encoding="utf-8"))

    def test_empty_or_brak_tokens_section_is_taken(self) -> None:
        self.assertIn("sekcja pusta albo „brak” → bierzesz", self._rule())

    def test_closed_issue_reference_is_taken(self) -> None:
        self.assertIn("odwołania wyłącznie do zamkniętych issue (CLOSED) → bierzesz", self._rule())

    def test_open_issue_reference_is_skipped_with_number(self) -> None:
        rule = self._rule()
        self.assertIn("„Nowe / zmienione tokeny”", rule)
        self.assertIn("gh issue view <M> --json state", rule)
        self.assertIn("skipped: design tokens pending (#M)", rule)
        self.assertIn("traktuj jak OPEN", rule)

    def test_report_row_lists_tokens_pending_skip(self) -> None:
        rows = [line for line in self._rule().splitlines() if line.startswith("| #J | skipped:")]
        self.assertEqual(len(rows), 1)
        self.assertIn("skipped: design tokens pending (#M)", rows[0])


class TestDesignSyncStates(unittest.TestCase):
    """Stan DS i świeżość z artefaktu, nie z zakładanego pliku (#654)."""

    def test_states_and_freshness_chain_described(self) -> None:
        for path in DS_STATE_TEXTS:
            text = path.read_text(encoding="utf-8")
            for needle in DS_STATES:
                self.assertIn(needle, text, path.name)
            self.assertRegex(text, FRESHNESS_CHAIN, path.name)

    def test_artifact_file_never_assumed_to_exist(self) -> None:
        for path in DS_TEXTS:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("Pierwszy sync", text, path.name)
            self.assertNotIn("brak pierwszego syncu", text, path.name)
            for line in text.splitlines():
                if "artifact.json" in line:
                    self.assertRegex(line, r"(?i)\b(jeśli|gdy|opcjonalny)\b", f"{path.name}: {line}")

    def test_report_header_value_has_no_label_prefix(self) -> None:
        """Nagłówek raportu `- Sync:` podaje wartość bez prefiksu „sync:” (review #654)."""
        text = (AGENTS / "design-audit.md").read_text(encoding="utf-8")
        header = [line for line in text.splitlines() if "- Sync:" in line]
        self.assertEqual(len(header), 1)
        self.assertIn("| nieznany |", header[0])
        self.assertNotIn("sync: nieznany", header[0])

    def test_design_link_skips_readme_for_editing_code(self) -> None:
        text = (AGENTS / "design-link.md").read_text(encoding="utf-8")
        self.assertIn('"editing": "code"', text)
        self.assertIn("README pomijasz", text)


class TestBootstrapGate(_BootstrapTestCase):
    def _run(self, workspace: Path, clients: str, web: str = "react", **kwargs: bool) -> None:
        _profile(workspace, clients=clients, web=web)
        run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients=clients, **kwargs)

    def test_claude_keeps_block_without_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude")
            text = (workspace / ".claude" / "agents" / "create-task.md").read_text(encoding="utf-8")
            self.assertIn("Design: teraz | później", text)
            self.assertNotIn("<!-- clients", text)
            self.assertNotIn("<!-- /clients", text)
            self.assertTrue((workspace / HANDOFF).is_file())

    def test_handoff_points_to_design_commands(self) -> None:
        """Przekazanie odsyła do komend designu zamiast ręcznych kroków speca (#623)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude")
            text = (workspace / HANDOFF).read_text(encoding="utf-8")
            for command in ("design-link", "design-audit", "design-spec <N>"):
                self.assertIn(f"/kit-ai:{command}", text)
            self.assertIn("Człowiek:", text)
            self.assertIn("Komenda `/kit-ai:design-spec`:", text)
            self.assertNotIn("gh issue edit", text)
            self.assertNotIn("@KIT_", text)

    def test_opencode_drops_block_and_claude_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "opencode")
            self.assertFalse((workspace / HANDOFF).exists())
            for path in workspace.rglob("*"):
                if path.is_file() and ".git" not in path.parts:
                    text = path.read_text(encoding="utf-8", errors="ignore")
                    self.assertNotIn("Design: teraz", text, path)
                    for name in CLAUDE_ONLY:
                        self.assertNotIn(name, text, path)

    def test_reload_without_claude_removes_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude,opencode")
            self.assertTrue((workspace / HANDOFF).is_file())
            self._run(workspace, "opencode")
            self.assertFalse((workspace / HANDOFF).exists())

    def test_edited_handoff_still_removed_without_claude(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude,opencode")
            with (workspace / HANDOFF).open("a", encoding="utf-8") as fh:
                fh.write("stara wersja kita\n")
            self._run(workspace, "opencode")
            self.assertFalse((workspace / HANDOFF).exists())

    def test_keep_unselected_clients_keeps_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude,opencode")
            self._run(workspace, "opencode", keep_unselected_clients=True)
            self.assertTrue((workspace / HANDOFF).is_file())

    def test_no_client_tier_no_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude", web="none")
            self.assertFalse((workspace / HANDOFF).exists())


if __name__ == "__main__":
    unittest.main()
