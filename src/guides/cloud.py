"""`kit-ai cloud run`: polecenia wykonane w sesji chmury Claude na wskazanym commicie (#871).

Sesja dostaje gotowy skrypt, więc kody wyjścia i końcówki logów zapisuje program, a nie model.
Wynik wraca jako osierocony commit na gałęzi ``claude/kit-cloud/<id>``; czekanie to samo
``git ls-remote``, bez tokenów modelu.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, NoReturn

# Warunek na `sys.platform`, nie `try`: type checker pomija gałąź drugiego systemu.
if sys.platform != "win32":
    import fcntl
    import pty
    import select
    import struct
    import termios

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_TIMEOUT = 2
EXIT_NOT_STARTED = 3
EXIT_INTERRUPTED = 130

DEFAULT_TIMEOUT_MINUTES = 30.0
RESULT_BRANCH_PREFIX = "claude/kit-cloud/"
TAIL_LINES = 100

_POLL_SECONDS = 10.0
_LAUNCH_SECONDS = 180.0
_READ_WAIT_SECONDS = 0.2
# Szeroki terminal: zawinięty wiersz rozciąłby adres sesji.
_TERMINAL_COLUMNS, _TERMINAL_ROWS = 1000, 50
# Po wypisaniu adresu sesja już istnieje; `claude` dostaje chwilę na własne zakończenie.
_EXIT_GRACE_SECONDS = 15.0
_GIT_TIMEOUT_SECONDS = 120
# Przerwy między próbami pobrania gotowego wyniku.
_FETCH_RETRY_SECONDS = (2.0, 4.0, 8.0)

# Znak po identyfikatorze jest wymagany: odczyt z terminala może uciąć adres w połowie.
_SESSION_URL_RE = re.compile(r"(https://claude\.ai/code/session_[A-Za-z0-9]+)(?=[^A-Za-z0-9])")
_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

# Działa w chmurze, poza pakietem `guides`: tylko biblioteka standardowa.
_RUNNER = r'''
import json, shutil, subprocess, sys, tempfile, time

payload = json.load(open(sys.argv[1], encoding="utf-8"))
sha, branch, commands = payload["sha"], payload["branch"], payload["commands"]


def git(*args, stdin=None):
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.strip()[-2000:]}")
    return done.stdout.strip()


def docker_ready():
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def run(command):
    with tempfile.TemporaryFile() as log:
        code = subprocess.run(
            ["bash", "-c", command], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
        ).returncode
        log.seek(0, 2)
        log.seek(max(0, log.tell() - 200_000))
        text = log.read().decode("utf-8", "replace")
    # Pasek postępu nadpisuje wiersz przez \r: zostaje tylko jego ostatni stan.
    lines = [line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.removesuffix("\n").split("\n")]
    return {"command": command, "exit_code": code, "tail": lines[-payload["tail_lines"]:]}


def start_docker():
    # Zawsze, gdy się da: polecenie może użyć Dockera pośrednio (make, testcontainers).
    if not (shutil.which("docker") and shutil.which("dockerd")) or docker_ready():
        return
    with open("/tmp/kit-cloud-dockerd.log", "ab") as log:
        daemon = subprocess.Popen(
            ["dockerd"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
        )
    for _ in range(60):
        if docker_ready() or daemon.poll() is not None:
            return
        time.sleep(1)


result = {"sha": "", "commands": []}
try:
    git("fetch", "--no-tags", "origin", sha)
    git("checkout", "--detach", sha)
    result["sha"] = git("rev-parse", "HEAD")
    start_docker()
    for command in commands:
        result["commands"].append(run(command))
        print(result["commands"][-1]["exit_code"], command, flush=True)
except (OSError, RuntimeError) as exc:
    result["error"] = str(exc)

blob = git("hash-object", "-w", "--stdin", stdin=json.dumps(result, ensure_ascii=False, indent=2))
tree = git("mktree", stdin=f"100644 blob {blob}\tresult.json\n")
commit = git("-c", "user.name=kit-cloud", "-c", "user.email=kit-cloud@localhost",
             "commit-tree", tree, "-m", "chore: kit-ai cloud run result")
for attempt in range(4):
    try:
        git("push", "--no-verify", "origin", f"{commit}:refs/heads/{branch}")
        break
    except RuntimeError as exc:
        if attempt == 3:
            raise
        print(exc, flush=True)
        time.sleep(2 ** (attempt + 1))
print("wynik wypchnięty:", branch)
'''.strip()

_PROMPT = """\
Uruchom sprawdzenie dla commita {sha}. Nie zmieniaj kodu, nie rób własnych commitów, brancha ani PR.

Wykonaj w katalogu repo poniższy blok bash dosłownie, bez poprawek. Skrypt przełącza repo na commit
(detached), włącza `dockerd`, gdy Docker nie działa, uruchamia polecenia po kolei i wypycha
`result.json` na gałąź `{branch}`. Może trwać dłużej niż limit jednej komendy: uruchom go w tle
i poczekaj, aż się skończy.

~~~~bash
cat > /tmp/kit-cloud-{run_id}.py <<'KIT_CLOUD_EOF'
{runner}
KIT_CLOUD_EOF
cat > /tmp/kit-cloud-{run_id}.json <<'KIT_CLOUD_EOF'
{payload}
KIT_CLOUD_EOF
python3 /tmp/kit-cloud-{run_id}.py /tmp/kit-cloud-{run_id}.json
~~~~

Zasady:
- Nieudane polecenie to poprawny wynik. Nie naprawiaj go i nie uruchamiaj ponownie.
- Nie uruchamiaj `playwright install`: Chromium jest w `/opt/pw-browsers`.
- Nie wypisuj zmiennych środowiskowych ani sekretów.
- Pushuj wyłącznie przez ten skrypt, tylko na `{branch}`.
- Po zakończeniu skryptu odpowiedz jednym zdaniem i zakończ.
"""


class CloudError(RuntimeError):
    """Sesji chmury nie dało się wystartować."""


class CloudArgumentParser(argparse.ArgumentParser):
    """Parser, którego błędy składni nie udają przekroczonego czasu (domyślny kod argparse to 2)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_NOT_STARTED, f"{self.prog}: błąd: {message}\n")

    def parse_known_args(self, args=None, namespace=None):  # noqa: D102
        parsed, extras = super().parse_known_args(args, namespace)
        if extras:
            self.error("nieznane argumenty: " + " ".join(extras))
        return parsed, extras


def timeout_minutes(raw: str) -> float:
    """Wartość `--timeout`: skończona, dodatnia liczba minut."""
    value = float(raw)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("oczekiwano dodatniej liczby minut")
    return value


def _find_exe(name: str) -> str | None:
    """
    Znajdź program Windows tylko w bezwzględnych wpisach `PATH`.

    `shutil.which` i `CreateProcess` zaczynają od bieżącego katalogu, czyli od plików repo.

    Args:
        name: Nazwa pliku z rozszerzeniem.

    Returns:
        str | None: Ścieżka bezwzględna albo ``None``.
    """
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(entry.strip('"')) / name
        # `Path.is_file` rzuca PermissionError dla wpisu bez prawa odczytu.
        if candidate.is_absolute() and os.path.isfile(candidate):
            return str(candidate)
    return None


def _git(repo: Path, *args: str, stdin: str | None = None) -> str:
    """
    Uruchom gita bez pytań o hasło.

    Args:
        repo: Katalog repo.
        *args: Argumenty gita.
        stdin: Tekst na wejście polecenia.

    Returns:
        str: Przycięty stdout.

    Raises:
        CloudError: Brak gita, przekroczony czas albo niezerowy kod.
    """
    git = _find_exe("git.exe") if sys.platform == "win32" else "git"
    if git is None:
        raise CloudError("brak programu `git` w PATH")
    try:
        done = subprocess.run(
            [git, "-C", str(repo), *args],
            input=stdin if stdin is not None else "",
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CloudError(f"git {args[0]}: {exc}") from exc
    if done.returncode:
        raise CloudError(f"git {args[0]}: {done.stderr.strip() or f'kod {done.returncode}'}")
    return done.stdout.strip()


def _clean(text: str) -> str:
    """Tekst bez sekwencji sterujących terminala."""
    return _CONTROL_RE.sub("", _ANSI_RE.sub("", text))


def _on_origin(repo: Path, sha: str) -> bool:
    """Czy commit jest osiągalny z którejś gałęzi `origin` (stan zdalny, nie lokalne refy)."""
    heads = _git(repo, "ls-remote", "--heads", "origin")
    tips = [line.split()[0] for line in heads.splitlines() if line.strip()]
    if not tips:
        return False
    revisions = "\n".join([sha, *(f"^{tip}" for tip in tips)]) + "\n"

    def reachable() -> bool:
        return not _git(repo, "rev-list", "--ignore-missing", "--max-count=1", "--stdin", stdin=revisions)

    if reachable():
        return True
    # Czubki gałęzi mogą być lokalnie nieznane; bez nich odpowiedź „nie ma” byłaby zgadywaniem.
    _git(
        repo, "fetch", "--no-tags", "--no-write-fetch-head", "--stdin", "origin",
        stdin="\n".join(tips) + "\n",
    )
    return reachable()


def build_prompt(sha: str, commands: list[str], run_id: str) -> str:
    """
    Złóż polecenie dla sesji chmury.

    Args:
        sha: Pełny SHA sprawdzanego commita.
        commands: Polecenia powłoki w kolejności uruchamiania.
        run_id: Identyfikator przebiegu (nazwa gałęzi wyniku i plików tymczasowych).

    Returns:
        str: Treść polecenia ze skryptem i danymi.
    """
    branch = RESULT_BRANCH_PREFIX + run_id
    payload = {"sha": sha, "branch": branch, "commands": commands, "tail_lines": TAIL_LINES}
    return _PROMPT.format(
        sha=sha,
        branch=branch,
        run_id=run_id,
        runner=_RUNNER,
        payload=json.dumps(payload, ensure_ascii=False),
    )


if sys.platform == "win32":

    class _Terminal:
        """Proces w pseudoterminalu Windows (ConPTY)."""

        def __init__(self, argv: list[str], cwd: Path) -> None:
            """
            Uruchom proces.

            Args:
                argv: Ścieżka programu `.exe` i argumenty.
                cwd: Katalog roboczy.

            Raises:
                CloudError: Brak `pywinpty` albo proces nie wystartował.
            """
            try:
                # Import tutaj: uszkodzony `pywinpty` nie może zablokować pozostałych komend kita.
                import winpty
            except ImportError as exc:
                raise CloudError(f"brak pseudoterminala: nie działa pakiet pywinpty ({exc})") from exc
            self._error = winpty.WinptyError
            try:
                self._pty = winpty.PTY(
                    _TERMINAL_COLUMNS, _TERMINAL_ROWS, backend=winpty.Backend.ConPTY
                )
                # `cmdline` to same argumenty: nazwę programu dokleja winpty.
                self._pty.spawn(argv[0], " " + subprocess.list2cmdline(argv[1:]), cwd=str(cwd))
            except (OSError, self._error) as exc:
                raise CloudError(f"nie dało się uruchomić `claude`: {exc}") from exc

        def read(self) -> bytes | None:
            """Kolejna porcja wyjścia, ``b""`` gdy jeszcze jej nie ma, ``None`` po końcu procesu."""
            # Stan sprawdzany przed odczytem i przerwą: końcówka wyjścia dochodzi po końcu procesu.
            alive = self._pty.isalive()
            try:
                text = self._pty.read(blocking=False)
                if not text:
                    time.sleep(_READ_WAIT_SECONDS)
                    text = self._pty.read(blocking=False)
            except (OSError, self._error):
                return None
            if text:
                return text.encode("utf-8", "replace")
            return b"" if alive else None

        def close(self) -> None:
            """Zakończ proces razem z potomkami i zwolnij terminal."""
            deadline = time.monotonic() + 1
            while self._pty.isalive() and time.monotonic() < deadline:
                time.sleep(0.05)
            if self._pty.isalive():
                problem = None
                system_root = os.environ.get("SystemRoot", r"C:\Windows")
                try:
                    done = subprocess.run(
                        [rf"{system_root}\System32\taskkill.exe", "/T", "/F", "/PID", str(self._pty.pid)],
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
                    )
                    if done.returncode and self._pty.isalive():
                        problem = f"taskkill: kod {done.returncode}"
                except (OSError, subprocess.TimeoutExpired) as exc:
                    problem = str(exc)
                if problem:
                    print(
                        f"uwaga: nie zatrzymano `claude` (PID {self._pty.pid}): {problem}",
                        file=sys.stderr, flush=True,
                    )
            try:
                self._pty.cancel_io()
            except (OSError, self._error):
                pass  # terminal jest już zamknięty

    def _find_claude() -> str:
        """Ścieżka `claude.exe`; wrapper `.cmd` z npm ucina wielolinijkowe polecenie."""
        claude = _find_exe("claude.exe")
        if claude:
            return claude
        wrapper = _find_exe("claude.cmd")
        if wrapper:
            raise CloudError(f"potrzebny natywny `claude.exe` w PATH, a jest tylko {wrapper}")
        raise CloudError("brak programu `claude` w PATH")

else:

    class _Terminal:
        """Proces w pseudoterminalu POSIX."""

        def __init__(self, argv: list[str], cwd: Path) -> None:
            """
            Uruchom proces.

            Args:
                argv: Program i argumenty.
                cwd: Katalog roboczy.

            Raises:
                CloudError: Proces nie wystartował.
            """
            self._master, slave = pty.openpty()
            try:
                size = struct.pack("HHHH", _TERMINAL_ROWS, _TERMINAL_COLUMNS, 0, 0)
                fcntl.ioctl(slave, termios.TIOCSWINSZ, size)
                self._process = subprocess.Popen(
                    argv, cwd=cwd, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                )
            except OSError as exc:
                os.close(self._master)
                raise CloudError(f"nie dało się uruchomić `claude`: {exc}") from exc
            finally:
                os.close(slave)

        def read(self) -> bytes | None:
            """Kolejna porcja wyjścia, ``b""`` gdy jeszcze jej nie ma, ``None`` po końcu procesu."""
            if not select.select([self._master], [], [], _READ_WAIT_SECONDS)[0]:
                return b"" if self._process.poll() is None else None
            try:
                return os.read(self._master, 65536) or None
            except OSError:  # Linux zgłasza EIO po zamknięciu drugiej strony
                return None

        def close(self) -> None:
            """Zakończ proces i zwolnij terminal."""
            try:
                self._process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._process.terminate()
                try:
                    self._process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait()
            os.close(self._master)

    def _find_claude() -> str:
        """Ścieżka programu `claude`."""
        claude = shutil.which("claude")
        if claude is None:
            raise CloudError("brak programu `claude` w PATH")
        return claude


def start_session(repo: Path, prompt: str, *, launch_seconds: float = _LAUNCH_SECONDS) -> str:
    """
    Wystartuj `claude --cloud` w pseudoterminalu i odczytaj adres sesji.

    Args:
        repo: Katalog repo, z którego startuje sesja.
        prompt: Polecenie dla sesji.
        launch_seconds: Limit czekania na adres.

    Returns:
        str: Adres sesji.

    Raises:
        CloudError: Brak pseudoterminala albo `claude`, albo `claude` nie podał adresu.
    """
    terminal = _Terminal([_find_claude(), "--cloud", prompt], repo)
    raw = b""
    url = None
    deadline = time.monotonic() + launch_seconds
    try:
        while time.monotonic() < deadline:
            chunk = terminal.read()
            if chunk is None:
                break
            if not chunk:
                continue
            raw += chunk
            if url is None:
                found = _SESSION_URL_RE.search(_ANSI_RE.sub("", raw.decode("utf-8", "replace")))
                if found:
                    url = found[1]
                    deadline = min(deadline, time.monotonic() + _EXIT_GRACE_SECONDS)
    finally:
        terminal.close()

    text = _ANSI_RE.sub("", raw.decode("utf-8", "replace"))
    found = _SESSION_URL_RE.search(text + "\n")
    if found:
        return found[1]
    lines = [line for line in (_clean(item).strip() for item in text.splitlines()) if line]
    raise CloudError("`claude --cloud` nie podał adresu sesji:\n" + "\n".join(lines[-20:]))


def _wait_for_result(repo: Path, ref: str, deadline: float, poll_seconds: float) -> str | None:
    """SHA commita z wynikiem albo ``None`` po czasie; chwilowy błąd sieci nie przerywa czekania."""
    while True:
        try:
            line = _git(repo, "ls-remote", "origin", ref)
        except CloudError as exc:
            print(f"uwaga: {exc}; próbuję dalej", file=sys.stderr, flush=True)
            line = ""
        if line:
            return line.split()[0]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(poll_seconds, remaining))


def _is_noop(command: str) -> bool:
    """Czy polecenie to same białe znaki i komentarze (bash zwróciłby 0, niczego nie sprawdzając)."""
    return all(not line.strip() or line.lstrip().startswith("#") for line in command.splitlines())


def _fetch_result(repo: Path, ref: str, commit: str) -> str:
    """Treść `result.json`; chwilowy błąd sieci jest ponawiany."""
    for delay in (*_FETCH_RETRY_SECONDS, None):
        try:
            _git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "origin", ref)
            break
        except CloudError as exc:
            if delay is None:
                raise
            print(f"uwaga: {exc}; próbuję dalej", file=sys.stderr, flush=True)
            time.sleep(delay)
    return _git(repo, "show", f"{commit}:result.json")


def _result_problem(result: Any, sha: str, commands: list[str]) -> str | None:
    """Powód, dla którego wynikowi nie można ufać, albo ``None``."""
    if not isinstance(result, dict):
        return "result.json nie jest obiektem"
    if result.get("error"):
        return f"błąd w sesji: {_clean(str(result['error']))}"
    if result.get("sha") != sha:
        return f"wynik dotyczy innego commita: {_clean(str(result.get('sha')))}, oczekiwano {sha}"
    entries = result.get("commands")
    if not isinstance(entries, list) or not all(
        isinstance(entry, dict)
        and type(entry.get("exit_code")) is int
        and isinstance(entry.get("tail"), list)
        for entry in entries
    ):
        return "result.json ma nieprawidłowy format"
    if [entry.get("command") for entry in entries] != commands:
        return "lista poleceń w wyniku różni się od zleconej"
    return None


def _report(raw: str, sha: str, commands: list[str]) -> int:
    """Sprawdź i wypisz wynik; zwróć kod wyjścia."""
    try:
        result = json.loads(raw)
    except ValueError as exc:
        print(f"kit-ai cloud: result.json nie jest poprawnym JSON: {exc}", file=sys.stderr)
        return EXIT_FAILED
    problem = _result_problem(result, sha, commands)
    if problem:
        print(f"kit-ai cloud: {problem}", file=sys.stderr)
        return EXIT_FAILED
    failed = 0
    for entry in result["commands"]:
        failed += entry["exit_code"] != 0
        print(f"\n$ {_clean(entry['command'])}")
        for line in entry["tail"]:
            print(_clean(str(line)))
        print(f"→ kod {entry['exit_code']}")
    print(f"\nCommit {sha}: {len(commands) - failed}/{len(commands)} poleceń przeszło")
    return EXIT_FAILED if failed else EXIT_OK


def run_cloud(
    repo: Path,
    commands: list[str],
    *,
    ref: str = "HEAD",
    timeout_seconds: float = DEFAULT_TIMEOUT_MINUTES * 60,
    poll_seconds: float = _POLL_SECONDS,
) -> int:
    """
    Uruchom polecenia w sesji chmury i poczekaj na wynik.

    Args:
        repo: Katalog w repo z `origin` na GitHubie.
        commands: Polecenia powłoki, uruchamiane po kolei.
        ref: Commit do sprawdzenia; musi być na `origin`.
        timeout_seconds: Limit czekania na wynik od startu sesji.
        poll_seconds: Odstęp między sprawdzeniami gałęzi wyniku.

    Returns:
        int: 0 wszystko przeszło, 1 polecenie nie przeszło albo wynik jest niewiarygodny,
            2 przekroczony czas, 3 nie dało się wystartować, 130 przerwane (Ctrl+C).
    """
    run_id = secrets.token_hex(6)
    branch = RESULT_BRANCH_PREFIX + run_id
    result_ref = f"refs/heads/{branch}"
    cleanup = f"git push origin --delete {branch}"
    url = None
    try:
        try:
            if any(_is_noop(command) for command in commands):
                raise CloudError("puste polecenie: niczego by nie sprawdziło")
            if ref.startswith("-"):
                raise CloudError(f"nieprawidłowy --ref: {ref}")
            sha = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
            if not _on_origin(repo, sha):
                raise CloudError(f"commita {sha} nie ma na origin; najpierw zrób push")
            if _git(repo, "status", "--porcelain"):
                print(
                    "uwaga: niezacommitowane zmiany nie trafią do chmury",
                    file=sys.stderr, flush=True,
                )
            url = start_session(repo, build_prompt(sha, commands, run_id))
        except CloudError as exc:
            print(f"kit-ai cloud: {exc}", file=sys.stderr)
            return EXIT_NOT_STARTED

        print(f"Sesja: {url}\nCommit: {sha}\nCzekam na wynik ({branch})…", flush=True)
        deadline = time.monotonic() + timeout_seconds
        commit = _wait_for_result(repo, result_ref, deadline, poll_seconds)
        if commit is None:
            print(
                f"kit-ai cloud: przekroczony czas ({timeout_seconds / 60:g} min). Sesja może nadal "
                f"działać: {url}\nGdy wypchnie wynik, usuń gałąź: {cleanup}",
                file=sys.stderr,
            )
            return EXIT_TIMEOUT
        try:
            raw = _fetch_result(repo, result_ref, commit)
        except CloudError as exc:
            # Gałąź zostaje: to jedyna kopia wyniku, którego nie udało się odczytać.
            print(
                f"kit-ai cloud: nie odczytano wyniku: {exc}\nSesja: {url}\n"
                f"Odczyt: git fetch origin {result_ref} && git show {commit}:result.json\n"
                f"Potem usuń gałąź: {cleanup}",
                file=sys.stderr,
            )
            return EXIT_FAILED
        try:
            # --no-verify: hook pre-push projektu nie ma czego sprawdzać przy usuwaniu gałęzi wyniku.
            _git(repo, "push", "--no-verify", "origin", "--delete", result_ref)
        except CloudError as exc:
            print(f"uwaga: nie usunięto gałęzi wyniku ({exc}); zrób to: {cleanup}", file=sys.stderr)
        return _report(raw, sha, commands)
    except KeyboardInterrupt:
        session = url or "adres nieznany; jeśli sesja wystartowała, jest na https://claude.ai/code"
        print(
            f"\nkit-ai cloud: przerwano. Sesja może nadal działać: {session}\n"
            f"Gdy wypchnie wynik, usuń gałąź: {cleanup}",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
