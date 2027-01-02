"""Wspólny adapter REST dla GitHuba w sesjach chmury Claude (#906).

W sesji chmury Claude (claude.ai/code) proxy blokuje GraphQL błędem HTTP 403, ale przepuszcza
wywołania REST ``gh api repos/{owner}/{repo}/...``. Ten moduł wykrywa sesję chmury i mapuje
odpowiedzi REST na pola używane przez ``issue_run``, ``issue_stats`` i ``pr_stats``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

GhRun = Callable[[list[str], Path], str]

_TRUTHY = frozenset({"1", "true", "yes"})
_PROXY_TOKEN_VALUE = "proxy-injected"
_GRAPHQL_BLOCKED_MARKERS = (
    "github graphql is not available",
    "graphql query is not enabled",
    "only the pinned set of pr-review operations",
)
_FAIL_CONCLUSIONS = frozenset(
    {"failure", "timed_out", "action_required", "startup_failure", "stale"}
)
_DECISION_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED", "DISMISSED"})
_REPO_SEG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SCP_REMOTE_RE = re.compile(r"^[^@\s]+@[^:\s]+:([^/\s]+/[^/\s]+?)(?:\.git)?/?$")
_URL_REMOTE_RE = re.compile(r"^(?:https?|ssh|git)://[^/\s]+/(.+?)(?:\.git)?/?$")


def is_cloud_session(env: Mapping[str, str] | None = None) -> bool:
    """Czy proces działa w sesji chmury Claude (gdzie GraphQL GitHuba jest zablokowany).

    Sprawdza ``CLAUDE_CODE_REMOTE`` (dokumentacja Claude Code Cloud Environments) oraz
    wartość ``proxy-injected`` w ``GH_TOKEN`` / ``GITHUB_TOKEN``.

    Args:
        env: Mapowanie zmiennych środowiskowych (domyślnie ``os.environ``).

    Returns:
        bool: ``True`` dla sesji chmury; ``False`` poza nią.
    """
    source = os.environ if env is None else env
    remote = str(source.get("CLAUDE_CODE_REMOTE", "")).strip().lower()
    if remote in _TRUTHY:
        return True
    return any(
        str(source.get(var, "")).strip() == _PROXY_TOKEN_VALUE
        for var in ("GH_TOKEN", "GITHUB_TOKEN")
    )


def parse_github_repo(remote_url: str) -> str | None:
    """Wyznacz ``owner/repo`` z adresu URL remote (także proxy chmury Claude).

    Args:
        remote_url: URL z ``git remote get-url origin``.

    Returns:
        str | None: ``owner/repo`` albo ``None``, gdy format nie pasuje.
    """
    url = remote_url.strip()
    if not url:
        return None
    path = ""
    scp = _SCP_REMOTE_RE.match(url)
    if scp:
        path = scp.group(1)
    else:
        parsed = _URL_REMOTE_RE.match(url)
        if parsed:
            path = parsed.group(1)
    if not path:
        return None
    parts = [part for part in path.split("/") if part]
    if len(parts) < 2:
        return None
    owner, repo = parts[-2], parts[-1]
    if not (_REPO_SEG_RE.fullmatch(owner) and _REPO_SEG_RE.fullmatch(repo)):
        return None
    return f"{owner}/{repo}"


def resolve_repo_slug(cwd: Path, env: Mapping[str, str] | None = None) -> str | None:
    """Wyznacz ``owner/repo`` z ``GH_REPO`` albo z URL ``origin``.

    Args:
        cwd: Katalog repozytorium.
        env: Mapowanie zmiennych środowiskowych (domyślnie ``os.environ``).

    Returns:
        str | None: ``owner/repo`` albo ``None``.
    """
    source = os.environ if env is None else env
    explicit = str(source.get("GH_REPO", "")).strip()
    if explicit:
        return explicit
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return parse_github_repo(proc.stdout)


def gh_env(cwd: Path, env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """Zwróć ``env`` z ``GH_REPO`` w sesji chmury, gdy remote to proxy.

    Poza sesją chmury albo gdy ``GH_REPO`` jest już ustawione, zwraca ``None``
    (``subprocess.run`` dziedziczy bieżące środowisko).

    Args:
        cwd: Katalog repozytorium.
        env: Opcjonalne mapowanie zmiennych środowiskowych.

    Returns:
        dict[str, str] | None: Kopia środowiska z ``GH_REPO`` albo ``None``.
    """
    source = os.environ if env is None else env
    if not is_cloud_session(source) or str(source.get("GH_REPO", "")).strip():
        return None
    slug = resolve_repo_slug(cwd, source)
    if not slug:
        return None
    updated = dict(source)
    updated["GH_REPO"] = slug
    return updated


def is_graphql_blocked_error(message: str) -> bool:
    """Czy komunikat błędu ``gh`` oznacza blokadę GraphQL przez proxy sesji chmury.

    Args:
        message: Treść błędu z ``stderr`` / ``RuntimeError``.

    Returns:
        bool: ``True``, gdy komunikat wskazuje blokadę GraphQL przez proxy chmury.
    """
    low = message.lower()
    return any(marker in low for marker in _GRAPHQL_BLOCKED_MARKERS)


def fetch_rest_pages(
    gh_run: GhRun,
    cwd: Path,
    endpoint: str,
    *,
    limit: int = 100,
    per_page: int = 100,
    exclude_prs: bool = False,
) -> list[dict[str, Any]]:
    """Pobierz kolejne strony listy z GitHub REST API bez zależności od ``--slurp``.

    Args:
        gh_run: Wywołanie ``gh``.
        cwd: Katalog repozytorium.
        endpoint: Ścieżka REST z ewentualnymi parametrami zapytania (bez ``per_page`` / ``page``).
        limit: Maksymalna liczba zwróconych elementów po filtrowaniu.
        per_page: Rozmiar jednej strony REST (do 100).
        exclude_prs: ``True`` — pomija elementy zawierające klucz ``pull_request``.

    Returns:
        list[dict[str, Any]]: Zgromadzone obiekty JSON (co najwyżej ``limit``).
    """
    sep = "&" if "?" in endpoint else "?"
    items: list[dict[str, Any]] = []
    page = 1
    while len(items) < limit:
        raw = gh_run(["gh", "api", f"{endpoint}{sep}per_page={per_page}&page={page}"], cwd)
        if not raw.strip():
            break
        data = json.loads(raw)
        if not isinstance(data, list) or not data:
            break
        for entry in data:
            if not isinstance(entry, dict):
                continue
            if exclude_prs and "pull_request" in entry:
                continue
            items.append(entry)
            if len(items) >= limit:
                break
        if len(data) < per_page:
            break
        page += 1
    return items


def map_rest_issue(item: dict[str, Any]) -> dict[str, Any]:
    """Przekształć obiekt issue z REST na pola zwracane przez ``gh issue --json``.

    Args:
        item: Obiekt JSON z ``GET /repos/{owner}/{repo}/issues`` lub ``/issues/{n}``.

    Returns:
        dict[str, Any]: Słownik z kluczami ``number``, ``title``, ``labels``, ``body``, ``state``.
    """
    raw_labels = item.get("labels") or []
    labels = [
        {"name": str(lbl.get("name", ""))} if isinstance(lbl, dict) else {"name": str(lbl)}
        for lbl in raw_labels
    ]
    return {
        "number": int(item["number"]),
        "title": str(item.get("title", "")),
        "labels": labels,
        "body": str(item.get("body") or ""),
        "state": str(item.get("state", "open")).upper(),
    }


def map_rest_issue_state(item: dict[str, Any]) -> str:
    """Wyznacz stan ``OPEN`` / ``CLOSED`` / ``MERGED`` z obiektu REST ``/issues/{n}``.

    Args:
        item: Obiekt JSON z ``GET /repos/{owner}/{repo}/issues/{n}``.

    Returns:
        str: ``MERGED`` dla scalonego PR-a, w przeciwnym razie ``OPEN`` / ``CLOSED``.
    """
    pr_meta = item.get("pull_request")
    if isinstance(pr_meta, dict) and pr_meta.get("merged_at"):
        return "MERGED"
    return str(item.get("state", "open")).upper()


def map_rest_pr(item: dict[str, Any]) -> dict[str, Any]:
    """Przekształć obiekt PR z REST na pola zwracane przez ``gh pr list --json``.

    Args:
        item: Obiekt JSON z ``GET /repos/{owner}/{repo}/pulls`` lub ``/pulls/{n}``.

    Returns:
        dict[str, Any]: Słownik z kluczami używanymi przez ``issue_stats`` i ``pr_stats``.
    """
    base = item.get("base") or {}
    head = item.get("head") or {}
    user = item.get("user") or {}
    mergeable_raw = item.get("mergeable")
    if mergeable_raw is True:
        mergeable = "MERGEABLE"
    elif mergeable_raw is False:
        mergeable = "CONFLICTING"
    else:
        mergeable = "UNKNOWN"
    return {
        "number": int(item["number"]),
        "title": str(item.get("title", "")),
        "baseRefName": str(base.get("ref", "")) if isinstance(base, dict) else "",
        "headRefName": str(head.get("ref", "")) if isinstance(head, dict) else "",
        "headSha": str(head.get("sha", "")) if isinstance(head, dict) else "",
        "author": {"login": str(user.get("login", "unknown"))} if isinstance(user, dict) else {"login": "unknown"},
        "state": str(item.get("state", "open")),
        "isDraft": bool(item.get("draft", False)),
        "mergeable": mergeable,
        "body": str(item.get("body") or ""),
    }


def map_check_runs(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Przekształć odpowiedź ``/commits/{sha}/check-runs`` na wpisy ``name,state,bucket``.

    Args:
        payload: Słownik JSON z kluczem ``check_runs``.

    Returns:
        list[dict[str, str]]: Wpisy zgodne z ``gh pr checks --json name,state,bucket``.
    """
    runs = payload.get("check_runs") or []
    result: list[dict[str, str]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        status = str(run.get("status") or "").lower()
        conclusion = str(run.get("conclusion") or "").lower()
        if status != "completed":
            bucket = "pending"
            state = (status or "pending").upper()
        elif conclusion == "success":
            bucket = "pass"
            state = "SUCCESS"
        elif conclusion in ("neutral", "skipped"):
            bucket = "skipping"
            state = conclusion.upper()
        elif conclusion == "cancelled":
            bucket = "cancel"
            state = "CANCELLED"
        elif conclusion in _FAIL_CONCLUSIONS:
            bucket = "fail"
            state = conclusion.upper()
        else:
            bucket = "pending"
            state = (conclusion or status or "pending").upper()
        result.append({"name": str(run.get("name", "")), "state": state, "bucket": bucket})
    return result


def map_commit_statuses(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Przekształć odpowiedź ``/commits/{sha}/status`` na wpisy ``name,state,bucket``.

    Args:
        payload: Słownik JSON z kluczem ``statuses``.

    Returns:
        list[dict[str, str]]: Wpisy zgodne z ``gh pr checks --json name,state,bucket``.
    """
    statuses = payload.get("statuses") or []
    result: list[dict[str, str]] = []
    for entry in statuses:
        if not isinstance(entry, dict):
            continue
        raw_state = str(entry.get("state") or "pending").lower()
        if raw_state == "success":
            bucket = "pass"
        elif raw_state in ("failure", "error"):
            bucket = "fail"
        else:
            bucket = "pending"
        result.append(
            {
                "name": str(entry.get("context", "")),
                "state": raw_state.upper(),
                "bucket": bucket,
            }
        )
    return result


def map_latest_reviews(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Zredukuj historię recenzji REST ``/pulls/{n}/reviews`` do ``latestReviews``.

    Komentarz (``COMMENTED``) nie nadpisuje wcześniejszej decyzji (``APPROVED``,
    ``CHANGES_REQUESTED``, ``DISMISSED``) tego samego autora, a ``PENDING`` jest pomijane.

    Args:
        items: Chronologiczna lista recenzji z REST API.

    Returns:
        list[dict[str, Any]]: Lista wpisów ``{"author": {"login": ...}, "state": ...}``.
    """
    latest: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        state = str(item.get("state") or "").upper()
        if not state or state == "PENDING":
            continue
        user = item.get("user") or {}
        login = str(user.get("login", "unknown")) if isinstance(user, dict) else "unknown"
        prev = latest.get(login)
        if state == "COMMENTED" and prev in _DECISION_STATES:
            continue
        latest[login] = state
    return [{"author": {"login": login}, "state": state} for login, state in latest.items()]
