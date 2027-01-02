"""Katalog pytań o projekt z manifestu — warunki ocenione na bieżącym Profilu.

Python niczego tu nie skanuje: sygnały ``detect:`` sprawdza agent w plikach repo.
Ten moduł tylko wybiera pytania aktualne dla Profilu i podpowiedź układu katalogów.
"""

from __future__ import annotations

from guides.gamedev_catalog import (
    GamedevCatalog,
    format_provider_option,
    load_gamedev_catalog,
)
from guides.manifest import LayoutHint, Manifest, ProfileValues, Question

_PROFILE_KEYS = ("backend", "web", "mobile", "codegen")


def active_questions(manifest: Manifest, values: ProfileValues) -> list[Question]:
    """Pytania, których ``when:`` jest spełnione dla Profilu (kolejność z manifestu)."""
    return [q for q in manifest.questions.values() if q.when.holds(values)]


def layout_hints(manifest: Manifest, values: ProfileValues) -> list[LayoutHint]:
    """Podpowiedzi układu pasujące do Tierów (backend i klient mają osobne wpisy)."""
    return [hint for hint in manifest.layouts if hint.when.holds(values)]


def _target(question: Question) -> str:
    if question.sets.startswith("paths."):
        return f"`{question.sets}` (mapa `paths:`) w `.ai/project.profile.yaml`"
    if question.sets.startswith("game."):
        if question.multi:
            return (
                f"`{question.sets}` (mapa `game:`) w `.ai/project.profile.yaml`: "
                "lista to suma wyborów ze wszystkich grup dla tego klucza "
                "— zapis zmienia tylko id z grup pokazanych użytkownikowi: "
                "id usuwasz tylko, gdy odznaczone w każdej pokazanej grupie, w której występuje, "
                "a id spoza pokazanych grup zostają w liście bez zmian; "
                "grupy bez opcji pomijasz; pusta grupa nie czyści listy; "
                "niepusta lista z Profilu jest propozycją (także przy `--yes`); "
                "klucz usuwasz albo zapisujesz `[]` dopiero, gdy po scaleniu nie zostało żadne id"
            )
        return f"`{question.sets}` (mapa `game:`) w `.ai/project.profile.yaml`"
    if question.sets:
        return f"`{question.sets}:` w `.ai/project.profile.yaml`"
    actions = ", ".join(
        f"`{key}:` += {', '.join(f'`{v}`' for v in items)}" for key, items in question.on_yes.items()
    )
    return f"przy `yes` dopisz do `.ai/project.profile.yaml`: {actions}"


def _current(question: Question, values: ProfileValues) -> str | None:
    """Obecna wartość z Profilu: klucz z ``sets`` albo lista z ``on_yes`` obecna w ``values``."""
    if question.sets in _PROFILE_KEYS:
        return f"{values.get(question.sets, 'none')}"
    if question.sets.startswith("game."):
        value = values.get(question.sets)
        if isinstance(value, tuple):
            return f"[{', '.join(value)}]"
        if isinstance(value, str) and value:
            return value
        return None
    for key in question.on_yes:
        value = values.get(key)
        if isinstance(value, tuple):
            return f"{key}: [{', '.join(value)}]"
    return None


def _gamedev_catalog_if_needed(
    manifest: Manifest, active: list[Question]
) -> tuple[GamedevCatalog | None, str | None]:
    if not any(q.options_from and q.options_from.catalog == "gamedev" for q in active):
        return None, None
    try:
        return load_gamedev_catalog(manifest.kit_root), None
    except (FileNotFoundError, ValueError) as exc:
        return None, str(exc)


def render_catalog(manifest: Manifest, values: ProfileValues) -> str:
    """
    Katalog pytań jako Markdown dla agenta /kit-ai:kit-project-begin.

    Args:
        manifest: Manifest z sekcjami ``questions`` i ``layouts``.
        values: Bieżący Profil — Tiery (``none`` dla pustych), efektywny ``codegen``
            i ``domains``.

    Returns:
        str: Aktywne pytania z opcjami, domyślnymi i sygnałami, lista pominiętych,
            podpowiedź układu katalogów.
    """
    tiers = " ".join(f"{key}=`{values.get(key, 'none')}`" for key in ("backend", "web", "mobile"))
    lines = [
        "# Katalog pytań o projekt",
        "",
        f"Profil teraz: {tiers}.",
        "",
        "Dla każdego pytania najpierw sprawdź `Wykrywanie` w plikach repo (glob od roota, "
        "regex w treści pliku); pytaj tylko o to, czego nie wykryłeś — z numerem, opcjami "
        "i domyślną. Warunki zależą od Profilu: po zapisaniu `domains:` i po zapisaniu "
        "Tierów wywołaj `list_questions` ponownie.",
        "",
    ]
    active = active_questions(manifest, values)
    gamedev_catalog, gamedev_catalog_error = _gamedev_catalog_if_needed(manifest, active)
    raw_dimension = values.get("game.dimension")
    game_dimension = raw_dimension if isinstance(raw_dimension, str) and raw_dimension != "none" else None
    for number, question in enumerate(active, start=1):
        lines.append(f"## {number}. `{question.question_id}` — {question.question}")
        lines.append("")
        if question.options_from and question.options_from.catalog == "gamedev":
            if gamedev_catalog_error is not None or gamedev_catalog is None:
                lines.append(
                    f"- ⚠ Nie udało się wczytać katalogu dostawców: {gamedev_catalog_error or 'brak pliku'}"
                )
            else:
                # Pytanie o silnik/edytor/bibliotekę/generator bierze opcje wprost z katalogu (ADR-0001).
                dim_filter = None if question.options_from.kind == "engine" else game_dimension
                providers = gamedev_catalog.filter(
                    kind=question.options_from.kind,
                    produces_any=question.options_from.produces_any,
                    dimension=dim_filter,
                )
                if providers:
                    lines.append(f"- Opcje: {' | '.join(f'`{p.id}`' for p in providers)}")
                    for provider in providers:
                        lines.append(f"  - {format_provider_option(provider)}")
                    if any(p.cost in ("paid", "freemium") for p in providers):
                        lines.append(
                            "- Zasada kosztu: domyślnie darmowe (`free`); płatne i `freemium` wybieraj tylko po zgodzie użytkownika."
                        )
                elif dim_filter:
                    lines.append(f"- Opcje: brak dostawców dla wymiaru `{dim_filter}`")
                else:
                    lines.append("- Opcje: brak dostawców w katalogu")
        elif question.options:
            lines.append(f"- Opcje: {' | '.join(f'`{o}`' for o in question.options)}")
        default_value = question.default_for(values)
        if default_value:
            lines.append(f"- Domyślnie: `{default_value}`")
        elif question.sets.startswith("game."):
            lines.append("- Domyślnie: brak")
        current = _current(question, values)
        if current is not None:
            lines.append(f"- Teraz w Profilu: `{current}`")
        lines.append(f"- Zapis: {_target(question)}")
        if question.detect:
            signals = "; ".join(
                f"`{s.glob}`" + (f" ~ `{s.pattern}`" if s.pattern else "") + f" → `{s.value}`"
                for s in question.detect
            )
            lines.append(f"- Wykrywanie: {signals}")
        lines.append("")

    skipped_questions = [q for q in manifest.questions.values() if q not in active]
    skipped = [q.question_id for q in skipped_questions]
    # Pominięte pytanie z `defaults:` pasującym do Profilu (np. codegen gry bez Tierów):
    # bez zapisu zostałaby stara wartość ze świeżego Profilu.
    forced = [
        f"- `{q.sets}: {value}`"
        for q in skipped_questions
        if q.sets in _PROFILE_KEYS and (value := q.override_for(values)) is not None
    ]
    if skipped:
        lines.extend(
            [
                "## Pominięte (warunek niespełniony dla Profilu)",
                "",
                ", ".join(f"`{qid}`" for qid in skipped),
                "",
            ]
        )
    if forced:
        lines.extend(["## Zapisz bez pytania (pytanie pominięte)", "", *forced, ""])

    lines.extend(
        [
            "## Sekcja `server:` (server-guard na VPS)",
            "",
            "Nie pytaj o nią w wywiadzie — brak sekcji to `guard: auto` i lista kita. Zapisz "
            "ją w `.ai/project.profile.yaml` tylko na życzenie użytkownika: `guard: auto` albo "
            "`off`, `deny` / `allow` jako listy dosłownych wywołań (allow projektu > deny projektu). "
            "Schemat i propozycje: dokumentacja kita „Server guard” (https://github.com/radthenone/ai-instruction-kit-mcp/blob/dev/website/docs/hosty/server-guard.md).",
            "",
            "## Sekcja `worktree:` (Managed Worktree)",
            "",
            "Nie pytaj o nią w wywiadzie — worktree jest opcjonalny (ADR-0014), a brak sekcji oznacza "
            "domyślne kopiowanie plików maszynowych (.env, konfiguracje MCP) i automatyczny overlay venv. "
            "Zapisz ją w `.ai/project.profile.yaml` tylko na życzenie użytkownika: `copy` (dodatkowe pliki), "
            "`link` (zasoby tylko do odczytu), `setup` (komendy po utworzeniu), `venv` (`auto` | `overlay` | `none`). "
            "Szczegóły: dokumentacja kita „Managed Worktree” (https://github.com/radthenone/ai-instruction-kit-mcp/blob/dev/website/docs/koncepcja/managed-worktree.md).",
            "",
            "## Układ katalogów",
            "",
        ]
    )
    hints = layout_hints(manifest, values)
    for hint in hints:
        if hint.warning:
            lines.extend([f"⚠ {hint.warning}", ""])
        elif hint.module and hint.module in manifest.modules:
            info = manifest.modules[hint.module]
            lines.extend(
                [f"Podpowiedź z `{hint.module}` — dopasuj do repo i zapisz w `paths:` Profilu:", ""]
            )
            if info.path.is_file():
                lines.extend([info.path.read_text(encoding="utf-8").strip(), ""])
    if not hints:
        lines.append(
            "Brak drzewka dla tej kombinacji Tierów — domyślne ścieżki per Tier z pytań `paths-*`."
        )
    return "\n".join(lines)
