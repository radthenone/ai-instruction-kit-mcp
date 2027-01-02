"""Serwer MCP (MCPServer, mcp 2.x) — wystawia instrukcje projektu jako tools i resources."""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from guides import configure_logging, get_version
from guides.bootstrap import BootstrapError, BootstrapPlan, plan_bootstrap, run_bootstrap
from guides.brief_rules import get_brief_rules
from guides.cli import (
    SetupError,
    doctor_report,
    kit_source,
    own_kit_root,
    reload_doctor,
    tools_report,
)
from guides.cli import reload_workspace as reload_workspace_files
from guides.clients import (
    active_client_id,
    expand_clients,
    format_clients_arg,
    parse_clients,
)
from guides.command_selection import (
    DOCTOR_CHECK_COMMAND,
    DOCTOR_FIX_COMMAND,
    DOCTOR_MANUAL_FIX,
    has_command,
)
from guides.council import load_council
from guides.host_profile import get_host_profile
from guides.kit_status import check_kit_updates
from guides.labels import LabelsError, Runner
from guides.labels import ensure_labels as ensure_repo_labels
from guides.manifest import load_manifest
from guides.questions import render_catalog
from guides.resolver import (
    MIGRATION_NOTICE,
    ResolvedProfile,
    normalize_language,
    resolve_workspace_profile,
)

logger = logging.getLogger(__name__)

_INSTRUCTIONS_RULES = get_brief_rules("pl")

_STATIC_INSTRUCTIONS = (
    "Dostarcza modułowe instrukcje architektury i stacku dla projektu. "
    "Przed pracą nad backendem pobierz bundle backend; nad frontendem — frontend; "
    "nad architekturą/infra — architecture. Overlay projektu zawiera unikalne ścieżki i taski. "
    "Język prozy (odpowiedzi, docstringi, body issue/commit) ustawia --language / GUIDES_LANGUAGE; "
    "tytuły issue/PR/branch zawsze po angielsku. "
    "Klienci AI (--clients) to metadane instalacji — get_clients; treść bundle bez zmian. "
    "Pliki kita (hooki, agenci, komendy) instalują bootstrap_workspace i reload_workspace, "
    "a brakujące etykiety GitHuba zakłada ensure_labels — "
    "jedyne narzędzia zapisujące, domyślnie dry_run=True."
)

mcp = MCPServer("kit-ai-mcp", instructions=_STATIC_INSTRUCTIONS)

_kit_root: Path | None = None
_workspace_root: Path | None = None
_extra_overlays: list[Path] = []
_language_override: str | None = None
_clients: list[str] = ["all"]
_client: str | None = None
_legacy_config: bool = False
_gh_runner: Runner | None = None


def _get_resolved():
    """Rozwiąż profil workspace'u (brak profilu = sam core + ostrzeżenie)."""
    return resolve_workspace_profile(
        _workspace_root or Path.cwd().resolve(),
        kit_root=_kit_root,
        extra_overlays=_extra_overlays or None,
        language_override=_language_override,
        notice=MIGRATION_NOTICE if _legacy_config else "",
        client=_client,
    )


def build_instructions(resolved: ResolvedProfile) -> str:
    """
    Instrukcje serwera MCP z wartościami Profilu (#307, #324).

    Brief jest ten sam, który bootstrap wpisuje do ``AGENTS.md`` — agent nie musi
    wołać ``get_language`` / ``get_index``, żeby poznać język, bazę, Tiery i codegen.

    Args:
        resolved: Rozwiązany profil workspace'u.

    Returns:
        str: Brief projektu + krótka mapa narzędzi MCP + reguły i klasyfikacja.
    """
    current_host = get_host_profile()
    return "\n".join(
        [
            f"# kit-ai-mcp — {resolved.name}",
            "",
            resolved.project_brief.strip(),
            "",
            f"- **Host:** `{current_host}`",
            "",
            "## Narzędzia",
            "",
            "- `get_bundle(name)` — pełna treść bundle'a (backend, frontend, architecture, …).",
            "- `get_overlay()` — unikalne fakty tego repo; pierwszeństwo przed bundlami.",
            "- `get_language()` / `get_codegen()` / `get_clients()` / `get_council()` — polityka i metadane z Profilu.",
            "- `get_index()` / `list_modules()` / `get_module(id)` — rejestr i pojedyncze moduły.",
            "- `bootstrap_workspace()` / `reload_workspace()` — instalacja plików kita, domyślnie dry-run.",
            "",
            get_brief_rules(resolved.language),
            "",
            _STATIC_INSTRUCTIONS,
        ]
    )


def _set_instructions(text: str) -> None:
    """Podmień instructions po parsowaniu argv (MCPServer 2.x ma tylko getter ``instructions``)."""
    mcp._lowlevel_server.instructions = text


def _apply_profile_instructions() -> None:
    """Ustaw instructions z Profilu; błąd (Profil, prywatne API ``mcp``) tylko logujemy."""
    configure_logging()
    try:
        _set_instructions(build_instructions(_get_resolved()))
    except Exception as exc:
        # Uszkodzony Profil nie może zabić handshake'u; narzędzia zwrócą błąd przy wołaniu.
        # Log na stderr — stdout to kanał MCP (stdio).
        logger.warning("guides: instrukcje z Profilu niedostępne: %r", exc)


@mcp.tool()
def list_bundles() -> str:
    """
    Lista dostępnych bundle'i instrukcji dla bieżącego profilu projektu.

    Returns:
        str: Markdown z listą bundle'i i liczbą modułów.
    """
    resolved = _get_resolved()
    lines = [f"# Bundle'e dla `{resolved.name}`", ""]
    for name, bundle in resolved.bundles.items():
        missing = f" ⚠ brak: {', '.join(bundle.missing_modules)}" if bundle.missing_modules else ""
        lines.append(f"- **{name}** — {len(bundle.module_ids)} modułów{missing}")
    return "\n".join(lines)


@mcp.tool()
def get_bundle(name: str) -> str:
    """
    Pobierz pełną treść bundle'a instrukcji.

    Args:
        name: Nazwa bundle'a, np. backend, frontend, architecture, full.

    Returns:
        str: Połączona treść Markdown wszystkich modułów w bundle'u + ścieżki
            projektu i overlay (jeśli dotyczy).
    """
    resolved = _get_resolved()
    bundle = resolved.bundles.get(name)
    if bundle is None:
        available = ", ".join(sorted(resolved.bundles))
        return f"Nieznany bundle `{name}`. Dostępne: {available}"

    content = bundle.content
    if name not in (
        "backend", "frontend", "architecture", "payments", "infra", "devops", "full"
    ):
        return content
    if resolved.paths_line:
        content += f"\n\n---\n\n{resolved.paths_line}"
    if resolved.overlay_content:
        content += f"\n\n---\n\n{resolved.overlay_content}"
    return content


@mcp.tool()
def get_index() -> str:
    """
    Indeks włączonych modułów i bundle'i dla bieżącego profilu.

    Returns:
        str: Markdown z podsumowaniem konfiguracji profilu.
    """
    return _get_resolved().index_markdown


@mcp.tool()
def get_overlay() -> str:
    """
    Pobierz overlay projektu — unikalne instrukcje tylko dla tego repo.

    Returns:
        str: Treść `.ai/project.md` i innych overlay wskazanych w profilu.
    """
    overlay = _get_resolved().overlay_content
    return overlay if overlay else "_Brak overlay projektu._"


@mcp.tool()
def get_language() -> str:
    """
    Aktualny język instrukcji i polityka tytułów vs prozy.

    Returns:
        str: Markdown z kodem języka, modułem `core:language-*` i regułami EN/PL.
    """
    resolved = _get_resolved()
    lang = resolved.language
    module_id = resolved.language_module_id
    if lang == "en":
        prose = (
            "Agent replies, public docstrings, issue/PR bodies, review comments, "
            "and commit messages — **English**."
        )
        chat = "Chat replies: English (unless user asks otherwise)."
        tdd: list[str] = []
    else:
        prose = (
            "Odpowiedzi agenta, docstringi publiczne, body issue/PR, komentarze review "
            "i komunikaty commitów — **po polsku**."
        )
        chat = "Odpowiedzi w czacie: po polsku (chyba że user prosi inaczej)."
        tdd = [
            "- **`/tdd` override** (`core:language-pl` § Testy): \"the project's domain language\" "
            "means the English term names from `CONTEXT.md` headings, never the Polish definition prose."
        ]

    lines = [
        f"# Language: `{lang}`",
        "",
        f"- Module: `{module_id}`",
        f"- Override CLI/env: `{_language_override or '—'}` "
        f"(GUIDES_LANGUAGE / `--language` wins over profile YAML)",
        "",
        "## Policy",
        "",
        "- **Titles always English**: issue title, PR title, branch slug "
        "(`feat/42-add-cart-coupon`).",
        f"- **Prose follows `{lang}`**: {prose}",
        "- **Code identifiers**: always English, including test function and class names "
        "(`test_*`, `class Test*`).",
        f"- {chat}",
        *tdd,
        "",
        "Source of truth for agents: this tool + the language module inside bundles.",
    ]
    return "\n".join(lines)


@mcp.tool()
def get_codegen() -> str:
    """
    Aktualny wybór generatora klienta API (`codegen:` w profilu — jedyne źródło, ADR-0007).

    Returns:
        str: Markdown — ``orval`` (schema → `frontend/src/api/generated` + mutatory),
            ``none`` (tool-agnostyczny klient, konkret w overlay projektu) albo
            ``graphql`` (GraphQL zamiast REST, patrz `arch:api-contract:graphql`).
    """
    resolved = _get_resolved()
    codegen = resolved.codegen
    if codegen == "orval":
        detail = (
            "**Orval**: `task orval:generate` (nazwa taska zależy od overlay projektu) "
            "czyta OpenAPI schema i generuje typowanego klienta + mutatory do "
            "`frontend/src/api/generated/`. Nie edytuj wygenerowanych plików ręcznie."
        )
    elif codegen == "graphql":
        detail = (
            "**GraphQL** — zamiast REST+OpenAPI. `graphql-codegen` generuje typy z "
            "`.graphql` query + schema. Osobny pipeline niż Orval — patrz "
            "`arch:api-contract:graphql`."
        )
    else:
        detail = (
            "**Brak Orval** — generyczny/tool-agnostyczny klient API albo typy ręczne. "
            "Konkretne narzędzie i komenda regeneracji — overlay projektu `.ai/project.md`."
        )
    module_suffix = {"orval": "", "none": ":none", "graphql": ":graphql"}[codegen]
    lines = [
        f"# Codegen: `{codegen}`",
        "",
        "- Źródło: `codegen:` w `.ai/project.profile.yaml` (bez pary backend + klient "
        "(web/mobile) efektywny codegen to `none`)",
        "",
        detail,
        "",
        f"Moduł: `arch:api-contract{module_suffix}`.",
    ]
    return "\n".join(lines)

@mcp.tool()
def get_council() -> str:
    """
    Skład rady (`council:` w Profilu — jedyne źródło, ADR-0007): rundy, trzej delegaci i zapasowe supp-target.

    Brak składu w Profilu to zgłoszenie, nie domyślny dobór flagowców.

    Returns:
        str: Markdown — liczba rund, delegaci jako JSON w kształcie `target` z `delegate_task` oraz `supp-target`, i uwagi z walidacji.
    """
    config = load_council(_get_resolved().profile_path)
    if not config.members and any("brak bloku `council:`" in n for n in config.notices):
        workspace = _get_resolved().workspace_root
        edit = has_command(workspace, _get_resolved().kit_root, "kit-project-edit")
        how = " przez `/kit-ai:kit-project-edit`" if edit else ""
        return (
            "# Rada (council): brak bloku `council:` w Profilu\n\n"
            f"Skonfiguruj skład rady w `.ai/project.profile.yaml`{how} "
            "(blok `council:` z `rounds` i trzema członkami w `members`)."
        )
    lines = ["# Rada (council)", "", f"- Rundy: {config.rounds}"]
    if config.members:
        members_json = [member.to_dict() for member in config.members]
        lines += [
            "",
            "Członkowie (`target` dla `delegate_task`):",
            "",
            "```json",
            json.dumps(members_json, ensure_ascii=False, indent=2),
            "```",
        ]
    else:
        lines += ["", "Członkowie: brak poprawnych wpisów — popraw blok `council:` w Profilu."]
    if config.notices:
        lines += ["", *(f"- {notice}" for notice in config.notices)]
    return "\n".join(lines)


@mcp.tool()
def list_questions() -> str:
    """
    Katalog pytań o projekt (domena, Tiery, warianty, codegen, architektura, ścieżki).

    Warunki ocenione na bieżącym Profilu; sygnały wykrywania (glob + regex treści)
    sprawdza agent w plikach repo. Zawiera też podpowiedź układu katalogów dla
    wybranych Tierów web/mobile.

    Returns:
        str: Markdown — aktywne pytania z opcjami, domyślnymi, miejscem zapisu i sygnałami.
    """
    resolved = _get_resolved()
    manifest = load_manifest(_kit_root)
    domains = tuple(
        name
        for name, module_id in manifest.mappings.domains.items()
        if module_id in resolved.enabled_module_ids
    )
    values: dict[str, str | tuple[str, ...]] = {
        **resolved.tiers,
        "codegen": resolved.codegen,
        "domains": domains,
    }
    if resolved.game is not None:
        if resolved.game.dimension:
            values["game.dimension"] = resolved.game.dimension
        if resolved.game.engine:
            values["game.engine"] = resolved.game.engine
        if resolved.game.editors:
            values["game.editors"] = resolved.game.editors
        if resolved.game.assets:
            values["game.assets"] = resolved.game.assets
        if resolved.game.generators:
            values["game.generators"] = resolved.game.generators
    return render_catalog(manifest, values)


@mcp.tool()
def check_kit_status() -> str:
    """
    Sprawdź czy kit zmienił się od ostatniego `bootstrap-project.sh` w tym repo.

    Tanie: porównuje commit zapisany w `.ai/.kit-bootstrap.json` z aktualnym HEAD
    kita (git rev-parse/diff --name-only) — nie czyta treści modułów instrukcji.
    Moduły (`modules/*.md`) są i tak czytane live przez `get_bundle`/`get_overlay`,
    więc nigdy nie "gniją" — ten tool dotyczy tylko plików które bootstrap
    **kopiuje** (agents/commands/mcp.json), bo te są statyczną migawką.

    Returns:
        str: Markdown — aktualny / zmienił się (+ lista plików które re-bootstrap
            by nadpisał) / brak stampu / brak lokalnej historii git do porównania.
    """
    resolved = _get_resolved()
    kit_root = (
        own_kit_root(resolved.workspace_root, resolved.kit_root)
        if resolved.workspace_root
        else resolved.kit_root
    )
    status = check_kit_updates(kit_root=kit_root, workspace_root=resolved.workspace_root)
    if resolved.workspace_root is None:
        return status
    return f"{status}\n\n{doctor_report(resolved.workspace_root, kit_root)}"


def _require_workspace() -> Path:
    """Zwróć root repo aplikacji albo wyjaśnij, czego brakuje (nigdy nie zgaduj cwd)."""
    if _workspace_root is None:
        raise BootstrapError(
            "Brak roota repo aplikacji. Uruchom serwer MCP z `--workspace /sciezka/do/repo` "
            "albo ustaw GUIDES_WORKSPACE. Bootstrap nie zapisze do bieżącego katalogu "
            "procesu serwera — to nie musi być twoje repo."
        )
    return _workspace_root


def _bootstrap_kwargs(clients: str | None, language: str | None) -> dict:
    """Złóż flagi bootstrapu: jawne argumenty narzędzia > ustawienia startowe serwera."""
    resolved = _get_resolved()
    return {
        "kit_root": resolved.kit_root,
        "clients": format_clients_arg(parse_clients(clients) if clients else _clients),
        "language": normalize_language(language) if language else resolved.language,
        "from_src": kit_source(resolved.kit_root).value,
    }


def _plan_lines(plan: BootstrapPlan) -> list[str]:
    """Sekcje planu dry-runu: nowe / nadpisane / usunięte + licznik bez zmian."""
    lines: list[str] = []
    for title, paths in (
        ("Nowe pliki", plan.created),
        ("Nadpisane", plan.modified),
        ("Usunięte przy sprzątaniu klientów", plan.deleted),
    ):
        if paths:
            lines.append(f"## {title} ({len(paths)})")
            lines.append("")
            lines.extend(f"- `{p}`" for p in paths)
            lines.append("")
    if plan.unchanged:
        # Świadomie licznik, nie sekcja: przy `--clients all` to grubo ponad sto
        # plików, których bootstrap i tak nie tknie. Nagłówek `##` obiecywałby
        # wyliczenie, więc raport urywałby się na pustej sekcji.
        lines.append(
            f"Bez zmian: {len(plan.unchanged)} plików kita już zgodnych "
            "z tą wersją (nie wyliczam ich)."
        )
        lines.append("")
    if not plan.touches_disk:
        lines.append("Repo jest już zbootstrapowane tymi flagami — nic by się nie zmieniło.")
        lines.append("")
    return lines


@mcp.tool()
def reload_workspace(dry_run: bool = True) -> str:
    """
    Odśwież pliki kita z Profilu repo (to samo co ``kit-ai reload``).

    Język i klienci z ``.ai/project.profile.yaml``; ``.ai/project.md`` nietknięty.
    Repo ze starą konfiguracją (stamp z presetem, bez Profilu) dostaje Profil
    core + none i nowy mcp.json. ``dry_run=True`` (domyślnie) nic nie zapisuje.

    Args:
        dry_run: ``True`` — tylko plan z sandboxu. ``False`` — faktyczny zapis.

    Returns:
        str: Markdown — plan albo raport z odświeżenia.
    """
    try:
        workspace = _require_workspace()
        settings, result, hint = reload_workspace_files(
            workspace, _get_resolved().kit_root, dry_run=dry_run
        )
    except (SetupError, BootstrapError, ValueError) as exc:
        return f"# reload_workspace: błąd\n\n{exc}"
    header = [
        f"- Workspace: `{workspace}`",
        f"- Z Profilu: `--language {settings.language} --clients {settings.clients}`",
    ]
    if settings.migrated:
        header.append("- Migracja: stara konfiguracja (preset) → Profil core + none")
    header.append("")
    report, warnings = reload_doctor(
        workspace, _get_resolved().kit_root, settings.clients, dry_run=dry_run
    )
    tools_lines = tools_report(workspace)
    tools_block = ["", *tools_lines] if tools_lines else []
    resolved_kit = own_kit_root(workspace, _get_resolved().kit_root)
    if has_command(workspace, resolved_kit, "kit-check"):
        agent_line = (
            f"**Agent:** Zaproponuj użytkownikowi `{DOCTOR_CHECK_COMMAND}` na tej partii "
            f"({warnings} do naprawy, `.ai/.kit-doctor.json`) — dopiero na czystym drzewie bez "
            "lokalnych commitów na bazie (zmiany zacommituj na osobnym branchu → PR → merge → "
            "powrót na bazę i `git pull --ff-only`, albo je odłóż); nie uruchamiaj `kit-check` sam."
        )
    elif has_command(workspace, resolved_kit, "kit-project-edit"):
        agent_line = (
            f"**Agent:** Uruchom teraz `{DOCTOR_FIX_COMMAND}` na tej partii "
            f"({warnings} do naprawy, `.ai/.kit-doctor.json`) — nie czekaj na prośbę."
        )
    else:
        agent_line = (
            f"**Agent:** Zajmij się teraz tą partią: {DOCTOR_MANUAL_FIX} "
            f"({warnings} do naprawy, `.ai/.kit-doctor.json`) — nie czekaj na prośbę."
        )
    if isinstance(result, BootstrapPlan):
        return "\n".join(
            [
                "# reload_workspace — dry run (nic nie zapisano)",
                "",
                *header,
                *_plan_lines(result),
                "Żeby zastosować: wywołaj ponownie z `dry_run=False`.",
                "",
                report,
                *tools_block,
            ]
        )
    return "\n".join(
        ["# reload_workspace — odświeżono", "", *header, "```", result, "```", ""]
        + ["- Zrestartuj IDE w repo aplikacji, żeby wczytało hooki i komendy.", "", report, *tools_block]
        + (["", agent_line] if warnings else [])
        + (["", hint] if hint else [])
    )


@mcp.tool()
def ensure_labels(dry_run: bool = True) -> str:
    """
    Załóż w repo GitHuba brakujące etykiety kita (to samo co ``kit-ai labels``).

    Zestaw ``type: *``, kategorie triage, ``scope: *`` według Tierów Profilu i etykiety
    stanu (nazwy z ``docs/agents/triage-labels.md`` projektu, gdy jest). Istniejących
    nie modyfikuje. Zapisuje w GitHubie, nie na dysku — stąd ta sama bramka co
    ``bootstrap_workspace``: ``dry_run=True`` (domyślnie) tylko planuje.

    Args:
        dry_run: ``True`` — tylko plan. ``False`` — ``gh label create`` dla brakujących.

    Returns:
        str: Licznik i nazwy etykiet albo jedna linia o braku ``gh``/auth/remote.
    """
    try:
        workspace = _require_workspace()
        resolved = _get_resolved()
        report = ensure_repo_labels(
            workspace, resolved.kit_root, dry_run=dry_run, run=_gh_runner, tiers=resolved.tiers
        )
    except (BootstrapError, LabelsError, ValueError, OSError) as exc:
        return f"# ensure_labels: błąd\n\n{exc}"
    if dry_run:
        return f"# ensure_labels — dry run (nic nie utworzono)\n\n{report}\n\n" \
            "Żeby założyć brakujące: wywołaj ponownie z `dry_run=False`."
    return f"# ensure_labels — zastosowano\n\n{report}"


@mcp.tool()
def bootstrap_workspace(
    clients: str | None = None,
    language: str | None = None,
    with_overlay: bool = False,
    keep_unselected_clients: bool = False,
    dry_run: bool = True,
) -> str:
    """
    Zainstaluj pliki kita (hooki, agenci, komendy, mcp.json, stamp) w repo aplikacji.

    Jedyne narzędzie MCP, które **zapisuje na dysk** — reszta serwera jest tylko do
    odczytu. Bez tego trzeba sklonować kit lokalnie i ręcznie odpalić
    ``scripts/bootstrap-project.sh``; tu ten sam skrypt uruchamia serwer, który już
    ma wszystkie szablony pod ręką.

    ``dry_run=True`` jest domyślne i nic nie zapisuje: skrypt leci na kopii kitowej
    powierzchni repo w katalogu tymczasowym, a wynikiem jest lista plików, które
    powstałyby, zostałyby nadpisane albo usunięte. Zapis wymaga jawnego
    ``dry_run=False`` — hooki ``PreToolUse`` łapią ``Bash``/``Edit``/``Write``,
    a nie nazwy narzędzi MCP, więc ta domyślka jest tu jedyną bramką.

    Args:
        clients: ``--clients``: all | claude | codex | antigravity | opencode (po przecinku). Domyślnie: wartość startowa serwera.
        language: Język prozy ``pl``/``en``. Domyślnie: język bieżącego profilu.
        with_overlay: Skopiuj szablon ``.ai/project.md``, jeśli repo go nie ma.
        keep_unselected_clients: Nie usuwaj kitowych plików klientów spoza ``clients``.
        dry_run: ``True`` (domyślnie) — tylko plan. ``False`` — faktyczny zapis.

    Returns:
        str: Markdown — plan zmian (dry run) albo raport z instalacji i stampu.
    """
    try:
        workspace = _require_workspace()
        kwargs = _bootstrap_kwargs(clients, language)
        if kwargs["kit_root"].resolve() == workspace.resolve():
            raise BootstrapError(
                f"Workspace i kit to ten sam katalog (`{workspace}`). Bootstrap uruchamia się "
                "w repo aplikacji, nie w repo kita."
            )
        kwargs.update(
            with_overlay=with_overlay,
            keep_unselected_clients=keep_unselected_clients,
        )
        flags = f"--language {kwargs['language']} --clients {kwargs['clients']}"
        header = [
            f"- Workspace: `{workspace}`",
            f"- Kit: `{kwargs['kit_root']}`",
            f"- Flagi: `{flags}`",
            "",
        ]

        if dry_run:
            plan = plan_bootstrap(workspace_root=workspace, **kwargs)
            lines = [
                "# bootstrap_workspace — dry run (nic nie zapisano)",
                "",
                *header,
                *_plan_lines(plan),
            ]
            lines.append(
                "Żeby zastosować: wywołaj ponownie z `dry_run=False`. To jedyne narzędzie "
                "MCP tego serwera, które pisze po repo — hooki kita go nie zatrzymają."
            )
            return "\n".join(lines)

        output = run_bootstrap(target=workspace, **kwargs)
        stamp = workspace / ".ai" / ".kit-bootstrap.json"
        lines = ["# bootstrap_workspace — zainstalowano", "", *header, "```", output, "```", ""]
        stamp_state = "zapisany" if stamp.is_file() else "**BRAK — sprawdź wyjście skryptu**"
        lines.append(f"- Stamp: `{stamp}` — {stamp_state}")
        lines.append("- Zrestartuj IDE w repo aplikacji, żeby wczytało hooki i komendy.")
        return "\n".join(lines)
    except (BootstrapError, ValueError, RuntimeError) as exc:
        return f"# bootstrap_workspace: błąd\n\n{exc}"


@mcp.tool()
def list_modules() -> str:
    """
    Lista wszystkich modułów dostępnych w instruction-kit (manifest).

    Returns:
        str: Markdown z identyfikatorami i tytułami modułów.
    """
    manifest = load_manifest(_kit_root)
    lines = ["# Moduły instruction-kit", ""]
    for module_id, info in sorted(manifest.modules.items()):
        tags = ", ".join(info.tags) if info.tags else "-"
        lines.append(f"- `{module_id}` — {info.title} _(tags: {tags})_")
    return "\n".join(lines)


@mcp.tool()
def get_module(module_id: str) -> str:
    """
    Pobierz pojedynczy moduł instrukcji po identyfikatorze.

    Args:
        module_id: Id modułu z manifestu, np. stack:django-drf:backend-standard.

    Returns:
        str: Treść Markdown modułu.
    """
    manifest = load_manifest(_kit_root)
    info = manifest.modules.get(module_id)
    if info is None:
        return f"Nieznany moduł `{module_id}`."
    if not info.path.is_file():
        return f"Plik modułu nie istnieje: {info.path}"
    content = info.path.read_text(encoding="utf-8")
    return manifest.resolve_text(content, "shared")


@mcp.tool()
def get_clients() -> str:
    """
    Lista klientów AI skonfigurowanych przy starcie MCP (``--clients`` / GUIDES_CLIENTS).

    Metadane instalacji szablonów — **nie** zmieniają treści bundle.

    Returns:
        str: Markdown z wartością flagi i rozwiniętą listą id klientów.
    """
    flag = format_clients_arg(_clients)
    expanded = expand_clients(_clients)
    client_line = f"- Client (`--client`): `{_client}`" if _client else "- Client (`--client`): _none_"
    lines = [
        "# Clients (MCP metadata)",
        "",
        f"- Flag `--clients`: `{flag}`",
        f"- Expanded: {', '.join(f'`{c}`' for c in expanded) or '_none_'}",
        client_line,
        "",
        "Bundle content is identical for every client. "
        "Use this only to know which IDE packs were intended at bootstrap.",
    ]
    return "\n".join(lines)


@mcp.resource("guides://index")
def resource_index() -> str:
    """Resource: indeks profilu projektu."""
    return _get_resolved().index_markdown


@mcp.resource("guides://overlay")
def resource_overlay() -> str:
    """Resource: overlay projektu."""
    overlay = _get_resolved().overlay_content
    return overlay if overlay else "_Brak overlay._"


def _register_bundle_resources() -> None:
    """Zarejestruj resources guides://bundle/{name} dynamicznie."""
    resolved = _get_resolved()
    for bundle_name in resolved.bundles:

        def make_handler(name: str):
            def handler() -> str:
                return get_bundle(name)

            handler.__name__ = f"resource_bundle_{name}"
            return handler

        mcp.resource(f"guides://bundle/{bundle_name}")(make_handler(bundle_name))


def main(argv: list[str] | None = None) -> None:
    """Entrypoint CLI serwera MCP."""
    global _kit_root, _workspace_root, _extra_overlays
    global _language_override, _clients, _client, _legacy_config

    configure_logging()
    parser = argparse.ArgumentParser(prog="guides-mcp", description="Instruction-kit MCP server")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
        help="Pokaż wersję pakietu i zakończ",
    )
    parser.add_argument(
        "--workspace",
        required=False,
        help="Root repo aplikacji (profil .ai/project.profile.yaml + overlay .ai/project.md)",
    )
    parser.add_argument(
        "--profile",
        required=False,
        help="DEPRECATED — ignorowane (profil zawsze .ai/project.profile.yaml w --workspace)",
    )
    parser.add_argument(
        "--preset",
        required=False,
        help="DEPRECATED — ignorowane (Tiery z profilu zamiast presetów; serwer startuje na corze)",
    )
    parser.add_argument(
        "--overlay",
        action="append",
        default=[],
        help="Dodatkowy plik overlay (można podać wielokrotnie)",
    )
    parser.add_argument(
        "--language",
        required=False,
        choices=("pl", "en", "PL", "EN"),
        help="Język prozy instrukcji (pl|en); tytuły issue/PR zawsze EN. Domyślnie: profil lub pl",
    )
    # Konfiguracje klienta sprzed ADR-0007 wciąż podają `--codegen` — serwer ma wystartować
    # z ostrzeżeniem o migracji, nie paść na argparse; `kit-ai reload` je przepisze.
    parser.add_argument("--codegen", required=False, help=argparse.SUPPRESS)
    parser.add_argument(
        "--kit-root",
        required=False,
        help="Root repozytorium instruction-kit (domyślnie: auto-detect)",
    )
    parser.add_argument(
        "--clients",
        required=False,
        default=None,
        help=(
            "Metadane klientów AI: all | claude | codex | antigravity | opencode "
            "(lista po przecinku). Nie zmienia bundle."
        ),
    )
    parser.add_argument(
        "--client",
        required=False,
        default=None,
        help=(
            "Identyfikator klienta AI tego serwera MCP: claude | codex | "
            "antigravity | opencode. Służy do celowanego deliverowania instrukcji (np. codegraph)."
        ),
    )
    args = parser.parse_args(argv)

    if args.kit_root:
        _kit_root = Path(args.kit_root).resolve()
    elif os.environ.get("GUIDES_KIT_ROOT"):
        _kit_root = Path(os.environ["GUIDES_KIT_ROOT"]).resolve()

    if args.workspace:
        _workspace_root = Path(args.workspace).resolve()
    elif os.environ.get("GUIDES_WORKSPACE"):
        _workspace_root = Path(os.environ["GUIDES_WORKSPACE"]).resolve()

    _extra_overlays = [Path(p).resolve() for p in args.overlay]
    if os.environ.get("GUIDES_OVERLAY"):
        _extra_overlays.append(Path(os.environ["GUIDES_OVERLAY"]).resolve())

    lang_cli = args.language or os.environ.get("GUIDES_LANGUAGE")
    if lang_cli:
        _language_override = normalize_language(lang_cli)

    clients_raw = args.clients if args.clients is not None else os.environ.get("GUIDES_CLIENTS")
    try:
        _clients = parse_clients(clients_raw)
    except ValueError as exc:
        parser.error(f"--clients: {exc}")

    client_raw = args.client if args.client is not None else os.environ.get("GUIDES_CLIENT")
    if client_raw:
        try:
            _client = active_client_id(client_raw)
        except ValueError as exc:
            parser.error(f"--client: {exc}")

    _legacy_config = bool(
        args.preset
        or args.profile
        or args.codegen
        or os.environ.get("GUIDES_PRESET")
        or os.environ.get("GUIDES_PROFILE")
        or os.environ.get("GUIDES_CODEGEN")
    )

    if _workspace_root is None:
        _workspace_root = Path.cwd().resolve()

    # Instrukcje z Profilu dopiero teraz — workspace, język i overlay są już z argv.
    _apply_profile_instructions()

    _register_bundle_resources()
    mcp.run()


if __name__ == "__main__":
    main()
