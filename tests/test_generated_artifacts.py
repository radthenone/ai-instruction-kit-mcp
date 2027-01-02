"""
Spójność artefaktów generowanych z jednego źródła.

Dwie luki, które ten moduł zamyka:

1. Wpis w `manifest.yaml` może wskazywać na nieistniejący plik — dotąd ujawniało
   się to dopiero przy `get_module()` u użytkownika.
2. To repo dogfooduje własny kit: `.claude/agents/` i plugin
   `.claude/skills/kit-ai/` to kopie `templates/shared/agents/`, a `.claude/skills/`
   to kopie `templates/shared/skills/`. Dodanie agenta albo skilla bez
   regeneracji kopii przechodziło CI niezauważone.

Parytet kopii sprawdzamy **wywołując prawdziwy bootstrap**, a nie powtarzając tu
jego logikę transformacji — test powtarzający kod produkcyjny powtórzyłby też
jego błędy.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

# Jedno źródło wykrywania Git Basha — to samo, którego używa test_shell_suites.
from _shell import is_ci, posix_path, resolve_bash

from guides.command_selection import blocked_domain_skills
from guides.manifest import find_kit_root, load_manifest

KIT_ROOT = find_kit_root(Path(__file__))

# Katalogi `.claude/`, które bootstrap wypełnia wyłącznie agentami kita — tylko tu
# nadmiarowy plik dowodzi sieroty.
DOGFOOD_DIRS = (".claude/agents",)
PLUGIN_SKILLS_DIR = ".claude/skills/kit-ai/skills"

# Kopia agenta u każdego klienta z Profilu repo, którą trzymamy w gicie. Dawniej test
# patrzył tylko na `.claude/` i Codex/OpenCode rozjeżdżały się po cichu
# (night-run bez heartbeatu, brak /headless). Antygravity (`.agents/skills/`) jest w
# .gitignore — nie ma czego porównywać.
DOGFOOD_AGENT_PATHS = (
    ".claude/agents/{name}.md",
    ".claude/skills/kit-ai/skills/{name}/SKILL.md",
    ".codex/skills/{name}/SKILL.md",
    ".opencode/commands/kit-ai/{name}.md",
)

# Skille ze wspólnego źródła sprawdzamy tylko w `.claude/skills/`. `.agents/skills/`
# jest w .gitignore z dobrego powodu — lądują tam też skille instalowane spoza kita
# (npx skills add), więc kopii kitowych po prostu tam nie śledzimy.
#
# Odwrotności — testu "katalog bez źródła w shared to sierota" — tu nie ma i mieć
# nie może: `.claude/skills/` dzielimy z tymi samymi obcymi skillami (np. wygenerowany
# `ai-instruction-kit-mcp`), więc nadmiarowy katalog nie jest dowodem na nic.
DOGFOOD_SKILL_DIR = ".claude/skills"

# Guardraile mają jedno źródło (templates/shared/guards) i trafiają do katalogu
# hooków każdego klienta, który potrafi je egzekwować. Kopia w tym repo musi być
# identyczna ze źródłem — inaczej klienci rozjeżdżają się na polityce,
# co jest dokładnie tą luką, dla której guardraile trafiły do shared.
GUARD_COPIES: tuple[tuple[str, str], ...] = (
    (".claude/hooks", "git-guard.mjs"),
    (".claude/hooks", "sensitive-files-guard.mjs"),
    (".claude/hooks", "invoke-hook.js"),
    (".claude/hooks", "bash-guard.mjs"),
    (".claude/hooks", "linters-guard.mjs"),
    (".claude/hooks", "rtk-check.mjs"),
    (".claude/hooks", "kit-doctor-reminder.mjs"),
    (".claude/hooks", "retro-session-end.mjs"),
    (".claude/hooks", "subagent-remote-guard.mjs"),
    (".claude/hooks", "read-range-guard.mjs"),
    (".codex/hooks", "kit-doctor-reminder.mjs"),
)


class TestManifestPaths(unittest.TestCase):
    """Każdy moduł z rejestru musi mieć plik na dysku."""

    def test_every_module_path_exists(self) -> None:
        """Literówka w `path:` nie może przejść do wydania."""
        manifest = load_manifest(KIT_ROOT)
        missing = sorted(
            f"{module_id} -> {info.path.relative_to(KIT_ROOT)}"
            for module_id, info in manifest.modules.items()
            if not info.path.is_file()
        )
        self.assertEqual(missing, [], msg=f"moduły bez pliku: {missing}")


class TestDogfoodCopies(unittest.TestCase):
    """Kopie agentów w tym repo == to, co wygenerowałby bootstrap."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.mkdtemp(prefix="kit-dogfood-")
        target = Path(cls._tmp) / "generated"
        boot = KIT_ROOT / "scripts" / "bootstrap-project.sh"
        # Ten sam Profil co repo kita — od jego Tierów zależy, którzy agenci się instalują.
        (target / ".ai").mkdir(parents=True)
        profile = KIT_ROOT / ".ai" / "project.profile.yaml"
        shutil.copy2(profile, target / ".ai" / "project.profile.yaml")
        clients = yaml.safe_load(profile.read_text(encoding="utf-8"))["clients"]

        # Windows nie umie odpalić `.sh` przez CreateProcess (WinError 193) — bootstrap
        # trzeba podać bashowi jawnie, tak samo jak robią to pozostałe suity.
        bash = resolve_bash()
        if not bash:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            if is_ci():
                raise AssertionError("brak bash na CI — parytet kopii musi być sprawdzony")
            raise unittest.SkipTest("brak bash — pomijam parytet kopii")

        result = subprocess.run(
            [
                bash,
                "--noprofile",
                "--norc",
                posix_path(boot),
                str(target),
                "--clients",
                clients,
                "--from",
                str(KIT_ROOT),
            ],
            capture_output=True,
            text=True,
            # Windows dekoduje stdout dzieci Pythona jako cp1250 — jak w `run_bootstrap`.
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        if result.returncode != 0:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise AssertionError(f"bootstrap nie wystartował ({result.returncode}): {result.stderr}")
        cls.generated = target

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _shared_agents(self) -> list[Path]:
        agents = sorted((KIT_ROOT / "templates" / "shared" / "agents").glob("*.md"))
        self.assertNotEqual(agents, [], msg="brak agentów w templates/shared/agents")
        return agents

    def test_copies_match_bootstrap_output(self) -> None:
        """Każdy shared agent ma w repo kopię identyczną z wygenerowaną."""
        stale: list[str] = []
        for agent in self._shared_agents():
            for pattern in DOGFOOD_AGENT_PATHS:
                rel = pattern.format(name=agent.stem)
                in_repo = KIT_ROOT / rel
                expected = self.generated / rel
                if not expected.is_file():
                    # Agent Tieru, którego Profil repo nie wybiera — kopii ma nie być.
                    if in_repo.is_file():
                        stale.append(f"{rel} — kopia agenta spoza Tierów Profilu")
                elif not in_repo.is_file():
                    stale.append(f"{rel} — brak kopii w repo")
                elif in_repo.read_text(encoding="utf-8") != expected.read_text(encoding="utf-8"):
                    stale.append(f"{rel} — kopia rozjechała się ze źródłem")
        self.assertEqual(stale, [], msg="uruchom `kit-ai reload` w repo kita: " + "; ".join(stale))

    def test_profile_matches_bootstrap_output(self) -> None:
        """Bootstrap dopisuje do Profilu blok `agents:` — Profil repo musi go już mieć."""
        rel = ".ai/project.profile.yaml"
        self.assertEqual(
            (KIT_ROOT / rel).read_text(encoding="utf-8"),
            (self.generated / rel).read_text(encoding="utf-8"),
            msg="uruchom `kit-ai reload` w repo kita",
        )

    def test_guard_copies_match_shared_source(self) -> None:
        """Hook u klienta == plik w `templates/shared/guards/` po podstawieniu prefiksu."""
        import sys
        sys.path.insert(0, str(KIT_ROOT / "scripts"))
        from command_prefix import read_values, resolve
        source_dir = KIT_ROOT / "templates" / "shared" / "guards"
        manifest = KIT_ROOT / "manifest.yaml"
        stale: list[str] = []
        for rel_dir, name in GUARD_COPIES:
            source = source_dir / name
            self.assertTrue(source.is_file(), msg=f"brak źródła {source}")
            in_repo = KIT_ROOT / rel_dir / name
            if not in_repo.is_file():
                stale.append(f"{rel_dir}/{name} — brak kopii w repo")
            else:
                client_raw = rel_dir.strip(".").split("/")[0]
                client = "antigravity" if client_raw == "agents" else client_raw
                sigil, namespace, name_prefix = read_values(manifest, client)
                expected_text = resolve(source.read_text(encoding="utf-8"), sigil=sigil, namespace=namespace, name_prefix=name_prefix)
                if in_repo.read_text(encoding="utf-8") != expected_text:
                    stale.append(f"{rel_dir}/{name} — kopia rozjechała się ze źródłem")
        self.assertEqual(
            stale,
            [],
            msg="uruchom bootstrap na tym repo: " + "; ".join(stale),
        )

    def test_guard_copies_match_bootstrap_output(self) -> None:
        """To samo, ale względem tego, co naprawdę instaluje bootstrap."""
        stale = [
            f"{rel_dir}/{name}"
            for rel_dir, name in GUARD_COPIES
            if (KIT_ROOT / rel_dir / name).read_bytes()
            != (self.generated / rel_dir / name).read_bytes()
        ]
        self.assertEqual(stale, [], msg=f"kopie niezgodne z bootstrapem: {stale}")

    def test_codex_does_not_get_claude_only_guards(self) -> None:
        """bash-guard, linters-guard, rtk-check, subagent-remote-guard i read-range-guard sa tylko dla Claude Code (#63, #403, #785)."""
        for name in (
            "bash-guard.mjs",
            "linters-guard.mjs",
            "rtk-check.mjs",
            "subagent-remote-guard.mjs",
            "read-range-guard.mjs",
        ):
            self.assertFalse((self.generated / ".codex/hooks" / name).exists(), name)

    def test_issue_run_lean_settings_copy(self) -> None:
        """Zestaw nocy (#783, #808): kopia w repo == bootstrap, bez blokady serwerów i pluginów, których używa procedura."""
        import json

        rel = ".claude/issue-run-settings.json"
        generated = (self.generated / rel).read_bytes()
        self.assertEqual((KIT_ROOT / rel).read_bytes(), generated, msg="uruchom `kit-ai reload` w repo kita")
        lean = json.loads(generated)
        denied = {entry["serverName"] for entry in lean["deniedMcpServers"]}
        self.assertTrue({"mikrus", "wmux", "headroom", "claude-artifacts"} <= denied)
        self.assertFalse({"kit-ai-mcp", "t3-code", "codegraph"} & denied)
        plugins = lean["enabledPlugins"]
        self.assertEqual(set(plugins.values()), {False})  # zestaw tylko wyłącza, niczego nie włącza użytkownikowi
        names = {plugin.split("@")[0] for plugin in plugins}
        self.assertTrue({"caveman", "ponytail"} <= names)
        self.assertFalse({"superpowers", "kit-ai", "context7", "github"} & names)

    def test_no_legacy_guards_left(self) -> None:
        """Guards v1 (gate-*) nie moga wrocic ani do szablonow, ani do kopii w repo."""
        for rel in (".claude/hooks", ".codex/hooks", "templates/shared/guards"):
            for name in ("gate-destructive.sh", "gate-push.sh", "gate-file-writes.mjs"):
                self.assertFalse((KIT_ROOT / rel / name).exists(), f"{rel}/{name}")
                self.assertFalse((self.generated / rel / name).exists(), f"{rel}/{name}")

    def _shared_skills(self) -> list[Path]:
        return sorted(
            path.parent for path in (KIT_ROOT / "templates" / "shared" / "skills").glob("*/SKILL.md")
        )

    def test_skill_copies_match_bootstrap_output(self) -> None:
        """Każdy aktywny shared skill ma w repo kopię identyczną z wygenerowaną; domenowych spoza Profilu brak."""
        profile_text = (KIT_ROOT / ".ai" / "project.profile.yaml").read_text(encoding="utf-8")
        blocked = blocked_domain_skills(profile_text, KIT_ROOT)
        stale: list[str] = []
        for skill in self._shared_skills():
            rel = f"{DOGFOOD_SKILL_DIR}/{skill.name}/SKILL.md"
            in_repo = KIT_ROOT / rel
            expected = self.generated / rel
            if skill.name in blocked:
                if expected.is_file():
                    stale.append(f"{rel} — bootstrap zainstalował skill zablokowany domeną")
                if in_repo.is_file():
                    stale.append(f"{rel} — kopia skilla spoza domen Profilu")
                continue
            self.assertTrue(expected.is_file(), msg=f"bootstrap nie zainstalował {rel}")
            if not in_repo.is_file():
                stale.append(f"{rel} — brak kopii w repo")
            elif in_repo.read_text(encoding="utf-8") != expected.read_text(encoding="utf-8"):
                stale.append(f"{rel} — kopia rozjechała się ze źródłem")
        self.assertEqual(
            stale,
            [],
            msg="uruchom bootstrap na tym repo albo zregeneruj kopie: " + "; ".join(stale),
        )

    def test_no_orphan_copies(self) -> None:
        """Kopia bez odpowiednika w shared to pozostałość po usuniętym agencie."""
        known = {agent.name for agent in self._shared_agents()}
        known_stems = {agent.stem for agent in self._shared_agents()}
        orphans = sorted(
            f"{rel_dir}/{found.name}"
            for rel_dir in DOGFOOD_DIRS
            for found in (KIT_ROOT / rel_dir).glob("*.md")
            if found.name not in known
        )
        orphans += sorted(
            f"{PLUGIN_SKILLS_DIR}/{found.parent.name}"
            for found in (KIT_ROOT / PLUGIN_SKILLS_DIR).glob("*/SKILL.md")
            if found.parent.name not in known_stems
        )
        self.assertEqual(orphans, [], msg=f"kopie bez źródła w shared: {orphans}")


class TestProjectAgentsNeverWriteModules(unittest.TestCase):
    """Agenci konfiguracji projektu piszą tylko do repo projektu — `modules/` kita jest poza ich zasięgiem (#124)."""

    def test_modules_only_mentioned_as_forbidden(self) -> None:
        negations = ("nie ", "nigdy", "nic ", "zakaz")
        for name in ("kit-project-begin", "kit-project-edit", "kit-check"):
            text = (KIT_ROOT / "templates" / "shared" / "agents" / f"{name}.md").read_text(encoding="utf-8")
            for line in text.splitlines():
                if re.search(r"(?<![\w])modules/", line):
                    with self.subTest(agent=name, line=line):
                        self.assertTrue(any(n in line.lower() for n in negations), line)


if __name__ == "__main__":
    unittest.main()
