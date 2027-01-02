"""Katalog dostawców gamedev oraz parsowanie/walidacja sekcji ``game:`` w Profilu (#920).

Jedno źródło danych (``catalog/gamedev-providers.yaml``) ładowane bez twardych list
dostawców w Pythonie (ADR-0001). Id lokalnie uruchamialnych silników i edytorów
(``godot``, ``unity``, ``blender``) mają źródło kodu w :data:`guides.tools.KNOWN_TOOLS`
(tam żyją też ``env_var``, binarki i regexy detekcji issue), a test spójności gwarantuje,
że katalog je zawiera — ``tools:`` deklaruje *gdzie* uruchamiać program, a ``game:`` *co*
projekt wybrał.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from guides.tools import KNOWN_TOOLS

CATALOG_REL_PATH = Path("catalog") / "gamedev-providers.yaml"

PROVIDER_KINDS: tuple[str, ...] = ("engine", "library", "generator", "editor")
PROVIDER_PRODUCES: tuple[str, ...] = ("model", "sprite", "texture", "audio", "animation")
GAME_DIMENSIONS: tuple[str, ...] = ("2d", "2.5d", "3d")
PROVIDER_COSTS: tuple[str, ...] = ("free", "freemium", "paid")
ACCESS_TYPES: tuple[str, ...] = ("local", "mcp", "api", "skill", "browser")
RIGHTS_AFTER_CANCEL: tuple[str, ...] = ("retained", "lost", "unverified", "n/a")
GAME_KEYS: tuple[str, ...] = ("dimension", "engine", "editors", "assets", "generators")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Oczekiwany `kind` dostawcy dla każdego listowego/pojedynczego pola sekcji `game:`.
_FIELD_KIND: dict[str, str] = {
    "engine": "engine",
    "editors": "editor",
    "assets": "library",
    "generators": "generator",
}


@dataclass(frozen=True)
class AccessMethod:
    """Metoda dostępu do dostawcy (local, mcp, api, skill, browser)."""

    type: str
    env: str | None = None
    url: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class ProviderPlan:
    """Jeden plan cenowy dostawcy z licencją wyniku i datą sprawdzenia."""

    name: str
    paid: bool
    license: str
    commercial: bool
    public_repo: bool
    rights_after_cancel: str
    terms_url: str
    checked_at: str
    notes: str | None = None


@dataclass(frozen=True)
class GamedevProvider:
    """Wpis pojedynczego dostawcy w katalogu gamedev."""

    id: str
    name: str
    kind: str
    produces: tuple[str, ...]
    dimensions: tuple[str, ...]
    cost: str
    free_alternative: str | None
    free_alternative_note: str | None
    runtime: bool
    access: tuple[AccessMethod, ...]
    plans: tuple[ProviderPlan, ...]
    notes: str | None = None

    @property
    def needs_free_alternative_warning(self) -> bool:
        """Czy dostawca jest płatny/freemium i nie ma darmowego zamiennika."""
        return self.cost in ("paid", "freemium") and self.free_alternative is None


@dataclass(frozen=True)
class GamedevCatalog:
    """Załadowany katalog dostawców gamedev."""

    path: Path
    providers: dict[str, GamedevProvider] = field(default_factory=dict)

    def filter(
        self,
        *,
        kind: str | None = None,
        produces_any: Sequence[str] = (),
        dimension: str | None = None,
    ) -> list[GamedevProvider]:
        """Zwróć dostawców pasujących do kryteriów w kolejności z katalogu.

        Wpisy z pustym ``dimensions`` (np. audio) pasują do każdego wymiaru.
        """
        wanted_produces = set(produces_any)
        result: list[GamedevProvider] = []
        for provider in self.providers.values():
            if kind is not None and provider.kind != kind:
                continue
            if wanted_produces and not (wanted_produces & set(provider.produces)):
                continue
            if dimension and dimension in GAME_DIMENSIONS and provider.dimensions:
                if dimension not in provider.dimensions:
                    continue
            result.append(provider)
        return result


@dataclass(frozen=True)
class GameConfig:
    """Sparsowana sekcja ``game:`` z Profilu."""

    dimension: str | None = None
    engine: str | None = None
    editors: tuple[str, ...] = ()
    assets: tuple[str, ...] = ()
    generators: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedGame:
    """Wynik parsowania i walidacji sekcji ``game:`` Profilu."""

    game: GameConfig | None
    warnings: tuple[str, ...] = ()


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_access(raw_list: Any, provider_id: str) -> tuple[AccessMethod, ...]:
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError(f"katalog[{provider_id}].access: oczekiwano niepustej listy")
    methods: list[AccessMethod] = []
    for idx, entry in enumerate(raw_list):
        if not isinstance(entry, Mapping):
            raise ValueError(f"katalog[{provider_id}].access[{idx}]: oczekiwano mapy")
        access_type = str(entry.get("type", "")).strip()
        if access_type not in ACCESS_TYPES:
            raise ValueError(
                f"katalog[{provider_id}].access[{idx}].type: nieznana wartość {access_type!r} "
                f"(dozwolone: {', '.join(ACCESS_TYPES)})"
            )
        methods.append(
            AccessMethod(
                type=access_type,
                env=_opt_str(entry.get("env")),
                url=_opt_str(entry.get("url")),
                note=_opt_str(entry.get("note")),
            )
        )
    return tuple(methods)


def _parse_plans(raw_list: Any, provider_id: str) -> tuple[ProviderPlan, ...]:
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError(f"katalog[{provider_id}].plans: oczekiwano niepustej listy")
    plans: list[ProviderPlan] = []
    for idx, entry in enumerate(raw_list):
        if not isinstance(entry, Mapping):
            raise ValueError(f"katalog[{provider_id}].plans[{idx}]: oczekiwano mapy")
        name = _opt_str(entry.get("name"))
        if not name:
            raise ValueError(f"katalog[{provider_id}].plans[{idx}].name: wymagane")
        paid = entry.get("paid")
        if not isinstance(paid, bool):
            raise ValueError(f"katalog[{provider_id}].plans[{name}].paid: oczekiwano bool")
        license_text = _opt_str(entry.get("license"))
        if not license_text:
            raise ValueError(f"katalog[{provider_id}].plans[{name}].license: wymagane")
        commercial = entry.get("commercial")
        if not isinstance(commercial, bool):
            raise ValueError(f"katalog[{provider_id}].plans[{name}].commercial: oczekiwano bool")
        public_repo = entry.get("public_repo")
        if not isinstance(public_repo, bool):
            raise ValueError(f"katalog[{provider_id}].plans[{name}].public_repo: oczekiwano bool")
        rights = str(entry.get("rights_after_cancel", "")).strip()
        if rights not in RIGHTS_AFTER_CANCEL:
            raise ValueError(
                f"katalog[{provider_id}].plans[{name}].rights_after_cancel: "
                f"nieznana wartość {rights!r} (dozwolone: {', '.join(RIGHTS_AFTER_CANCEL)})"
            )
        terms_url = _opt_str(entry.get("terms_url"))
        if not terms_url or not terms_url.startswith(("https://", "http://")):
            raise ValueError(
                f"katalog[{provider_id}].plans[{name}].terms_url: wymagany poprawny URL"
            )
        checked_at = str(entry.get("checked_at", "")).strip()
        if not _DATE_RE.match(checked_at):
            raise ValueError(
                f"katalog[{provider_id}].plans[{name}].checked_at: "
                f"wymagana data YYYY-MM-DD, jest {checked_at!r}"
            )
        plans.append(
            ProviderPlan(
                name=name,
                paid=paid,
                license=license_text,
                commercial=commercial,
                public_repo=public_repo,
                rights_after_cancel=rights,
                terms_url=terms_url,
                checked_at=checked_at,
                notes=_opt_str(entry.get("notes")),
            )
        )
    return tuple(plans)


def _str_tuple(raw: Any, label: str, allowed: tuple[str, ...]) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"{label}: oczekiwano listy")
    items: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text not in allowed:
            raise ValueError(f"{label}: nieznana wartość {text!r} (dozwolone: {', '.join(allowed)})")
        items.append(text)
    return tuple(items)


def load_gamedev_catalog(kit_root: Path, *, catalog_path: Path | None = None) -> GamedevCatalog:
    """Wczytaj i zwaliduj katalog dostawców gamedev z pliku YAML.

    Args:
        kit_root: Katalog główny kita (zawiera ``catalog/gamedev-providers.yaml``).
        catalog_path: Opcjonalna bezpośrednia ścieżka do pliku katalogu (np. w testach).

    Returns:
        GamedevCatalog: Zwalidowany katalog dostawców.

    Raises:
        FileNotFoundError: Gdy plik katalogu nie istnieje.
        ValueError: Gdy struktura lub reguły katalogu są niepoprawne.
    """
    path = catalog_path if catalog_path is not None else kit_root / CATALOG_REL_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Brak katalogu dostawców gamedev: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"katalog: błąd składni YAML w {path}: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ValueError(f"katalog: oczekiwano mapy najwyższego poziomu w {path}")
    raw_providers = raw.get("providers")
    if not isinstance(raw_providers, list):
        raise ValueError(f"katalog.providers: oczekiwano listy w {path}")

    providers: dict[str, GamedevProvider] = {}
    for idx, entry in enumerate(raw_providers):
        if not isinstance(entry, Mapping):
            raise ValueError(f"katalog.providers[{idx}]: oczekiwano mapy")
        pid = _opt_str(entry.get("id"))
        if not pid:
            raise ValueError(f"katalog.providers[{idx}].id: wymagane")
        if pid in providers:
            raise ValueError(f"katalog.providers: duplikat id {pid!r}")
        name = _opt_str(entry.get("name")) or pid
        kind = str(entry.get("kind", "")).strip()
        if kind not in PROVIDER_KINDS:
            raise ValueError(
                f"katalog[{pid}].kind: nieznana wartość {kind!r} "
                f"(dozwolone: {', '.join(PROVIDER_KINDS)})"
            )
        produces = _str_tuple(entry.get("produces"), f"katalog[{pid}].produces", PROVIDER_PRODUCES)
        dimensions = _str_tuple(
            entry.get("dimensions"), f"katalog[{pid}].dimensions", GAME_DIMENSIONS
        )
        cost = str(entry.get("cost", "")).strip()
        if cost not in PROVIDER_COSTS:
            raise ValueError(
                f"katalog[{pid}].cost: nieznana wartość {cost!r} "
                f"(dozwolone: {', '.join(PROVIDER_COSTS)})"
            )
        runtime = entry.get("runtime", False)
        if not isinstance(runtime, bool):
            raise ValueError(f"katalog[{pid}].runtime: oczekiwano bool")

        has_free_alt_key = "free_alternative" in entry
        free_alt = _opt_str(entry.get("free_alternative"))
        free_alt_note = _opt_str(entry.get("free_alternative_note"))
        if cost in ("paid", "freemium"):
            if not has_free_alt_key:
                raise ValueError(
                    f"katalog[{pid}]: wpis {cost} musi deklarować free_alternative "
                    "(id darmowego zamiennika albo jawne null)"
                )
            if free_alt is None and not free_alt_note:
                raise ValueError(
                    f"katalog[{pid}]: jawny brak free_alternative (null) wymaga "
                    "pola free_alternative_note"
                )

        providers[pid] = GamedevProvider(
            id=pid,
            name=name,
            kind=kind,
            produces=produces,
            dimensions=dimensions,
            cost=cost,
            free_alternative=free_alt,
            free_alternative_note=free_alt_note,
            runtime=runtime,
            access=_parse_access(entry.get("access"), pid),
            plans=_parse_plans(entry.get("plans"), pid),
            notes=_opt_str(entry.get("notes")),
        )

    for pid, provider in providers.items():
        alt = provider.free_alternative
        if alt is None:
            continue
        target = providers.get(alt)
        if target is None:
            raise ValueError(
                f"katalog[{pid}].free_alternative: nieznany dostawca {alt!r}"
            )
        if target.cost != "free":
            raise ValueError(
                f"katalog[{pid}].free_alternative: zamiennik {alt!r} musi mieć cost: free "
                f"(ma {target.cost!r})"
            )

    return GamedevCatalog(path=path, providers=providers)


def tool_ids_missing_from_catalog(catalog: GamedevCatalog) -> tuple[str, ...]:
    """Zwróć id z :data:`guides.tools.KNOWN_TOOLS`, których brak jako silnik/edytor w katalogu."""
    missing: list[str] = []
    for tool_id in KNOWN_TOOLS:
        entry = catalog.providers.get(tool_id)
        if entry is None or entry.kind not in ("engine", "editor"):
            missing.append(tool_id)
    return tuple(missing)


def _known_ids_label(catalog: GamedevCatalog, kind: str) -> str:
    return ", ".join(p.id for p in catalog.filter(kind=kind))


def _check_provider_choice(
    catalog: GamedevCatalog,
    field_name: str,
    item_id: str,
    warnings: list[str],
    *,
    dimension: str | None = None,
) -> None:
    expected_kind = _FIELD_KIND[field_name]
    provider = catalog.providers.get(item_id)
    if provider is None:
        warnings.append(
            f"game.{field_name}: nieznane id {item_id!r} "
            f"(znane dla {expected_kind}: {_known_ids_label(catalog, expected_kind)})"
        )
        return
    if provider.kind != expected_kind:
        warnings.append(
            f"game.{field_name}: {item_id!r} ma typ {provider.kind!r}, "
            f"oczekiwano {expected_kind!r}"
        )
        return
    if dimension and provider.dimensions and dimension not in provider.dimensions:
        warnings.append(
            f"game.{field_name}: {item_id!r} nie wspiera wymiaru {dimension!r} "
            f"(obsługiwane: {', '.join(provider.dimensions)})"
        )
    if provider.needs_free_alternative_warning:
        detail = f" — {provider.free_alternative_note}" if provider.free_alternative_note else ""
        warnings.append(
            f"game.{field_name}: {item_id!r} ({provider.cost}) nie ma darmowego zamiennika{detail}"
        )


def parse_game(
    profile_data: Mapping[str, Any] | None,
    catalog: GamedevCatalog,
) -> ParsedGame:
    """Sparsuj i zwaliduj sekcję ``game:`` z Profilu względem katalogu dostawców.

    Profil bez klucza ``game:`` zwraca ``ParsedGame(game=None, warnings=())`` —
    nie zmienia zachowania projektów niebędących grami.

    Args:
        profile_data: Sparsowana mapa Profilu YAML (albo ``None``).
        catalog: Załadowany katalog dostawców gamedev.

    Returns:
        ParsedGame: Sparsowana konfiguracja gry i lista ostrzeżeń.
    """
    if not isinstance(profile_data, Mapping) or "game" not in profile_data:
        return ParsedGame(game=None)
    raw_game = profile_data.get("game")
    if raw_game is None:
        return ParsedGame(game=None)
    if not isinstance(raw_game, Mapping):
        return ParsedGame(
            game=None,
            warnings=("game: oczekiwano mapy z kluczami dimension, engine, editors, assets, generators",),
        )

    warnings: list[str] = []
    for key in raw_game:
        if key not in GAME_KEYS:
            warnings.append(
                f"game.{key}: nieznane pole (dozwolone: {', '.join(GAME_KEYS)})"
            )

    dimension: str | None = None
    raw_dim = raw_game.get("dimension")
    if raw_dim is not None:
        if not isinstance(raw_dim, str) or raw_dim.strip().lower() not in GAME_DIMENSIONS:
            warnings.append(
                f"game.dimension: nieznany wymiar {raw_dim!r} "
                f"(dozwolone: {', '.join(GAME_DIMENSIONS)})"
            )
        else:
            dimension = raw_dim.strip().lower()

    engine: str | None = None
    raw_engine = raw_game.get("engine")
    if raw_engine is not None:
        if not isinstance(raw_engine, str) or not raw_engine.strip():
            warnings.append(f"game.engine: oczekiwano niepustego id silnika, jest {raw_engine!r}")
        else:
            engine = raw_engine.strip()
            _check_provider_choice(catalog, "engine", engine, warnings, dimension=dimension)

    parsed_lists: dict[str, tuple[str, ...]] = {}
    for list_field in ("editors", "assets", "generators"):
        raw_val = raw_game.get(list_field)
        if raw_val is None:
            parsed_lists[list_field] = ()
            continue
        if not isinstance(raw_val, list):
            warnings.append(f"game.{list_field}: oczekiwano listy identyfikatorów")
            parsed_lists[list_field] = ()
            continue
        items: list[str] = []
        for entry in raw_val:
            if not isinstance(entry, str) or not entry.strip():
                warnings.append(
                    f"game.{list_field}: oczekiwano niepustego stringa, jest {entry!r}"
                )
                continue
            item_id = entry.strip()
            if item_id in items:
                continue
            items.append(item_id)
            _check_provider_choice(catalog, list_field, item_id, warnings, dimension=dimension)
        parsed_lists[list_field] = tuple(items)

    return ParsedGame(
        game=GameConfig(
            dimension=dimension,
            engine=engine,
            editors=parsed_lists["editors"],
            assets=parsed_lists["assets"],
            generators=parsed_lists["generators"],
        ),
        warnings=tuple(warnings),
    )


def format_provider_option(provider: GamedevProvider) -> str:
    """Krótki opis opcji dostawcy do katalogu pytań (z ostrzeżeniem o braku zamiennika)."""
    parts = [f"`{provider.id}` ({provider.cost})"]
    if provider.cost in ("paid", "freemium"):
        if provider.free_alternative:
            parts.append(f"zamiennik: `{provider.free_alternative}`")
        else:
            note = f": {provider.free_alternative_note}" if provider.free_alternative_note else ""
            parts.append(f"⚠ płatny bez darmowego zamiennika{note}")
    return " — ".join(parts)
