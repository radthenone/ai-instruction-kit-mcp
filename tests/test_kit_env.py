"""Start serwera z klonu bez instalacji i dogrywanie zależności w install/reload (#853)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    # _shell i test_bootstrap leżą obok testu; `python -m unittest tests.<moduł>` ich sam nie znajdzie.
    sys.path.insert(0, str(TESTS_DIR))
from _shell import is_ci  # noqa: E402
from test_bootstrap import KIT_ROOT, _BootstrapTestCase  # noqa: E402

from guides import cli, kit_env  # noqa: E402

CLIENT_FILES = {
    "claude": ".mcp.json",
    "codex": ".codex/config.toml",
    "antigravity": ".agents/mcp_config.json",
    "opencode": "opencode.json",
}
OLD_START = ["uv", "run", "--project", "/stary/klon", "guides-mcp", "--language", "pl"]
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


def _client_argv(workspace: Path, client: str) -> list[str]:
    """Komenda serwera kita z konfiguracji klienta."""
    text = (workspace / CLIENT_FILES[client]).read_text(encoding="utf-8")
    if client == "codex":
        entry = tomllib.loads(text)["mcp_servers"]["kit-ai-mcp"]
    elif client == "opencode":
        return json.loads(text)["mcp"]["servers"]["kit-ai-mcp"]["command"]
    else:
        entry = json.loads(text)["mcpServers"]["kit-ai-mcp"]
    return [entry["command"], *entry["args"]]


def _write_old_configs(workspace: Path) -> None:
    """Konfiguracje sprzed #853: `uv run` bez `--no-sync` i konsolowy `guides-mcp`."""
    command, *args = OLD_START
    server = {"command": command, "args": args}
    old = {
        "claude": json.dumps({"mcpServers": {"kit-ai-mcp": server}}),
        "antigravity": json.dumps({"mcpServers": {"kit-ai-mcp": server}}),
        "opencode": json.dumps(
            {"mcp": {"servers": {"kit-ai-mcp": {"type": "local", "command": OLD_START}}}}
        ),
        "codex": f'[mcp_servers.kit-ai-mcp]\ncommand = "{command}"\nargs = {json.dumps(args)}\n',
    }
    for client, text in old.items():
        path = workspace / CLIENT_FILES[client]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _quiet_main(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class TestSyncDependencies(unittest.TestCase):
    """`uv sync` zależności: kiedy rusza, z jakimi flagami i co mówi po błędzie."""

    def _sync(self, runner: mock.Mock, *, vps: bool = False, no_sync: str = "") -> str:
        with (
            mock.patch.dict(os.environ, {"UV_NO_SYNC": no_sync}),
            mock.patch.object(kit_env, "is_vps_host", return_value=vps),
            mock.patch.object(kit_env.subprocess, "run", runner),
        ):
            return kit_env.sync_dependencies(Path("/kit"))

    def test_installs_only_dependencies(self) -> None:
        """Pakiet kita zostaje nietknięty — inaczej uv podmieniałby zablokowany plik .exe."""
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        self.assertEqual(self._sync(runner), "")
        argv = runner.call_args.args[0]
        self.assertEqual(argv[:4], ["uv", "sync", "--project", str(Path("/kit"))])
        self.assertIn("--no-install-project", argv)
        self.assertIn("--frozen", argv)
        self.assertIn("--inexact", argv)

    def test_vps_and_uv_no_sync_install_nothing(self) -> None:
        for vps, no_sync in ((True, ""), (False, "1"), (False, "true")):
            with self.subTest(vps=vps, no_sync=no_sync):
                runner = mock.Mock()
                note = self._sync(runner, vps=vps, no_sync=no_sync)
                runner.assert_not_called()
                self.assertIn(kit_env.sync_command(Path("/kit")), note)

    def test_failure_returns_reason_and_command(self) -> None:
        locked = subprocess.CompletedProcess([], 2, "", "failed to remove file (os error 32)")
        for runner, reason in (
            (mock.Mock(return_value=locked), "os error 32"),
            (mock.Mock(side_effect=FileNotFoundError("brak uv")), "brak uv"),
        ):
            with self.subTest(reason=reason):
                note = self._sync(runner)
                self.assertIn("UWAGA", note)
                self.assertIn(reason, note)
                self.assertIn(kit_env.sync_command(Path("/kit")), note)


class TestLauncher(unittest.TestCase):
    """`scripts/start_server.py`: start mimo zablokowanego pliku i czytelny brak zależności."""

    def test_missing_dependencies_explain_the_fix(self) -> None:
        # `-S` pomija site-packages: serwer widzi samo stdlib, jak w pustym `.venv`.
        result = subprocess.run(
            [sys.executable, "-S", str(KIT_ROOT / kit_env.LAUNCHER)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(kit_env.sync_command(KIT_ROOT), result.stderr)
        self.assertIn(f'uv tool install --force --editable "{KIT_ROOT.as_posix()}"', result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_starts_while_another_process_holds_the_stale_executable(self) -> None:
        """Klon z nieaktualnym pakietem i trzymanym `guides-mcp`: serwer wstaje, `.venv` bez zmian."""
        if not shutil.which("uv"):
            if is_ci():
                self.fail("brak uv w CI — serwer musi wystartować komendą klienta")
            self.skipTest("brak uv w PATH")
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "kit"
            for name in ("src", "scripts", "modules", "templates"):
                shutil.copytree(KIT_ROOT / name, kit / name, ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("pyproject.toml", "uv.lock", "README.md", "manifest.yaml"):
                shutil.copy2(KIT_ROOT / name, kit / name)
            venv = kit / ".venv"
            subprocess.run(
                [sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, timeout=120
            )
            # Zależności z bieżącego środowiska, bez pakietu guides-mcp — uv uzna `.venv` za nieaktualne.
            site = next(venv.rglob("site-packages"))
            paths = [p for p in sys.path if p and Path(p).name in ("site-packages", "win32", "lib")]
            (site / "deps.pth").write_text("\n".join(paths), encoding="utf-8")
            bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
            executable = bin_dir / ("guides-mcp.exe" if os.name == "nt" else "guides-mcp")
            executable.write_bytes(b"stary")
            before = sorted(p.relative_to(venv) for p in venv.rglob("*") if "__pycache__" not in p.parts)

            env = {k: v for k, v in os.environ.items() if k not in ("UV_NO_SYNC", "VIRTUAL_ENV", "PYTHONPATH")}
            # Na Windows otwarty uchwyt nie pozwala usunąć pliku — jak działający serwer innej sesji.
            with executable.open("rb"):
                result = subprocess.run(
                    ["uv", *kit_env.server_args(str(kit)), "--kit-root", str(kit), "--workspace", tmp],
                    input=json.dumps(INITIALIZE) + "\n",
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
                    cwd=tmp,
                    timeout=120,
                    check=False,
                )
            self.assertIn('"serverInfo"', result.stdout, result.stderr)
            self.assertEqual(executable.read_bytes(), b"stary")
            after = sorted(p.relative_to(venv) for p in venv.rglob("*") if "__pycache__" not in p.parts)
            self.assertEqual(after, before)


class TestInstallAndReload(_BootstrapTestCase):
    """Install i reload zapisują nową komendę i dogrywają zależności klonu."""

    def test_reload_replaces_old_start_command_in_every_client(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir()
            cli.write_profile(app, KIT_ROOT, language="pl", clients="all")
            _write_old_configs(app)
            with mock.patch.object(cli, "sync_dependencies", return_value="UWAGA: zależności") as sync:
                code, out = _quiet_main("reload", str(app))
            self.assertEqual(code, 0, out)
            sync.assert_called_once_with(KIT_ROOT)
            self.assertIn("UWAGA: zależności", out)

            expected = ["uv", *kit_env.server_args(str(KIT_ROOT))]
            for client in CLIENT_FILES:
                with self.subTest(client=client):
                    argv = _client_argv(app, client)
                    self.assertEqual(argv[: len(expected)], expected)
                    self.assertNotIn("guides-mcp", argv)
                    self.assertNotIn("/stary/klon", argv)

    def test_install_syncs_and_dry_run_does_not(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(cli, "run_bootstrap", return_value="wynik\n"),
            mock.patch.object(cli, "plan_bootstrap"),
            mock.patch.object(cli, "sync_dependencies", return_value="uwaga") as sync,
        ):
            app = Path(tmp) / "app"
            output = cli.install_workspace(app, KIT_ROOT, language="pl", clients="all")
            self.assertEqual(output, "wynik\n\nuwaga")
            sync.assert_called_once_with(KIT_ROOT)

            sync.reset_mock()
            cli.reload_workspace(app, KIT_ROOT, dry_run=True)
            sync.assert_not_called()

    def test_remote_source_does_not_sync(self) -> None:
        remote = cli.KitSource("git+https://x/kit.git@v1", is_clone=False)
        with (
            mock.patch.object(cli, "kit_source", return_value=remote),
            mock.patch.object(cli, "sync_dependencies") as sync,
        ):
            self.assertEqual(cli._with_dependencies("wynik", Path("/kit")), "wynik")
        sync.assert_not_called()


if __name__ == "__main__":
    unittest.main()
