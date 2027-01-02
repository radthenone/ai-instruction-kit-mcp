"""Ładowanie manifest.yaml i metadanych modułów."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ModuleInfo:
    """Metadane pojedynczego modułu instrukcji."""

    module_id: str
    path: Path
    title: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class VariantRule:
    """Reguła wariantu/substytucji: moduł bazowy + dozwolone wartości."""

    base: str
    default: str
    values: dict[str, str]

    def module_for(self, value: str | None) -> str:
        """
        Moduł dla wartości Decyzji, z fallbackiem na domyślną.

        Pusta reguła (Kit Root ze starym manifestem, bez sekcji ``mappings``) zwraca
        moduł bazowy — Substytucja i Wariant stają się wtedy tożsamością zamiast
        wywracać serwer.

        Args:
            value: Wartość z profilu (dowolny case) albo ``None``.

        Returns:
            str: ID modułu wariantu albo moduł bazowy, gdy reguła jest pusta.
        """
        key = value.strip().lower() if isinstance(value, str) else ""
        return self.values.get(key) or self.values.get(self.default) or self.base

    def normalize(self, value: str | None) -> str:
        """
        Znormalizuj wartość Decyzji do jednej z dozwolonych.

        Args:
            value: Wartość z profilu, CLI albo env.

        Returns:
            str: Rozpoznana wartość albo ``default``.
        """
        key = value.strip().lower() if isinstance(value, str) else ""
        return key if key in self.values else self.default

    def knows(self, value: str | None) -> bool:
        """
        Czy reguła zna tę wartość?

        Args:
            value: Wartość z profilu.

        Returns:
            bool: ``True`` gdy wartość jest na liście dozwolonych.
        """
        key = value.strip().lower() if isinstance(value, str) else ""
        return key in self.values


_EMPTY_RULE = VariantRule(base="", default="", values={})


@dataclass(frozen=True)
class BundleRule:
    """Selektor zawartości bundle'a: Tiery + tagi modułów (``*`` = wszystko)."""

    tiers: tuple[str, ...]
    tags: tuple[str, ...]
    exclude_tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Mappings:
    """
    Reguły przekładu Profilu na Module ID (ADR-0001).

    Jedyne źródło wiedzy o tym, jakie technologie Kit zna — `resolver` ich nie duplikuje.
    """

    stacks: dict[str, list[str]]
    tiers: dict[str, dict[str, list[str]]]
    capabilities: dict[str, str]
    domains: dict[str, str]
    patterns: dict[str, str]
    slots: dict[str, dict[str, str]]
    variants: dict[str, VariantRule]
    substitutions: dict[str, VariantRule]
    languages: VariantRule
    module_aliases: dict[str, str]
    name_aliases: dict[str, str]

    def rule(self, slot: str) -> VariantRule:
        """
        Reguła Wariantu albo Substytucji dla Slotu.

        Args:
            slot: Nazwa Slotu (np. ``auth``, ``codegen``).

        Returns:
            VariantRule: Reguła; pusta, gdy manifest jej nie zna.
        """
        return self.variants.get(slot) or self.substitutions.get(slot) or _EMPTY_RULE

    def all_module_ids(self) -> set[str]:
        """
        Wszystkie Module ID występujące po prawej stronie mapowań.

        Returns:
            set[str]: ID do sprawdzenia względem rejestru modułów.
        """
        found: set[str] = set()
        for modules in self.stacks.values():
            found.update(modules)
        for tier_values in self.tiers.values():
            for modules in tier_values.values():
                found.update(modules)
        for simple in (self.capabilities, self.domains, self.patterns):
            found.update(simple.values())
        for slot in self.slots.values():
            found.update(slot.values())
        for rule in (*self.variants.values(), *self.substitutions.values(), self.languages):
            found.add(rule.base)
            found.update(rule.values.values())
        found.update(self.module_aliases.values())
        found.discard("")
        return found

    def canonical_module_id(self, module_id: str) -> str:
        """
        Rozwiń Alias Module ID do postaci kanonicznej.

        Args:
            module_id: Surowe ID z profilu albo bundle'a.

        Returns:
            str: Kanoniczne ID (bez zmian, gdy nie jest Aliasem).
        """
        return self.module_aliases.get(module_id, module_id)

    def canonical_name(self, name: str) -> str:
        """
        Rozwiń Alias nazwy sekcji profilu (Capability / Domain / Pattern).

        Args:
            name: Nazwa z profilu.

        Returns:
            str: Kanoniczna nazwa (bez zmian, gdy nie jest Aliasem).
        """
        return self.name_aliases.get(name, name)


NOT_NONE = "!none"

# Klucz Profilu → wartość; listy (np. ``domains``) jako krotka.
ProfileValues = Mapping[str, str | tuple[str, ...]]


@dataclass(frozen=True)
class Condition:
    """Warunek na Profilu: ``all`` — każdy klucz pasuje, ``any`` — choć jeden."""

    all: dict[str, tuple[str, ...]] = field(default_factory=dict)
    any: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def holds(self, values: ProfileValues) -> bool:
        """
        Czy warunek jest spełniony dla wartości Profilu.

        Args:
            values: Klucz Profilu → wartość (Tiery znormalizowane, brak = ``none``);
                lista pasuje, gdy pasuje choć jeden jej element.

        Returns:
            bool: ``True`` gdy pasują wszystkie ``all`` i choć jedno ``any``.
        """

        def matches(key: str, allowed: tuple[str, ...]) -> bool:
            value = values.get(key, "none")
            items = (value,) if isinstance(value, str) else value
            return any(
                item in allowed or (NOT_NONE in allowed and item != "none") for item in items
            )

        if not all(matches(key, allowed) for key, allowed in self.all.items()):
            return False
        return not self.any or any(matches(key, allowed) for key, allowed in self.any.items())


@dataclass(frozen=True)
class Signal:
    """Sygnał wykrywania: plik pasujący do ``glob`` (i ``pattern`` w treści) → ``value``."""

    glob: str
    value: str
    pattern: str | None = None


@dataclass(frozen=True)
class OptionsFrom:
    """Źródło dynamicznych opcji pytania (np. katalog dostawców gamedev)."""

    catalog: str
    kind: str | None = None
    produces_any: tuple[str, ...] = ()


@dataclass(frozen=True)
class Question:
    """Pytanie o projekt z katalogu manifestu."""

    question_id: str
    question: str
    sets: str
    options: tuple[str, ...]
    default: str
    defaults: tuple[tuple[Condition, str], ...]
    when: Condition
    detect: tuple[Signal, ...]
    on_yes: dict[str, tuple[str, ...]]
    multi: bool = False
    options_from: OptionsFrom | None = None

    def override_for(self, values: ProfileValues) -> str | None:
        """Pierwsza pasująca wartość z ``defaults`` albo ``None``."""
        return next((value for cond, value in self.defaults if cond.holds(values)), None)

    def default_for(self, values: ProfileValues) -> str:
        """Domyślna odpowiedź dla Profilu — pierwsza pasująca z ``defaults``, inaczej ``default``."""
        override = self.override_for(values)
        return self.default if override is None else override


@dataclass(frozen=True)
class LayoutHint:
    """Podpowiedź układu katalogów (moduł spoza Bundli) albo ostrzeżenie dla kombinacji Tierów."""

    when: Condition
    module: str | None = None
    warning: str | None = None


CMD_PLACEHOLDER = "@KIT_CMD_PREFIX@"
NAME_PLACEHOLDER = "@KIT_NAME_PREFIX@"


@dataclass(frozen=True)
class CommandPrefix:
    """Forma wywołania komend jednego celu (#525): znak, przestrzeń w treści i w `name:`."""

    sigil: str
    namespace: str
    name_prefix: str

    def resolve(self, text: str) -> str:
        """
        Podstaw placeholdery prefiksu w tekście.

        Args:
            text: Treść zawierająca placeholdery @KIT_CMD_PREFIX@ i @KIT_NAME_PREFIX@.

        Returns:
            str: Treść z rozwiniętymi prefiksami.
        """
        return text.replace(CMD_PLACEHOLDER, self.sigil + self.namespace).replace(
            NAME_PLACEHOLDER, self.name_prefix
        )


@dataclass(frozen=True)
class Manifest:
    """Zmanifestowana kolekcja modułów, domyślnych bundle'i i mapowań."""

    kit_root: Path
    modules: dict[str, ModuleInfo]
    bundles: dict[str, BundleRule]
    mappings: Mappings
    questions: dict[str, Question] = field(default_factory=dict)
    layouts: tuple[LayoutHint, ...] = ()
    command_prefixes: dict[str, CommandPrefix] = field(default_factory=dict)
    command_groups: dict[str, tuple[str, ...]] = field(default_factory=dict)
    domain_skills: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def command_prefix(self, target: str) -> CommandPrefix:
        """
        Zwróć prefiks komend celu z sekcji ``command_prefixes`` w manifest.yaml.

        Args:
            target: Nazwa celu (klient albo ``shared``).

        Returns:
            CommandPrefix: Trzy pola celu.

        Raises:
            ValueError: Gdy cel nie jest zadeklarowany w manifeście.
        """
        try:
            return self.command_prefixes[target]
        except KeyError:
            raise ValueError(f"Brak command_prefixes dla celu: {target}") from None

    def resolve_text(self, text: str, target: str = "shared") -> str:
        """
        Podstaw placeholdery dla danego celu (domyślnie shared).

        Args:
            text: Treść z placeholderami.
            target: Nazwa celu w command_prefixes.

        Returns:
            str: Rozwinięty tekst.
        """
        prefix = self.command_prefixes.get(target)
        if prefix is not None:
            return prefix.resolve(text)
        return text.replace(CMD_PLACEHOLDER, "/").replace(NAME_PLACEHOLDER, "")


def find_kit_root(start: Path | None = None) -> Path:
    """
    Znajdź katalog root instruction-kit (zawiera manifest.yaml).

    Args:
        start: Punkt startowy wyszukiwania; domyślnie katalog pakietu guides.

    Returns:
        Path: Absolutna ścieżka do root repozytorium instruction-kit.

    Raises:
        FileNotFoundError: Gdy manifest.yaml nie zostanie znaleziony.
    """
    env_root = os.environ.get("GUIDES_KIT_ROOT")
    if env_root:
        return Path(env_root).resolve()

    # Zainstalowany pakiet (uvx --from git+...)
    pkg_data = Path(__file__).resolve().parent / "_data"
    if (pkg_data / "manifest.yaml").is_file():
        return pkg_data

    current = (start or Path(__file__).resolve()).resolve()
    if current.is_file():
        current = current.parent

    for candidate in [current, *current.parents]:
        manifest_path = candidate / "manifest.yaml"
        if manifest_path.is_file():
            return candidate

    raise FileNotFoundError(
        "Nie znaleziono manifest.yaml — ustaw GUIDES_KIT_ROOT lub użyj uvx z repozytorium git."
    )


def load_manifest(kit_root: Path | None = None) -> Manifest:
    """
    Wczytaj manifest.yaml z instruction-kit.

    Args:
        kit_root: Opcjonalny root kit; gdy brak — wykrywany automatycznie.

    Returns:
        Manifest: Sparsowany manifest z modułami i bundle'ami.
    """
    root = kit_root or find_kit_root()
    manifest_path = root / "manifest.yaml"
    raw: dict[str, Any] = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))

    modules: dict[str, ModuleInfo] = {}
    for module_id, meta in raw.get("modules", {}).items():
        rel_path = meta["path"]
        modules[module_id] = ModuleInfo(
            module_id=module_id,
            path=root / rel_path,
            title=meta.get("title", module_id),
            tags=tuple(meta.get("tags", [])),
        )

    bundles: dict[str, BundleRule] = {}
    for name, rule in raw.get("bundles", {}).items():
        rule = rule or {}
        bundles[str(name)] = BundleRule(
            tiers=tuple(str(t) for t in rule.get("tiers", [])),
            tags=tuple(str(t) for t in rule.get("tags", [])),
            exclude_tags=tuple(str(t) for t in rule.get("exclude_tags", [])),
        )
    if not bundles:
        bundles = {
            name: BundleRule(tiers=(), tags=())
            for name in (
                "backend", "frontend", "architecture", "infra", "devops", "payments", "full",
            )
        }

    mappings = _load_mappings(raw.get("mappings", {}))
    return Manifest(
        kit_root=root,
        modules=modules,
        bundles=bundles,
        mappings=mappings,
        questions={
            str(qid): _question(str(qid), meta or {}, mappings)
            for qid, meta in (raw.get("questions") or {}).items()
        },
        layouts=tuple(
            LayoutHint(
                when=_condition(entry.get("when")),
                module=entry.get("module"),
                warning=entry.get("warning"),
            )
            for entry in raw.get("layouts") or []
        ),
        command_prefixes=_load_command_prefixes(raw.get("command_prefixes") or {}),
        command_groups={
            str(name): tuple(map(str, members or ()))
            for name, members in (raw.get("command_groups") or {}).items()
        },
        domain_skills={
            str(name): tuple(map(str, members or ()))
            for name, members in (raw.get("domain_skills") or {}).items()
        },
    )


def _load_command_prefixes(raw: dict[str, Any]) -> dict[str, CommandPrefix]:
    """
    Wczytaj sekcję ``command_prefixes`` (#525) i sprawdź znak wywołania.

    Args:
        raw: Surowa sekcja ``command_prefixes`` z YAML.

    Returns:
        dict[str, CommandPrefix]: Prefiks per cel.

    Raises:
        ValueError: Gdy sigil nie jest ``/`` ani ``$``.
    """
    prefixes: dict[str, CommandPrefix] = {}
    for target, meta in raw.items():
        meta = meta or {}
        sigil = str(meta.get("sigil", ""))
        if sigil not in ("/", "$"):
            raise ValueError(f"command_prefixes.{target}.sigil: dozwolone / albo $, jest {sigil!r}")
        prefixes[str(target)] = CommandPrefix(
            sigil=sigil,
            namespace=str(meta.get("namespace") or ""),
            name_prefix=str(meta.get("name_prefix") or ""),
        )
    return prefixes


def _condition(raw: dict[str, Any] | None) -> Condition:
    """Warunek ``when:`` z YAML (``all`` / ``any``: klucz → lista wartości)."""
    raw = raw or {}

    def section(name: str) -> dict[str, tuple[str, ...]]:
        return {
            str(key): tuple(str(v) for v in (values if isinstance(values, list) else [values]))
            for key, values in (raw.get(name) or {}).items()
        }

    return Condition(all=section("all"), any=section("any"))


def _question(question_id: str, raw: dict[str, Any], mappings: Mappings) -> Question:
    """
    Pytanie z sekcji ``questions``.

    Pytanie o Tier bez ``options:`` dostaje Stacki z ``mappings.tiers`` + ``none`` —
    nowy Stack w manifeście od razu jest opcją, bez drugiej listy.
    """
    sets = str(raw.get("sets", ""))
    options = [str(o) for o in raw.get("options") or []]
    if not options and sets in mappings.tiers:
        options = ["none", *mappings.tiers[sets]]
    raw_options_from = raw.get("options_from")
    options_from: OptionsFrom | None = None
    if isinstance(raw_options_from, Mapping) and raw_options_from.get("catalog"):
        produces_raw = raw_options_from.get("produces_any") or ()
        options_from = OptionsFrom(
            catalog=str(raw_options_from["catalog"]),
            kind=str(raw_options_from["kind"]) if raw_options_from.get("kind") else None,
            produces_any=tuple(str(p) for p in produces_raw),
        )
    return Question(
        question_id=question_id,
        question=str(raw.get("question", question_id)),
        sets=sets,
        options=tuple(options),
        default=str(raw.get("default", "")),
        defaults=tuple(
            (_condition(entry.get("when")), str(entry.get("value", "")))
            for entry in raw.get("defaults") or []
        ),
        when=_condition(raw.get("when")),
        detect=tuple(
            Signal(
                glob=str(entry["glob"]),
                value=str(entry.get("value", "")),
                pattern=str(entry["pattern"]) if entry.get("pattern") else None,
            )
            for entry in raw.get("detect") or []
        ),
        on_yes={
            str(key): tuple(str(v) for v in values)
            for key, values in (raw.get("on_yes") or {}).items()
        },
        multi=raw.get("multi") is True,
        options_from=options_from,
    )


def _variant_rule(raw: dict[str, Any]) -> VariantRule:
    """
    Zbuduj ``VariantRule`` z sekcji manifestu.

    Args:
        raw: Fragment YAML z kluczami ``base`` / ``default`` / ``values``.

    Returns:
        VariantRule: Reguła wariantu albo substytucji.
    """
    values = {str(key): str(value) for key, value in raw.get("values", {}).items()}
    default = str(raw.get("default", ""))
    if default not in values:
        default = next(iter(values), "")
    return VariantRule(base=str(raw.get("base", "")), default=default, values=values)


def _load_mappings(raw: dict[str, Any]) -> Mappings:
    """
    Wczytaj sekcję ``mappings`` manifestu.

    Args:
        raw: Zawartość klucza ``mappings`` (pusty dict gdy brak).

    Returns:
        Mappings: Reguły przekładu Profilu na Module ID.
    """
    return Mappings(
        stacks={
            str(name): [str(mid) for mid in modules]
            for name, modules in raw.get("stacks", {}).items()
        },
        tiers={
            str(tier): {
                str(stack): [str(mid) for mid in (modules or [])]
                for stack, modules in (values or {}).items()
            }
            for tier, values in raw.get("tiers", {}).items()
        },
        capabilities={str(k): str(v) for k, v in raw.get("capabilities", {}).items()},
        domains={str(k): str(v) for k, v in raw.get("domains", {}).items()},
        patterns={str(k): str(v) for k, v in raw.get("patterns", {}).items()},
        slots={
            str(slot): {str(value): str(mid) for value, mid in values.items()}
            for slot, values in raw.get("slots", {}).items()
        },
        variants={
            str(name): _variant_rule(rule) for name, rule in raw.get("variants", {}).items()
        },
        substitutions={
            str(name): _variant_rule(rule) for name, rule in raw.get("substitutions", {}).items()
        },
        languages=_variant_rule(raw.get("languages", {})),
        module_aliases={
            str(k): str(v) for k, v in raw.get("aliases", {}).get("modules", {}).items()
        },
        name_aliases={
            str(k): str(v) for k, v in raw.get("aliases", {}).get("names", {}).items()
        },
    )
