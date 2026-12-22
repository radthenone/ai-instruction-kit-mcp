"""Retro: deterministyczny skaner sesji agentów (#371, część (a) #338).

Czyta transkrypty Claude Code (JSONL razem z subagentami), nocne logi ``night-run`` i
``opencode.log`` (#423) i wyciąga sygnały: deny
guardów, błędy narzędzi, blokady harnessu, błędy API, powtórzone wywołania, zgodność
z ``get_overlay`` przed edycją kodu oraz koszt sesji. Do ``~/.cache`` trafia tylko
znormalizowany tekst i zamaskowane evidence, nigdy całe wiadomości. Nic tu nie woła
modelu (0 tokenów).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
KEY_LIMIT = 200
EVIDENCE_LIMIT = 240
REPEAT_THRESHOLD = 3
# Druga nazwa to serwer sprzed zmiany nazwy (#576): starsze zapisy sesji też się liczą.
OVERLAY_TOOLS = frozenset({"mcp__kit-ai-mcp__get_overlay", "mcp__project-guides__get_overlay"})
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
KIT_CODE_PATH = re.compile(r"(?:^|/)(?:src|tests|templates|modules)/")

_HOOK_DENY = re.compile(r"^PreToolUse:(?P<tool>[\w-]+) hook error: (?P<guard>[\w.-]+): (?P<msg>.*)$")
_TRAILING_TAG = re.compile(r"\s*\[[\w.-]+\]\s*$")
_HARNESS_BLOCKS = (
    ("safety-check", re.compile(r"built-in safety check", re.IGNORECASE)),
)
_SECRETS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)
_BEARER = re.compile(r"(?i)\bbearer\s+\S+")
_KEY_VALUE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?key)(\s*[=:]\s*)\S+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HOME = re.compile(r"/(?:home|Users)/[^/\s]+")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_LONG_HEX = re.compile(r"\b[0-9a-fA-F]{12,}\b")
_DIGITS = re.compile(r"\d+")
_EXIT_CODE = re.compile(r"^Exit code -?\d+$")
# Kod 1 tych komend znaczy „brak dopasowania”, nie błąd (#693).
_NO_MATCH_COMMANDS = frozenset({"grep", "egrep", "fgrep", "rg", "ugrep", "diff", "cmp", "test", "["})


def mask(text: str) -> str:
    """Maskuje sekrety, e-maile i nazwę użytkownika w ścieżce domowej."""
    masked = _HOME.sub("~", text)
    for pattern in _SECRETS:
        masked = pattern.sub("<secret>", masked)
    masked = _BEARER.sub("Bearer <secret>", masked)
    masked = _KEY_VALUE.sub(r"\1\2<secret>", masked)
    return _EMAIL.sub("<email>", masked)


def normalize(text: str) -> str:
    """Klucz grupowania: bez katalogu domowego, identyfikatorów, liczb i nadmiaru spacji."""
    collapsed = _HOME.sub("~", text)
    collapsed = _UUID.sub("<id>", collapsed)
    collapsed = _LONG_HEX.sub("<id>", collapsed)
    collapsed = _DIGITS.sub("N", collapsed)
    return " ".join(collapsed.split())[:KEY_LIMIT]


def evidence(text: str) -> str:
    """Zamaskowany, jednowierszowy fragment do zapisu (nigdy cała wiadomość)."""
    single = " ".join(mask(text).split())
    if len(single) <= EVIDENCE_LIMIT:
        return single
    return single[: EVIDENCE_LIMIT - 3] + "..."


def fingerprint(kind: str, key: str) -> str:
    """Stały klucz deduplikacji znaleziska — ten sam problem daje ten sam ciąg w każdej sesji."""
    return hashlib.sha256(f"{kind}\x1f{key}".encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Signal:
    """Pojedyncze wykrycie w sesji (termin „Sygnał” z CONTEXT.md)."""

    kind: str
    key: str
    evidence: str
    guard: str | None = None
    tool_name: str | None = None
    tool_input: Any = None
    count: int = 1


@dataclass
class SessionMetrics:
    """Koszt sesji liczony z ``message.usage`` (każde wywołanie API raz)."""

    api_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_sum: int = 0
    cache_creation_sum: int = 0
    max_context: int = 0


@dataclass
class ParsedSession:
    session_id: str
    files: int
    branch: str | None = None
    signals: list[Signal] = field(default_factory=list)
    metrics: SessionMetrics = field(default_factory=SessionMetrics)
    attempts: int | None = None
    duration_s: float = 0.0


@dataclass
class _Scan:
    """Stan przebiegu przez wszystkie pliki sesji (główny plik i subagenty)."""

    branch: str | None = None
    tool_uses: dict[str, tuple[str, dict]] = field(default_factory=dict)
    seen_message_ids: set[str] = field(default_factory=set)
    signals: list[Signal] = field(default_factory=list)
    metrics: SessionMetrics = field(default_factory=SessionMetrics)
    first: datetime | None = None
    last: datetime | None = None


@dataclass
class _FileState:
    """Stan jednego pliku (subagenta): reguły i liczniki obowiązują w kontekście agenta."""

    overlay_seen: bool = False
    unseen_edits: int = 0
    first_unseen: str = ""
    seen_tool_ids: set[str] = field(default_factory=set)
    seen_result_ids: set[str] = field(default_factory=set)
    repeats: dict[str, int] = field(default_factory=dict)


def parse_session(paths: list[Path], session_id: str) -> ParsedSession:
    """Wyciąga sygnały i metryki z plików sesji (główny JSONL i jego subagenty)."""
    scan = _Scan()
    for path in paths:
        _scan_file(path, scan, session_id=session_id)
    return ParsedSession(
        session_id=session_id,
        files=len(paths),
        branch=scan.branch,
        signals=scan.signals,
        metrics=scan.metrics,
        duration_s=(scan.last - scan.first).total_seconds() if scan.first and scan.last else 0.0,
    )


def _read_records(path: Path) -> Iterator[dict]:
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                yield data


def _scan_file(path: Path, scan: _Scan, *, session_id: str = "") -> None:
    agent_id = path.stem if path.stem != session_id else "main"
    state = _FileState()
    for record in _read_records(path):
        _count_time(record, scan)
        if not scan.branch and isinstance(record.get("gitBranch"), str) and record["gitBranch"]:
            scan.branch = record["gitBranch"]
        if record.get("isApiErrorMessage") is True:
            scan.signals.append(_api_signal(_flatten(_content(record))))
            continue
        message = record.get("message")
        if not isinstance(message, dict):
            continue
        _count_usage(message, scan)
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                _on_tool_use(block, scan, state)
            elif block.get("type") == "tool_result":
                _on_tool_result(block, scan, state)
    if state.unseen_edits:
        key = f"missing-get_overlay-before-edit:{agent_id}"
        ev = f"{agent_id}: {state.first_unseen}"
        scan.signals.append(
            Signal(
                "mcp_compliance",
                key,
                evidence(ev),
                count=state.unseen_edits,
            )
        )
    for key, count in sorted(state.repeats.items()):
        if count >= REPEAT_THRESHOLD:
            name = key.split(" ", 1)[0]
            scan.signals.append(
                Signal("repeated_tool_use", normalize(mask(key)), evidence(key), tool_name=name, count=count)
            )


def _content(record: dict) -> Any:
    message = record.get("message")
    return message.get("content") if isinstance(message, dict) else None


def _count_time(record: dict, scan: _Scan) -> None:
    try:
        stamp = datetime.fromisoformat(str(record.get("timestamp")))
    except ValueError:
        return
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    scan.first = min(scan.first or stamp, stamp)
    scan.last = max(scan.last or stamp, stamp)


def _count_usage(message: dict, scan: _Scan) -> None:
    usage = message.get("usage")
    msg_id = message.get("id")
    if not isinstance(usage, dict) or not msg_id or msg_id in scan.seen_message_ids:
        return
    scan.seen_message_ids.add(msg_id)
    cache_read = _int(usage.get("cache_read_input_tokens"))
    cache_creation = _int(usage.get("cache_creation_input_tokens"))
    input_tokens = _int(usage.get("input_tokens"))
    output_tokens = _int(usage.get("output_tokens"))
    context = input_tokens + cache_read + cache_creation
    scan.metrics.api_calls += 1
    scan.metrics.input_tokens += input_tokens
    scan.metrics.output_tokens += output_tokens
    scan.metrics.cache_read_sum += cache_read
    scan.metrics.cache_creation_sum += cache_creation
    scan.metrics.max_context = max(scan.metrics.max_context, context)


def _on_tool_use(block: dict, scan: _Scan, state: _FileState) -> None:
    tool_id = str(block.get("id") or "")
    if tool_id:
        if tool_id in state.seen_tool_ids:
            return
        state.seen_tool_ids.add(tool_id)
    name = str(block.get("name") or "")
    raw_input = block.get("input")
    tool_input = raw_input if isinstance(raw_input, dict) else {}
    if tool_id:
        scan.tool_uses[tool_id] = (name, tool_input)
    if name in OVERLAY_TOOLS:
        state.overlay_seen = True
    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    if name in EDIT_TOOLS and path and KIT_CODE_PATH.search(path) and not state.overlay_seen:
        state.unseen_edits += 1
        state.first_unseen = state.first_unseen or path
    repeat_key = f"{name} {json.dumps(tool_input, sort_keys=True, ensure_ascii=False)}"
    state.repeats[repeat_key] = state.repeats.get(repeat_key, 0) + 1


_QUESTIONING_TOOLS = frozenset({
    "confirm_repository_trust",
    "askfollowupquestion",
    "askuserquestion",
    "ask_followup_question",
    "ask_user",
    "ask_question",
})


def _is_questioning_tool(name: str) -> bool:
    if not name:
        return False
    lower = name.lower()
    base = lower.rsplit("__", 1)[-1]
    return base in _QUESTIONING_TOOLS or "confirm_repository_trust" in lower


def _is_json(text: str) -> bool:
    stripped = text.strip()
    if (stripped.startswith("{") and stripped.endswith("}")) or (stripped.startswith("[") and stripped.endswith("]")):
        try:
            json.loads(stripped)
            return True
        except ValueError:
            return False
    return False


def _no_match_only(command: str) -> bool:
    """Czy ostatnia komenda potoku traktuje kod 1 jako „brak dopasowania” (#693)."""
    words = command.rsplit("|", 1)[-1].split()
    if not words:
        return False
    head = os.path.basename(words[0].strip("\"'"))
    if head in _NO_MATCH_COMMANDS:
        return True
    return head == "rtk" and len(words) > 1 and words[1] == "grep"


def _on_tool_result(block: dict, scan: _Scan, state: _FileState) -> None:
    text = _flatten(block.get("content"))
    lines = text.strip().splitlines()
    first = lines[0] if lines else ""
    is_error = block.get("is_error") is True
    tool_use_id = str(block.get("tool_use_id") or "")
    # Ten sam wynik wraca drugi raz w rekordzie `api-request-blob` (#693).
    if tool_use_id:
        if tool_use_id in state.seen_result_ids:
            return
        state.seen_result_ids.add(tool_use_id)
    tool_name, tool_input = scan.tool_uses.get(tool_use_id, ("", None))
    hook = _HOOK_DENY.match(first)
    if hook and is_error:
        guard = hook.group("guard")
        message = _TRAILING_TAG.sub("", hook.group("msg"))
        scan.signals.append(
            Signal(
                "guard_deny",
                f"{guard}: {normalize(mask(message))}",
                evidence(message),
                guard=guard,
                tool_name=tool_name or hook.group("tool"),
                tool_input=tool_input,
            )
        )
        return
    if is_error and not _is_json(text):
        for label, pattern in _HARNESS_BLOCKS:
            if first and pattern.search(first):
                scan.signals.append(Signal("harness_block", label, evidence(first)))
                return
    if _is_questioning_tool(tool_name):
        ev = f"{tool_name}: {first}" if first else tool_name
        scan.signals.append(
            Signal(
                "questioning_tool",
                normalize(mask(ev)),
                evidence(ev),
                tool_name=tool_name,
                tool_input=tool_input,
            )
        )
        return
    if is_error and first:
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if first == "Exit code 1" and isinstance(command, str) and _no_match_only(command):
            return
        # Bash zaczyna błąd od „Exit code N” — bez tego wszystkie błędy Bash zlałyby się w jedno Znalezisko.
        detail = next((line for line in lines[1:] if line.strip()), "") if _EXIT_CODE.match(first) else ""
        line = f"{first}: {detail}" if detail else first
        scan.signals.append(Signal("tool_error", normalize(mask(line)), evidence(line)))


def _api_signal(text: str) -> Signal:
    lowered = text.lower()
    if "rate_limit" in lowered or "rate limit" in lowered:
        label = "rate_limit"
    elif "authentication" in lowered:
        label = "authentication_failed"
    else:
        label = "other"
    return Signal("api_error", f"api:{label}", evidence(text))


def _flatten(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    return ""


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


GUARD_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
REPLAY_TIMEOUT = 10.0
# Łączny limit replayu na jeden skan: hook SessionEnd ma 120 s, reszta deny dostaje ``unknown``.
REPLAY_BUDGET = 60.0


@dataclass(frozen=True)
class Finding:
    """Znalezisko: sygnały o tym samym fingerprincie (termin „Znalezisko” z CONTEXT.md)."""

    kind: str
    fingerprint: str
    count: int
    evidence: str
    guard: str | None = None
    tool_name: str | None = None
    replay: str = "n/a"


def replay_guard(
    guard: str | None,
    tool_name: str | None,
    tool_input: Any,
    *,
    kit_root: Path,
    cwd: Path,
    branch: str | None = None,
    timeout: float = REPLAY_TIMEOUT,
) -> str:
    """Odtwarza decyzję aktualnego guarda z ``templates/shared/guards`` dla zapisanego wywołania.

    Zwraca ``allow`` albo ``deny``; ``unknown``, gdy nie da się rozstrzygnąć (brak guarda,
    brak wejścia, błąd procesu, nieczytelna odpowiedź). Pusta odpowiedź przy kodzie 0
    znaczy brak opinii, czyli ``allow``.
    """
    node = shutil.which("node")
    if guard is None or not GUARD_NAME.fullmatch(guard) or node is None or tool_input is None:
        return "unknown"
    script = kit_root / "templates" / "shared" / "guards" / f"{guard}.mjs"
    if not script.is_file():
        return "unknown"
    payload = json.dumps(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": tool_name or "",
            "tool_input": tool_input,
            "cwd": str(cwd),
            "branch": branch,
        },
        ensure_ascii=False,
    )
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(cwd)}
    if branch:
        env["GIT_BRANCH"] = branch
    try:
        proc = subprocess.run(
            [node, str(script)],
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=str(cwd),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    output = proc.stdout.strip()
    if not output:
        return "allow"
    try:
        data = json.loads(output.splitlines()[-1])
    except ValueError:
        return "unknown"
    if not isinstance(data, dict):
        return "unknown"
    hook = data.get("hookSpecificOutput")
    decision = hook.get("permissionDecision") if isinstance(hook, dict) else data.get("permissionDecision")
    return decision if decision in ("allow", "deny") else "unknown"


def budgeted_replay(
    *, kit_root: Path, cwd: Path, branch: str | None = None, budget: float = REPLAY_BUDGET
) -> Callable[[Signal], str]:
    """Replay guardów z łącznym limitem czasu; po jego wyczerpaniu zwraca ``unknown``."""
    deadline = time.monotonic() + budget

    def replay(signal: Signal) -> str:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "unknown"
        return replay_guard(
            signal.guard,
            signal.tool_name,
            signal.tool_input,
            kit_root=kit_root,
            cwd=cwd,
            branch=branch,
            timeout=min(REPLAY_TIMEOUT, remaining),
        )

    return replay


def build_findings(signals: list[Signal], *, replay: Callable[[Signal], str]) -> list[Finding]:
    """Grupuje sygnały po fingerprincie; deny, który na aktualnym kicie się nie odtwarza, odpada.

    Każdy deny guarda odtwarzany jest raz na unikalne wywołanie (guard, narzędzie, wejście).
    Inne rodzaje sygnałów nie są odtwarzane.
    """
    verdicts: dict[tuple[str | None, str | None, str], str] = {}
    groups: dict[str, list[tuple[Signal, str]]] = {}
    for signal in signals:
        status = "n/a"
        if signal.kind == "guard_deny":
            call = (signal.guard, signal.tool_name, json.dumps(signal.tool_input, sort_keys=True, default=str))
            if call not in verdicts:
                verdicts[call] = replay(signal)
            status = verdicts[call]
            if status == "allow":
                continue
        groups.setdefault(fingerprint(signal.kind, signal.key), []).append((signal, status))
    findings: list[Finding] = []
    for fp, members in groups.items():
        first = members[0][0]
        if first.kind == "guard_deny":
            replay_status = "deny" if any(status == "deny" for _, status in members) else "unknown"
        else:
            replay_status = "n/a"
        findings.append(
            Finding(
                kind=first.kind,
                fingerprint=fp,
                count=sum(signal.count for signal, _ in members),
                evidence=first.evidence,
                guard=first.guard,
                tool_name=first.tool_name,
                replay=replay_status,
            )
        )
    return sorted(findings, key=lambda finding: (finding.kind, finding.fingerprint))


SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_PROJECT_CHARS = re.compile(r"[^A-Za-z0-9]")
_REPO_CHARS = re.compile(r"[^A-Za-z0-9._-]")
_SINCE_DAYS = re.compile(r"(\d+)d")


def project_dir_name(workspace: Path) -> str:
    """Nazwa katalogu projektu w ``~/.claude/projects``: każdy znak spoza ``[A-Za-z0-9]`` to ``-``."""
    return _PROJECT_CHARS.sub("-", str(workspace.resolve()))


def repo_name(workspace: Path) -> str:
    """Nazwa repo w ścieżce cache (nazwa katalogu roboczego, bez znaków ze ścieżek)."""
    return _REPO_CHARS.sub("-", workspace.resolve().name) or "repo"


def headless_repo_name(workspace: Path) -> str:
    """Nazwa głównego checkoutu, także z linked worktree; jak ``runsRoot()`` w ``headless.mjs`` (#463)."""
    try:
        common = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return workspace.resolve().name
    return Path(os.path.normpath(workspace / common)).parent.name


def default_projects_root() -> Path:
    return Path.home() / ".claude" / "projects"


def default_cache_root() -> Path:
    """``$XDG_CACHE_HOME/kit-ai/retro`` albo ``~/.cache/kit-ai/retro``."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "kit-ai" / "retro"


def default_headless_root() -> Path:
    """``$XDG_CACHE_HOME/kit-ai/headless`` — runy ``/kit-ai:headless`` poza projektem (#463)."""
    xdg = os.environ.get("XDG_CACHE_HOME")
    # Względny XDG ignorujemy jak ``runsRoot()``: log w worktree zniknąłby razem z nim.
    # ``root`` zamiast ``is_absolute()``: na Windows ``\cache`` jest bezwzględne dla ``isAbsolute`` w node.
    cache = Path(xdg) if xdg and Path(xdg).root else Path.home() / ".cache"
    return cache / "kit-ai" / "headless"


def default_night_root() -> Path:
    """Katalog ``~/.cache``, w którym nocne runy zapisują ``night-run-<repo>-<data>/``."""
    return Path.home() / ".cache"


def default_opencode_log() -> Path:
    """``opencode.log`` CLI opencode: pod ``$XDG_DATA_HOME`` albo ``~/.local/share``."""
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return data_home / "opencode" / "log" / "opencode.log"


def parse_since(value: str, *, now: datetime) -> float:
    """``Nd`` (ostatnie N dni) albo ``YYYY-MM-DD`` (północ czasu lokalnego) jako znacznik czasu."""
    days = _SINCE_DAYS.fullmatch(value)
    if days:
        return (now - timedelta(days=int(days.group(1)))).timestamp()
    try:
        return datetime.strptime(value, "%Y-%m-%d").timestamp()
    except ValueError as exc:
        raise ValueError(f"nieznany format --since: {value} (oczekiwano YYYY-MM-DD albo Nd)") from exc


def kit_sha(workspace: Path) -> str:
    """Commit kita, z którego działa serwer MCP; inaczej ``unknown``.

    Najpierw pin ``@<ref>`` z ``--from git+…`` (instalacja przez uvx), potem HEAD klona z ``--kit-root``.
    """
    try:
        config = json.loads((workspace / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown"
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not isinstance(servers, dict):
        return "unknown"
    for server in servers.values():
        args = server.get("args") if isinstance(server, dict) else None
        if not isinstance(args, list):
            continue
        pairs = [(flag, value) for flag, value in zip(args, args[1:]) if isinstance(value, str)]
        for flag, value in pairs:
            if flag == "--from" and value.startswith("git+") and "@" in value.rsplit("/", 1)[-1]:
                return value.rsplit("@", 1)[1]
        for flag, value in pairs:
            if flag != "--kit-root":
                continue
            try:
                result = subprocess.run(
                    ["git", "-C", value, "rev-parse", "--short=12", "HEAD"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                continue
            sha = result.stdout.strip()
            if result.returncode == 0 and sha:
                return sha
    return "unknown"


def find_session_files(projects_root: Path, session_id: str) -> list[Path]:
    """Plik JSONL sesji i pliki jej subagentów albo sam plik subagenta (id z ``Agent``); pusta lista, gdy brak."""
    if not SESSION_ID.fullmatch(session_id):
        raise ValueError(f"nieprawidłowy identyfikator sesji: {session_id!r}")
    matches = sorted(projects_root.glob(f"*/{session_id}.jsonl"), key=_mtime, reverse=True)
    if not matches:
        return sorted(projects_root.glob(f"*/*/subagents/agent-{session_id.removeprefix('agent-')}.jsonl"))[:1]
    return [matches[0], *_subagent_files(matches[0].parent, session_id)]


def _subagent_files(project_dir: Path, session_id: str) -> list[Path]:
    return sorted((project_dir / session_id / "subagents").glob("*.jsonl"))


def _mtime(path: Path) -> float:
    return path.stat().st_mtime


HEADLESS_EXIT = re.compile(r"^\[headless\] kod wyjścia: (-?\d+)\s*$", re.MULTILINE)
HEADLESS_CLEAN = re.compile(
    r"^## git status --short\n\(czysto\)\n## git log [^\n]*\n\(brak commitów\)", re.MULTILINE
)


def headless_runs(workspace: Path) -> list[Path]:
    """Przebiegi z ``headless.log``, każdy to osobna sesja.

    Źródła: cache ``<repo>/<run>/`` (#463) oraz przejściowo ``.ai/headless-runs/<run>/``.
    """
    roots = [default_headless_root() / headless_repo_name(workspace), workspace / ".ai" / "headless-runs"]
    return [
        run
        for root in roots
        for run in sorted(root.glob("*"))
        if run.is_dir() and SESSION_ID.fullmatch(run.name) and (run / "headless.log").is_file()
    ]


def _own_report(text: str) -> str:
    """Tekst od ostatniego ``raport końcowy``; czysty raport wklejony echem wcześniej nie liczy się jako własny."""
    final = text.rfind(HEADLESS_REPORT)
    return text[final:] if final != -1 else text


def parse_headless_run(run_dir: Path) -> ParsedSession:
    """Sygnały przebiegu headless: ostatni kod wyjścia z ``headless.events.log`` (bez niego z ``headless.log``)
    i czystość drzewa po wyjściu 0 z raportu w ``headless.log``."""
    events = run_dir / "headless.events.log"
    if events.is_file():
        # Najpierw kod wyjścia, potem log: raport jest zapisany przed kodem, więc późniejszy odczyt logu go widzi.
        exits = HEADLESS_EXIT.findall(_read_text(events))
        log_text = _read_text(run_dir / "headless.log")
        exit_name = "headless.events.log"
    else:
        # Przebieg bez pliku zdarzeń: kod i raport z jednego odczytu logu.
        log_text = _read_text(run_dir / "headless.log")
        exits = HEADLESS_EXIT.findall(log_text)
        exit_name = "headless.log"
    signals: list[Signal] = []
    if not exits:
        signals.append(Signal("headless_exit", "exit-missing", f"brak linii kod wyjścia w {exit_name}"))
    elif exits[-1] != "0":
        signals.append(Signal("headless_exit", "exit-nonzero", evidence(f"kod wyjścia: {exits[-1]}")))
    elif HEADLESS_CLEAN.search(_own_report(log_text)):
        signals.append(Signal("headless_no_change", "exit0-clean-tree", "kod wyjścia: 0, czyste drzewo po przebiegu"))
    return ParsedSession(session_id=run_dir.name, files=1, signals=signals)


NIGHT_LOG = re.compile(r"headless-(?P<ticket>\d+)[\w-]*\.log")
# Ścieżka z cache (#463) albo z `.ai/headless-runs`; separator `/` lub `\` (Windows); spacje w ścieżce dozwolone.
HEADLESS_RUN_LOG = re.compile(
    r"^\[headless\] log: .*headless(?:-runs)?[\\/](?:[^\\/\n]+[\\/])?(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-\d{3}Z)-",
    re.MULTILINE,
)
HEADLESS_REPORT = "[headless] raport końcowy"
HEADLESS_SIGNAL = re.compile(r"^\[headless\] sygnał SIG[A-Z0-9]+", re.MULTILINE)
HALT_TICKET = re.compile(r"#(\d+)")
_LOGFMT = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\S*)')
_CAUSE_TYPE = re.compile(r"[A-Za-z_][\w.]*")
_PATH_TOKEN = re.compile(r"\S*[/\\]\S*")
_RUN_STAMP = "%Y-%m-%dT%H-%M-%S-%fZ"
_OPENCODE_STAMP = "%Y-%m-%dT%H:%M:%S.%fZ"


@dataclass(frozen=True)
class _OpencodeError:
    """Błąd ``level=ERROR`` z ``opencode.log``: klucz i zamaskowany dowód, bez surowego ``cause=``."""

    at: datetime
    key: str
    evidence: str


@dataclass
class _Ticket:
    """Jeden nocny ticket: wszystkie jego logi, próby i sygnały (jedna Sesja)."""

    logs: list[Path] = field(default_factory=list)
    attempts: int = 0
    signals: list[Signal] = field(default_factory=list)
    window: tuple[datetime, datetime] | None = None


def night_run_dirs(night_root: Path, repo: str) -> list[tuple[str, Path]]:
    """Katalogi ``issue-run-<repo>-<data>[-<sufiks>]`` (i dawne ``night-run-…``); nazwa repo musi pasować w całości, nie prefiksem."""
    if not night_root.is_dir():
        return []
    pattern = re.compile(rf"(?:night|issue)-run-{re.escape(repo)}-(\d{{4}}-\d{{2}}-\d{{2}}(?:-[A-Za-z0-9_-]+)?)")
    found: list[tuple[str, Path]] = []
    try:
        entries = sorted(night_root.iterdir())
    except OSError:
        return []
    for path in entries:
        match = pattern.fullmatch(path.name)
        if match and path.is_dir():
            found.append((match.group(1), path))
    return found


def read_opencode_errors(path: Path) -> list[_OpencodeError]:
    """Linie ``level=ERROR`` z ``opencode.log``; WARN i prośba o pomoc (``ShowHelp``) nie są sygnałem."""
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return []
    errors: list[_OpencodeError] = []
    with handle:
        for line in handle:
            if "level=ERROR" not in line or "ShowHelp" in line:
                continue
            fields = {name: value.strip('"') for name, value in _LOGFMT.findall(line)}
            if fields.get("level") != "ERROR":
                continue
            try:
                at = datetime.strptime(fields.get("timestamp", ""), _OPENCODE_STAMP).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            message = fields.get("message", "")
            cause = _CAUSE_TYPE.match(fields.get("cause", ""))
            cause_type = cause.group(0) if cause else ""
            # Klucz bez ścieżek, ID i ``run=``: 22 linie z różnymi ścieżkami dają jeden fingerprint.
            key = normalize(f"{_PATH_TOKEN.sub('', message)} {cause_type}")
            text = f"{message}: {cause_type}" if cause_type else message
            errors.append(_OpencodeError(at=at, key=key, evidence=evidence(text)))
    return errors


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _run_start(stamp: str) -> datetime | None:
    """Początek przebiegu z nazwy katalogu runu (``<ts>-<wykonawca>``, ``ts`` w UTC)."""
    try:
        return datetime.strptime(stamp, _RUN_STAMP).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _safe_mtime(path: Path) -> float | None:
    """Czas modyfikacji albo None, gdy plik zniknął lub nie daje się odczytać (skan go pomija)."""
    try:
        return _mtime(path)
    except OSError:
        return None


def _fresh(path: Path, cutoff: float | None) -> bool:
    """Plik zmieniony od ``cutoff`` (``--since``); bez cutoffu każdy plik jest świeży."""
    if cutoff is None:
        return True
    mtime = _safe_mtime(path)
    return mtime is not None and mtime >= cutoff


def _night_halt(path: Path) -> tuple[str | None, Signal] | None:
    """Pierwsza linia ``halt.md``: ticket z pierwszego ``#N`` w tej linii, bez numeru zostaje Sesja nocy."""
    if not path.is_file():
        return None
    lines = _read_text(path).splitlines()
    first = lines[0] if lines else ""
    match = HALT_TICKET.search(first)
    signal = Signal("night_halt", normalize(mask(first)) or "halt", evidence(first) or "halt.md")
    return (match.group(1) if match else None, signal)


def _exit_signals(text: str) -> list[Signal]:
    """Klasa wyjścia jednego logu, liczona tylko od ostatniego ``raport końcowy``.

    Linie wklejone echem przed raportem (np. ``cat`` cudzego ``headless.log``) nie są kodem tego przebiegu.
    Stary format (raport bez kodu wyjścia po nim) nie daje klasy wyjścia.
    """
    final = text.rfind(HEADLESS_REPORT)
    if final == -1:
        return [Signal("headless_exit", "exit-missing", "brak raportu końcowego w logu nocy")]
    tail = text[final:]
    exits = HEADLESS_EXIT.findall(tail)
    if not exits:
        # Przebieg zabity sygnałem nie zapisuje kodu wyjścia, ale jego linia `sygnał` jest w logu przed raportem.
        # Liczy się tylko sygnał własnego przebiegu: między poprzednim raportem (np. wklejonym echem) a tym.
        previous = text.rfind(HEADLESS_REPORT, 0, final)
        start = max(previous, 0)
        signals = list(HEADLESS_SIGNAL.finditer(text[start:final]))
        if signals:
            begin = start + signals[-1].start()
            line = text[begin:].split("\n", 1)[0]
            return [Signal("headless_exit", "killed-signal", evidence(line))]
        return []
    if exits[-1] != "0":
        return [Signal("headless_exit", "exit-nonzero", evidence(f"kod wyjścia: {exits[-1]}"))]
    if HEADLESS_CLEAN.search(tail):
        return [Signal("headless_no_change", "exit0-clean-tree", "kod wyjścia: 0, czyste drzewo po przebiegu")]
    return []


def _opencode_signals(
    windows: dict[str, tuple[datetime, datetime]], errors: list[_OpencodeError]
) -> dict[str, list[Signal]]:
    """Błąd trafia do ticketu, którego okno go obejmuje; przy nakładaniu do najpóźniej zaczętego okna."""
    found: dict[str, list[Signal]] = {}
    for error in errors:
        owners = [(start, number) for number, (start, end) in windows.items() if start <= error.at <= end]
        if owners:
            _, number = max(owners)
            found.setdefault(number, []).append(Signal("opencode_error", error.key, error.evidence))
    return found


def _unused_replay(signal: Signal) -> str:
    """Sygnały nocne nie są odtwarzane; replay dotyczy tylko deny guardów z JSONL sesji."""
    return "unknown"


def _load_ticket(logs: list[Path]) -> _Ticket:
    """Próby, klasy wyjścia i okno ticketu z jego logów; filtr ``--since`` działa dopiero przy zapisie."""
    texts = [_read_text(path) for path in logs]
    ticket = _Ticket(logs=logs, attempts=len(logs))
    for text in texts:
        ticket.signals.extend(_exit_signals(text))
    starts: list[datetime] = []
    for text in texts:
        # Pierwszy nagłówek pliku to start tego wywołania; późniejsze to echo zagnieżdżonych przebiegów.
        match = HEADLESS_RUN_LOG.search(text)
        start = _run_start(match.group(1)) if match else None
        if start is not None:
            starts.append(start)
    mtimes = [mtime for mtime in map(_safe_mtime, logs) if mtime is not None]
    if starts and mtimes:
        end = datetime.fromtimestamp(max(mtimes), tz=timezone.utc)
        ticket.window = (min(starts), end)
    return ticket


def night_sessions(
    night_root: Path, repo: str, *, cutoff: float | None, opencode_log: Path | None
) -> list[ParsedSession]:
    """Sesje nocne repo: jeden ticket (wszystkie logi i próby) to jedna Sesja.

    Próba to plik logu ``headless-<N>[-rK].log`` (jedno wywołanie ``/kit-ai:headless``). Linie wykonawcy
    wklejone do logu (np. ``cat`` własnego ``headless.log``) nie tworzą prób ani klas.
    Okno ticketu w ``opencode.log`` to od startu wywołania do mtime jego logów.
    Halt bez numeru ticketu zostaje na Sesji nocy ``night-<data>-halt`` (osobna przestrzeń ID).
    ``cutoff`` wybiera ticket w całości: gdy któryś jego log jest świeży, bierzemy wszystkie logi,
    bo częściowa Sesja nadpisałaby pełny wynik poprzedniego skanu.
    """
    sessions: list[ParsedSession] = []
    for stamp, night_dir in night_run_dirs(night_root, repo):
        all_logs: dict[str, list[Path]] = {}
        try:
            entries = sorted(night_dir.iterdir())
        except OSError:
            continue
        for path in entries:
            match = NIGHT_LOG.fullmatch(path.name)
            if match and path.is_file():
                all_logs.setdefault(match.group("ticket"), []).append(path)
        halt_path = night_dir / "halt.md"
        halt = _night_halt(halt_path)
        halt_fresh = halt is not None and _fresh(halt_path, cutoff)
        halt_ticket = halt[0] if halt is not None else None
        if halt is not None and halt_ticket is None and halt_fresh:
            sessions.append(ParsedSession(session_id=f"night-{stamp}-halt", files=0, signals=[halt[1]]))
        # Okna i atrybucja błędów opencode liczą się po wszystkich ticketach nocy; cutoff wybiera tylko zapis.
        tickets = {number: _load_ticket(logs) for number, logs in all_logs.items()}
        if halt is not None and halt_ticket is not None:
            tickets.setdefault(halt_ticket, _Ticket()).signals.append(halt[1])
        windows = {number: ticket.window for number, ticket in tickets.items() if ticket.window is not None}
        errors = read_opencode_errors(opencode_log) if windows and opencode_log is not None else []
        for number, signals in _opencode_signals(windows, errors).items():
            tickets[number].signals.extend(signals)
        for number, ticket in sorted(tickets.items(), key=lambda item: int(item[0])):
            included = (
                cutoff is None
                or any(_fresh(path, cutoff) for path in ticket.logs)
                or (halt_fresh and halt_ticket == number)
            )
            if included:
                sessions.append(
                    ParsedSession(
                        session_id=f"night-{stamp}-{number}",
                        files=len(ticket.logs),
                        signals=ticket.signals,
                        attempts=ticket.attempts,
                    )
                )
    return sessions


def _scan_files(
    files: list[Path],
    *,
    session_id: str,
    workspace: Path,
    cache_root: Path,
    replay: Callable[[Signal], str] | None = None,
    kit_root: Path,
    sha: str,
    now: datetime | None,
) -> tuple[Path, list[Finding]]:
    """Sesja Claude: parsuje jej pliki razem z subagentami i zapisuje wpisy."""
    parsed = parse_session(files, session_id=session_id)
    replay_fn = replay or budgeted_replay(kit_root=kit_root, cwd=workspace, branch=parsed.branch)
    return _write_entries(
        parsed,
        source="claude",
        workspace=workspace,
        cache_root=cache_root,
        replay=replay_fn,
        sha=sha,
        now=now,
    )


def _write_entries(
    parsed: ParsedSession,
    *,
    source: str,
    workspace: Path,
    cache_root: Path,
    replay: Callable[[Signal], str],
    sha: str,
    now: datetime | None,
) -> tuple[Path, list[Finding]]:
    """Odtwarza deny, buduje Znaleziska i zapisuje wpisy do ``cache_root/<repo>/<sesja>.jsonl``.

    Plik powstaje przez zapis tymczasowy i podmianę, więc ponowny skan tej samej sesji
    zastępuje wynik zamiast go dublować.
    """
    session_id = parsed.session_id
    findings = build_findings(parsed.signals, replay=replay)
    repo = repo_name(workspace)
    base = {"schema": SCHEMA_VERSION, "source": source, "repo": repo, "kit_sha": sha, "session": session_id}
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    session_record: dict = {
        "type": "session",
        **base,
        "scanned_at": stamp,
        "branch": parsed.branch,
        "files": parsed.files,
        "metrics": asdict(parsed.metrics),
        "findings": len(findings),
    }
    if parsed.attempts is not None:
        session_record["attempts"] = parsed.attempts
    records: list[dict] = [session_record]
    for finding in findings:
        records.append(
            {
                "type": "finding",
                **base,
                "kind": finding.kind,
                "fingerprint": finding.fingerprint,
                "guard": finding.guard,
                "tool": finding.tool_name,
                "count": finding.count,
                "replay": finding.replay,
                "evidence": finding.evidence,
            }
        )
    target_dir = cache_root / repo
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{session_id}.jsonl"
    staging = target.with_name(f"{target.name}.tmp")
    staging.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8", newline="\n")
    os.replace(staging, target)
    return target, findings


def scan_session(
    session_id: str,
    *,
    workspace: Path,
    projects_root: Path,
    cache_root: Path,
    kit_root: Path,
    runner: Callable[[Signal], str] | None = None,
    now: datetime | None = None,
) -> Path:
    """Skanuje jedną sesję razem z subagentami i zwraca ścieżkę wpisów w cache repo."""
    files = find_session_files(projects_root, session_id)
    if not files:
        raise ValueError(f"nie znaleziono sesji {session_id} w {projects_root}")
    target, _ = _scan_files(
        files,
        session_id=session_id,
        workspace=workspace,
        cache_root=cache_root,
        replay=runner,
        kit_root=kit_root,
        sha=kit_sha(workspace),
        now=now,
    )
    return target


def scan_command(
    workspace: Path,
    *,
    session: str | None,
    since: str | None,
    projects_root: Path,
    cache_root: Path,
    kit_root: Path,
    runner: Callable[[Signal], str] | None = None,
    now: datetime | None = None,
    night_root: Path | None = None,
    opencode_log: Path | None = None,
) -> str:
    """Tekst wyniku ``kit-ai retro scan``: jedna sesja (``session``) albo sesje repo, opcjonalnie od ``since``."""
    stamp = now or datetime.now(timezone.utc)
    sha = kit_sha(workspace)
    if session is not None:
        files = find_session_files(projects_root, session)
        if not files:
            raise ValueError(f"nie znaleziono sesji {session} w {projects_root}")
        target, findings = _scan_files(
            files,
            session_id=session,
            workspace=workspace,
            cache_root=cache_root,
            replay=runner,
            kit_root=kit_root,
            sha=sha,
            now=stamp,
        )
        parsed = parse_session(files, session_id=session)
        m = parsed.metrics
        cost_str = (
            f"koszt: {m.api_calls} tury · {m.input_tokens} in · {m.cache_creation_sum} cache_creation · "
            f"{m.cache_read_sum} cache_read · {m.output_tokens} out · {m.max_context} maks. kontekst"
        )
        lines = [f"retro: sesja {session} → {target} (znaleziska: {len(findings)}, {cost_str})"]
        lines += [
            f"  {f.kind} ×{f.count} replay={f.replay}" + (f" [{f.guard}]" if f.guard else "") + f": {f.evidence}"
            for f in findings
        ]
        return "\n".join(lines)
    cutoff = parse_since(since, now=stamp) if since else None
    base = projects_root / project_dir_name(workspace)
    mains = [
        main
        for main in sorted(base.glob("*.jsonl"))
        if SESSION_ID.fullmatch(main.stem) and _fresh(main, cutoff)
    ]
    runs = [
        run
        for run in headless_runs(workspace)
        if _fresh(run / "headless.log", cutoff)
    ]
    nights = (
        night_sessions(night_root, repo_name(workspace), cutoff=cutoff, opencode_log=opencode_log)
        if night_root is not None
        else []
    )
    if not mains and not runs and not nights:
        return f"retro: brak sesji i przebiegów headless w {base}"
    found_total = 0
    for main in mains:
        _, findings = _scan_files(
            [main, *_subagent_files(base, main.stem)],
            session_id=main.stem,
            workspace=workspace,
            cache_root=cache_root,
            replay=runner,
            kit_root=kit_root,
            sha=sha,
            now=stamp,
        )
        found_total += len(findings)
    for run in runs:
        parsed_run = parse_headless_run(run)
        replay_fn = runner or budgeted_replay(kit_root=kit_root, cwd=workspace, branch=parsed_run.branch)
        _, findings = _write_entries(
            parsed_run,
            source="headless",
            workspace=workspace,
            cache_root=cache_root,
            replay=replay_fn,
            sha=sha,
            now=stamp,
        )
        found_total += len(findings)
    for night in nights:
        _, findings = _write_entries(
            night,
            source="night",
            workspace=workspace,
            cache_root=cache_root,
            replay=_unused_replay,
            sha=sha,
            now=stamp,
        )
        found_total += len(findings)
    return (
        f"retro: sesje: {len(mains)}, przebiegi headless: {len(runs)}, sesje nocne: {len(nights)}, "
        f"znaleziska: {found_total} → {cache_root / repo_name(workspace)}"
    )
