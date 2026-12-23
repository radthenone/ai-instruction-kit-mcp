"""``kit-ai night-ctx`` — deterministyczny nagłówek CTX nocy (#314).

Nagłówek ma znacznik generatora, ``Host:`` równe ``kit-ai host``, BASE wg wspólnej
reguły bazy, bramki szybkie z overlayu albo CI i język z Profilu. Wartości bez
deterministycznego źródła są jawnie oznaczone jako „założenie”.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import cli

KIT_ROOT = Path(__file__).resolve().parents[1]


def _run(*argv: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    out = io.StringIO()
    with (
        mock.patch.dict(os.environ, env or {}, clear=False),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(out),
    ):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=False
    )


def _init_repo(repo: Path, *, dev: str | None = "same", default: str = "main") -> None:
    """Repo z ``origin/<default>`` i opcjonalnie ``origin/dev``.

    ``dev="same"`` — dev na tej samej commitcie co default; ``"behind"`` — dev jest
    przodkiem default; ``"ahead"`` — dev ma własny commit; ``None`` — brak dev.
    """
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", default)
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if dev is not None:
        if dev == "ahead":
            _git(repo, "checkout", "-q", "-b", "dev")
            (repo / "dev.txt").write_text("d\n", encoding="utf-8")
            _git(repo, "add", "dev.txt")
            _git(repo, "commit", "-q", "-m", "dev")
            dev_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
            _git(repo, "checkout", "-q", default)
        elif dev == "behind":
            dev_sha = base
            (repo / "main.txt").write_text("m\n", encoding="utf-8")
            _git(repo, "add", "main.txt")
            _git(repo, "commit", "-q", "-m", "main")
            base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        else:
            dev_sha = base
        _git(repo, "update-ref", "refs/remotes/origin/dev", dev_sha)
    _git(repo, "update-ref", f"refs/remotes/origin/{default}", base)
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{default}")


def _write_overlay(repo: Path, *, base: str | None = None, commands: tuple[str, ...] = ()) -> None:
    (repo / ".ai").mkdir(parents=True, exist_ok=True)
    lines = ["# Overlay projektu"]
    if base:
        lines.append(f"base: {base}")
    if commands:
        lines += ["", "## Komendy", *(f"- {c}" for c in commands)]
    (repo / ".ai" / "project.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_profile(repo: Path, *, language: str = "pl") -> None:
    (repo / ".ai").mkdir(parents=True, exist_ok=True)
    (repo / ".ai" / "project.profile.yaml").write_text(
        f"name: demo\nlanguage: {language}\nbackend: none\nweb: none\nmobile: none\n",
        encoding="utf-8",
    )


class NightCtxTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "repo"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _ctx(self, *, env: dict[str, str] | None = None) -> str:
        code, out = _run("night-ctx", str(self.repo), env=env or {"KIT_HOST_PROFILE": "vps"})
        self.assertEqual(code, 0, out)
        return out

    def test_marker_and_host_from_override(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        for host in ("vps", "local"):
            with self.subTest(host=host):
                out = self._ctx(env={"KIT_HOST_PROFILE": host, "GUIDES_HOST_PROFILE": ""})
                self.assertIn(f"<!-- kit-ai night-ctx v1 host={host} -->", out)
                self.assertIn(f"Host: `{host}`", out)

    def test_language_from_profile(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo, language="en")
        out = self._ctx()
        self.assertIn("Język: `en`", out)

    def test_base_from_overlay_wins(self) -> None:
        _init_repo(self.repo, dev="behind")
        _write_overlay(self.repo, base="release")
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("BASE: `release`", out)
        self.assertIn("base: z project.md", out)

    def test_active_dev_is_base(self) -> None:
        _init_repo(self.repo, dev="ahead")
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("BASE: `dev`", out)
        self.assertIn("dev aktywny", out)

    def test_dev_equal_to_default_is_base(self) -> None:
        _init_repo(self.repo, dev="same")
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("BASE: `dev`", out)
        self.assertIn("dev aktywny", out)

    def test_dev_behind_default_falls_back_to_default(self) -> None:
        _init_repo(self.repo, dev="behind")
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("BASE: `main`", out)
        self.assertIn("dev w tyle", out)

    def test_missing_dev_falls_back_to_default(self) -> None:
        _init_repo(self.repo, dev=None)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("BASE: `main`", out)
        self.assertIn("brak dev", out)

    def test_quick_gates_from_overlay(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo, commands=("Szybko: `make test-fast`",))
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("Bramki szybkie: `make test-fast`", out)
        self.assertIn("overlay", out)

    def test_header_gates_come_from_profile_like_kit_ai_gates(self) -> None:
        from guides.night_ctx import render_night_ctx

        _write_overlay(self.repo, commands=("Szybko: `make test-fast`",))
        _write_profile(self.repo)
        profile = self.repo / ".ai" / "project.profile.yaml"
        profile.write_text(
            profile.read_text(encoding="utf-8")
            + 'gates:\n  - paths: ["src/**"]\n    run: "make lint"\n  - paths: ["tests/**"]\n    run: "make lint"\n',
            encoding="utf-8",
        )
        out = render_night_ctx(self.repo, host="local")
        self.assertIn("Bramki szybkie: `make lint` — źródło: Profil (`gates:`)", out)
        profile.write_text(
            profile.read_text(encoding="utf-8") + '  - paths: ["src/**"]\n    run: "make smoke"\n    host: local\n',
            encoding="utf-8",
        )
        self.assertIn("`make lint`, `make smoke` —", render_night_ctx(self.repo, host="local"))
        self.assertNotIn("make smoke", render_night_ctx(self.repo, host="vps"))

    def test_quick_gates_merge_overlay_and_ci(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo, commands=("Szybko: `make test-fast`",))
        _write_profile(self.repo)
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: make lint\n      - run: make test-fast\n"
            "      - run: uv run python -m unittest discover -s tests\n",
            encoding="utf-8",
        )
        out = self._ctx()
        gates = next(ln for ln in out.splitlines() if ln.startswith("- Bramki szybkie:"))
        self.assertIn("`make test-fast`", gates)
        self.assertIn("`make lint`", gates)
        self.assertNotIn("unittest discover", gates)
        self.assertEqual(gates.count("`make test-fast`"), 1, gates)
        self.assertIn("overlay + CI", gates)

    def test_quick_gates_from_ci_without_overlay_commands(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - name: Lint\n        run: uv run ruff check .\n"
            "      - name: Deploy\n        run: ./deploy.sh\n",
            encoding="utf-8",
        )
        out = self._ctx()
        self.assertIn("uv run ruff check .", out)
        self.assertIn("CI", out)
        self.assertNotIn("deploy.sh", out)

    def _write_ci_with_test_step(self) -> None:
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  backend:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - name: Lint\n        run: task lints:backend:ruff:check\n"
            "      - name: Test\n        run: task test:backend-local -- src/\n",
            encoding="utf-8",
        )

    def _gates_line(self) -> str:
        out = self._ctx()
        return next(ln for ln in out.splitlines() if ln.startswith("- Bramki szybkie:"))

    def test_overlay_test_fast_replaces_ci_test_step(self) -> None:
        # #647: krok testowy z CI to pełny zestaw — lokalnie idzie `test-fast` z overlayu.
        _init_repo(self.repo)
        _write_overlay(
            self.repo,
            commands=(
                "test-fast backend: `uv run pytest -n auto --no-cov <ścieżki>`",
                "test-full backend: `uv run pytest --cov`",
            ),
        )
        _write_profile(self.repo)
        self._write_ci_with_test_step()
        gates = self._gates_line()
        self.assertIn("`uv run pytest -n auto --no-cov <ścieżki>`", gates)
        self.assertNotIn("task test:backend-local", gates)
        self.assertNotIn("uv run pytest --cov", gates)
        self.assertIn("`task lints:backend:ruff:check`", gates)

    def test_lint_step_on_tests_dir_and_formatted_test_full_entry(self) -> None:
        # Lint z katalogiem `tests` to nie krok testowy; `test-full` w backtickach też odpada.
        _init_repo(self.repo)
        _write_overlay(
            self.repo,
            commands=("`test-fast web`: `bun run test -- <ścieżki>`", "`test-full web`: `bun run test:coverage`"),
        )
        _write_profile(self.repo)
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - name: Lint\n        run: uv run ruff check src tests\n",
            encoding="utf-8",
        )
        gates = self._gates_line()
        self.assertIn("`uv run ruff check src tests`", gates)
        self.assertNotIn("test-full", gates)
        self.assertNotIn("test:coverage", gates)

    def test_ci_setup_steps_do_not_take_quick_gate_slots(self) -> None:
        # #650: kroki instalacji i setupu z CI odpadają przed limitem 4, więc lint zostaje.
        _init_repo(self.repo)
        _write_overlay(
            self.repo,
            commands=("test-fast backend: `uv run pytest -n auto --no-cov <ścieżki>`",),
        )
        _write_profile(self.repo)
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  backend:\n    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - name: System packages\n"
            "        run: sudo apt-get update && sudo apt-get install -y libpango-1.0-0\n"
            "      - name: Sync\n        run: uv sync --frozen --all-extras\n"
            "      - name: Frontend\n        run: npm ci\n"
            "      - name: Install hooks\n        run: pre-commit install\n"
            "      - name: Setup tooling\n        run: make tools\n"
            "      - name: Lint\n        run: task lints:backend:ruff:check\n",
            encoding="utf-8",
        )
        gates = self._gates_line()
        self.assertIn("`uv run pytest -n auto --no-cov <ścieżki>`", gates)
        self.assertIn("`task lints:backend:ruff:check`", gates)
        for setup in ("apt-get", "uv sync", "npm ci", "pre-commit install", "make tools"):
            self.assertNotIn(setup, gates)

    def test_ci_setup_commands_are_not_quick_gates(self) -> None:
        # #650: każda komenda instalacji / setupu z listy odpada, lint zostaje.
        setup = (
            "sudo apt-get update",
            "apt install -y jq",
            "uv sync --frozen",
            "uv pip install -r requirements.txt",
            "pip install -e .",
            "npm install",
            "pnpm install --frozen-lockfile",
            "bun install",
            "yarn install --immutable",
            "poetry install --no-root",
            "corepack enable",
        )
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        steps = "".join(f"      - run: {cmd}\n" for cmd in setup)
        (workflows / "ci.yml").write_text(
            "name: CI\non: [pull_request]\njobs:\n  backend:\n    runs-on: ubuntu-latest\n"
            "    steps:\n" + steps + "      - run: task lints:backend:ruff:check\n",
            encoding="utf-8",
        )
        gates = self._gates_line()
        self.assertIn("`task lints:backend:ruff:check`", gates)
        for cmd in setup:
            self.assertNotIn(cmd, gates)

    def test_ci_test_step_without_overlay_gets_default_pytest(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        self._write_ci_with_test_step()
        gates = self._gates_line()
        # #776: linia bramek = wynik `kit-ai gates`; podpowiedź testów (#647) ma osobną linię.
        self.assertNotIn("pytest <pliki", gates)
        self.assertNotIn("task test:backend-local", gates)
        self.assertIn("- Testy ticketu: `pytest <pliki dotknięte ticketem>` — źródło: założenie", self._ctx())

    def test_overlay_without_test_fast_still_gets_default_pytest(self) -> None:
        # #647: bez wpisu `test-fast` w overlayu bramką testów wraca domyślny pytest,
        # nawet gdy overlay ma inne komendy (np. lint).
        _init_repo(self.repo)
        _write_overlay(self.repo, commands=("Lint: `make lint`", "test-full backend: `make test`"))
        _write_profile(self.repo)
        self._write_ci_with_test_step()
        gates = self._gates_line()
        self.assertIn("`make lint`", gates)
        self.assertNotIn("make test", gates)
        self.assertIn("- Testy ticketu: `pytest <pliki dotknięte ticketem>`", self._ctx())

    def test_header_gates_equal_kit_ai_gates_with_empty_gates_block(self) -> None:
        from guides.issue_run import evaluate_gates
        from guides.night_ctx import derived_gates, render_night_ctx

        _write_overlay(self.repo, commands=("Lint: `make lint`",))
        _write_profile(self.repo)
        self._write_ci_with_test_step()
        overlay = (self.repo / ".ai" / "project.md").read_text(encoding="utf-8")
        result = evaluate_gates(["a.py"], "dev", overlay_text=overlay, fallback=derived_gates(self.repo, overlay))
        expected = ", ".join(f"`{check['command']}`" for check in result["checks"])
        self.assertIn(f"- Bramki szybkie: {expected} — źródło:", render_night_ctx(self.repo, host="local"))

    def test_no_sources_marks_assumption(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("założenie", out)

    def test_header_says_full_suite_only_in_ci(self) -> None:
        _init_repo(self.repo)
        _write_overlay(self.repo)
        _write_profile(self.repo)
        out = self._ctx()
        self.assertIn("Pełny zestaw testów: tylko CI", out)


class TestNightCtxGit(unittest.TestCase):
    def test_git_subprocess_uses_utf8_and_replace(self) -> None:
        from guides.night_ctx import _git

        with mock.patch("subprocess.run") as fake_run:
            fake_run.return_value = subprocess.CompletedProcess([], 0, "main\n", "")
            res = _git(Path("/fake/repo"), "symbolic-ref", "HEAD")

        fake_run.assert_called_once()
        kwargs = fake_run.call_args.kwargs
        self.assertEqual(kwargs.get("encoding"), "utf-8")
        self.assertEqual(kwargs.get("errors"), "replace")
        self.assertEqual(res, "main")


if __name__ == "__main__":
    unittest.main()
