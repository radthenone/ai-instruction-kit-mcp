"""Komenda `design-files` (#659): dwa tryby, odmowa przy `editing: code`, `meta.ref`, kopie canvasów, PR przy `pull`, tylko Claude."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from test_bootstrap import _BootstrapTestCase

from guides.bootstrap import run_bootstrap, stage_shared_agents

KIT_ROOT = Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
TEMPLATE = AGENTS / "design-files.md"
MODULE = KIT_ROOT / "modules" / "architecture" / "design-link.md"
AUDIT = AGENTS / "design-audit.md"
DESIGN_DOCS = KIT_ROOT / "website" / "docs" / "design"
CLAUDE_BLOCK = re.compile(r"<!-- clients: claude -->\n(.*?)<!-- /clients -->", re.DOTALL)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _rows(text: str, prefix: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(prefix)]


def _section(text: str, heading: str) -> str:
    """Tekst od nagłówka `## <heading>` do następnego nagłówka `##`."""
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end == -1 else text[start:end]


class TestDesignFilesTemplate(unittest.TestCase):
    """Szablon `design-files`: dwa tryby, odmowa przy `editing: code`, `meta.ref`, odświeżenie kopii, PR przy `pull`."""

    def test_frontmatter_is_client_tier_and_claude_only(self) -> None:
        head = _read(TEMPLATE).split("\n---\n", 1)[0]
        self.assertIn("name: @KIT_NAME_PREFIX@design-files", head)
        self.assertIn("tier: client", head)
        self.assertIn("clients: claude", head)

    def test_describes_push_and_pull_modes(self) -> None:
        text = _read(TEMPLATE)
        self.assertIn("## Tryb `push` (repo → DS)", text)
        self.assertIn("## Tryb `pull` (DS → repo)", text)

    def test_refuses_both_modes_for_editing_code(self) -> None:
        text = _read(TEMPLATE)
        self.assertIn('"editing": "code"', text)
        self.assertIn("odmowa obu trybów", text)
        refusal = [block for block in CLAUDE_BLOCK.findall(text) if "/design-sync" in block]
        self.assertTrue(refusal, "wskazanie /design-sync musi być w bloku klienta Claude")

    def test_push_sets_meta_ref_and_source(self) -> None:
        text = _read(TEMPLATE)
        self.assertIn("meta.ref", text)
        self.assertIn("meta.source", text)

    def test_push_refreshes_canvas_copies_with_separate_consent(self) -> None:
        text = _read(TEMPLATE)
        push = _section(text, "## Tryb `push`")
        for needle in ("project/ds/", "tokens.json", "tokens.css", "designSystems", "copiedAt", "version", "„Install”"):
            self.assertIn(needle, push)
        self.assertIn("osobn", push)
        self.assertIn("zgod", push)

    def test_push_scope_covers_tokens_fonts_and_assets(self) -> None:
        push = _section(_read(TEMPLATE), "## Tryb `push`")
        for needle in ("`paths.design-tokens`", "`.ai/project.profile.yaml`", "type.fonts", "`assets`"):
            self.assertIn(needle, push)

    def test_pull_always_goes_through_pr(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        for needle in ("git-start", "git-commit", "git-end", "PR"):
            self.assertIn(needle, pull)

    def test_pull_copies_assets_byte_for_byte(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        for needle in ("read_asset", "blob", "bajt w bajt", "`assets`"):
            self.assertIn(needle, pull)

    def test_pull_writes_fonts_and_tokens_in_package_format(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        self.assertIn("type.fonts", pull)
        self.assertIn("`design-tokens`", pull)
        self.assertIn("w jej formacie", pull)

    def test_keeps_readme_and_pliki_group_untouched(self) -> None:
        text = _read(TEMPLATE)
        self.assertIn("README", text)
        self.assertIn("`Pliki`", text)

    def test_repo_read_only_in_push(self) -> None:
        self.assertIn("repo jest tylko do odczytu", _section(_read(TEMPLATE), "## Tryb `push`"))


class TestDesignFilesPushGuard(unittest.TestCase):
    """Strażnik `push` przy `visual: design` (#673): trzy stany tokenu wobec bazy `meta.ref`, domyślne pominięcie tokenów zmienionych w DS."""

    def test_push_compares_three_states_against_meta_ref_base(self) -> None:
        push = _section(_read(TEMPLATE), "## Tryb `push`")
        for needle in (
            "`meta.ref`",
            "`git show <sha>:<ścieżka>`",
            "DS teraz",
            "baza",
            "repo teraz",
            "zmieniony w DS",
            "zmieniony po obu stronach",
        ):
            self.assertIn(needle, push)

    def test_push_skips_ds_changed_tokens_by_default_and_points_to_pull(self) -> None:
        push = _section(_read(TEMPLATE), "## Tryb `push`")
        self.assertIn("domyślnie", push)
        self.assertIn("`@KIT_CMD_PREFIX@design-files pull`", push)
        self.assertIn("po wyraźnym wyborze", push)

    def test_push_without_meta_ref_has_no_base_and_asks_before_writing(self) -> None:
        push = _section(_read(TEMPLATE), "## Tryb `push`")
        self.assertIn("brak `meta.ref`", push)
        self.assertIn("bez bazy", push)
        self.assertIn("zanim zapisze", push)

    def test_guard_limited_to_visual_design(self) -> None:
        push = _section(_read(TEMPLATE), "## Tryb `push`")
        self.assertIn("`visual: design`", push)
        self.assertIn("`visual: code`", push)

    def test_push_both_sides_changed_keeps_ds_value_and_asks_for_explicit_overwrite(self) -> None:
        rows = _rows(_section(_read(TEMPLATE), "## Tryb `push`"), "   - **Zmieniony po obu stronach**")
        self.assertEqual(len(rows), 1)
        for needle in (
            "DS / baza / repo",
            "domyślnie",
            "zostaje wartość DS",
            "`@KIT_CMD_PREFIX@design-files pull`",
            "po wyraźnym wyborze",
            "DS = repo",
        ):
            self.assertIn(needle, rows[0])

    def test_push_normalizes_values_before_comparing(self) -> None:
        rows = _rows(_section(_read(TEMPLATE), "## Tryb `push`"), "   - **Normalizacja:**")
        self.assertEqual(len(rows), 1)
        for needle in (
            "`from-code.md`",
            "(krok 4)",
            "małymi literami",
            "`{x}`",
            "`calc()`",
            "przed każdym porównaniem",
            "osobno w każdym motywie",
        ):
            self.assertIn(needle, rows[0])

    def test_push_names_unreachable_base_on_card(self) -> None:
        rows = _rows(_section(_read(TEMPLATE), "## Tryb `push`"), "   - **Baza:**")
        self.assertEqual(len(rows), 1)
        for needle in (
            "`git fetch origin <BASE>`",
            "`git rev-parse --is-shallow-repository`",
            "`git fetch --unshallow`",
            "nieosiągalna",
            "po cichu",
        ):
            self.assertIn(needle, rows[0])


class TestDesignFilesPullDerivedFiles(unittest.TestCase):
    """Pliki pochodne z paczki przy `pull` (#674): klucz `design-tokens-build`, komenda po zapisie paczki, gałęzie bez klucza i błędu."""

    def test_pull_reads_build_key_from_komendy_via_get_overlay(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        for needle in ("`design-tokens-build`", "„## Komendy”", "get_overlay"):
            self.assertIn(needle, pull)

    def test_card_shows_build_command_before_write(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        card = pull[pull.index("2. **Karta przed zapisem.**") : pull.index("3. **PR kita.**")]
        self.assertIn("design-tokens-build", card)
        self.assertIn("komend", card)

    def test_build_runs_after_package_write_and_before_commit(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        write = pull.index("zapis plików: paczka")
        derived = pull.index("pliki pochodne z paczki (krok 4)")
        commit = pull.index("`@KIT_CMD_PREFIX@git-commit`, review")
        self.assertLess(write, derived)
        self.assertLess(derived, commit)
        step = pull[pull.index("4. **Pliki pochodne z paczki") :]
        self.assertIn("Po zapisie paczki", step)
        self.assertIn("przed `@KIT_CMD_PREFIX@git-commit`", step)

    def test_branch_without_key_is_noted_on_card_and_hand_back(self) -> None:
        text = _read(TEMPLATE)
        phrase = "pliki pochodne: brak komendy `design-tokens-build`"
        self.assertIn(phrase, _section(text, "## Tryb `pull`"))
        self.assertIn(phrase, _section(text, "## Hand-back"))

    def test_build_failure_keeps_package_and_marks_pr_needs_local(self) -> None:
        text = _read(TEMPLATE)
        phrase = "pliki pochodne nieodświeżone: <pierwsza linia błędu>"
        pull = _section(text, "## Tryb `pull`")
        self.assertIn(phrase, pull)
        self.assertIn("body PR", pull)
        self.assertIn("needs-local", pull)
        self.assertIn(phrase, _section(text, "## Hand-back"))

    def test_failed_build_reverts_command_changes_before_commit(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        failed = pull[pull.index("**Komenda pada**") : pull.index("**Klucza nie ma:**")]
        for needle in (
            "git restore --",
            "rm --",
            "przed `@KIT_CMD_PREFIX@git-commit`",
            "`git checkout .`",
            "`git clean -f`",
        ):
            self.assertIn(needle, failed)

    def test_snapshots_separate_command_output_from_pull_files(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        intro = pull[pull.index("4. **Pliki pochodne") : pull.index("**Klucz jest:**")]
        for needle in (
            "status --porcelain -z -uall",
            "design-tokens-before",
            "design-tokens-after",
            "Przed komendą",
            "różnic",
            "sha256sum",
            "kolizj",
        ):
            self.assertIn(needle, intro)

    def test_unexpected_command_changes_stay_out_of_pr(self) -> None:
        text = _read(TEMPLATE)
        pull = _section(text, "## Tryb `pull`")
        success = pull[pull.index("**Klucz jest:**") : pull.index("**Komenda pada**")]
        self.assertNotIn("`*lock*`", pull)
        for needle in (
            "basename",
            "`bun.lock`",
            "`bun.lockb`",
            "`package-lock.json`",
            "`npm-shrinkwrap.json`",
            "`yarn.lock`",
            "`pnpm-lock.yaml`",
            "`uv.lock`",
            "`poetry.lock`",
            "`Cargo.lock`",
            "`Gemfile.lock`",
            "`composer.lock`",
            "`*.lock`",
            "nieoczekiwane zmiany komendy",
        ):
            self.assertIn(needle, success)
        self.assertIn("nieoczekiwane zmiany komendy", _section(text, "## Hand-back"))

    def test_status_snapshot_is_nul_separated_and_unquoted(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        intro = pull[pull.index("4. **Pliki pochodne") : pull.index("**Klucz jest:**")]
        for needle in ("core.quotePath=false", "-z", "NUL"):
            self.assertIn(needle, intro)

    def test_restore_comes_from_head_in_index_and_worktree(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        failed = pull[pull.index("**Komenda pada**") : pull.index("**Klucza nie ma:**")]
        for needle in (
            "git restore --staged --worktree --source=HEAD --",
            "git rm --cached --ignore-unmatch --",
            "rm --",
        ):
            self.assertIn(needle, failed)

    def test_empty_revert_list_runs_no_restore_or_rm(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        failed = pull[pull.index("**Komenda pada**") : pull.index("**Klucza nie ma:**")]
        self.assertIn("lista cofania jest pusta", failed)
        self.assertIn("nie wołasz ani `git restore`, ani `rm`", failed)

    def test_collision_on_failure_rewrites_pull_value_instead_of_restoring(self) -> None:
        pull = _section(_read(TEMPLATE), "## Tryb `pull`")
        failed = pull[pull.index("**Komenda pada**") : pull.index("**Klucza nie ma:**")]
        for needle in ("kolizj", "z DS", "kroku 1", "nie wracają do HEAD"):
            self.assertIn(needle, failed)

    def test_docs_name_build_key(self) -> None:
        komendy = _read(DESIGN_DOCS / "komendy.md")
        overlay = _read(KIT_ROOT / "website" / "docs" / "konfiguracja" / "overlay.md")
        self.assertIn("design-tokens-build", komendy)
        self.assertIn("design-tokens-build", overlay)


class TestDesignFilesModule(unittest.TestCase):
    """`arch:design-link`: reguła tokenów, pull jako jedyna droga DS → repo, zapis `assets` przez `design-files pull`."""

    def test_token_rule_names_both_push_routes(self) -> None:
        text = _read(MODULE)
        rule = next(line for line in text.splitlines() if "Tokeny mają jedno źródło" in line)
        self.assertIn("`/design-sync`", rule)
        self.assertIn("`design-files push`", rule)

    def test_pull_is_the_only_route_back_and_always_pr(self) -> None:
        text = _read(MODULE)
        self.assertIn("Jedyna droga DS → repo", text)
        self.assertIn("zawsze PR-em", text)

    def test_assets_writers_include_design_files_pull(self) -> None:
        rows = _rows(_read(MODULE), "| `assets` |")
        self.assertEqual(len(rows), 1)
        self.assertIn("`design-link`", rows[0])
        self.assertIn("`design-files pull`", rows[0])


class TestDesignFilesAuditActions(unittest.TestCase):
    """`design-audit`: akcje stanu syncu i „Tylko w DS” wskazują `design-files`."""

    def test_sync_states_point_to_design_files_push_inside_claude_block(self) -> None:
        text = _read(AUDIT)
        blocks = "".join(CLAUDE_BLOCK.findall(text))
        self.assertIn("design-files push", blocks)
        for state in ("Sync: wymaga syncu", "Sync: brak (DS edytowany ręcznie)", "kopia DS: stara"):
            self.assertIn(state, text)

    def test_only_in_ds_points_to_design_files_pull(self) -> None:
        lines = _read(AUDIT).splitlines()
        idx = next(i for i, line in enumerate(lines) if "**Tylko w DS**" in line)
        section = "\n".join(lines[idx : idx + 5])
        self.assertIn("design-files pull", section)


class TestDesignFilesDocs(unittest.TestCase):
    """Strona docs: komendy, proces, `design-json` i przegląd opisują `design-files`."""

    def test_komendy_documents_design_files_in_table_and_section(self) -> None:
        text = _read(DESIGN_DOCS / "komendy.md")
        self.assertIn("`/kit-ai:design-files", text)
        self.assertIn("## design-files", text)
        self.assertIn("/kit-ai:design-files push", text)
        self.assertIn("/kit-ai:design-files pull", text)

    def test_proces_step_seven_uses_push_before_design_sync(self) -> None:
        lines = _read(DESIGN_DOCS / "proces.md").splitlines()
        step_seven = next(i for i, line in enumerate(lines) if line.startswith("7. "))
        step_eight = next(i for i, line in enumerate(lines) if line.startswith("8. "))
        route_a = next(i for i, line in enumerate(lines) if line.lstrip().startswith("7a. "))
        route_b = next(i for i, line in enumerate(lines) if line.lstrip().startswith("7b. "))
        self.assertIn("`design-files push`", lines[route_a])
        self.assertIn("visual: design", lines[route_a])
        self.assertIn("/design-sync", lines[route_b])
        self.assertIn("editing: code", lines[route_b])
        self.assertLess(step_seven, route_a)
        self.assertLess(route_a, route_b)
        self.assertLess(route_b, step_eight)

    def test_design_json_names_design_files_pull_as_assets_writer(self) -> None:
        rows = [row for row in _rows(_read(DESIGN_DOCS / "design-json.md"), "| `assets` |") if "`design-link`" in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("`design-files pull`", rows[0])

    def test_przeglad_token_rule_names_both_directions(self) -> None:
        text = _read(DESIGN_DOCS / "przeglad.md")
        self.assertIn("`design-files push`", text)
        self.assertIn("`design-files pull`", text)


def _profile(root: Path, *, clients: str, web: str = "react") -> Path:
    (root / ".ai").mkdir(parents=True, exist_ok=True)
    (root / ".ai" / "project.profile.yaml").write_text(
        f"name: t\nclients: {clients}\nbackend: none\nweb: {web}\nmobile: none\n",
        encoding="utf-8",
    )
    return root


class TestDesignFilesInstall(_BootstrapTestCase):
    """Komenda jest tylko dla klienta Claude: pozostałe cele jej nie dostają."""

    def _run(self, workspace: Path, clients: str) -> None:
        _profile(workspace, clients=clients)
        run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients=clients)

    def test_claude_gets_design_files_and_others_do_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "claude,codex,opencode")
            self.assertTrue((workspace / ".claude" / "agents" / "design-files.md").is_file())
            self.assertTrue((workspace / ".claude" / "skills" / "kit-ai" / "skills" / "design-files" / "SKILL.md").is_file())
            others = [
                path
                for path in workspace.rglob("*")
                if path.is_file() and "design-files" in path.name and ".claude" not in path.parts
            ]
            self.assertEqual(others, [])

    def test_codex_only_project_has_no_design_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._run(workspace, "codex")
            leftovers = [path for path in workspace.rglob("*") if "design-files" in path.name]
            self.assertEqual(leftovers, [])


class TestDesignFilesPruneOtherClients(_BootstrapTestCase):
    """Sprzątanie klienta spoza Claude nie kasuje pliku użytkownika o nazwie kitowego agenta (#659)."""

    def test_prune_keeps_user_file_named_like_claude_only_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            _profile(workspace, clients="claude")
            user_skill = workspace / ".codex" / "skills" / "design-files" / "SKILL.md"
            user_skill.parent.mkdir(parents=True)
            user_skill.write_text("moj plik\n", encoding="utf-8")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            self.assertEqual(user_skill.read_text(encoding="utf-8"), "moj plik\n")

    def test_prune_still_removes_kit_codex_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            _profile(workspace, clients="codex,claude")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="codex,claude")
            kit_skills = sorted((workspace / ".codex" / "skills").glob("*/SKILL.md"))
            self.assertTrue(kit_skills)
            _profile(workspace, clients="claude")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            self.assertEqual([path for path in kit_skills if path.exists()], [])


class TestStageSharedAgentsClients(unittest.TestCase):
    """Filtr `clients:` we frontmatter agenta w `stage_shared_agents`, wzorem filtra `tier:`."""

    AGENT = "---\nname: design-files\ntier: client\nclients: claude\nmodel-tier: standard\n---\nbody\n"

    def _stage(self, tmp: Path, clients: set[str]) -> tuple[list[str], Path]:
        src = tmp / "src"
        src.mkdir()
        (src / "design-files.md").write_text(self.AGENT, encoding="utf-8")
        dest = tmp / "dest"
        skipped = stage_shared_agents(
            src_dir=src, dest_dir=dest, tiers={"client"}, clients=clients, headless_enabled=True
        )
        return skipped, dest

    def test_agent_skipped_for_other_clients(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skipped, dest = self._stage(Path(tmp), {"codex", "opencode"})
            self.assertEqual(skipped, ["design-files"])
            self.assertFalse((dest / "design-files.md").exists())

    def test_agent_kept_for_claude_without_frontmatter_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skipped, dest = self._stage(Path(tmp), {"claude", "codex"})
            self.assertEqual(skipped, [])
            self.assertFalse((dest / "design-files.md").exists())
            text = (dest / "claude" / "design-files.md").read_text(encoding="utf-8")
            self.assertNotIn("clients:", text)
            self.assertNotIn("tier:", text)
            self.assertNotIn("model-tier:", text)


if __name__ == "__main__":
    unittest.main()
