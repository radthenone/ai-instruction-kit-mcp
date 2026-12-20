"""`design-audit` kieruje token z inną wartością przy `visual: design` do `design-files pull` (#672)."""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
PULL = "`@KIT_CMD_PREFIX@design-files pull`"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _collect_block(lines: list[str], start_idx: int) -> str:
    block = [lines[start_idx]]
    for line in lines[start_idx + 1 :]:
        if line == "" or line.startswith(("   - ", "   ## ", "3. ", "   ```")):
            break
        block.append(line)
    return "\n".join(block)


def _bullet(lines: list[str], prefix: str) -> str:
    idx = next(i for i, line in enumerate(lines) if line.startswith(prefix))
    return _collect_block(lines, idx)


def _report_item(lines: list[str], heading: str) -> str:
    start = lines.index(heading)
    idx = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("   - "))
    return _collect_block(lines, idx)


class TestDesignAuditVisualRoute(unittest.TestCase):
    """Token przy `visual: design` idzie do `design-files pull`, przy `visual: code` zostaje issue `design: tokens`."""

    def setUp(self) -> None:
        self.lines = _read(AGENTS / "design-audit.md").splitlines()

    def test_conflict_token_under_visual_design_routes_to_pull(self) -> None:
        conflict = _bullet(self.lines, "   - **Konflikt**")
        self.assertIn("`visual: design`", conflict)
        self.assertIn(PULL, conflict)
        self.assertIn("nie issue `design: tokens`", conflict)

    def test_token_only_in_ds_under_visual_design_routes_to_pull(self) -> None:
        missing = _bullet(self.lines, "   - **Jest w designie, brakuje w kodzie**")
        self.assertIn("`visual: design`", missing)
        self.assertIn(PULL, missing)

    def test_token_only_in_ds_under_visual_code_stays_design_tokens_issue(self) -> None:
        missing = _bullet(self.lines, "   - **Jest w designie, brakuje w kodzie**")
        self.assertIn("`visual: code`", missing)
        self.assertIn("`design: tokens`", missing)

    def test_report_token_lines_name_design_files_pull(self) -> None:
        for heading in ("   ## Jest w designie, brakuje w kodzie", "   ## Konflikty"):
            with self.subTest(heading=heading):
                item = _report_item(self.lines, heading)
                self.assertIn("`visual: design`", item)
                self.assertIn(PULL, item)


if __name__ == "__main__":
    unittest.main()
