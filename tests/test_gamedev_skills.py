"""Testy skilli domeny ``gamedev``: kopie, licencje, odsyłacze, degradacja OpenCode i instalacja (#868)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
KIT_ROOT = TESTS_DIR.parents[0]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(KIT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(KIT_ROOT / "scripts"))

from install_shared_skills import dropped_files, install_degraded, install_native  # noqa: E402
from test_bootstrap import _BootstrapTestCase, _snapshot  # noqa: E402

from guides import cli  # noqa: E402
from guides.command_selection import (  # noqa: E402
    SelectionError,
    blocked_domain_skills,
    effective_domains,
    installed_commands,
    managed_domain_skills_in_gitignore,
    parse_domains,
    prune_deselected,
    read_domain_skills,
    selected_commands,
    skipped_commands,
    unverified_domain_files,
)
from guides.manifest import load_manifest  # noqa: E402

SKILLS_ROOT = KIT_ROOT / "templates" / "shared" / "skills"
SOURCES_MD = SKILLS_ROOT / "SOURCES.md"

GAMEDEV_SKILLS = {
    "scripting-blender-scenes": {
        "commit": "cc5b5365da2aa162f5bf6586e506ab36255962be",
        "licenses": ("LICENSE",),
    },
    "gd-economy-balance": {
        "commit": "3e6bdee582390939274bb7561177f9bd7c61dc68",
        "licenses": ("LICENSE", "NOTICE.md"),
    },
    "web-game-playtest": {
        "commit": "2edd54a2af7234030770e862b155057df79988be",
        "licenses": ("LICENSE", "NOTICE"),
    },
    "isometric-ops": {
        "commit": "d15079fc3345d228f916de98cd7b9e1be68ce5f9",
        "licenses": ("LICENSE",),
    },
}

FORBIDDEN_REFS = (
    "gd-pacing-progression",
    "gd-ux-audit",
    "gd-playtest",
    "gd-prototype",
    "gd-design-review",
    "system_map.py",
    "PROJECT.md",
    "DECISIONS.md",
    "game-loop",
    "phaser-arcade-physics",
    "genart-ops",
    "threejs-ops",
    "color-ops",
    "frontend-design",
    "playwright-ops",
    "SKILL-RESOURCE-PROTOCOL.md",
)

GAME_COMMANDS_NINE = {
    "git-start",
    "git-check",
    "git-commit",
    "git-end",
    "cleanup",
    "kit-project-begin",
    "kit-project-edit",
    "create-task",
    "review-bugbot",
}


def _run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _skill_files(name: str) -> set[str]:
    base = SKILLS_ROOT / name
    return {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()}


def _set_profile_line(app: Path, key: str, line: str) -> None:
    profile = app / ".ai" / "project.profile.yaml"
    kept = [
        row
        for row in profile.read_text(encoding="utf-8").splitlines()
        if not row.startswith(f"{key}:")
    ]
    if line:
        kept.append(line)
    profile.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def _set_domains(app: Path, line: str) -> None:
    _set_profile_line(app, "domains", line)


def _load_script(path: Path, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestGamedevSkillSources(unittest.TestCase):
    """Kopie, licencje, spis źródeł, odsyłacze, ostrzeżenie OpenCode i skrypty."""

    def test_manifest_domain_skills_matches_loader(self) -> None:
        raw = read_domain_skills(KIT_ROOT)
        loaded = load_manifest(KIT_ROOT).domain_skills
        self.assertEqual(raw, loaded)
        self.assertEqual(set(raw["gamedev"]), set(GAMEDEV_SKILLS))

    def test_every_skill_has_licenses_and_sources_entry(self) -> None:
        self.assertTrue(SOURCES_MD.is_file())
        sources_text = SOURCES_MD.read_text(encoding="utf-8")
        for name, meta in GAMEDEV_SKILLS.items():
            with self.subTest(skill=name):
                skill_dir = SKILLS_ROOT / name
                self.assertTrue((skill_dir / "SKILL.md").is_file())
                for lic in meta["licenses"]:
                    self.assertTrue((skill_dir / lic).is_file(), f"brak {name}/{lic}")
                self.assertIn(name, sources_text)
                self.assertIn(meta["commit"], sources_text)

    def test_no_uninstalled_skill_references_in_docs_and_presets(self) -> None:
        for name in GAMEDEV_SKILLS:
            text = (SKILLS_ROOT / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                for forbidden in FORBIDDEN_REFS:
                    self.assertNotIn(forbidden, text)
                self.assertIsNone(re.search(r"\.\./", text), f"martwy link ../ w {name}/SKILL.md")
        iso_root = SKILLS_ROOT / "isometric-ops"
        doc_files = [
            *sorted((iso_root / "references").glob("*.md")),
            iso_root / "assets" / "palettes" / "three-tone-presets.json",
        ]
        for path in doc_files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.relative_to(iso_root).as_posix()):
                for forbidden in FORBIDDEN_REFS:
                    self.assertNotIn(forbidden, text)

    def test_isometric_ops_states_project_docs_precedence(self) -> None:
        text = (SKILLS_ROOT / "isometric-ops" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("project's `docs/` take precedence", text)

    def test_apache_modified_file_has_notice_comment(self) -> None:
        text = (SKILLS_ROOT / "web-game-playtest" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Modified by ai-instruction-kit-mcp", text)

    def test_opencode_warning_lists_every_dropped_file(self) -> None:
        for name in GAMEDEV_SKILLS:
            skill_dir = SKILLS_ROOT / name
            expected = dropped_files(skill_dir)
            self.assertGreater(len(expected), 0, name)
            with self.subTest(skill=name), tempfile.TemporaryDirectory() as tmp:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    install_degraded(skill_dir, Path(tmp), "opencode")
                msg = err.getvalue()
                for rel in expected:
                    self.assertIn(rel, msg, f"brak {rel} w ostrzeżeniu OpenCode dla {name}")
                self.assertTrue((Path(tmp) / f"{name}.md").is_file())

    def test_domain_helpers_parse_validate_empty_and_extends(self) -> None:
        self.assertEqual(parse_domains("name: x\n"), set())
        self.assertEqual(parse_domains("domains:\nweb: none\n"), set())
        self.assertEqual(parse_domains("domains: []\n"), set())
        self.assertEqual(parse_domains("domains: gamedev\n"), {"gamedev"})
        self.assertEqual(parse_domains("domains: [gamedev]\n"), {"gamedev"})
        for bad in ("domains: [gamedev\nweb: none\n", "domains:\n  gamedev: true\n", "domains: all\n"):
            with self.subTest(bad=bad), self.assertRaises(SelectionError):
                parse_domains(bad)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.yaml"
            base.write_text("name: base\ndomains: [gamedev]\n", encoding="utf-8")
            child = Path(tmp) / "child.yaml"
            child_text = f"name: child\nextends: {base}\n"
            child.write_text(child_text, encoding="utf-8")
            self.assertEqual(effective_domains(child_text, KIT_ROOT, profile_path=child), {"gamedev"})
            self.assertEqual(blocked_domain_skills(child_text, KIT_ROOT, profile_path=child), set())

        self.assertEqual(blocked_domain_skills("name: x\n", KIT_ROOT), set(GAMEDEV_SKILLS))
        self.assertEqual(blocked_domain_skills("domains: []\n", KIT_ROOT), set(GAMEDEV_SKILLS))
        self.assertEqual(blocked_domain_skills("domains: [gamedev]\n", KIT_ROOT), set())

        game_profile = "name: game\nclients: claude\ndomains: [gamedev]\ncommands: [git, config, tasks]\n"
        expected = GAME_COMMANDS_NINE | set(GAMEDEV_SKILLS)
        self.assertEqual(selected_commands(game_profile, KIT_ROOT), expected)
        self.assertEqual(installed_commands(game_profile, KIT_ROOT), expected)

        skipped = skipped_commands(
            ["scripting-blender-scenes", "git-commit"],
            "name: x\nclients: claude\n",
            KIT_ROOT,
        )
        self.assertIn("scripting-blender-scenes", skipped)
        self.assertIn("gamedev", skipped["scripting-blender-scenes"])
        self.assertNotIn("git-commit", skipped)

    def test_unverified_domain_files_checks_batch_in_one_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            skill = app / ".claude/skills/isometric-ops/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("moje\n", encoding="utf-8")
            other = app / ".claude/agents/git-start.md"
            other.parent.mkdir(parents=True)
            other.write_text("kit\n", encoding="utf-8")
            rels = [".claude/skills/isometric-ops/SKILL.md", ".claude/agents/git-start.md"]
            self.assertEqual(
                unverified_domain_files(KIT_ROOT, app, rels),
                [".claude/skills/isometric-ops/SKILL.md"],
            )

    def test_install_protects_existing_domain_skill_files(self) -> None:
        skill_dir = SKILLS_ROOT / "isometric-ops"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native_dest = root / ".claude/skills"
            extra = native_dest / "isometric-ops/custom-note.md"
            extra.parent.mkdir(parents=True)
            extra.write_text("moje notatki\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                install_native(skill_dir, native_dest, "claude", root=root, protect_existing=True)
            self.assertEqual(extra.read_text(encoding="utf-8"), "moje notatki\n")
            self.assertFalse((native_dest / "isometric-ops/SKILL.md").exists())
            self.assertIn("kolizja", err.getvalue())

            oc_dest = root / ".opencode/commands/kit-ai"
            oc_file = oc_dest / "isometric-ops.md"
            oc_dest.mkdir(parents=True)
            oc_file.write_text("moja komenda opencode\n", encoding="utf-8")
            err_oc = io.StringIO()
            with contextlib.redirect_stderr(err_oc):
                install_degraded(skill_dir, oc_dest, "opencode", root=root, protect_existing=True)
            self.assertEqual(oc_file.read_text(encoding="utf-8"), "moja komenda opencode\n")
            self.assertIn("kolizja", err_oc.getvalue())

    def test_prune_without_stamp_uses_managed_gitignore_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            ref = Path(tmp) / "ref"
            rel = ".claude/skills/isometric-ops/SKILL.md"
            for base in (root, ref):
                p = base / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("tresc kita\n", encoding="utf-8")
            # Brak wpisu w .gitignore i brak stampu: plik zostaje.
            report_keep = prune_deselected(
                root, ref, ["isometric-ops"],
                stamp_only=["isometric-ops"],
                stamp_only_reasons={"isometric-ops": "brak domeny `gamedev` w Profilu"},
                managed_in_gitignore=managed_domain_skills_in_gitignore(root, ["isometric-ops"]),
            )
            self.assertTrue((root / rel).is_file())
            self.assertTrue(any("brak wpisu w stampie" in line for line in report_keep))

            # Jest wpis w zarządzanej sekcji kita w .gitignore: niezmieniona kopia znika.
            (root / ".gitignore").write_text(
                "# >>> instruction-kit >>>\n!.claude/skills/isometric-ops/\n# <<< instruction-kit <<<\n",
                encoding="utf-8",
            )
            managed = managed_domain_skills_in_gitignore(root, ["isometric-ops"])
            self.assertEqual(managed, {"isometric-ops"})
            prune_deselected(
                root, ref, ["isometric-ops"],
                stamp_only=["isometric-ops"],
                stamp_only_reasons={"isometric-ops": "brak domeny `gamedev` w Profilu"},
                managed_in_gitignore=managed,
            )
            self.assertFalse((root / rel).exists())

    def test_sheet_pack_preserves_semitransparent_rgba_without_mask(self) -> None:
        sheet_pack = (SKILLS_ROOT / "isometric-ops" / "scripts" / "sheet-pack.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('sheet.paste(crop, (f["x"], f["y"]))', sheet_pack)
        self.assertNotIn('sheet.paste(crop, (f["x"], f["y"]), crop)', sheet_pack)

    def test_blender_iso_rig_supports_blender5_and_fails_on_missing_passes(self) -> None:
        rig = _load_script(
            SKILLS_ROOT / "isometric-ops" / "assets" / "blender-iso-rig.py",
            "blender_iso_rig_test",
        )

        class _Socket:
            def __init__(self, name: str) -> None:
                self.name = name
                self.default_value = None

        class _OutputItems:
            def __init__(self) -> None:
                self._items: list[types.SimpleNamespace] = []

            def new(self, socket_type: str, name: str):
                item = types.SimpleNamespace(socket_type=socket_type, name=name)
                self._items.append(item)
                return item

            def __len__(self) -> int:
                return len(self._items)

            def __getitem__(self, idx: int):
                return self._items[idx]

        class _Node:
            def __init__(self, bl_idname: str) -> None:
                self.bl_idname = bl_idname
                self.name = bl_idname
                self.label = ""
                self.outputs = {"Image": _Socket("Image"), "Depth": _Socket("Depth"), "Normal": _Socket("Normal"), 0: _Socket("0"), 2: _Socket("2")}
                self.inputs = [_Socket(str(i)) for i in range(8)]
                self.format = types.SimpleNamespace(file_format="", color_mode="", color_depth="")
                self.file_output_items = _OutputItems()
                self.directory = ""

        class _Nodes(list):
            def get(self, name: str):
                return next((n for n in self if n.name == name), None)

            def new(self, bl_idname: str):
                if bl_idname == "CompositorNodeMixRGB":
                    raise RuntimeError("removed in Blender 5.0")
                node = _Node(bl_idname)
                self.append(node)
                return node

        class _Links(list):
            def new(self, src, dst) -> None:
                self.append((src, dst))

        created_groups: list[types.SimpleNamespace] = []

        def _new_group(name: str, type: str):
            grp = types.SimpleNamespace(
                name=name,
                type=type,
                nodes=_Nodes(),
                links=_Links(),
                interface=types.SimpleNamespace(new_socket=lambda **kw: None),
            )
            created_groups.append(grp)
            return grp

        scene = types.SimpleNamespace(
            compositing_node_group=None,
            view_layers=[types.SimpleNamespace(use_pass_z=False, use_pass_normal=False)],
            frame_current=1,
            render=types.SimpleNamespace(filepath=""),
        )
        fake_bpy = types.SimpleNamespace(
            app=types.SimpleNamespace(version=(5, 0, 0), background=True),
            context=types.SimpleNamespace(scene=scene),
            data=types.SimpleNamespace(
                node_groups=types.SimpleNamespace(new=_new_group),
                objects={"RenderPlatform": types.SimpleNamespace(rotation_euler=(0.0, 0.0, 0.0))},
            ),
            ops=types.SimpleNamespace(render=types.SimpleNamespace(render=lambda write_still=True: None)),
        )
        with tempfile.TemporaryDirectory() as tmp:
            depth_out, normal_out = rig.enable_controlnet_passes(fake_bpy, tmp)
            self.assertIsNotNone(depth_out)
            self.assertIsNotNone(normal_out)
            self.assertEqual(len(created_groups), 1)
            self.assertIs(scene.compositing_node_group, created_groups[0])

            fake_cam = types.SimpleNamespace(data=types.SimpleNamespace(ortho_scale=4.0))
            with (
                mock.patch.dict(sys.modules, {"bpy": fake_bpy, "mathutils": types.ModuleType("mathutils")}),
                mock.patch.object(rig, "build_rig", return_value=(fake_cam, None)),
                mock.patch.object(rig, "configure_render", return_value=None),
                mock.patch.object(sys, "argv", ["blender-iso-rig.py", "--", "--out", tmp, "--passes", "--json"]),
            ):
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                    rig.main()
                self.assertEqual(caught.exception.code, rig.EXIT_NOTHING)
                self.assertIn("MISSING_PASSES", out.getvalue())

    def test_bundled_offline_scripts_run(self) -> None:
        sim = SKILLS_ROOT / "gd-economy-balance" / "scripts" / "economy_sim.py"
        sample = SKILLS_ROOT / "gd-economy-balance" / "examples" / "sample_model.json"
        res = subprocess.run(
            [sys.executable, "-I", str(sim), "sim", str(sample), "--runs", "50", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertIn("stages", data)

        iso_check = SKILLS_ROOT / "isometric-ops" / "scripts" / "check-iso-facts.py"
        res_iso = subprocess.run(
            [sys.executable, str(iso_check), "--offline"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(res_iso.returncode, 0, res_iso.stdout + res_iso.stderr)


class TestGamedevSkillsBootstrap(_BootstrapTestCase, unittest.TestCase):
    """Instalacja, profil z commands:, legacy OpenCode, extends, domains [] i ochrona po stampie."""

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "app"

    def test_gamedev_domain_installs_all_files_and_removing_domain_prunes_them(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "all")
        self.assertEqual(code, 0, out)

        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp = json.loads((self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8"))
        for name in GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".codex" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp["copies"]))

        before_plain = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        after_plain = _snapshot(self.app)
        for rel in set(before_plain) | set(after_plain):
            if rel == ".ai/.kit-bootstrap.json":
                continue
            self.assertEqual(before_plain.get(rel), after_plain.get(rel), rel)

        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_game = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_game = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        for name in GAMEDEV_SKILLS:
            expected_files = _skill_files(name)
            for rel_dir in (".claude/skills", ".codex/skills", ".agents/skills"):
                dest = self.app / rel_dir / name
                actual_files = {
                    p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()
                }
                with self.subTest(skill=name, dest=rel_dir):
                    self.assertEqual(actual_files, expected_files)
            self.assertTrue((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").is_file())
            self.assertIn(f"!.claude/skills/{name}/", gitignore_game)
            self.assertIn(f"!.agents/skills/{name}/", gitignore_game)
            self.assertIn(f".claude/skills/{name}/SKILL.md", stamp_game["copies"])
            self.assertIn(f".codex/skills/{name}/SKILL.md", stamp_game["copies"])
            self.assertIn(f"UWAGA: skill {name} traci", out)
        self.assertIn("examples/sample_model.json", out)
        self.assertIn("modeling.md", out)

        own_skill = self.app / ".codex" / "skills" / "isometric-ops" / "SKILL.md"
        own_skill.write_text("moje lokalne zmiany\n", encoding="utf-8")

        _set_domains(self.app, "")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_after = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_after = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        self.assertEqual(own_skill.read_text(encoding="utf-8"), "moje lokalne zmiany\n")
        self.assertIn("brak domeny `gamedev` w Profilu", out)
        for name in GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore_after)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp_after["copies"]))
            if name != "isometric-ops":
                self.assertFalse((self.app / ".codex" / "skills" / name).exists())

    def test_recommended_game_profile_with_commands_gets_all_four_skills(self) -> None:
        code, out = _run_cli(
            "install", str(self.app), "--language", "pl", "--clients", "claude,codex,antigravity",
            "--commands", "git,config,tasks",
        )
        self.assertEqual(code, 0, out)
        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        for name in GAMEDEV_SKILLS:
            with self.subTest(skill=name):
                for rel_dir in (".claude/skills", ".codex/skills", ".agents/skills"):
                    self.assertTrue((self.app / rel_dir / name / "SKILL.md").is_file())
                self.assertIn(f"!.claude/skills/{name}/", (self.app / ".gitignore").read_text(encoding="utf-8"))
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in GAMEDEV_SKILLS:
            self.assertTrue((self.app / ".claude" / "skills" / name / "SKILL.md").is_file())

    def test_reload_and_remove_keep_legacy_opencode_and_unstamped_user_skills(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude,codex,opencode")
        self.assertEqual(code, 0, out)

        identical = self.app / ".claude" / "skills" / "scripting-blender-scenes" / "SKILL.md"
        identical.parent.mkdir(parents=True, exist_ok=True)
        identical.write_bytes((SKILLS_ROOT / "scripting-blender-scenes" / "SKILL.md").read_bytes())
        custom = self.app / ".codex" / "skills" / "gd-economy-balance" / "SKILL.md"
        custom.parent.mkdir(parents=True, exist_ok=True)
        custom.write_text("mój własny skill z upstreamu\n", encoding="utf-8")
        legacy_oc = self.app / ".opencode" / "command" / "isometric-ops.md"
        legacy_oc.parent.mkdir(parents=True, exist_ok=True)
        legacy_oc.write_text("moja stara komenda\n", encoding="utf-8")

        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertTrue(identical.is_file())
        self.assertTrue(custom.is_file())
        self.assertTrue(legacy_oc.is_file())
        self.assertIn("brak domeny `gamedev` w Profilu", out)
        self.assertIn("brak wpisu w stampie", out)

        # Włączenie `gamedev`: nie kasuje starej komendy OpenCode użytkownika ani jego katalogu.
        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertTrue(legacy_oc.is_file())
        self.assertEqual(custom.read_text(encoding="utf-8"), "mój własny skill z upstreamu\n")
        self.assertIn("kolizja", out)

        # `kit-ai remove` też nie usuwa żadnego z tych plików użytkownika.
        _set_domains(self.app, "domains: []")
        code, out = _run_cli("remove", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertTrue(custom.is_file())
        self.assertTrue(legacy_oc.is_file())
        self.assertIn("zostaje: brak zgodnego wpisu w stampie", out)

    def test_empty_domains_means_none_and_bad_syntax_stops_reload(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude")
        self.assertEqual(code, 0, out)
        _set_domains(self.app, "domains: []")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in GAMEDEV_SKILLS:
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())

        _set_domains(self.app, "domains: all")
        before = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertNotEqual(code, 0, out)
        self.assertIn("domains:", out)
        self.assertEqual(_snapshot(self.app), before)

    def test_extends_inherited_gamedev_installs_and_removes_skills(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude")
        self.assertEqual(code, 0, out)
        base = self.app / ".ai" / "base.yaml"
        base.write_text("name: base\ndomains: [gamedev]\n", encoding="utf-8")
        _set_profile_line(self.app, "extends", f"extends: {base}")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in GAMEDEV_SKILLS:
            self.assertTrue((self.app / ".claude" / "skills" / name / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
