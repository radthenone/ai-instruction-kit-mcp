#!/usr/bin/env python3
"""
Modele agentów kita: `model-tier:` w template, `targets:` i `agents:` w Profilu (ADR-0018).

Użycie:
    model_tiers.py sync PROFILE AGENTS_DIR
    model_tiers.py apply CLIENT PROFILE DEST_DIR

`sync` waliduje Profil i dopasowuje blok `agents:` do agentów kita (przepisuje tylko
ten blok, raport na stdout). `apply` dopisuje do frontmattera plików `DEST_DIR/<agent>.md`
`model:` (Claude także `effort:`) z `targets.<klient>.<tier>`; OpenCode dostaje wariant jako
sufiks nazwy modelu (`provider/model#variant`). Codex i Antigravity nie mają plików.
W katalogu pluginu Claude (`DEST_DIR/skills/<agent>/SKILL.md`) dostają je tylko skille z `context: fork`.

Bez PyYAML — bootstrap leci na systemowym Pythonie, a bloki mają wcięcia i proste wartości.
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

from frontmatter import find_frontmatter_end, parse_frontmatter

TIERS = ("tiny", "light", "standard", "heavy", "ultra")
# Tiery opcjonalne (#814): klient bez wpisu bierze sąsiedni, więc Profile z trzema tierami działają bez zmian.
FALLBACK_TIERS = {"tiny": "light", "ultra": "heavy"}
_ALLOWED = ", ".join(TIERS)
# Blok `targets:` (ADR-0018): klienci i tiery.
TARGET_CLIENTS = ("claude", "codex", "antigravity", "opencode")
# Wycofany tier `takeover` (#778): pomijany, żeby stare Profile dalej przechodziły reload.
RETIRED_TIERS = ("takeover",)
TARGET_FIELDS = ("providerInstanceId", "model", "options")
# Stare klucze modeli: nie są czytane, a ich obecność to błąd z instrukcją migracji.
RETIRED_KEYS = ("models", "t3")
# Skille zewnętrzne review (#775): bez szablonu w kicie, a reload zostawia je w `agents:`.
EXTERNAL_REVIEWERS = ("open-code-review-delegate",)

# Pole opcji bez przecinka i nawiasów, bez spacji na brzegach: dopasowanie jednoznaczne, czas liniowy.
_FIELD = r"[^,{}\s](?:[^,{}]*[^,{}\s])?"
_OPTION = re.compile(rf"\{{\s*id:\s*({_FIELD})\s*,\s*value:\s*({_FIELD})\s*\}}")
_OPTION_NC = rf"\{{\s*id:\s*{_FIELD}\s*,\s*value:\s*{_FIELD}\s*\}}"
# Lista opcji: wpisy oddzielone przecinkiem, dopuszczony końcowy przecinek (składnia YAML).
_OPTIONS_BODY = re.compile(rf"(?:{_OPTION_NC}(?:\s*,\s*{_OPTION_NC})*\s*,?)?")


class ProfileError(ValueError):
    """Profil ma niepoprawne `targets:`, `agents:` albo stare klucze modeli."""


def effective_tier(tiers: dict, tier: str) -> str:
    """Tier z wpisem w ``targets.<klient>``; brak ``tiny`` daje ``light``, brak ``ultra`` daje ``heavy``."""
    return tier if tier in tiers else FALLBACK_TIERS.get(tier, tier)


def template_tiers(agents_dir: Path) -> dict[str, str]:
    """Agent → `model-tier:` z frontmattera template."""
    tiers: dict[str, str] = {}
    for src in sorted(agents_dir.glob("*.md")):
        meta, _ = parse_frontmatter(src.read_text(encoding="utf-8"))
        if "model-tier" in meta:
            tiers[src.stem] = meta["model-tier"]
    return tiers


def _block_range(lines: list[str], key: str) -> tuple[int, int] | None:
    """Zakres linii bloku `key:` najwyższego poziomu, bez pustych linii i komentarzy na końcu."""
    start = next((i for i, line in enumerate(lines) if re.match(rf"{key}:\s*(#.*)?$", line)), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][0] in " \t#"):
        end += 1
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1
    return start, end


def _entries(lines: list[str]) -> list[tuple[int, str, str]]:
    """(wcięcie, klucz, wartość) z linii bloku; komentarze wycięte."""
    found = []
    for line in lines:
        line = _strip_comment(line.rstrip("\r\n"))
        if not line.strip():
            continue
        key, _, value = line.strip().partition(":")
        found.append((len(line) - len(line.lstrip()), key.strip(), value.strip()))
    return found


def _strip_comment(line: str) -> str:
    """
    Wycina komentarz zaczynający się od `#` na początku linii lub po białym znaku, poza cudzysłowem.

    W cudzysłowie podwójnym zapis escape nie zamyka cudzysłowu.

    Args:
        line: Linia Profilu bez końca linii.

    Returns:
        str: Linia bez komentarza.
    """
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote == '"' and ch == "\\":
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
        i += 1
    return line


def _unquote(raw: str, where: str) -> str:
    """
    Zdejmuje cudzysłowy z wartości pola zgodnie z YAML.

    Obsługiwane są tylko: podwojony apostrof w cudzysłowie pojedynczym oraz backslash i cudzysłów
    jako escape w cudzysłowie podwójnym. Pozostałe escape'y są błędem, a nie cichym przepisaniem.

    Args:
        raw: Surowa wartość z Profilu, po wycięciu komentarzy.
        where: Ścieżka pola do komunikatu błędu.

    Returns:
        str: Wartość bez cudzysłowów, bez białych znaków na brzegach.

    Raises:
        ProfileError: Cudzysłów bez domknięcia, nieescapowany cudzysłów w środku albo nieobsługiwany escape.
    """
    quotes = ("'", '"')
    if raw[:1] not in quotes and raw[-1:] not in quotes:
        return raw.strip()
    if len(raw) < 2 or raw[0] not in quotes or raw[-1] != raw[0]:
        raise ProfileError(f"Profil: `{where}` ma błędne cytowanie: `{raw}`.")
    quote, inner = raw[0], raw[1:-1]
    if quote == "'":
        if "'" in inner.replace("''", ""):
            raise ProfileError(f"Profil: `{where}` ma błędne cytowanie: `{raw}`.")
        return inner.replace("''", "'").strip()
    out: list[str] = []
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\":
            nxt = inner[i + 1 : i + 2]
            if nxt not in ('"', "\\"):
                raise ProfileError(f"Profil: `{where}` ma nieobsługiwany escape: `{raw}`.")
            out.append(nxt)
            i += 2
            continue
        if ch == '"':
            raise ProfileError(f"Profil: `{where}` ma błędne cytowanie: `{raw}`.")
        out.append(ch)
        i += 1
    return "".join(out).strip()


def _targets_tree(lines: list[str]) -> dict:
    """
    Zagnieżdżone słowniki z wcięć; pusta wartość = podsłownik, pozostałe = tekst.

    Pod kluczem tieru linie `- pole: wartość` tworzą listę wpisów łańcucha (kolejność = kolejność zapasu).
    """
    root: dict = {}
    # ramka: [wcięcie węzła, słownik albo lista wpisów, ścieżka, wcięcie dzieci (ustala się przy pierwszym dziecku),
    # (słownik rodzica, klucz) — potrzebne, gdy pusty węzeł zamienia się w listę]
    stack: list[list] = [[-1, root, "targets", None, None]]
    scalar: tuple[int, str] | None = None  # wcięcie i ścieżka ostatniego pola skalarnego
    for line in lines:
        line = _strip_comment(line.rstrip("\r\n"))
        if not line.strip():
            continue
        leading = line[: len(line) - len(line.lstrip())]
        if "\t" in leading:
            raise ProfileError("Profil: `targets:` nie przyjmuje tabulatorów we wcięciach — użyj spacji.")
        indent = len(leading)
        if line.strip() == "-" or line.strip().startswith("- "):
            if scalar and indent > scalar[0]:
                raise ProfileError(f"Profil: `{scalar[1]}` ma wartość skalarną i nie może mieć zagnieżdżenia.")
            scalar = None
            popped = None
            while stack[-1][0] >= indent:
                popped = stack.pop()
            frame = stack[-1]
            _, node, path, child_indent, owner = frame
            if isinstance(node, dict):
                if node:
                    # `-` na wcięciu klucza tieru: pusty klucz został zdjęty ze stosu, nie ma mieszanki pól
                    if popped is not None and popped[2].count(".") == 2 and not popped[1]:
                        raise ProfileError(
                            f"Profil: lista wpisów `- ` pod `{popped[2]}` musi być wcięta głębiej niż jego klucz "
                            "— przenieś `-` w prawo, np. `standard:` a pod nim `  - providerInstanceId: …`."
                        )
                    raise ProfileError(f"Profil: `{path}` miesza pola i listę wpisów — zostaw jedną formę.")
                if owner is None:
                    raise ProfileError("Profil: lista wpisów `- ` musi stać pod tierem, np. `standard:`.")
                parent, owner_key = owner
                node = []
                parent[owner_key] = node
                frame[1] = node
            if child_indent is None:
                frame[3] = indent
            elif indent != child_indent:
                raise ProfileError(f"Profil: wpisy listy w `{path}` mają różne wcięcia — wyrównaj myślniki.")
            item: dict = {}
            node.append(item)
            item_path = f"{path}[{len(node) - 1}]"
            rest = line[indent + 1 :]
            if rest.strip().startswith("{"):
                raise ProfileError(
                    f"Profil: `{item_path}` zapisz blokowo, nie inline `- {{ … }}`: "
                    "`- providerInstanceId: …`, a pod nim `model:` i `options:` wcięte do pierwszego pola."
                )
            if not rest.strip():
                stack.append([indent, item, item_path, None, None])
                continue
            column = indent + 1 + len(rest) - len(rest.lstrip())
            stack.append([indent, item, item_path, column, None])
            line = " " * column + rest.lstrip()
            indent = column
        key, sep, value = line.strip().partition(":")
        key = key.strip()
        if not sep or not key:
            raise ProfileError(f"Profil: `targets:` ma linię bez klucza: `{line.strip()}`.")
        if scalar and indent > scalar[0]:
            raise ProfileError(f"Profil: `{scalar[1]}` ma wartość skalarną i nie może mieć zagnieżdżenia.")
        scalar = None
        while stack[-1][0] >= indent:
            stack.pop()
        frame = stack[-1]
        _, node, path, child_indent, _owner = frame
        if isinstance(node, list):
            raise ProfileError(f"Profil: `{path}` ma listę wpisów `- ` — pola wpisu wcinaj pod `-`.")
        if child_indent is None:
            frame[3] = indent
        elif indent != child_indent:
            raise ProfileError(
                f"Profil: klucz `{key}` w `{path}` ma inne wcięcie niż rodzeństwo — wyrównaj wcięcia."
            )
        if key in node:
            raise ProfileError(f"Profil: klucz `{path}.{key}` jest zdublowany — zostaw jeden wpis.")
        if value.strip():
            if key == "options" and value.strip().startswith("[") and not value.strip().endswith("]"):
                raise ProfileError(
                    f"Profil: `{path}.{key}` zapisz inline, np. `options: [{{ id: effort, value: low }}]`."
                )
            node[key] = _unquote(value.strip(), f"{path}.{key}")
            scalar = (indent, f"{path}.{key}")
        else:
            if key == "options":
                raise ProfileError(
                    f"Profil: `{path}.options` zapisz inline, np. `options: [{{ id: effort, value: low }}]` "
                    "albo `options: []`."
                )
            child: dict = {}
            node[key] = child
            stack.append([indent, child, f"{path}.{key}", None, (node, key)])
    return root


def _parse_options(where: str, raw: object) -> list[dict[str, str]]:
    """`options: [{ id: effort, value: low }]` → lista `{id, value}`; inne formy odrzucane."""
    form = f"Profil: `{where}.options` zapisz inline, np. `options: [{{ id: effort, value: low }}]`."
    if not isinstance(raw, str) or not (raw.startswith("[") and raw.endswith("]")):
        raise ProfileError(form)
    body = raw[1:-1]
    if not _OPTIONS_BODY.fullmatch(body.strip()):
        raise ProfileError(
            f"Profil: `{where}.options` ma wpis poza formatem `{{ id: …, value: … }}` (wpisy rozdziel przecinkiem)."
        )
    options = [
        {"id": _unquote(m.group(1), f"{where}.options"), "value": _unquote(m.group(2), f"{where}.options")}
        for m in _OPTION.finditer(body)
    ]
    if any(not opt["id"] or not opt["value"] for opt in options):
        raise ProfileError(f"Profil: pusta wartość w `{where}.options`.")
    seen: set[str] = set()
    for opt in options:
        if opt["id"] in seen:
            raise ProfileError(f"Profil: opcja `{opt['id']}` w `{where}.options` jest zdublowana — zostaw jedną.")
        seen.add(opt["id"])
    return options


def _target_entry(where: str, fields: dict) -> dict:
    """Jeden wpis `targets.<klient>.<tier>` (albo `[i]` na liście) → `{providerInstanceId, model, options}`."""
    for field in fields:
        if field not in TARGET_FIELDS:
            raise ProfileError(f"Profil: nieznane pole `{where}.{field}`. Dozwolone: {', '.join(TARGET_FIELDS)}.")
    provider = fields.get("providerInstanceId")
    if provider is None:
        raise ProfileError(f"Profil: `{where}` bez `providerInstanceId`.")
    if not isinstance(provider, str) or not provider:
        raise ProfileError(f"Profil: `{where}.providerInstanceId` bez wartości — wpisz nazwę instancji providera.")
    model = fields.get("model")
    if "model" in fields and (not isinstance(model, str) or not model):
        raise ProfileError(f"Profil: `{where}.model` bez modelu — wpisz nazwę albo usuń linię.")
    return {
        "providerInstanceId": provider,
        "model": model,
        "options": _parse_options(where, fields.get("options", "[]")),
    }


def _parse_targets(lines: list[str]) -> dict[str, dict[str, list[dict]]]:
    """
    Blok `targets:` → `targets[klient][tier] = [wpis, …]`; pierwszy wpis to domyślny, reszta to zapas.

    Tier to jeden wpis (pola pod kluczem tieru) albo lista `- providerInstanceId: …`.
    Powtórzona para `providerInstanceId` + `model` w liście to błąd `ProfileError`.
    Wycofany tier `takeover` jest pomijany.
    """
    tree = _targets_tree(lines)
    targets: dict[str, dict[str, list[dict]]] = {}
    for client, tiers in tree.items():
        if client not in TARGET_CLIENTS:
            raise ProfileError(f"Profil: nieznany klient `targets.{client}`. Dozwolone: {', '.join(TARGET_CLIENTS)}.")
        if not isinstance(tiers, dict):
            raise ProfileError(f"Profil: `targets.{client}` ma wartość zamiast tierów ({', '.join(TIERS)}).")
        if not tiers:
            raise ProfileError(
                f"Profil: `targets.{client}` bez tierów — dopisz co najmniej jeden tier ({', '.join(TIERS)}) albo usuń klienta."
            )
        found: dict[str, list[dict]] = {}
        for tier, fields in tiers.items():
            if tier in RETIRED_TIERS:
                continue
            if tier not in TIERS:
                raise ProfileError(f"Profil: nieznany tier `targets.{client}.{tier}`. Dozwolone: {', '.join(TIERS)}.")
            where = f"targets.{client}.{tier}"
            if isinstance(fields, list):
                found[tier] = []
                for i, item in enumerate(fields):
                    entry = _target_entry(f"{where}[{i}]", item)
                    pair = (entry["providerInstanceId"], entry["model"])
                    pairs = [(prev["providerInstanceId"], prev["model"]) for prev in found[tier]]
                    if pair in pairs:
                        raise ProfileError(
                            f"Profil: `{where}[{i}]` powtarza parę `providerInstanceId` + `model` "
                            f"z `{where}[{pairs.index(pair)}]`. Po limicie zapas trafiłby na ten sam model; "
                            "zmień model albo providera."
                        )
                    found[tier].append(entry)
            elif isinstance(fields, dict):
                found[tier] = [_target_entry(where, fields)]
            else:
                raise ProfileError(
                    f"Profil: `{where}` ma wartość zamiast pól (`providerInstanceId`, `model`, `options`)."
                )
        if not found:
            raise ProfileError(
                f"Profil: `targets.{client}` ma tylko wycofany `takeover` — dopisz tier ({', '.join(TIERS)}) albo usuń klienta."
            )
        targets[client] = found
    return targets


def _parse_profile_chains(text: str) -> tuple[dict[str, dict[str, list[dict]]], dict[str, list[str]] | None]:
    """
    `targets:` (łańcuchy wpisów) i `agents:` z Profilu, zwalidowane.

    Returns:
        tuple: ``(targets[klient][tier] = [{providerInstanceId, model, options}, …], agents[tier] = [nazwy] albo None bez bloku)``.

    Raises:
        ProfileError: Stare klucze `models:` / `t3:`, zapis inline, nieznany klient, tier, pole
            albo agent w dwóch tierach.
    """
    retired = re.search(rf"^({'|'.join(RETIRED_KEYS)}):", text, re.MULTILINE)
    if retired:
        raise ProfileError(
            f"Profil: `{retired.group(1)}:` nie jest już czytany — przenieś wpisy do bloku `targets:` "
            "(dokumentacja kita „Modele agentów” (https://github.com/radthenone/ai-instruction-kit-mcp/blob/dev/website/docs/konfiguracja/modele-agentow.md)), np. przez komendę kit-project-edit."
        )
    for key in ("targets", "agents"):
        if re.search(rf"^{key}:[ \t]*[^\s#]", text, re.MULTILINE):
            raise ProfileError(f"Profil: `{key}:` zapisz blokiem z wcięciami (jak w dokumentacji kita „Modele agentów”), nie w jednej linii.")
        if len(re.findall(rf"^{key}:", text, re.MULTILINE)) > 1:
            raise ProfileError(f"Profil: blok `{key}:` jest zdublowany na najwyższym poziomie — zostaw jeden.")
    lines = text.splitlines(keepends=True)
    span = _block_range(lines, "targets")
    targets = _parse_targets(lines[span[0] + 1 : span[1]]) if span else {}
    span = _block_range(lines, "agents")
    if span is None:
        return targets, None
    agents: dict[str, list[str]] = {}
    seen: dict[str, str] = {}
    entries = _entries(lines[span[0] + 1 : span[1]])
    if any(tier.startswith("-") for _, tier, _ in entries):
        raise ProfileError(
            "Profil: `agents.<tier>` to lista nazw po przecinku w jednej linii, "
            "np. `light: git-start,cleanup`."
        )
    for _, tier, value in entries:
        if tier not in TIERS:
            raise ProfileError(
                f"Profil: nieznany tier `agents.{tier}`. Dozwolone: {_ALLOWED} — "
                "przenieś jego agentów do jednego z nich."
            )
        if value[:1] in ("'", '"') and value[-1:] == value[:1]:
            # Cały zapis w cudzysłowie: zdejmij go raz i dziel po przecinkach; pozycji nie cytujemy ponownie.
            names = [n.strip() for n in _unquote(value, f"agents.{tier}").split(",") if n.strip()]
        else:
            body = value[1:-1] if value.startswith("[") and value.endswith("]") else value
            if "[" in body or "]" in body:
                raise ProfileError(f"Profil: `agents.{tier}` ma niedopasowane nawiasy `[]`.")
            names = [_unquote(n.strip(), f"agents.{tier}") for n in body.split(",") if n.strip()]
        stripped = value.strip()
        explicit_empty = stripped.startswith("[") and stripped.endswith("]") and stripped[1:-1].strip() == ""
        if not names and not explicit_empty:
            raise ProfileError(f"Profil: `agents.{tier}` jest pusty — wpisz nazwy agentów albo `[]`.")
        if "" in names:
            raise ProfileError(f"Profil: pusta nazwa agenta w `agents.{tier}`.")
        for name in names:
            if name in seen:
                raise ProfileError(
                    f"Profil: agent `{name}` jest w dwóch tierach (`agents.{seen[name]}` "
                    f"i `agents.{tier}`). Zostaw go w jednym."
                )
            seen[name] = tier
        if tier in agents:
            raise ProfileError(f"Profil: tier `agents.{tier}` jest zdublowany — zostaw jeden wpis.")
        agents[tier] = names
    return targets, agents


def _first_entries(chains: dict[str, dict[str, list[dict]]]) -> dict[str, dict[str, dict]]:
    """Łańcuchy → pierwszy wpis każdego tieru (domyślny target, kształt jak dawniej)."""
    return {client: {tier: chain[0] for tier, chain in tiers.items()} for client, tiers in chains.items()}


def parse_profile(text: str) -> tuple[dict[str, dict[str, dict]], dict[str, list[str]] | None]:
    """
    `targets:` i `agents:` z Profilu, zwalidowane; tier z listą daje pierwszy wpis (domyślny).

    Args:
        text: Treść `.ai/project.profile.yaml`.

    Returns:
        tuple: ``(targets[klient][tier] = {providerInstanceId, model, options}, agents[tier] = [nazwy] albo None bez bloku)``.

    Raises:
        ProfileError: Jak `_parse_profile_chains`.
    """
    chains, agents = _parse_profile_chains(text)
    return _first_entries(chains), agents


def parse_target_chains(text: str) -> dict[str, dict[str, list[dict]]]:
    """
    Łańcuchy zapasowe z `targets:` Profilu: cały tier, nie tylko pierwszy wpis.

    Args:
        text: Treść `.ai/project.profile.yaml`.

    Returns:
        dict: ``targets[klient][tier] = [{providerInstanceId, model, options}, …]``; pierwszy wpis to domyślny, reszta to zapas w kolejności z Profilu.

    Raises:
        ProfileError: Jak `parse_profile`.
    """
    return _parse_profile_chains(text)[0]


def sync_agents(
    text: str, template: dict[str, str], selected: set[str] | None = None
) -> tuple[str, list[str]]:
    """
    Dopasuj blok `agents:` do agentów kita. Profil wygrywa nad template.

    `selected` (#866): komendy zainstalowane według `commands:` Profilu; `None` = wszystkie. Pozostali agenci
    znikają z bloku, a po ponownym wybraniu wracają z tierem z template.

    Returns:
        tuple: ``(nowy tekst Profilu, raport zmian)``; bez zmian — tekst bez dotykania.
    """
    _, agents = parse_profile(text)
    report: list[str] = []
    synced: dict[str, list[str]] = {tier: [] for tier in TIERS}
    for tier, names in (agents or {}).items():
        for name in names:
            if name in EXTERNAL_REVIEWERS or (name in template and (selected is None or name in selected)):
                synced[tier].append(name)
            elif name in template:
                report.append(f"- agents.{tier}: {name} (nie jest instalowany: commands:, Tier albo klient)")
            else:
                report.append(f"- agents.{tier}: {name} (nie ma takiego agenta w kicie)")
    assigned = {name for names in synced.values() for name in names}
    for name in sorted(template):
        if name not in assigned and (selected is None or name in selected):
            synced[template[name]].append(name)
            report.append(f"+ agents.{template[name]}: {name}")
    if agents is not None and not report:
        return text, []

    eol = "\r\n" if "\r\n" in text else "\n"
    block = [f"agents:{eol}"] + [f"  {tier}: {','.join(names)}{eol}" for tier, names in synced.items() if names]
    lines = text.splitlines(keepends=True)
    span = _block_range(lines, "agents")
    if span:
        lines[span[0] : span[1]] = block
        return "".join(lines), report
    if text and not text.endswith("\n"):
        text += eol
    return text + (eol if text.strip() else "") + "".join(block), report


def resolve_target(entry: dict, targets: dict[str, dict[str, dict]]) -> dict:
    """
    Wpis `target` (council) → obiekt `{providerInstanceId, model, options}`.

    Args:
        entry: Ref ``{"target": "<klient>.<tier>"}`` z opcjonalnym ``model`` / ``options``
            albo pełny wpis z ``providerInstanceId``.
        targets: Wynik `parse_profile` (klucz `targets`).

    Returns:
        dict: Kopia obiektu target z nadpisaniem ``model`` / ``options`` z wpisu.

    Raises:
        ProfileError: Nieznany ref albo wpis bez ``target`` i bez ``providerInstanceId``.
    """
    if "target" in entry:
        ref = entry["target"]
        client, _, tier = ref.partition(".")
        tiers = targets.get(client, {})
        base = tiers.get(effective_tier(tiers, tier))
        if base is None:
            raise ProfileError(f"Profil: nieznany ref `target: {ref}` — brak `targets.{client}.{tier}`.")
        resolved = copy.deepcopy(base)
        if "model" in entry:
            resolved["model"] = entry["model"]
        if "options" in entry:
            resolved["options"] = copy.deepcopy(entry["options"])
        return resolved
    if "providerInstanceId" in entry:
        return {
            "providerInstanceId": entry["providerInstanceId"],
            "model": entry.get("model"),
            "options": copy.deepcopy(entry.get("options", [])),
        }
    raise ProfileError("Profil: wpis bez `target` i bez `providerInstanceId`.")


def resolve_chain(entry: dict, chains: dict[str, dict[str, list[dict]]]) -> list[dict]:
    """
    Wpis `target` → łańcuch kolejnych prób: jawny `model` (i `options`) na początku, potem wpisy tieru.

    Args:
        entry: Ref jak w `resolve_target`.
        chains: Wynik `parse_target_chains` (klucz `targets`).

    Returns:
        list[dict]: Kolejne obiekty `{providerInstanceId, model, options}`; pierwszy to domyślny albo nadpisany.

    Raises:
        ProfileError: Jak w `resolve_target`.
    """
    head = resolve_target(entry, _first_entries(chains))
    if "target" not in entry:
        return [head]
    client, _, tier = entry["target"].partition(".")
    tail = copy.deepcopy(chains[client][effective_tier(chains[client], tier)])
    if "model" not in entry and "options" not in entry:
        return tail
    pair = (head["providerInstanceId"], head["model"])
    return [head] + [item for item in tail if (item["providerInstanceId"], item["model"]) != pair]


def apply_models(client: str, profile_text: str, dest_dir: Path) -> None:
    """Dopisz `model:` (Claude też `effort:`) agentom, których tier ma wpis w `targets:` (ADR-0018)."""
    if client not in ("claude", "opencode"):
        return  # Codex i Antigravity nie mają plików agentów.
    targets, agents = parse_profile(profile_text)
    mapping = targets.get(client, {})
    for tier, names in (agents or {}).items():
        entry = mapping.get(effective_tier(mapping, tier))
        if not entry:
            continue
        option = {opt["id"]: opt["value"] for opt in entry["options"]}
        extra = []
        if entry["model"]:
            suffix = f"#{option['variant']}" if client == "opencode" and "variant" in option else ""
            extra.append(f"model: {entry['model']}{suffix}\n")
        if client == "claude" and "effort" in option:
            extra.append(f"effort: {option['effort']}\n")
        if not extra:
            continue
        for name in names:
            path = dest_dir / f"{name}.md"
            skill = dest_dir / "skills" / name / "SKILL.md"
            if not path.is_file():
                path = skill
            if not path.is_file():
                continue
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            end = find_frontmatter_end(lines)
            if path == skill and "context: fork\n" not in lines[:end]:
                continue  # Skill bez forka działa w sesji głównej: `model:` przepisałby cache wątku.
            lines[end:end] = extra
            path.write_text("".join(lines), encoding="utf-8", newline="\n")


def main(argv: list[str]) -> int:
    try:
        if len(argv) in (4, 5) and argv[1] == "sync":
            profile, agents_dir = Path(argv[2]), Path(argv[3])
            text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
            synced, report = sync_agents(
                text, template_tiers(agents_dir), set(argv[4].split()) if len(argv) == 5 else None
            )
            if synced != text:
                profile.write_text(synced, encoding="utf-8", newline="\n")
            for line in report:
                print(f"  {line}")
            return 0
        if len(argv) == 5 and argv[1] == "apply":
            profile = Path(argv[3])
            text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
            apply_models(argv[2], text, Path(argv[4]))
            return 0
    except ProfileError as exc:
        print(f"{exc} (plik: .ai/project.profile.yaml)", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
