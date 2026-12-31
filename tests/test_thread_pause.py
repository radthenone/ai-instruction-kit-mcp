"""Kontrakt ręcznej pauzy T3 i wznowienia (#863)."""

import re
import unittest
from pathlib import Path

from guides.command_selection import SelectionError, expand_commands
from guides.manifest import load_manifest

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

    def test_remote_request_requires_fresh_user_message(self) -> None:
        for verb in ("pause", "resume"):
            card = (AGENTS / f"thread-{verb}.md").read_text(encoding="utf-8")
            gate = card[:card.index("1. ")]
            for token in ("sourceThreadId", "itemId", "createdBy=user", "ID celu", "nowsze",
                          "już użyte", "zakończ bez zmian", "textOffset=nextTextOffset"):
                self.assertIn(token, gate)
            self.assertLess(gate.index("createdBy=user"), gate.rindex("zakończ bez zmian"))

    def test_pause_verifies_watches_and_handles_unresponsive_children(self) -> None:
        card = (AGENTS / "thread-pause.md").read_text(encoding="utf-8")
        for token in ("list_thread_pull_requests", "cursor=nextCursor", "watching=true", "until",
                      "t3_thread_wait", "brak odpowiedzi", "ostatni znany postęp", "nadal aktywne"):
            self.assertIn(token, card)
        self.assertLess(card.index("unwatch_pull_request"), card.index("watching=false"))
        self.assertLess(card.index("brak odpowiedzi"), card.index("task_cancel"))

    def test_resume_rejects_changed_owner_and_previously_disabled_tasks(self) -> None:
        card = (AGENTS / "thread-resume.md").read_text(encoding="utf-8")
        before = card[:card.index("enabled=true")]
        self.assertIn("wcześniej wyłączone pomiń", before)
        self.assertIn("zmiana właściciela → przerwij", before)
        self.assertLess(before.index("textOffset=nextTextOffset"), before.index("list_scheduled_tasks"))

    def test_failed_restore_stops_before_success(self) -> None:
        card = (AGENTS / "thread-resume.md").read_text(encoding="utf-8")
        failure = card[card.index("Przy błędzie"):card.index("RESUMED")]
        for token in ("wycofaj", "RESUMING", "zakończ turę", "po pełnym sukcesie"):
            self.assertIn(token, failure)

    def test_command_forms_of_every_client_are_accepted(self) -> None:
        manifest = load_manifest(ROOT)
        for verb in ("pause", "resume"):
            name = f"thread-{verb}"
            card = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
            forms = [
                f"{sigil}{rest}{name}"
                for sigil, rest in (
                    ("/", "kit-ai:"), ("$", "kit-ai:"), ("/", "skill:kit-ai:"), ("/", "kit-ai/"), ("/", ""),
                )
            ]
            for client in ("claude", "codex", "antigravity", "opencode"):
                rendered = manifest.command_prefix(client).resolve(card)
                found = re.search(rf"`(\^\S*{name}\S*)`", rendered)
                if found is None:
                    self.fail(f"brak wzorca komendy w karcie {name}")
                pattern = found.group(1)
                for form in forms:
                    for target in ("T1", "[Wątek A](t3-thread://env/env%3AT1)"):
                        with self.subTest(client=client, form=form, target=target):
                            match = re.match(pattern, f"{form} {target}")
                            if match is None:
                                self.fail("wzorzec nie przyjął poprawnej komendy")
                            self.assertEqual(match.groups()[-1], target)
                for wrong in (
                    f"nie rób {name}", f"{name} nie działa dla T1, dlaczego?", f"{name} T1",
                    f"/{name}", f"/{name}-x T1", f"/inny:{name} T1", f"/kit-ai:{name} A, ale nie ruszaj T1",
                ):
                    with self.subTest(client=client, wrong=wrong):
                        self.assertNotRegex(wrong, pattern)

    def test_direct_command_and_freshness_use_original_message(self) -> None:
        for verb in ("pause", "resume"):
            card = (AGENTS / f"thread-{verb}.md").read_text(encoding="utf-8")
            gate = card[:card.index("1. ")]
            for token in ("bez `senderThreadId`", "czas oryginału ostatniego przyjętego",
                          "polecenia pauzy lub wznowienia", "czas oryginału w historii"):
                self.assertIn(token, gate)

    def test_paused_thread_ignores_wakeups_in_later_turns(self) -> None:
        card = (AGENTS / "thread-pause.md").read_text(encoding="utf-8")
        for token in ("Pauza działa od odczytania polecenia", "Nie zaczynaj kolejnej", "ignoruj ticki",
                      "Wyjątek to jawne polecenie użytkownika `thread-resume`", "w kolejnych turach"):
            self.assertIn(token, card)
        self.assertLess(card.index("ignoruj ticki"), card.index("PAUSING"))

    def test_watchdog_needs_matching_run_context(self) -> None:
        source = (ROOT / "src/guides/issue_run.py").read_text(encoding="utf-8")
        self.assertIn("`kit-ai run watchdog --ctx {ctx} --status <thread.status>`", source)
        for verb in ("pause", "resume"):
            card = (AGENTS / f"thread-{verb}.md").read_text(encoding="utf-8")
            self.assertIn("`kit-ai run watchdog --ctx <CTX> --status` z pełną ścieżką tego CTX", card)
