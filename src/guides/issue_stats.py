"""``kit-ai issue stats`` — analiza i priorytetyzacja otwartych issues.

Generuje raport z dokładnie 4 sekcjami:
  1. Status bieżący: Co faktycznie zostało do zrobienia?
  2. Rekomendowana kolejność prac (Roadmapa)
  3. Podejście, skille i metodyka per zadanie
  4. Przegląd gotowości issues pod issue-run
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from guides.github_api import (
    GhRun,
    fetch_rest_pages,
    gh_env,
    is_cloud_session,
    is_graphql_blocked_error,
    map_rest_issue,
    map_rest_issue_state,
    map_rest_pr,
)

SECTION_HEADERS = [
    "## 1. Status bieżący: Co faktycznie zostało do zrobienia?",
    "## 2. Rekomendowana kolejność prac (Roadmapa)",
    "## 3. Podejście, skille i metodyka per zadanie",
    "## 4. Przegląd gotowości issues pod issue-run",
]

SIZES = ("S", "M", "L")
SIZE_PREFIX = "size: "

_LABEL_READY = "ready-for-agent"
_LABEL_HUMAN = "ready-for-human"
_LABEL_NEEDS_INFO = "needs-info"
_LABEL_TRIAGE = "needs-triage"
_LABEL_WONTFIX = "wontfix"
_LABEL_NEEDS_LOCAL = "needs-local"

_SKIP_LABELS = {_LABEL_HUMAN, _LABEL_NEEDS_INFO, _LABEL_TRIAGE, _LABEL_WONTFIX}

_EFFORT_RE = re.compile(
    r"\bkryteria\s+akceptacji\b|\bkryteri[au]m\s+uko[ńn]czenia\b|\bplan\s+skr[oó]cony\b",
    re.IGNORECASE,
)
_PATH_RE = re.compile(
    r"(?<![\w./-])((?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_.\-]+\.[A-Za-z0-9]+"
    r"|[A-Za-z0-9_.\-]+\.(?:py|md|toml|yaml|yml|json|mjs|js|ts|tsx|sh))"
)
_BACKTICK_RE = re.compile(r"`([^`]+)`")
# Cały span backtickowy jako katalog: bez spacji, placeholderów (``<N>``, ``…``) i wiodącego ``/``,
# więc ``git grep … templates/shared`` czy ``/kit-ai:git-start`` to nie ścieżki.
_BARE_DIR_RE = re.compile(r"[^\s/<>…:]+(?:/[^\s/<>…:]+)+")
_ROOT_GLOB_RE = re.compile(r"\*+[A-Za-z0-9_.\-]*\.[A-Za-z0-9]+")
_DIR_PATH_RE = re.compile(r"^(?:[A-Za-z0-9_.\-]+/)+$")
_SCOPE_HEADER_RE = re.compile(r"^#{1,6}\s+Zakres\b", re.IGNORECASE)
_PARENT_RE = re.compile(
    r"\b(?:parent|epic|nadrz[ęe]dne(?:\s+issue)?)[:\s#]*#?(\d+)", re.IGNORECASE
)
_DEP_RE = re.compile(
    r"\b(?:zale[żz]y\s+od|wymaga|po|depends\s+on|blocked\s+by|prerequisite:?|sub-issue\s+pod)\s+#?(\d+)",
    re.IGNORECASE,
)
_SPEC_PATH_RE = re.compile(r"docs/design/[^\s`\"'\)\]]+\.md")
_NEGATION_RE = re.compile(
    r"\b(brak|bez|nie\s+ma|missing|no\s+spec|not\s+found)\b", re.IGNORECASE
)
# Placeholder treści sekcji Spec (poza samą negacją): TODO/TBD/none/n/a.
_SPEC_PLACEHOLDER_RE = re.compile(r"\b(todo|tbd|none|n/?a)\b", re.IGNORECASE)
# Goły katalog jednosegmentowy w prozie rozpoznajemy tylko dla znanych katalogów
# głównych repo, inaczej każde słowo byłoby ścieżką (#708).
_KNOWN_ROOT_DIRS = {"src", "tests", "docs", "templates", "modules", "scripts"}
# Glob ścieżkowy w prozie (też bez backticków): ``src/**/*.py``, ``**/*.py``, ``*.py``.
_PLAIN_GLOB_RE = re.compile(
    r"(?<![\w./*-])((?:(?:[A-Za-z0-9_.\-]+|\*\*|\*)/)*"
    r"[A-Za-z0-9_.\-]*\*+[A-Za-z0-9_.\-]*(?:/[A-Za-z0-9_.\-*]+)*)"
)
_SPEC_SECTION_RE = re.compile(r"^#{1,6}\s+(?:design\s+)?spec\b", re.IGNORECASE)
_NO_SCOPE_REASON = "brak ścieżek w ## Zakres — szeregowo"


def _clean_md(text: str) -> str:
    """Zabezpiecz tekst przed rozbiciem komórek tabeli Markdown."""
    return text.replace("|", "/").strip()


def _is_dir_path(path: str) -> bool:
    """Czy ścieżka wygląda na katalog (``/`` na końcu albo ostatni segment bez kropki)."""
    stripped = path.strip()
    if stripped.endswith("/"):
        return True
    last = stripped.rstrip("/").rsplit("/", 1)[-1]
    return "." not in last


def _paths_overlap(left: str, right: str) -> bool:
    """Czy dwie ścieżki się nakładają — z granicą separatora ``/``.

    Args:
        left: Pierwsza ścieżka/katalog/glob po normalizacji zakresu.
        right: Druga ścieżka/katalog/glob.

    Returns:
        bool: ``True`` tylko przy równości albo zawieraniu katalogu
        po granicy ``/`` (``src/guides`` nie koliduje z ``src/guides2``,
        a ``src/a.py`` nie z ``src/a.py2``).
    """
    a = left.strip().rstrip("/")
    b = right.strip().rstrip("/")
    if not a or not b:
        return False
    # ``.`` = katalog główny repo (glob ``*.py``/``**/*.py``): koliduje ze wszystkim.
    if a in (".", "./") or b in (".", "./"):
        return True
    if a == b:
        return True
    if _is_dir_path(left) and b.startswith(a + "/"):
        return True
    if _is_dir_path(right) and a.startswith(b + "/"):
        return True
    return False


def paths_collide(left: list[str], right: list[str]) -> bool:
    """Czy listy ścieżek dwóch issues mają jakiekolwiek przecięcie."""
    return any(_paths_overlap(a, b) for a in left for b in right)


def _touches_reload_snapshot(paths: list[str], snapshot_paths: list[str]) -> bool:
    """Czy zakres issue dotyka plików objętych snapshotem reloadu kita."""
    for path in paths:
        clean = path.strip("/")
        if clean in (".", "") and path.strip().rstrip("/").endswith("."):
            return True
        for snap in snapshot_paths:
            if clean == snap or snap.startswith(clean + "/") or clean.startswith(snap + "/"):
                return True
            # Szablon agenta generuje pliki klienta oparte o nazwę pliku/stem.
            if clean.startswith("templates/shared/agents/"):
                stem = Path(clean).stem
                if stem and (f"/{stem}/" in snap or snap.endswith(f"/{stem}.md")):
                    return True
    return False


def read_profile_tiers(workspace: Path) -> dict[str, str]:
    """Tiery ``backend``/``web``/``mobile`` z Profilu projektu (brak pliku = ``none``).

    Args:
        workspace: Katalog repo z ``.ai/project.profile.yaml``.

    Returns:
        dict[str, str]: Wartości tierów; nieobecne klucze mają ``"none"``.
    """
    tiers = {"backend": "none", "web": "none", "mobile": "none"}
    profile = Path(workspace) / ".ai" / "project.profile.yaml"
    if not profile.is_file():
        return tiers
    for line in profile.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^(backend|web|mobile):\s*(\S+)", line)
        if match:
            tiers[match.group(1)] = match.group(2)
    return tiers


def _has_design_spec(
    body: str, *, number: int | None = None, workspace: Path | None = None
) -> bool:
    """Czy body/workspace dowodzą istnienia speca (nie sama wzmianka ścieżki).

    Spec istnieje, gdy: sekcja ``## Spec``/``## Design Spec`` ma niepustą
    treść, albo wskazany plik ``docs/design/*.md`` istnieje w ``workspace``
    (w tym ``docs/design/<number>.md``), bez negacji w linii ze ścieżką.

    Args:
        body: Treść issue.
        number: Numer issue (do ``docs/design/<N>.md``).
        workspace: Repo, gdy znane; bez niego sprawdzenie pliku odpada.

    Returns:
        bool: Czy spec jest faktycznie dostępny.
    """
    if not body:
        # Bez body plik <N>.md w workspace nadal może istnieć.
        if workspace is not None and number is not None:
            return (Path(workspace) / "docs" / "design" / f"{number}.md").is_file()
        return False
    lines = body.splitlines()
    # Sekcja nagłówkowa Spec/Design Spec z niepustą treścią.
    for idx, line in enumerate(lines):
        if _SPEC_SECTION_RE.match(line.strip()):
            for follow in lines[idx + 1:]:
                stripped = follow.strip()
                if re.match(r"^#{1,6}\s+", stripped):
                    break
                if stripped and not _NEGATION_RE.search(stripped) and not _SPEC_PLACEHOLDER_RE.search(stripped):
                    return True
    if workspace is not None:
        candidates: list[str] = []
        if number is not None:
            candidates.append(f"docs/design/{number}.md")
        for line in lines:
            if _NEGATION_RE.search(line):
                continue
            for match in _SPEC_PATH_RE.finditer(line):
                candidates.append(match.group(0).rstrip(".,;:"))
        for rel in candidates:
            if (Path(workspace) / rel).is_file():
                return True
    return False


class RepoFiles:
    """Indeks plików z ``git ls-files``: rozwija gołe nazwy ze ``## Zakres`` i odsiewa nie-ścieżki."""

    def __init__(self, files: list[str]) -> None:
        """Zbuduj indeks.

        Args:
            files: Ścieżki plików względem korzenia repo, z separatorem ``/``.
        """
        self._root = {f for f in files if "/" not in f}
        self._top_dirs = {f.split("/", 1)[0] for f in files if "/" in f}
        self._by_name: dict[str, list[str]] = {}
        for path in files:
            self._by_name.setdefault(path.rsplit("/", 1)[-1], []).append(path)

    def resolve(self, path: str) -> list[str]:
        """Rozwiń ścieżkę ze zakresu do ścieżek repo.

        Args:
            path: Ścieżka wyciągnięta z body issue.

        Returns:
            list[str]: Goła nazwa pliku → plik w korzeniu albo wszystkie pliki o tej nazwie (brak = pusta
            lista). Katalog bez końcowego ``/`` spoza katalogów głównych repo (``n/d``) → pusta lista.
            Reszta bez zmian, bo ``## Zakres`` może wskazywać plik, którego jeszcze nie ma.
        """
        if path == "." or path.endswith("/") or path in self._top_dirs or path in _KNOWN_ROOT_DIRS:
            return [path]
        if "/" not in path:
            return [path] if path in self._root else self._by_name.get(path, [])
        if _is_dir_path(path) and path.split("/", 1)[0] not in self._top_dirs:
            return []
        return [path]


def load_repo_files(workspace: Path) -> RepoFiles | None:
    """Indeks plików repo.

    Args:
        workspace: Katalog repo.

    Returns:
        RepoFiles | None: ``None``, gdy to nie repo gita albo brak śledzonych plików (ścieżki zostają surowe).
    """
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", "ls-files"],
            cwd=workspace,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    files = proc.stdout.splitlines() if proc.returncode == 0 else []
    return RepoFiles(files) if files else None


@dataclass
class IssueInfo:
    """Dane jednego issue z listy."""

    number: int
    title: str
    labels: list[str] = field(default_factory=list)
    body: str = ""
    state: str = "open"
    merged_pr: bool = False  # Czy powiązane PR zmergowane na dev?
    closed_deps: set[int] = field(default_factory=set)  # Zależności zamknięte na GitHubie, już nie blokują.
    linked_deps: set[int] = field(default_factory=set)  # Relacja ``blocked_by`` z API GitHuba, poza body (#788).
    repo_files: RepoFiles | None = field(default=None, repr=False, compare=False)
    sub_issues: dict[int, str] = field(default_factory=dict)  # Sub-issues z GitHuba: numer -> stan (#848).

    @property
    def parent_skip_reason(self) -> str | None:
        """Powód pominięcia issue nadrzędnego; ``None``, gdy nie ma sub-issues."""
        if not self.sub_issues:
            return None
        opened = [f"#{num}" for num, state in sorted(self.sub_issues.items()) if state != "closed"]
        if opened:
            return f"issue nadrzędne, otwarte sub-issues: {', '.join(opened)}"
        return f"issue nadrzędne, wszystkie sub-issues zamknięte ({len(self.sub_issues)}) — sprawdź i zamknij"

    @property
    def clean_title(self) -> str:
        return _clean_md(self.title)

    @property
    def skip_label(self) -> str | None:
        for lbl in self.labels:
            if lbl in _SKIP_LABELS:
                return lbl
        return None

    @property
    def is_ready(self) -> bool:
        return _LABEL_READY in self.labels

    @property
    def needs_local(self) -> bool:
        return _LABEL_NEEDS_LOCAL in self.labels

    @property
    def issue_type(self) -> str:
        for lbl in self.labels:
            if lbl.startswith("type: "):
                return lbl.removeprefix("type: ")
            if lbl in ("bug", "enhancement"):
                return lbl
        return "inne"

    @property
    def acceptance_criteria_count(self) -> int:
        """Szacunkowa liczba kryteriów akceptacji z body issue."""
        if not self.body:
            return 0
        lines = [ln.strip() for ln in self.body.splitlines()]
        in_criteria = False
        count = 0
        for line in lines:
            if _EFFORT_RE.search(line):
                in_criteria = True
                continue
            if in_criteria:
                if re.match(r"^#{1,6}\s+", line) and not _EFFORT_RE.search(line):
                    in_criteria = False
                elif re.match(r"^[-*]\s+\S", line) or re.match(r"^\d+\.\s+\S", line):
                    count += 1
        return max(count, 0)

    @property
    def size_label(self) -> str | None:
        """Rozmiar z etykiety ``size: S|M|L`` albo ``None``."""
        for lbl in self.labels:
            if lbl.startswith(SIZE_PREFIX) and lbl.removeprefix(SIZE_PREFIX) in SIZES:
                return lbl.removeprefix(SIZE_PREFIX)
        return None

    @property
    def effort(self) -> str:
        """Nakład ``S``/``M``/``L``: etykieta ``size:`` wygrywa, bez niej liczba kryteriów."""
        if self.size_label:
            return self.size_label
        cnt = self.acceptance_criteria_count
        return "S" if cnt <= 2 else "M" if cnt <= 4 else "L"

    @property
    def effort_label(self) -> str:
        """Nakład z podanym źródłem: etykieta albo liczba kryteriów."""
        if self.size_label:
            return f"{self.size_label} (etykieta)"
        return {"S": "S (≤2 kryteria)", "M": "M (3–4 kryteria)", "L": "L (>4 kryteria)"}[self.effort]

    @property
    def effort_key(self) -> tuple[int, int]:
        """Klucz sortowania: rozmiar, potem liczba kryteriów."""
        return SIZES.index(self.effort), self.acceptance_criteria_count

    @property
    def estimated_minutes(self) -> str:
        """Szacunek czasu dla nakładu."""
        return {"S": "5–15 min", "M": "15–30 min", "L": "30–60 min"}[self.effort]

    @property
    def dependencies(self) -> list[int]:
        """Numery innych issues, od których to issue zależy (bez zamkniętych, ``closed_deps``)."""
        deps = sorted(self.linked_deps - self.closed_deps - {self.number})
        for line in (self.body or "").splitlines():
            for match in _DEP_RE.finditer(line):
                try:
                    num = int(match.group(1))
                    if num != self.number and num not in deps and num not in self.closed_deps:
                        deps.append(num)
                except ValueError:
                    continue
        return deps

    @property
    def blocked_by(self) -> list[int]:
        """Zaliasowanie ``dependencies`` pod nazwę relacji ``blocked_by`` z GitHuba."""
        return self.dependencies

    @property
    def parent_number(self) -> int | None:
        """Numer issue nadrzędnego/epickiego, gdy body go nazywa."""
        if not self.body:
            return None
        match = _PARENT_RE.search(self.body)
        if match:
            num = int(match.group(1))
            return num if num != self.number else None
        return None

    @property
    def design_labels(self) -> list[str]:
        """Etykiety ``design:*`` tego issue."""
        return [lbl for lbl in self.labels if lbl.startswith("design:")]

    @property
    def scope_paths(self) -> list[str]:
        """Ścieżki zakresu; przy znanym ``repo_files`` rozwinięte do ścieżek repo."""
        if self.repo_files is None:
            return self._raw_scope_paths
        return list(dict.fromkeys(p for raw in self._raw_scope_paths for p in self.repo_files.resolve(raw)))

    @property
    def _raw_scope_paths(self) -> list[str]:
        """Ścieżki/katalogi z sekcji ``## Zakres`` (fallback: całe body, gdy sekcji brak)."""
        if not self.body:
            return []
        lines = self.body.splitlines()
        section: list[str] = []
        in_scope = False
        seen_scope = False
        for line in lines:
            stripped = line.strip()
            if _SCOPE_HEADER_RE.match(stripped):
                in_scope = True
                seen_scope = True
                continue
            if in_scope and re.match(r"^#{1,6}\s+", stripped):
                in_scope = False
            if in_scope:
                section.append(line)
        source = "\n".join(section) if seen_scope else self.body
        paths: list[str] = []

        def add(token: str) -> None:
            token = token.strip().rstrip(",;")
            if token and token not in paths:
                paths.append(token)

        def add_glob(token: str) -> None:
            """Dodaj katalog wynikający z globa (``.`` dla globów od korzenia repo)."""
            token = token.strip().rstrip(".,;")
            # Glob ma ``/`` albo postać ``*.ext``; reszta to kursywa, lista lub rodzina nazw (``review-*``).
            if token.startswith("/") or ("/" not in token and not _ROOT_GLOB_RE.fullmatch(token)):
                return
            # Usuń wiodące segmenty ``**/`` — nie zawężają katalogu.
            while token.startswith("**/"):
                token = token[3:]
            prefix = token.split("*", 1)[0]
            if "/" in prefix:
                add(prefix[: prefix.rfind("/") + 1])
            else:
                # ``*.py`` / ``**/*.py`` / ``*/x.py``: korzeń repo koliduje ze wszystkim.
                add(".")

        # Ścieżki w backtickach (też katalogi bez rozszerzenia) mają pierwszeństwo.
        for span in _BACKTICK_RE.finditer(source):
            inner = span.group(1).strip()
            if "*" in inner:
                # Komenda ze spacjami: tylko same globy, bez reszty argumentów.
                for token in _PLAIN_GLOB_RE.findall(inner) if re.search(r"\s", inner) else [inner]:
                    add_glob(token)
                continue
            if _DIR_PATH_RE.match(inner):
                add(inner)
            elif _BARE_DIR_RE.fullmatch(inner) and "." not in inner.rsplit("/", 1)[-1]:
                # Katalog bez końcowego ``/`` (``src/guides``).
                add(inner)
            elif "/" not in inner and "." not in inner and inner in _KNOWN_ROOT_DIRS:
                # Goły katalog jednosegmentowy (``src``); inne słowa (``issue-run``) to nie ścieżki.
                add(inner)
            else:
                for match in _PATH_RE.finditer(inner):
                    add(match.group(1).rstrip("."))
        plain = _BACKTICK_RE.sub(" ", source)
        for match in _PATH_RE.finditer(plain):
            add(match.group(1).rstrip("."))
        # Globy także poza backtickami (``src/**/*.py``, ``**/*.py``, ``*.py``).
        for match in _PLAIN_GLOB_RE.finditer(plain):
            add_glob(match.group(1))
        # Katalogi także poza backtickami (ostatni segment bez rozszerzenia).
        for match in re.finditer(
            r"(?<![\w./-])((?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_.\-]+(?:/\*[\w.*-]*)?|\*{1,2}/[\w.*/-]+)",
            plain,
        ):
            token = match.group(1).rstrip(".,;")
            if "*" in token:
                continue  # Globy obsługuje _PLAIN_GLOB_RE powyżej (bez duplikatów).
            elif "." not in token.rstrip("/").rsplit("/", 1)[-1]:
                add(token)
        # Katalog jednosegmentowy z ``/`` (``src/``) oraz goły znany katalog główny.
        for match in re.finditer(r"(?<![\w./-])([A-Za-z0-9_.\-]+/)(?![\w./-])", plain):
            add(match.group(1))
        # Fallback na całe body: goły ``docs`` w prozie to zwykłe słowo, nie katalog (#787).
        if seen_scope:
            for match in re.finditer(r"(?<![\w./-])([A-Za-z0-9_.\-]+)(?![\w./-])", plain):
                if match.group(1) in _KNOWN_ROOT_DIRS:
                    add(match.group(1))
        return paths

    @property
    def has_scope_section(self) -> bool:
        """Czy body ma sekcję ``## Zakres``."""
        return any(_SCOPE_HEADER_RE.match(line.strip()) for line in (self.body or "").splitlines())

    def host_reasons(
        self,
        snapshot_paths: list[str] | None = None,
        *,
        workspace: Path | None = None,
    ) -> tuple[str, list[str]]:
        """Klasyfikacja hosta: ``("vps"|"local", powody)``.

        Args:
            snapshot_paths: Klucze ``reload_snapshot.json`` (repo kita) do wykrycia
                zmian wymagających reloadu/snapshotu.
            workspace: Repo do sprawdzenia istniejącego ``docs/design/*.md``.

        Returns:
            tuple[str, list[str]]: Klasa hosta i lista ludzkich powodów.
        """
        reasons: list[str] = []
        if self.needs_local:
            reasons.append("etykieta `needs-local`")
        if self.design_labels and not _has_design_spec(
            self.body or "", number=self.number, workspace=workspace
        ):
            reasons.append(f"etykieta `{self.design_labels[0]}` bez speca (brak `docs/design/*.md`)")
        if snapshot_paths and not self.scope_paths:
            reasons.append("nieznany zakres (brak ścieżek w ## Zakres) — możliwy reload/snapshot")
        elif snapshot_paths and _touches_reload_snapshot(self.scope_paths, snapshot_paths):
            reasons.append("zmiany objęte `reload_snapshot.json` (wymaga snapshotu/reloadu)")
        return ("local" if reasons else "vps"), reasons

    @property
    def host_classification(self) -> str:
        """``vps`` albo ``local`` — patrz :meth:`host_reasons` (bez snapshotu)."""
        return self.host_reasons()[0]

    @property
    def is_local_only(self) -> bool:
        """Czy issue wymaga hosta ``local``."""
        return self.host_classification == "local"

    @property
    def is_vps_ready(self) -> bool:
        """Czy issue można bezpiecznie wykonać na VPS."""
        return self.host_classification == "vps"

    @property
    def open_questions(self) -> list[str]:
        """Wykryj sekcję 'Otwarte pytania' lub pytania blokujące."""
        if not self.body:
            return []
        questions: list[str] = []
        in_q_section = False
        for line in self.body.splitlines():
            s = line.strip()
            if re.search(r"\botwarte\s+pytani[ae]\b", s, re.IGNORECASE):
                in_q_section = True
                continue
            if in_q_section:
                if re.match(r"^#{1,6}\s+", s):
                    in_q_section = False
                elif s.startswith("- ") or s.startswith("* ") or s.endswith("?"):
                    q = s.lstrip("-* ").strip()
                    if q:
                        questions.append(_clean_md(q))
            elif "?" in s and not s.startswith("http") and not s.startswith("<!--"):
                questions.append(_clean_md(s.lstrip("-* ").strip()))
        return questions


def _gh_run(argv: list[str], cwd: Path) -> str:
    """Uruchom ``gh`` w katalogu ``cwd`` i zwróć stdout. Podnosi RuntimeError przy błędzie."""
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            env=gh_env(cwd),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as err:
        raise RuntimeError(f"Nie można uruchomić gh: {err}") from err
    if proc.returncode != 0:
        err_msg = proc.stderr.strip() or f"gh zakończony kodem {proc.returncode}"
        raise RuntimeError(f"Błąd gh: {err_msg}")
    return proc.stdout


def fetch_issues(workspace: Path, gh_run: GhRun = _gh_run) -> tuple[list[IssueInfo], bool]:
    """Pobierz otwarte issues przez ``gh issue list`` (w chmurze REST). Zwraca (issues, is_partial)."""
    if is_cloud_session():
        data = [
            map_rest_issue(item)
            for item in fetch_rest_pages(
                gh_run,
                workspace,
                "repos/{owner}/{repo}/issues?state=open",
                limit=100,
                exclude_prs=True,
            )
        ]
    else:
        raw = gh_run(
            [
                "gh", "issue", "list",
                "--state", "open",
                "--limit", "100",
                "--json", "number,title,labels,body,state",
            ],
            workspace,
        )
        if not raw.strip():
            return [], False
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return [], False
        if not isinstance(data, list):
            return [], False

    issues: list[IssueInfo] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        number = item.get("number")
        title = item.get("title", "")
        if not isinstance(number, int) or not isinstance(title, str):
            continue
        raw_labels = item.get("labels") or []
        labels: list[str] = []
        for lbl in raw_labels:
            if isinstance(lbl, dict):
                name = lbl.get("name", "")
                if isinstance(name, str) and name:
                    labels.append(name)
            elif isinstance(lbl, str) and lbl:
                labels.append(lbl)
        body = item.get("body") or ""
        state = item.get("state", "open")
        issues.append(IssueInfo(
            number=number,
            title=str(title),
            labels=labels,
            body=str(body),
            state=str(state),
        ))
    is_partial = len(issues) >= 100
    return issues, is_partial


def _attach_sub_issues_rest(issues: list[IssueInfo], workspace: Path, gh_run: GhRun) -> None:
    """Uzupełnij ``sub_issues`` przez REST ``/issues/{n}/sub_issues`` (sesja chmury)."""
    for issue in issues:
        try:
            nodes = fetch_rest_pages(
                gh_run,
                workspace,
                f"repos/{{owner}}/{{repo}}/issues/{issue.number}/sub_issues",
                limit=100,
            )
            issue.sub_issues = {int(node["number"]): str(node.get("state", "open")).lower() for node in nodes}
        except (RuntimeError, ValueError, KeyError, TypeError):
            continue


def attach_sub_issues(issues: list[IssueInfo], workspace: Path, gh_run: GhRun = _gh_run) -> None:
    """Uzupełnij ``sub_issues`` jednym zapytaniem GraphQL (w chmurze REST, #848, #906).

    Args:
        issues: Issues do sprawdzenia; dostają ``sub_issues``.
        workspace: Katalog repo.
        gh_run: Wywołanie ``gh``. Błąd (np. API bez sub-issues) zostawia plan bez zmian.
    """
    if not issues:
        return
    if is_cloud_session():
        _attach_sub_issues_rest(issues, workspace, gh_run)
        return
    # ``issueOrPullRequest``: numer PR na liście nie psuje całego zapytania.
    fields = " ".join(
        f"i{issue.number}: issueOrPullRequest(number: {issue.number}) "
        "{ ... on Issue { subIssues(first: 100) { nodes { number state } } } }"
        for issue in issues
    )
    query = f"query($owner: String!, $repo: String!) {{ repository(owner: $owner, name: $repo) {{ {fields} }} }}"
    try:
        raw = gh_run(
            ["gh", "api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-f", f"query={query}"],
            workspace,
        )
        repository = json.loads(raw)["data"]["repository"]
        for issue in issues:
            nodes = ((repository.get(f"i{issue.number}") or {}).get("subIssues") or {}).get("nodes") or []
            issue.sub_issues = {int(node["number"]): str(node["state"]).lower() for node in nodes}
    except RuntimeError as err:
        if is_graphql_blocked_error(str(err)):
            _attach_sub_issues_rest(issues, workspace, gh_run)
        return
    except (ValueError, KeyError, TypeError, AttributeError):
        return


def _pr_links_issue(issue_number: int, pr: dict[str, Any]) -> bool:
    """Czy PR jest faktycznie powiązany z issue (nie przypadkowe wspomnienie)."""
    base = pr.get("baseRefName", "")
    if not (isinstance(base, str) and base in ("dev", "main", "master")):
        return False
    pr_title = str(pr.get("title", ""))
    pr_head = str(pr.get("headRefName", ""))
    pr_body = str(pr.get("body", ""))
    num_pattern = str(issue_number)
    title_linked = f"#{num_pattern}" in pr_title or f"({num_pattern})" in pr_title
    branch_linked = bool(re.search(rf"[/-]{num_pattern}(?:[-/]|$)", pr_head))
    body_linked = bool(
        re.search(
            rf"(?i)\b(close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved)\s+[:#]?\s*{num_pattern}\b",
            pr_body,
        )
        or re.search(rf"(?i)issues?/{num_pattern}\b", pr_body)
    )
    return title_linked or branch_linked or body_linked


_MERGED_PRS_CLOUD_LIMIT = 1000


def detect_merged_issues(issues: list[IssueInfo], workspace: Path, gh_run: GhRun = _gh_run) -> bool:
    """Oznacz issues, których powiązane PR zostały faktycznie zmergowane na dev.

    W sesji chmury pobiera kolejne strony zamkniętych PR-ów przez REST
    (do wyczerpania albo ``_MERGED_PRS_CLOUD_LIMIT``) i filtruje te z ``merged_at``.

    Returns:
        bool: ``True``, gdy lista zamkniętych PR-ów w chmurze została obcięta limitem.
    """
    if is_cloud_session():
        try:
            raw_prs = fetch_rest_pages(
                gh_run,
                workspace,
                "repos/{owner}/{repo}/pulls?state=closed&sort=updated&direction=desc",
                limit=_MERGED_PRS_CLOUD_LIMIT,
            )
        except (RuntimeError, ValueError):
            return False
        merged = [map_rest_pr(pr) for pr in raw_prs if pr.get("merged_at")]
        for issue in issues:
            if any(_pr_links_issue(issue.number, pr) for pr in merged):
                issue.merged_pr = True
        return len(raw_prs) >= _MERGED_PRS_CLOUD_LIMIT
    for issue in issues:
        try:
            raw = gh_run(
                [
                    "gh", "pr", "list",
                    "--state", "merged",
                    "--search", f"#{issue.number}",
                    "--json", "number,title,baseRefName,headRefName,body",
                    "--limit", "5",
                ],
                workspace,
            )
        except RuntimeError:
            continue
        if not raw.strip():
            continue
        try:
            prs: Any = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(prs, list):
            continue
        for pr in prs:
            if isinstance(pr, dict) and _pr_links_issue(issue.number, pr):
                issue.merged_pr = True
                break
    return False


def drop_closed_dependencies(issues: list[IssueInfo], workspace: Path, gh_run: GhRun = _gh_run) -> None:
    """Zdejmij z issues zależności, które na GitHubie są już zamknięte albo zmergowane.

    Args:
        issues: Otwarte issues; dostają ``closed_deps``.
        workspace: Katalog repo.
        gh_run: Wywołanie ``gh``. Błąd zostawia zależność jako blokadę.
    """
    open_numbers = {i.number for i in issues}
    closed: set[int] = set()
    for num in sorted({d for i in issues for d in i.dependencies} - open_numbers):
        try:
            if is_cloud_session():
                raw = gh_run(["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{num}"], workspace)
                data = {"state": map_rest_issue_state(json.loads(raw))}
            else:
                # Działa też dla numeru PR (stan ``MERGED``).
                data = json.loads(gh_run(["gh", "issue", "view", str(num), "--json", "state"], workspace))
        except (RuntimeError, ValueError):
            continue
        if isinstance(data, dict) and str(data.get("state", "")).upper() in ("CLOSED", "MERGED"):
            closed.add(num)
    for issue in issues:
        issue.closed_deps = closed


def _issue_run_command(issue: IssueInfo) -> str:
    """Gotowa komenda ``/kit-ai:issue-run`` dla issue."""
    return f"/kit-ai:issue-run #{issue.number}"


def _gh_edit_command(issue: IssueInfo, action: str) -> str:
    """Gotowa komenda ``gh issue edit`` dla issue."""
    if action == "ready":
        return (
            f"gh issue edit {issue.number} "
            f"--remove-label ready-for-human --remove-label needs-triage --add-label ready-for-agent"
        )
    if action == "skip":
        return (
            f"gh issue edit {issue.number} --add-label wontfix"
        )
    return f"gh issue edit {issue.number}"


def _find_cycle_members(candidates: list[IssueInfo]) -> dict[int, list[int]]:
    """Mapowanie numer -> członkowie cyklu, dla węzłów w cyklu ``blocked_by``.

    Args:
        candidates: Issues brane pod uwagę (zależności spoza listy ignorowane).

    Returns:
        dict[int, list[int]]: Każdy numer w cyklu i posortowana lista cyklu.
    """
    by_num = {i.number: i for i in candidates}
    result: dict[int, list[int]] = {}
    for issue in candidates:
        # DFS od zależności issue: czy da się wrócić do issue.number?
        stack = [d for d in issue.dependencies if d in by_num]
        seen: set[int] = set()
        cycle: set[int] = {issue.number}
        while stack:
            cur = stack.pop()
            if cur == issue.number:
                # Zbierz osiągalne z cyklu węzły, które też prowadzą z powrotem.
                result[issue.number] = sorted(cycle | _cycle_reachable(issue.number, by_num))
                break
            if cur in seen:
                continue
            seen.add(cur)
            cycle.add(cur)
            stack.extend(d for d in by_num[cur].dependencies if d in by_num)
    return result


def _cycle_reachable(start: int, by_num: dict[int, IssueInfo]) -> set[int]:
    """Węzły osiągalne z ``start`` i mogące do niego wrócić (członkowie tego samego cyklu)."""
    # Węzły, z których ``start`` jest osiągalny (odwrotny graf), przecięte z osiągalnymi.
    forward: set[int] = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        for dep in by_num.get(cur, IssueInfo(start, "")).dependencies:
            if dep in by_num and dep not in forward:
                forward.add(dep)
                stack.append(dep)
    reverse: dict[int, list[int]] = {n: [] for n in by_num}
    for num, iss in by_num.items():
        for dep in iss.dependencies:
            if dep in reverse:
                reverse[dep].append(num)
    backward: set[int] = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        for prev in reverse.get(cur, []):
            if prev not in backward:
                backward.add(prev)
                stack.append(prev)
    return (forward & backward) | {start}


def _sort_with_dependencies(ready: list[IssueInfo]) -> list[IssueInfo]:
    """Sortuj zadania gotowe uwzględniając zależności, a następnie nakład prac (S przed M przed L)."""
    ready_by_num = {i.number: i for i in ready}
    visited: set[int] = set()
    order: list[IssueInfo] = []

    def visit(issue: IssueInfo) -> None:
        if issue.number in visited:
            return
        visited.add(issue.number)
        # Najpierw odwiedź warunki wstępne, które są w liście ready
        for dep_num in issue.dependencies:
            if dep_num in ready_by_num and dep_num not in visited:
                visit(ready_by_num[dep_num])
        order.append(issue)

    # Sortuj wstępnie wg nakładu (S -> M -> L)
    effort_sorted = sorted(ready, key=lambda i: i.effort_key)
    for i in effort_sorted:
        visit(i)

    return order


@dataclass
class Wave:
    """Jedna fala: issues wykonywane równolegle (albo solo — szeregowo)."""

    index: int
    issues: list[IssueInfo] = field(default_factory=list)

    @property
    def numbers(self) -> list[int]:
        """Numery issues w fali, w kolejności deterministycznej."""
        return [i.number for i in self.issues]

    @property
    def kind(self) -> str:
        """``parallel`` dla fali z >1 issue, inaczej ``serial``."""
        return "parallel" if len(self.issues) > 1 else "serial"

    @property
    def reason(self) -> str:
        """Powód fali szeregowej wymuszonej nieznanym zakresem (pusty, gdy brak)."""
        if any(not issue.scope_paths for issue in self.issues):
            return _NO_SCOPE_REASON
        return ""

    @property
    def paths(self) -> list[str]:
        """Suma ścieżek zakresu wszystkich issues fali."""
        out: list[str] = []
        for issue in self.issues:
            for path in issue.scope_paths:
                if path not in out:
                    out.append(path)
        return out


@dataclass
class WavePlan:
    """Deterministyczny plan fal równoległych i szeregowych."""

    waves: list[Wave] = field(default_factory=list)
    excluded: list[IssueInfo] = field(default_factory=list)
    excluded_reasons: dict[int, str] = field(default_factory=dict)
    host: str = "auto"
    tiers: dict[str, str] = field(default_factory=dict)
    snapshot_paths: list[str] | None = None
    workspace: Path | None = None
    commands: dict[str, Any] = field(default_factory=dict)

    @property
    def ordered_issues(self) -> list[IssueInfo]:
        """Issues w kolejności krok po kroku (fala po fali)."""
        return [issue for wave in self.waves for issue in wave.issues]

    @property
    def ordered_numbers(self) -> list[int]:
        """Numery issues w kolejności krok po kroku."""
        return [i.number for i in self.ordered_issues]

    @property
    def warnings(self) -> list[dict[str, Any]]:
        """Ostrzeżenia o zaplanowanych issues bez sekcji ``## Zakres`` (#787)."""
        return [
            {
                "number": i.number,
                "message": "brak sekcji `## Zakres` — zakres zgadnięty z body; "
                "uzupełnij ją przez `/kit-ai:create-task`",
            }
            for i in self.ordered_issues
            if not i.has_scope_section
        ]

    @property
    def steps(self) -> list[IssueInfo]:
        """Alias ``ordered_issues``."""
        return self.ordered_issues

    def host_of(self, issue: IssueInfo) -> str:
        """Klasa hosta issue z uwzględnieniem snapshotu reloadu."""
        return issue.host_reasons(self.snapshot_paths, workspace=self.workspace)[0]

    def host_reasons_of(self, issue: IssueInfo) -> list[str]:
        """Powody klasyfikacji hosta issue."""
        return issue.host_reasons(self.snapshot_paths, workspace=self.workspace)[1]


def _load_snapshot_paths(workspace: Path | None) -> list[str] | None:
    """Klucze ``tests/fixtures/reload_snapshot.json`` z repo kita, gdy istnieje."""
    if workspace is None:
        return None
    snap = Path(workspace) / "tests" / "fixtures" / "reload_snapshot.json"
    if not snap.is_file():
        return None
    try:
        data = json.loads(snap.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError, OSError):
        return None
    return list(data) if isinstance(data, dict) else None


def _wave_commands(waves: list[Wave]) -> dict[str, Any]:
    """Gotowe komendy copy-paste: szeregowo (issue-run) i falami (wave-run)."""
    ordered = [n for wave in waves for n in wave.numbers]
    nums = " ".join(f"#{n}" for n in ordered)
    return {
        "issue_run": f"/kit-ai:issue-run {nums}".strip() if nums else "",
        "wave_run": [
            f"/kit-ai:wave-run {' '.join(f'#{n}' for n in w.numbers)}" for w in waves
        ],
    }


def build_wave_plan(
    issues: list[IssueInfo],
    *,
    host: str = "auto",
    tiers: dict[str, str] | None = None,
    snapshot_paths: list[str] | None = None,
    workspace: Path | None = None,
    numbers: list[int] | None = None,
) -> WavePlan:
    """Zbuduj plan fal z listy issues (deterministycznie).

    Fala równoległa = brak ``blocked_by`` między falami i brak przecięć ścieżek
    z ``## Zakres``. Kolizja plikowa albo zależność wymusza falę szeregową
    (kolejną). ``host="vps"`` odrzuca ``local-only`` do ``excluded``;
    ``"local"`` i ``"auto"`` (klasyfikacja bez filtrowania) planują wszystko.
    Zależności spoza puli kandydatów (brakujące w ``issues`` lub wykluczone
    przed planowaniem) są traktowane jako zewnętrzne/ignorowane; propagowane
    są tylko wykluczenia w trakcie planowania (host ``vps``, cykle
    ``blocked_by``) — patrz ``propagate_excluded``.

    Args:
        issues: Otwarte issues do zaplanowania.
        host: ``auto`` | ``vps`` | ``local``.
        tiers: Tiery Profilu (backend/web/mobile) — tylko do metadanych planu.
        snapshot_paths: Klucze snapshotu reloadu; bez niego — z ``workspace``.
        workspace: Repo (snapshot, Profil tierów, pliki do rozwinięcia ścieżek), gdy podano.
        numbers: Gdy podano, planuj tylko te numery (pomija filtr ready).

    Returns:
        WavePlan: Fale, odrzucone, kolejność i gotowe komendy.
    """
    if snapshot_paths is None and workspace is not None:
        snapshot_paths = _load_snapshot_paths(Path(workspace))
    resolved_tiers = tiers
    if resolved_tiers is None and workspace is not None:
        resolved_tiers = read_profile_tiers(Path(workspace))
    if workspace is not None:
        repo_files = load_repo_files(Path(workspace))
        for issue in issues:
            issue.repo_files = repo_files
    host_key = (host or "auto").strip().lower()
    if host_key not in ("auto", "vps", "local"):
        raise ValueError(f"Nieznany host: {host!r} (auto|vps|local)")

    excluded: list[IssueInfo] = []
    reasons: dict[int, str] = {}
    pool: list[IssueInfo] = []
    for issue in issues:
        if issue.merged_pr:
            excluded.append(issue)
            reasons[issue.number] = "zmergowane (PR na gałęzi integracyjnej)"
        elif issue.skip_label:
            excluded.append(issue)
            reasons[issue.number] = f"etykieta blokująca `{issue.skip_label}`"
        else:
            pool.append(issue)

    if numbers:
        wanted = set(numbers)
        candidates = [i for i in pool if i.number in wanted]
        # Jawnie żądane, ale nieobecne wśród otwartych issues: zgłoś, nie gub (#708).
        found = {i.number for i in issues}
        for num in sorted(wanted - found):
            excluded.append(IssueInfo(number=num, title=""))
            reasons[num] = "nie znaleziono wśród otwartych issues"
    elif any(i.is_ready for i in pool):
        candidates = [i for i in pool if i.is_ready]
        for issue in pool:
            if not issue.is_ready:
                excluded.append(issue)
                reasons[issue.number] = "brak etykiety `ready-for-agent`"
    else:
        candidates = list(pool)

    def propagate_excluded(pool_candidates: list[IssueInfo], triggers: set[int]) -> list[IssueInfo]:
        """Przenieś (transytywnie) zależne od ``triggers`` issues do ``excluded``.

        Propagacja obejmuje wyłącznie ``triggers`` przekazane przez wywołującego
        (issue nadrzędne, wykluczenia hosta ``vps`` albo członków cyklu ``blocked_by`` odkryte
        w trakcie planowania). Zależności spoza puli kandydatów — brakujące
        w ``issues`` albo wykluczone przed planowaniem (zmergowane, etykieta
        blokująca, brak ``ready-for-agent`` poza jawnym wyborem, numer spoza
        ``numbers``) — nie trafiają do ``triggers``, więc są traktowane jako
        zewnętrzne/ignorowane i nie wykluczają zależnych issues.

        Args:
            pool_candidates: Kandydaci do sprawdzenia zależności.
            triggers: Numery issues wykluczonych w trakcie planowania.

        Returns:
            list[IssueInfo]: Kandydaci bez (transytywnych) zależności od ``triggers``.
        """
        triggers = set(triggers)
        while True:
            kept_pool: list[IssueInfo] = []
            changed = False
            for issue in pool_candidates:
                bad = sorted(set(issue.blocked_by) & triggers)
                if bad:
                    excluded.append(issue)
                    reasons[issue.number] = f"zależne od wykluczonego #{bad[0]}"
                    triggers.add(issue.number)
                    changed = True
                else:
                    kept_pool.append(issue)
            pool_candidates = kept_pool
            if not changed:
                return pool_candidates

    parents = {i.number: reason for i in candidates if (reason := i.parent_skip_reason)}
    if parents:
        excluded += [i for i in candidates if i.number in parents]
        reasons.update(parents)
        candidates = propagate_excluded([i for i in candidates if i.number not in parents], set(parents))

    if host_key == "vps":
        kept: list[IssueInfo] = []
        vps_excluded: set[int] = set()
        for issue in candidates:
            klass, why = issue.host_reasons(snapshot_paths, workspace=workspace)
            if klass == "local":
                excluded.append(issue)
                reasons[issue.number] = "local-only: " + "; ".join(why)
                vps_excluded.add(issue.number)
            else:
                kept.append(issue)
        candidates = propagate_excluded(kept, vps_excluded)

    # Cykl blocked_by: nie rozrywaj cicho — wyklucz członków cyklu z powodem.
    cycles = _find_cycle_members(candidates)
    if cycles:
        kept = []
        for issue in candidates:
            if issue.number in cycles:
                members = " <-> ".join(f"#{n}" for n in cycles[issue.number])
                excluded.append(issue)
                reasons[issue.number] = f"cykl zależności blocked_by: {members}"
            else:
                kept.append(issue)
        candidates = propagate_excluded(kept, set(cycles))

    ordered = _sort_with_dependencies(candidates)
    waves: list[Wave] = []
    wave_of: dict[int, int] = {}
    for issue in ordered:
        min_wave = 0
        for dep in issue.dependencies:
            if dep in wave_of:
                min_wave = max(min_wave, wave_of[dep] + 1)
        idx = min_wave
        while True:
            while idx >= len(waves):
                waves.append(Wave(index=len(waves) + 1))
            # Pusta lista ścieżek = nieznany zakres = kolizja z każdym issue (#787).
            if not any(
                not issue.scope_paths
                or not other.scope_paths
                or paths_collide(issue.scope_paths, other.scope_paths)
                for other in waves[idx].issues
            ):
                waves[idx].issues.append(issue)
                wave_of[issue.number] = idx
                break
            idx += 1

    waves = [w for w in waves if w.issues]
    for pos, wave in enumerate(waves, 1):
        wave.index = pos
        wave.issues.sort(key=lambda i: (i.effort_key, i.number))

    return WavePlan(
        waves=waves,
        excluded=excluded,
        excluded_reasons=reasons,
        host=host_key,
        tiers=resolved_tiers or {},
        snapshot_paths=snapshot_paths,
        workspace=Path(workspace) if workspace is not None else None,
        commands=_wave_commands(waves),
    )


def wave_plan_to_dict(plan: WavePlan | list[IssueInfo]) -> dict[str, Any]:
    """Plan fal jako słownik (format ``--format json``).

    Args:
        plan: ``WavePlan`` albo lista ``IssueInfo`` (plan ``host="auto"``).

    Returns:
        dict[str, Any]: Fale, kolejność, odrzucone, hosty i komendy.
    """
    if isinstance(plan, list):
        plan = build_wave_plan(plan)
    return {
        "host": plan.host,
        "waves": [
            {
                "index": wave.index,
                "kind": wave.kind,
                "numbers": wave.numbers,
                "paths": wave.paths,
                "reason": wave.reason,
                "hosts": {str(i.number): plan.host_of(i) for i in wave.issues},
            }
            for wave in plan.waves
        ],
        "ordered": plan.ordered_numbers,
        "steps": [
            {
                "number": i.number,
                "title": i.clean_title,
                "host": plan.host_of(i),
                "blocked_by": i.blocked_by,
                "paths": i.scope_paths,
                "criteria": i.acceptance_criteria_count,
            }
            for i in plan.ordered_issues
        ],
        "issues": [
            {
                "number": i.number,
                "title": i.clean_title,
                "host": plan.host_of(i),
                "host_reasons": plan.host_reasons_of(i),
                "blocked_by": i.blocked_by,
                "paths": i.scope_paths,
                "criteria": i.acceptance_criteria_count,
                "parent": i.parent_number,
            }
            for i in plan.ordered_issues + plan.excluded
        ],
        "vps": [i.number for i in plan.ordered_issues if plan.host_of(i) == "vps"],
        "local": [i.number for i in plan.ordered_issues if plan.host_of(i) == "local"],
        "excluded": [
            {
                "number": i.number,
                "title": i.clean_title,
                "host": plan.host_of(i),
                "reason": plan.excluded_reasons.get(i.number, "poza planem fal"),
            }
            for i in plan.excluded
        ],
        "commands": plan.commands,
        "tiers": plan.tiers,
        "warnings": plan.warnings,
    }


def render_wave_plan(
    plan: WavePlan | list[IssueInfo], *, fmt: str = "md", host: str = "auto"
) -> str:
    """Renderuj plan fal jako Markdown (domyślnie) albo JSON.

    Args:
        plan: ``WavePlan`` albo lista ``IssueInfo``.
        fmt: ``md`` | ``json``.
        host: Host dla planu z listy (``auto`` ignorowane dla gotowego planu).

    Returns:
        str: Czytelna tabela fal + VPS vs local + kolejność + komendy.
    """
    if isinstance(plan, list):
        plan = build_wave_plan(plan, host=host)
    if fmt == "json":
        return json.dumps(wave_plan_to_dict(plan), ensure_ascii=False, indent=2)
    lines: list[str] = []
    lines.append("# Plan fal: równoległe vs szeregowe, VPS vs local")
    lines.append("")
    lines.append(f"Host planu: `{plan.host}` · fal: {len(plan.waves)} · zaplanowano: {len(plan.ordered_issues)}")
    lines.append("")
    lines.append("## Fale")
    lines.append("")
    lines.append("| Fala | Tryb | Issues | Host | Ścieżki zakresu |")
    lines.append("|---|---|---|---|---|")
    for wave in plan.waves:
        mode = "równoległa" if wave.kind == "parallel" else "szeregowa"
        nums = ", ".join(f"#{n}" for n in wave.numbers)
        hosts = ", ".join(sorted({plan.host_of(i) for i in wave.issues}))
        paths = ", ".join(f"`{p}`" for p in wave.paths) or "—"
        if wave.reason:
            paths = f"{paths} ({wave.reason})"
        lines.append(f"| {wave.index} | {mode} | {nums} | {hosts} | {paths} |")
    if not plan.waves:
        lines.append("| — | — | brak issues do zaplanowania | — | — |")
    lines.append("")
    if plan.warnings:
        lines.append("## Ostrzeżenia")
        lines.append("")
        for warning in plan.warnings:
            lines.append(f"- #{warning['number']}: {warning['message']}")
        lines.append("")
    lines.append("## VPS vs local")
    lines.append("")
    lines.append("| # | Tytuł | Host | Powód | `blocked_by` | Kryteria |")
    lines.append("|---|---|---|---|---|---|")
    for issue in plan.ordered_issues:
        why = "; ".join(plan.host_reasons_of(issue)) or "bezpieczne na VPS"
        deps = ", ".join(f"#{d}" for d in issue.blocked_by) or "brak"
        lines.append(
            f"| #{issue.number} | {issue.clean_title} | {plan.host_of(issue)} | {_clean_md(why)} | {deps} | {issue.acceptance_criteria_count} |"
        )
    lines.append("")
    lines.append("## Kolejność krok po kroku")
    lines.append("")
    for step, issue in enumerate(plan.ordered_issues, 1):
        lines.append(f"{step}. #{issue.number} — {issue.clean_title} (`{plan.host_of(issue)}`)")
    if not plan.ordered_issues:
        lines.append("Brak kroków — żadne issue nie pasuje do planu dla tego hosta.")
    lines.append("")
    if plan.excluded:
        lines.append("## Odrzucone z planu")
        lines.append("")
        for issue in plan.excluded:
            lines.append(
                f"- #{issue.number} — {issue.clean_title}: {_clean_md(plan.excluded_reasons.get(issue.number, 'poza planem'))}"
            )
        lines.append("")
    lines.append("## Gotowe komendy uruchomienia")
    lines.append("")
    lines.append("### Zwykły `issue-run` (szeregowo, w kolejności krok po kroku)")
    lines.append("")
    lines.append("```text")
    lines.append(plan.commands.get("issue_run") or "# brak zaplanowanych issues")
    lines.append("```")
    lines.append("")
    lines.append("### `wave-run` (fale równoległe, fala po fali, T3 Code)")
    lines.append("")
    lines.append("```text")
    lines.extend(plan.commands.get("wave_run") or ["# brak"])
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def render_report(
    issues: list[IssueInfo],
    is_partial: bool = False,
    tiers: dict[str, str] | None = None,
    workspace: Path | None = None,
) -> str:
    """Złóż raport z dokładnie 4 sekcjami.

    Args:
        issues: Otwarte issues do raportu.
        is_partial: Czy lista ucięta limitem 100.
        tiers: Tiery Profilu; ``None`` = z ``workspace`` albo same ``none``
            (wtedy raport nie podpowiada ``review-backend``/``review-frontend``).
        workspace: Repo do odczytu Profilu, gdy ``tiers`` nie podano.
    """
    if tiers is None:
        tiers = read_profile_tiers(Path(workspace)) if workspace is not None else {
            "backend": "none", "web": "none", "mobile": "none"
        }
    review_parts = ["`/kit-ai:review-bugbot`"]
    if str(tiers.get("backend", "none")).lower() != "none":
        review_parts.append("`/kit-ai:review-backend`")
    if str(tiers.get("web", "none")).lower() != "none" or str(tiers.get("mobile", "none")).lower() != "none":
        review_parts.append("`/kit-ai:review-frontend`")
    # Partycja issues
    done: list[IssueInfo] = [i for i in issues if i.merged_pr]
    skipped: list[IssueInfo] = [i for i in issues if not i.merged_pr and i.skip_label]
    ready: list[IssueInfo] = [
        i for i in issues
        if not i.merged_pr and not i.skip_label and i.is_ready
    ]
    not_ready: list[IssueInfo] = [
        i for i in issues
        if not i.merged_pr and not i.skip_label and not i.is_ready
    ]

    lines: list[str] = []

    # Sekcja 1
    lines.append(SECTION_HEADERS[0])
    lines.append("")
    total = len(issues)
    lines.append(
        f"Łącznie issues: **{total}** "
        f"(zmergowane: {len(done)}, gotowe do agenta: {len(ready)}, "
        f"pominięte: {len(skipped)}, oczekujące: {len(not_ready)})"
    )
    if is_partial:
        lines.append("")
        lines.append("> [!NOTE] Pobrano pierwsze 100 issues (limit zapytania). Backlog może zawierać więcej zgłoszeń.")
    lines.append("")

    if done:
        lines.append("### Kod już na dev (PR zmergowane)")
        lines.append("")
        lines.append("| # | Tytuł | Typ | Etykiety | Stan faktyczny |")
        lines.append("|---|-------|-----|----------|----------------|")
        for i in done:
            lbl_str = ", ".join(f"`{label}`" for label in i.labels) if i.labels else "—"
            lines.append(f"| #{i.number} | {i.clean_title} | {i.issue_type} | {lbl_str} | zmergowane na dev |")
        lines.append("")

    if skipped:
        lines.append("### Pominięte (blokujące etykiety)")
        lines.append("")
        lines.append("| # | Tytuł | Typ | Etykieta | Powód pominięcia |")
        lines.append("|---|-------|-----|----------|------------------|")
        for i in skipped:
            lines.append(f"| #{i.number} | {i.clean_title} | {i.issue_type} | `{i.skip_label}` | blokada triage |")
        lines.append("")

    if not_ready:
        lines.append("### Oczekujące (bez `ready-for-agent`)")
        lines.append("")
        lines.append("| # | Tytuł | Typ | Etykiety | Status przygotowania |")
        lines.append("|---|-------|-----|----------|----------------------|")
        for i in not_ready:
            lbl_str = ", ".join(f"`{label}`" for label in i.labels) if i.labels else "—"
            status = "wymaga grillowania / decyzji" if i.open_questions else "brak etykiety ready-for-agent"
            lines.append(f"| #{i.number} | {i.clean_title} | {i.issue_type} | {lbl_str} | {status} |")
        lines.append("")

    if ready:
        lines.append("### Gotowe do realizacji (`ready-for-agent`)")
        lines.append("")
        lines.append("| # | Tytuł | Typ | Nakład | needs-local | Gotowość |")
        lines.append("|---|-------|-----|--------|------------|----------|")
        for i in ready:
            nl = "tak" if i.needs_local else "nie"
            lines.append(f"| #{i.number} | {i.clean_title} | {i.issue_type} | {i.effort_label} | {nl} | ready-for-agent |")
        lines.append("")

    # Sekcja 2
    lines.append(SECTION_HEADERS[1])
    lines.append("")
    if not ready:
        lines.append("Brak issues gotowych do agenta. Sprawdź sekcję 1 i sekcję 4.")
        lines.append("")
    else:
        priority = _sort_with_dependencies(ready)

        # Graf zależności (ASCII)
        has_deps = any(i.dependencies for i in priority)
        lines.append("### Graf przepływu i zależności")
        lines.append("")
        lines.append("```text")
        if has_deps:
            for i in priority:
                if i.dependencies:
                    dep_str = ", ".join(f"#{d}" for d in i.dependencies)
                    lines.append(f"[{dep_str}] ───► [#{i.number}: {i.clean_title}]")
                else:
                    lines.append(f"[Start] ───► [#{i.number}: {i.clean_title}]")
        else:
            flow_items = " ──► ".join(f"#{i.number}" for i in priority)
            lines.append(f"[Start] ──► {flow_items} ──► [Wdrożone]")
        lines.append("```")
        lines.append("")

        lines.append("### Uzasadnienie kolejności")
        lines.append("")
        if has_deps:
            lines.append(
                "Kolejność uwzględnia warunki wstępne (zadania zależne następują po zadaniach bazowych). "
                "Wśród zadań niezależnych priorytet mają mniejsze moduły (S przed M przed L) "
                "oraz fundamenty infrastrukturalne."
            )
        else:
            lines.append(
                "Zadania są niezależne. Kolejność wynika z minimalizacji ryzyka i natychmiastowego zysku "
                "z dźwigni narzędziowej: najpierw zadania `S` (szybki feedback), następnie `M` i `L`."
            )
        lines.append("")

        lines.append("| Priorytet | # | Tytuł | Typ | Nakład | Zależności | Komenda |")
        lines.append("|-----------|---|-------|-----|--------|------------|---------|")
        for rank, i in enumerate(priority, 1):
            cmd = _issue_run_command(i)
            deps = ", ".join(f"#{d}" for d in i.dependencies) if i.dependencies else "brak"
            lines.append(
                f"| {rank} | #{i.number} | {i.clean_title} | {i.issue_type} | {i.effort_label} | {deps} | `{cmd}` |"
            )
        lines.append("")

    # Sekcja 3
    lines.append(SECTION_HEADERS[2])
    lines.append("")
    active_issues = [i for i in issues if not i.merged_pr and i.skip_label != _LABEL_WONTFIX]
    if not active_issues:
        lines.append("Brak aktywnych issues do analizy metodyki.")
        lines.append("")
    else:
        for i in active_issues:
            lines.append(f"### #{i.number} — {i.clean_title}")
            lines.append("")
            criteria = i.acceptance_criteria_count
            lines.append(f"- **Typ:** {i.issue_type} | **Nakład:** {i.effort_label} ({criteria} kryteriów akceptacji, szacunek: {i.estimated_minutes})")
            if i.needs_local:
                lines.append("- **Środowisko:** wymaga lokalnej weryfikacji (`needs-local`)")
            if i.dependencies:
                lines.append(f"- **Wymaga wcześniejszego wykonania:** {', '.join(f'#{d}' for d in i.dependencies)}")
            lines.append("- **Pełna procedura i skille:**")
            if not i.is_ready:
                lines.append("  1. *Scope & Alignment:* `/grill-me` (wyjaśnienie otwartych pytań i nadanie `ready-for-agent`)")
            else:
                lines.append("  1. *Scope & Alignment:* pominięte (gotowa specyfikacja `ready-for-agent`)")
            lines.append(f"  2. *Start i izolacja:* `/kit-ai:git-start #{i.number}` (+ opcjonalny worktree)")
            lines.append("  3. *Implementacja:* `/tdd` (czerwony test → implementacja → zielony → refactor)")
            lines.append("  4. *Commit:* `/kit-ai:git-commit` (Conventional Commits)")
            lines.append(f"  5. *Code Review:* {' + '.join(review_parts)}")
            lines.append("  6. *Finisz:* `/kit-ai:git-end` (lub Superpowers finishing → PR → merge)")
            lines.append(f"- **Komenda issue-run:** `{_issue_run_command(i)}`")
            if not i.is_ready:
                lines.append(f"- **Gotowe polecenie zmiany etykiety:** `{_gh_edit_command(i, 'ready')}`")
            lines.append("")

    # Sekcja 4
    lines.append(SECTION_HEADERS[3])
    lines.append("")
    unresolved = [i for i in issues if not i.merged_pr and i.skip_label != _LABEL_WONTFIX]
    if not unresolved:
        lines.append("Brak otwartych issues do przeglądu.")
        lines.append("")
    else:
        lines.append("### Tabela gotowości i analizy nakładu pracy")
        lines.append("")
        lines.append(
            "| # | Tytuł | Stan | Nakład (min) | Kryteria | needs-local | Pytania blokujące | Następny krok |"
        )
        lines.append(
            "|---|-------|------|--------------|----------|------------|-------------------|---------------|"
        )
        for i in unresolved:
            stan = "ready-for-agent" if i.is_ready else (i.skip_label or "oczekujące")
            has_crit = f"tak ({i.acceptance_criteria_count})" if i.acceptance_criteria_count > 0 else "brak"
            nl = "tak" if i.needs_local else "—"
            q_count = f"{len(i.open_questions)} pytań" if i.open_questions else "brak"
            if i.is_ready:
                next_step = "gotowe do `/kit-ai:issue-run`"
            elif i.open_questions:
                next_step = "zamknąć pytania + `ready-for-agent`"
            else:
                next_step = "nadać `ready-for-agent`"
            lines.append(
                f"| #{i.number} | {i.clean_title} | `{stan}` | {i.estimated_minutes} | {has_crit} | {nl} | {q_count} | {next_step} |"
            )
        lines.append("")

        # Zadania wymagające przygotowania przed issue-run
        needs_prep = [i for i in unresolved if not i.is_ready]
        if needs_prep:
            lines.append("### Przygotowanie zadań pod issue-run (zdjęcie blokad)")
            lines.append("")
            for i in needs_prep:
                lines.append(f"#### #{i.number} — {i.clean_title}")
                if i.open_questions:
                    lines.append("- **Pytania do rozstrzygnięcia:**")
                    for q in i.open_questions[:4]:
                        lines.append(f"  - {q}")
                lines.append(f"- **Polecenie nadania gotowości:** `{_gh_edit_command(i, 'ready')}`")
                lines.append("")

        # Rekomendacja segmentacji
        lines.append("### Rekomendowane segmenty issue-run")
        lines.append("")
        ready_ordered = _sort_with_dependencies(ready) if ready else []
        if ready_ordered:
            # Segmentacja: zadania solo (S lub infrastruktura), duety/zależne
            solo: list[IssueInfo] = [i for i in ready_ordered if i.effort == "S" and not i.dependencies]
            dependent_or_heavy: list[IssueInfo] = [i for i in ready_ordered if i not in solo]

            segment_idx = 1
            if solo:
                solo_cmds = " ".join(f"#{i.number}" for i in solo)
                lines.append(f"- **Segment {segment_idx} (szybkie / niezależne):** `/kit-ai:issue-run {solo_cmds} /kit-ai:review-bugbot`")
                segment_idx += 1
            if dependent_or_heavy:
                dep_cmds = " ".join(f"#{i.number}" for i in dependent_or_heavy)
                lines.append(f"- **Segment {segment_idx} (złożone / powiązane):** `/kit-ai:issue-run {dep_cmds} /kit-ai:review-bugbot`")
            lines.append("")
            all_cmds = " ".join(f"#{i.number}" for i in ready_ordered)
            lines.append(f"**Łączna komenda dla wszystkich gotowych:** `/kit-ai:issue-run {all_cmds} /kit-ai:review-bugbot`")
        else:
            lines.append("Brak zadań z etykietą `ready-for-agent`. Przygotuj zadania powyższymi komendami.")
        lines.append("")

    return "\n".join(lines)


def issue_stats_command(workspace: Path, gh_run: GhRun = _gh_run) -> str:
    """Główna logika komendy ``kit-ai issue stats``."""
    try:
        issues, is_partial = fetch_issues(workspace, gh_run)
    except RuntimeError as err:
        return f"Błąd GitHub CLI podczas pobierania issues: {err}\n"

    if not issues:
        empty_lines = [
            SECTION_HEADERS[0],
            "",
            "Brak otwartych issues w repozytorium.",
            "",
            SECTION_HEADERS[1],
            "",
            "Brak otwartych issues do zaplanowania.",
            "",
            SECTION_HEADERS[2],
            "",
            "Brak otwartych issues do analizy.",
            "",
            SECTION_HEADERS[3],
            "",
            "Brak otwartych issues do przeglądu.",
            "",
        ]
        return "\n".join(empty_lines)

    merged_truncated = detect_merged_issues(issues, workspace, gh_run)
    drop_closed_dependencies(issues, workspace, gh_run)
    report = render_report(issues, is_partial=is_partial, workspace=workspace)
    if merged_truncated:
        note = (
            f"> [!WARNING] W sesji chmury sprawdzono pierwsze {_MERGED_PRS_CLOUD_LIMIT} "
            "zamkniętych PR-ów — starsze scalone PR-y mogły nie zostać wykryte.\n\n"
        )
        return note + report
    return report


def _parse_issue_dict(item: dict) -> IssueInfo:
    number = item.get("number", 0)
    title = str(item.get("title", ""))
    raw_labels = item.get("labels") or []
    labels: list[str] = []
    for lbl in raw_labels:
        if isinstance(lbl, dict):
            name = lbl.get("name", "")
            if isinstance(name, str) and name:
                labels.append(name)
        elif isinstance(lbl, str) and lbl:
            labels.append(lbl)
    body = str(item.get("body") or "")
    state = str(item.get("state", "open"))
    merged_pr = bool(item.get("merged_pr", False))
    return IssueInfo(
        number=number,
        title=title,
        labels=labels,
        body=body,
        state=state,
        merged_pr=merged_pr,
    )


def generate_issue_stats_report(
    issues: list[dict] | list[IssueInfo],
    tiers: dict[str, str] | None = None,
    workspace: Path | None = None,
) -> str:
    """Generuj 4-sekcyjny raport z listy słowników lub obiektów IssueInfo."""
    parsed: list[IssueInfo] = []
    for item in issues:
        if isinstance(item, IssueInfo):
            parsed.append(item)
        elif isinstance(item, dict):
            parsed.append(_parse_issue_dict(item))
    return render_report(parsed, tiers=tiers, workspace=workspace)


def run_issue_stats(repo_root: str | Path = ".") -> str:
    """Wywołaj gh issue list i wygeneruj 4-sekcyjny raport."""
    return issue_stats_command(Path(repo_root))


def issue_waves_command(
    workspace: Path,
    *,
    numbers: list[int] | None = None,
    fmt: str = "md",
    host: str = "auto",
    gh_run: GhRun = _gh_run,
) -> str:
    """Główna logika ``kit-ai issue waves``: pobierz issues i renderuj plan fal.

    Args:
        workspace: Repo aplikacji (``gh`` + Profil + snapshot kita).
        numbers: Opcjonalna lista numerów (tylko te issue wchodzą do planu).
        fmt: ``md`` | ``json``.
        host: ``auto`` | ``vps`` | ``local`` (``vps`` odrzuca local-only).

    Returns:
        str: Plan fal albo komunikat błędu pobrania.
    """
    try:
        issues, _is_partial = fetch_issues(workspace, gh_run)
    except RuntimeError as err:
        return f"Błąd GitHub CLI podczas pobierania issues: {err}\n"
    drop_closed_dependencies(issues, workspace, gh_run)
    wanted = set(numbers or [])
    attach_sub_issues(
        [i for i in issues if not i.skip_label and (not wanted or i.number in wanted)], workspace, gh_run
    )
    plan = build_wave_plan(
        issues, host=host, workspace=workspace, numbers=numbers
    )
    return render_wave_plan(plan, fmt=fmt)


def run_issue_waves(
    repo_root: str | Path = ".",
    *,
    numbers: list[int] | None = None,
    fmt: str = "md",
    host: str = "auto",
    gh_run: GhRun = _gh_run,
) -> str:
    """Pobierz otwarte issues przez ``gh`` i wygeneruj plan fal."""
    return issue_waves_command(
        Path(repo_root), numbers=numbers, fmt=fmt, host=host, gh_run=gh_run
    )
