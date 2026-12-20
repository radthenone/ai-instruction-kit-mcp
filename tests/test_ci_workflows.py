"""Kontrakty bezpieczeństwa i zakresu workflow GitHub Actions (#704)."""

from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> tuple[dict, str]:
    """Zwraca sparsowany workflow i jego tekst źródłowy."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    return yaml.safe_load(text), text


def _commands(workflow: dict) -> str:
    """Łączy komendy run wszystkich zadań workflow."""
    return "\n".join(
        step.get("run", "") for job in workflow["jobs"].values() for step in job.get("steps", [])
    )


def _uses(workflow: dict) -> list[str]:
    """Zwraca wszystkie zewnętrzne akcje użyte w workflow."""
    return [
        step["uses"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if "uses" in step
    ]


def _frontmatter(text: str) -> dict:
    """Zwraca sparsowany blok frontmatter szablonu Markdown."""
    _, block, _ = text.split("---\n", 2)
    return yaml.safe_load(block)


class TestCiWorkflow(unittest.TestCase):
    """Główny CI obejmuje gałęzie robocze, lint, macierz i Windows."""

    def setUp(self) -> None:
        self.workflow, self.text = _workflow("ci.yml")

    def test_push_branches_and_security_limits(self) -> None:
        """Push na dev i gałęziach Conventional uruchamia ograniczony, przerywalny CI."""
        # PyYAML (YAML 1.1) parsuje klucz `on` jako True.
        triggers = self.workflow[True]
        expected = {"dev", "feat/**", "fix/**", "chore/**", "docs/**", "refactor/**"}
        self.assertTrue(expected.issubset(set(triggers["push"]["branches"])))
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        self.assertEqual(
            self.workflow["concurrency"]["cancel-in-progress"],
            "${{ github.ref != 'refs/heads/master' && github.ref != 'refs/heads/dev' && github.ref != 'refs/heads/main' }}",
        )
        for name, job in self.workflow["jobs"].items():
            with self.subTest(job=name):
                self.assertIn("timeout-minutes", job)

    def test_locked_sync_linters_and_typecheck(self) -> None:
        """CI synchronizuje lock i uruchamia ruff, shellcheck oraz ty."""
        commands = _commands(self.workflow)
        self.assertIn("uv sync --locked", commands)
        self.assertIn("ruff check .", commands)
        self.assertIn("shellcheck --severity=warning scripts/*.sh tests/*.sh", commands)
        self.assertRegex(commands, r"\bty check\b")

    def test_python_matrix_and_windows_smoke(self) -> None:
        """Pełne testy mają macierz Pythona, a Windows ma lekki smoke/unit."""
        matrix_jobs = [
            job
            for job in self.workflow["jobs"].values()
            if "python-version" in job.get("strategy", {}).get("matrix", {})
        ]
        self.assertEqual(len(matrix_jobs), 1)
        self.assertEqual(
            matrix_jobs[0]["strategy"]["matrix"]["python-version"],
            ["3.11", "3.12", "3.13"],
        )
        windows = [
            job for job in self.workflow["jobs"].values() if job["runs-on"] == "windows-latest"
        ]
        self.assertEqual(len(windows), 1)
        commands = _commands({"jobs": {"windows": windows[0]}})
        self.assertIn(
            "tests.test_resolver tests.test_manifest_mappings tests.test_mcp_compat", commands
        )
        self.assertIn("MCPServer", commands)


class TestWorkflowSecurity(unittest.TestCase):
    """Workflow automatyzacji ma przypięte akcje i kontrolę zaufania."""

    def test_all_actions_are_pinned_to_commit_sha(self) -> None:
        """Każda zewnętrzna akcja we wszystkich workflow używa pełnego SHA zamiast tagu."""
        workflows = sorted(WORKFLOWS.glob("*.y*ml"))
        self.assertTrue(workflows)
        for path in workflows:
            with self.subTest(workflow=path.name):
                workflow, _ = _workflow(path.name)
                uses = _uses(workflow)
                self.assertTrue(uses)
                for action in uses:
                    self.assertRegex(action, r"^[\w./-]+@[0-9a-f]{40}$")

    def test_claude_checks_commenter_association(self) -> None:
        """Claude reaguje na tekst członka zespołu, a nie na autora wątku."""
        workflow, _ = _workflow("claude.yml")
        condition = workflow["jobs"]["claude"]["if"]
        role_check = 'contains(fromJson(\'["OWNER", "MEMBER", "COLLABORATOR"]\'), {})'
        for association in ("OWNER", "MEMBER", "COLLABORATOR"):
            self.assertIn(association, condition)
        for clause in condition.split("||"):
            if "issue_comment" in clause or "pull_request_review_comment" in clause:
                self.assertIn(role_check.format("github.event.comment.author_association"), clause)
            if "'issues'" in clause:
                self.assertIn(role_check.format("github.event.issue.author_association"), clause)
        self.assertNotIn("concurrency", workflow)
        self.assertIn("concurrency", workflow["jobs"]["claude"])
        self.assertFalse(workflow["jobs"]["claude"]["concurrency"]["cancel-in-progress"])
        self.assertIn("timeout-minutes", workflow["jobs"]["claude"])

    def test_pages_pins_zensical_and_timeouts(self) -> None:
        """Build dokumentacji używa wersji zensical i ma limity czasu."""
        workflow, text = _workflow("pages.yml")
        self.assertRegex(text, r"\bzensical==[0-9][^\s]*\s+build")
        for job in workflow["jobs"].values():
            self.assertIn("timeout-minutes", job)


class TestRepositoryMetadata(unittest.TestCase):
    """Lock, Dependabot, CodeQL i szablony są częścią kontraktu repo."""

    def test_dev_tools_are_pinned_and_locked(self) -> None:
        """Grupa dev przypina ruff i ty, a lock zawiera oba pakiety."""
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        dev = project["dependency-groups"]["dev"]
        lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
        for tool in ("ruff", "ty"):
            with self.subTest(tool=tool):
                self.assertTrue(any(item.startswith(f"{tool}==") for item in dev))
                self.assertIn(f'name = "{tool}"', lock)

    def test_dependabot_and_codeql_cover_python_and_actions(self) -> None:
        """Aktualizacje obejmują uv i Actions, a CodeQL analizuje Python i JS."""
        text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        dependabot = yaml.safe_load(text)
        ecosystems = {item["package-ecosystem"] for item in dependabot["updates"]}
        self.assertEqual(ecosystems, {"uv", "github-actions"})
        codeql, _ = _workflow("codeql.yml")
        languages = codeql["jobs"]["analyze"]["strategy"]["matrix"]["language"]
        self.assertEqual(set(languages), {"python", "javascript-typescript"})

    def test_github_templates_exist(self) -> None:
        """GitHub pokazuje szablony bug report i feature request oraz checklistę testów w PR."""
        issue_templates = ROOT / ".github" / "ISSUE_TEMPLATE"
        for name in ("bug_report.md", "feature_request.md"):
            with self.subTest(template=name):
                path = issue_templates / name
                self.assertTrue(path.is_file())
                frontmatter = _frontmatter(path.read_text(encoding="utf-8"))
                for field in ("name", "about", "title", "labels"):
                    self.assertIn(field, frontmatter)
        pull_request = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
        self.assertIn("## Podsumowanie", pull_request)
        self.assertIn("## Testy", pull_request)


if __name__ == "__main__":
    unittest.main()
