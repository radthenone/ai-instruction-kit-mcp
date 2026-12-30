"""Kontrakt ręcznej pauzy T3 i wznowienia (#863)."""

import unittest
from pathlib import Path

from guides.command_selection import SelectionError, expand_commands

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "templates/shared/agents"


class ThreadPauseTests(unittest.TestCase):
    def test_selective_install_requires_resume_for_pause(self) -> None:
        with self.assertRaisesRegex(SelectionError, "thread-pause.*thread-resume"):
            expand_commands(["thread-pause"], ROOT)
        pair = ["thread-pause", "thread-resume"]
        self.assertEqual(set(expand_commands(pair, ROOT)), set(pair))

    def test_target_owns_checkpoint_and_schedule(self) -> None:
        for verb, enabled in (("pause", "false"), ("resume", "true")):
            with self.subTest(verb=verb):
                card = (AGENTS / f"thread-{verb}.md").read_text(encoding="utf-8")
                for token in (
                    f"@KIT_CMD_PREFIX@thread-{verb} [id wątku]", "Poza T3 Code", "t3_thread_read",
                    "t3_thread_send", "THREAD-PAUSE", "list_scheduled_tasks", "boundThreadId",
                    "scheduledTaskId", f"enabled={enabled}", "watchdog", "tick",
                ):
                    self.assertIn(token, card)
                self.assertNotIn("delete_scheduled_task", card)
                self.assertNotIn("t3_thread_interrupt", card)

    def test_pause_and_resume_order(self) -> None:
        pause = (AGENTS / "thread-pause.md").read_text(encoding="utf-8")
        resume = (AGENTS / "thread-resume.md").read_text(encoding="utf-8")
        self.assertLess(pause.index("PAUSING"), pause.index("enabled=false"))
        self.assertLess(pause.index("unwatch_pull_request"), pause.index("PAUSED"))
        self.assertLess(pause.index("task_cancel"), pause.index("PAUSED"))
        self.assertLess(resume.index("CI"), resume.index("watch_pull_request"))
        self.assertLess(resume.index("CI"), resume.index("enabled=true"))
        self.assertLess(resume.index("enabled=true"), resume.index("RESUMED"))
