"""Ścieżki projektu z mapy ``paths:`` Profilu i migracja sekcji ``## Ścieżki`` (#777).

Profil (``.ai/project.profile.yaml``) jest jedynym miejscem ścieżek kodu projektu::

    paths:
      backend: backend/
      web: frontend/web/

Czytają je render ``BUGBOT.md`` i ``AGENTS.md``, doctor, brief i ``get_bundle``. Sekcja ``## Ścieżki``
w ``.ai/project.md`` to stary zapis: ``kit-ai reload`` przenosi ją do Profilu, a wpisy,
których nie da się przenieść bez zgadywania, działają dalej jako źródło zapasowe
(z ostrzeżeniem doctora ``deprecated-overlay-paths``).

PyYAML importujemy leniwie: bootstrap bywa uruchamiany systemowym Pythonem bez niego.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from guides.bugbot_md import (
    PATHS_HEADING,
    overlay_path_entries,
    with_path_aliases,
)

_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_PLAIN = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./@+-]*")
_PATHS_LINE = re.compile(r"""(?m)^\ufeff?["']?paths["']?[ \t]*:""")
_BULLET_REST = re.compile(r"^\s*[-*]\s+[A-Za-z0-9_.-]+\s*:\s*(.+?)\s*$")
_CODE = re.compile(r"`[^`\n]+`")

# Nagłówek dla prozy użytkownika, która zostaje w overlayu po przeniesieniu kluczy.
PROSE_HEADING = "## Układ katalogów"
# Instrukcja z dawnego szablonu overlayu — po przeniesieniu kluczy nieaktualna.
_BOILERPLATE = re.compile(
    r"^(?:Katalog kodu każdego Tieru — moduły Stacków odwołują się do tych kluczy zamiast zakładać"
    r"|`backend/` czy `frontend/`\. Stack każdego Tieru: `\.ai/project\.profile\.yaml`\. Uzupełnia"
    r"|`\S*kit-project-begin` \(MCP `list_questions`\); Tier `none` — usuń linię\.)$"
)


def _parse_entries(raw: object) -> dict[str, str]:
    """
    Zwaliduj wartość klucza ``paths:`` Profilu, bez rozwijania aliasów.

    Args:
        raw: Wartość ``paths:`` po wczytaniu YAML-a (``None`` = brak wpisów).

    Returns:
        dict[str, str]: Klucz małymi literami → ścieżka.

    Raises:
        ValueError: Zły typ mapy, klucza lub wartości albo pusta wartość.
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("`paths` musi być mapą `klucz: ścieżka`")
    paths: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError(f"`paths`: niepoprawny klucz `{key}` (litery, cyfry, `_`, `.`, `-`)")
        if not isinstance(value, str):
            raise ValueError(f"`paths.{key}` musi być tekstem ze ścieżką")
        value = value.strip()
        if not value:
            raise ValueError(f"`paths.{key}` jest puste — podaj ścieżkę albo usuń klucz")
        if "`" in value or len(value.splitlines()) > 1:
            raise ValueError(f"`paths.{key}` musi być jedną linią bez backticków")
        paths.setdefault(key.lower(), value)
    return paths


def parse_paths(raw: object) -> dict[str, str]:
    """
    Zwaliduj ``paths:`` Profilu i rozwiń aliasy (``codegen-output`` → ``api-generated``).

    Args:
        raw: Wartość ``paths:`` po wczytaniu YAML-a (``None`` = brak wpisów).

    Returns:
        dict[str, str]: Klucz małymi literami → ścieżka.

    Raises:
        ValueError: Zły typ mapy, klucza lub wartości albo pusta wartość.
    """
    return with_path_aliases(_parse_entries(raw))


def _load_profile(text: str) -> dict[str, Any]:
    """Wczytaj Profil; bez PyYAML albo przy złym YAML-u błąd tylko, gdy jest ``paths:``."""
    has_paths = _PATHS_LINE.search(text) is not None
    try:
        import yaml
    except ImportError:
        if has_paths:
            raise ValueError(
                "`paths` w Profilu wymaga PyYAML — uruchom `kit-ai reload` zamiast skryptu"
            ) from None
        return {}
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        if has_paths:
            raise ValueError(f"nie można odczytać `paths` — niepoprawny YAML: {exc}") from exc
        return {}
    return data if isinstance(data, dict) else {}


def profile_paths(text: str) -> dict[str, str]:
    """
    Ścieżki z treści Profilu.

    Args:
        text: Treść ``.ai/project.profile.yaml``.

    Returns:
        dict[str, str]: Wynik ``parse_paths`` (pusty bez klucza ``paths:``).

    Raises:
        ValueError: Niepoprawne ``paths:``.
    """
    return parse_paths(_load_profile(text).get("paths"))


def _paths_nodes(text: str) -> tuple[Any, Any]:
    """Węzły YAML klucza i wartości ``paths:`` (``None``, gdy brak); zły YAML = ``ValueError``."""
    import yaml

    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"niepoprawny YAML: {exc}") from exc
    if not isinstance(root, yaml.MappingNode):
        return None, None
    return next((pair for pair in root.value if pair[0].value == "paths"), (None, None))


def profile_path_entries(text: str) -> list[tuple[int, str, str]]:
    """
    Wpisy ``paths:`` Profilu z numerami linii (dla doctora).

    Args:
        text: Treść ``.ai/project.profile.yaml``.

    Returns:
        list[tuple[int, str, str]]: Numer linii (1-based), klucz małymi literami i ścieżka.

    Raises:
        ValueError: Niepoprawne ``paths:``.
    """
    entries = _parse_entries(_load_profile(text).get("paths"))
    if not entries:
        return []
    key_node, node = _paths_nodes(text)
    # Wpisy scalone przez `<<` nie mają własnej linii: wskazujemy `paths:` albo początek pliku.
    fallback = key_node.start_mark.line + 1 if key_node else 1
    lines = {
        str(key.value).lower(): key.start_mark.line + 1 for key, _ in (node.value if node else [])
    }
    return [(lines.get(key, fallback), key, value) for key, value in entries.items()]


def merge_paths(raw: object, overlay_text: str) -> dict[str, str]:
    """
    Połącz ``paths:`` Profilu ze starą sekcją overlayu; aliasy rozwijane na końcu.

    Args:
        raw: Wartość ``paths:`` po wczytaniu YAML-a.
        overlay_text: Treść ``.ai/project.md``.

    Returns:
        dict[str, str]: Klucz → ścieżka; Profil wygrywa z overlayem.

    Raises:
        ValueError: Niepoprawne ``paths:`` w Profilu.
    """
    legacy: dict[str, str] = {}
    for _, key, value in overlay_path_entries(overlay_text):
        legacy.setdefault(key, value)
    return with_path_aliases({**legacy, **_parse_entries(raw)})


def effective_paths(profile_text: str, overlay_text: str) -> dict[str, str]:
    """
    Ścieżki projektu: Profil, a dla kluczy spoza niego stara sekcja overlayu.

    Args:
        profile_text: Treść ``.ai/project.profile.yaml``.
        overlay_text: Treść ``.ai/project.md``.

    Returns:
        dict[str, str]: Klucz → ścieżka.

    Raises:
        ValueError: Niepoprawne ``paths:`` w Profilu.
    """
    return merge_paths(_load_profile(profile_text).get("paths"), overlay_text)


def brief_line(paths: Mapping[str, str]) -> str:
    """
    Linia briefu i ``get_bundle`` ze ścieżkami projektu.

    Args:
        paths: Klucz → ścieżka.

    Returns:
        str: Linia Markdown albo pusty tekst bez ścieżek.
    """
    if not paths:
        return ""
    listed = ", ".join(f"{key}=`{value}`" for key, value in paths.items())
    return f"- **Ścieżki (`paths:` w Profilu):** {listed}"


@dataclass(frozen=True)
class PathsMigration:
    """Wynik migracji ``## Ścieżki`` → ``paths:``.

    Attributes:
        profile: Nowa treść Profilu.
        overlay: Nowa treść overlayu.
        moved: Klucze zdjęte z overlayu (są w Profilu).
        kept: Klucze, które zostały w overlayu i wymagają ręcznej decyzji.
    """

    profile: str
    overlay: str
    moved: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _scalar(value: str) -> str:
    """Zapis YAML tekstu: goły, gdy YAML czyta go z powrotem jako ten sam tekst."""
    import yaml

    if _PLAIN.fullmatch(value) and yaml.safe_load(value) == value:
        return value
    return json.dumps(value, ensure_ascii=False)


def _insert_paths(text: str, entries: list[tuple[str, str, str]]) -> str | None:
    """Dopisz wpisy ``(klucz, wartość, opis)`` do Profilu; ``None``, gdy się nie da."""
    eol = _eol(text)

    def render(indent: str) -> list[str]:
        return [
            f"{indent}{_scalar(key)}: {_scalar(value)}" + (f"  # {note}" if note else "") + eol
            for key, value, note in entries
        ]

    key_node, node = _paths_nodes(text)
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += eol
    if node is None:
        gap = [eol] if lines and lines[-1].strip() else []
        return "".join([*lines, *gap, f"paths:{eol}", *render("  ")])
    children = node.value if isinstance(node.value, list) else []
    if children:
        if node.flow_style:
            return None
        at = children[-1][1].end_mark.line + 1
        indent = " " * children[0][0].start_mark.column
    else:
        # `paths:` bez wartości; wariant `paths: {}` odrzuci weryfikacja wyniku.
        at = key_node.start_mark.line + 1
        indent = "  "
    return "".join([*lines[:at], *render(indent), *lines[at:]])


def _describe(lines: list[str], index: int, entry_lines: set[int]) -> tuple[str, int]:
    """Opis wpisu (tekst poza wartością i wcięte linie pod nim) oraz indeks za wpisem."""
    match = _BULLET_REST.match(lines[index].rstrip("\r\n"))
    rest = match.group(1) if match else ""
    if _CODE.search(rest):
        parts = [part.strip(" \t—–-") for part in _CODE.split(rest, maxsplit=1)]
    else:
        parts = [part.strip() for part in re.split(r"\s+[—–-]\s+", rest, maxsplit=1)[1:]]
    end = index + 1
    while (
        end < len(lines)
        and end not in entry_lines
        and lines[end].strip()
        and lines[end][0] in " \t"
    ):
        parts.append(lines[end].strip())
        end += 1
    return " ".join(part for part in parts if part), end


def _inert_lines(lines: list[str]) -> set[int]:
    """Indeksy linii w blokach kodu i komentarzach HTML: przykłady, których nie przenosimy."""
    inert: set[int] = set()
    fence = comment = False
    for index, line in enumerate(lines):
        if not comment and line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if not fence and "<!--" in line:
            comment = True
        if fence or comment:
            inert.add(index)
        if comment and "-->" in line:
            comment = False
    return inert


def _clean_section(body: list[str], eol: str) -> list[str]:
    """Sekcja bez przeniesionych kluczy: usuń instrukcję szablonu, zachowaj prozę."""
    rest = [line for line in body if not _BOILERPLATE.match(line.strip())]
    while rest and not rest[0].strip():
        rest.pop(0)
    return [PROSE_HEADING + eol, eol, *rest] if rest else []


def migrate_overlay_paths(profile_text: str, overlay_text: str) -> PathsMigration:
    """
    Przenieś wpisy ``## Ścieżki`` overlayu do ``paths:`` Profilu.

    W overlayu zostają wpisy, których nie da się przenieść bez zgadywania: wartość ze
    spacją (często komenda), wartość bez backticków niepodobna do ścieżki, wpis w bloku
    kodu lub komentarzu, klucz powtórzony i klucz, który w Profilu ma inną ścieżkę.
    Proza użytkownika zostaje pod nagłówkiem ``PROSE_HEADING``. Profil jest sprawdzany
    ponownym odczytem; gdy się nie zgadza, oba teksty wracają bez zmian.

    Args:
        profile_text: Treść Profilu.
        overlay_text: Treść overlayu.

    Returns:
        PathsMigration: Nowe treści oraz klucze przeniesione i pozostawione.

    Raises:
        ValueError: Niepoprawne ``paths:`` w Profilu.
    """
    data = _load_profile(profile_text)
    current = _parse_entries(data.get("paths"))
    entries = overlay_path_entries(overlay_text)
    untouched = PathsMigration(
        profile_text, overlay_text, kept=list(dict.fromkeys(key for _, key, _ in entries))
    )
    if not entries:
        return untouched

    lines = overlay_text.splitlines(keepends=True)
    inert = _inert_lines(lines)
    entry_lines = {number - 1 for number, _, _ in entries}
    added: list[tuple[str, str, str]] = []
    moved: list[str] = []
    kept: list[str] = []
    dropped: set[int] = set()
    seen = dict(current)
    for number, key, value in entries:
        index = number - 1
        note, end = _describe(lines, index, entry_lines)
        known = seen.get(key)
        ambiguous = (
            index in inert
            or re.search(r"\s", value)
            or ("`" not in lines[index] and not re.search(r"[/.]", value))
        )
        seen.setdefault(key, value)
        if ambiguous or not _KEY.fullmatch(key) or (known is not None and known != value):
            kept.append(key)
            continue
        if known is None:
            added.append((key, value, note))
        moved.append(key)
        dropped.update(range(index, end))
    if not moved:
        return untouched

    profile = profile_text
    if added:
        expected = {**(data.get("paths") or {}), **{key: value for key, value, _ in added}}
        try:
            updated = _insert_paths(profile_text, added)
            if updated is None or _load_profile(updated) != {**data, "paths": expected}:
                return untouched
        except ValueError:
            return untouched
        profile = updated

    eol = _eol(overlay_text)
    out: list[str] = []
    index = 0
    while index < len(lines):
        if not PATHS_HEADING.match(lines[index]):
            out.append(lines[index])
            index += 1
            continue
        end = index + 1
        while end < len(lines) and not lines[end].startswith("## "):
            end += 1
        section = [lines[i] for i in range(index, end) if i not in dropped]
        if any(i in entry_lines and i not in dropped for i in range(index, end)):
            out.extend(section)
        else:
            out.extend(_clean_section(section[1:], eol))
        index = end
    return PathsMigration(profile, "".join(out), list(dict.fromkeys(moved)), kept)


def _read(path: Path) -> str:
    """Treść pliku z zachowanymi końcami linii (pusta, gdy pliku nie ma)."""
    return path.read_bytes().decode("utf-8") if path.is_file() else ""


def main() -> int:
    """
    Migracja przy reloadzie: env ``PROFILE`` i ``OVERLAY`` (ścieżki plików projektu).

    Returns:
        int: 0 = gotowe albo nie ma czego przenosić, 1 = niepoprawne ``paths:``.
    """
    profile, overlay = Path(os.environ["PROFILE"]), Path(os.environ["OVERLAY"])
    profile_text, overlay_text = _read(profile), _read(overlay)
    try:
        import yaml  # noqa: F401
    except ImportError:
        try:
            _load_profile(profile_text)
        except ValueError as exc:
            print(f"{exc} (plik: .ai/project.profile.yaml)", file=sys.stderr)
            return 1
        if overlay_path_entries(overlay_text):
            print(
                "  ! `## Ścieżki` bez migracji do Profilu (brak PyYAML) → uruchom `kit-ai reload`"
            )
        return 0
    try:
        result = migrate_overlay_paths(profile_text, overlay_text)
    except ValueError as exc:
        print(f"{exc} (plik: .ai/project.profile.yaml)", file=sys.stderr)
        return 1
    # Najpierw Profil: przerwanie między zapisami zostawia klucze w obu plikach, nie w żadnym.
    if result.profile != profile_text:
        profile.write_bytes(result.profile.encode("utf-8"))
    if result.overlay != overlay_text:
        overlay.write_bytes(result.overlay.encode("utf-8"))
    if result.moved:
        print(
            "  ~ .ai/project.md: `## Ścieżki` przeniesione do `paths:` w "
            f".ai/project.profile.yaml ({', '.join(result.moved)})"
        )
    if result.kept:
        print(
            "  ! .ai/project.md: `## Ścieżki` — klucze do ręcznego przeniesienia do `paths:` "
            f"w Profilu: {', '.join(result.kept)}"
        )
    return 0
