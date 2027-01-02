# Katalog dostawców gamedev

Katalog dostawców leży w pliku `catalog/gamedev-providers.yaml` i jest jedynym źródłem danych
dla sekcji `game:` w `.ai/project.profile.yaml` oraz pytań konfiguracyjnych przy `domains: [gamedev]`.

## Jak dodać nowego dostawcę

Nowy dostawca (biblioteka assetów, generator grafiki/audio/animacji albo edytor) wymaga
**wyłącznie jednego wpisu** w `catalog/gamedev-providers.yaml` — bez zmian w kodzie Pythona
ani w `manifest.yaml`.

```yaml
  - id: nazwa-dostawcy
    name: Nazwa wyświetlana
    kind: library          # engine | library | generator | editor
    produces: [model]      # model | sprite | texture | audio | animation
    dimensions: ["3d"]     # 2d | 2.5d | 3d (pusta lista [] dla audio = pasuje wszędzie)
    cost: freemium         # free | freemium | paid
    free_alternative: quaternius  # wymagane dla paid/freemium (id cost: free albo null + free_alternative_note)
    runtime: false         # true tylko jeśli gra woła usługę w trakcie działania
    access:
      - type: browser      # local | mcp | api | skill | browser
        url: https://example.com/
    plans:
      - name: free
        paid: false
        license: CC0 1.0
        commercial: true
        public_repo: true
        rights_after_cancel: n/a  # retained | lost | unverified | n/a
        terms_url: https://example.com/license
        checked_at: "2027-01-02"
```

### Zasady kosztu i licencji

- Każdy wpis `paid` i `freemium` musi mieć pole `free_alternative` wskazujące istniejący wpis
  z `cost: free` albo jawne `null` wraz z `free_alternative_note` (taki wybór daje ostrzeżenie
  już w pytaniu konfiguracyjnym).
- Każdy plan musi mieć: `license`, `commercial`, `public_repo`, `rights_after_cancel`,
  `terms_url` oraz `checked_at` w formacie `YYYY-MM-DD`.
- Przy sprzecznych źródłach wpis przyjmuje wersję ostrzejszą.

## Jak dodać nowy silnik

Nowy silnik wymaga dwóch rzeczy:

1. Jednego wpisu z `kind: engine` w `catalog/gamedev-providers.yaml` (oraz — jeśli silnik jest
   uruchamiany lokalnie i potrzebuje `run: ask|local|cloud` w `tools:` — definicji w
   `src/guides/tools.py`, bo tam żyją `env_var`, nazwy binarek i regexy detekcji w issue;
   spójność `KNOWN_TOOLS` z katalogiem pilnuje test `test_known_tools_match_catalog_engines_and_editors`).
2. Osobnego modułu instrukcji dla tego silnika (w ramach prac nad modułami silników, zob. `#922`).

## Weryfikacja

Po dodaniu albo zmianie wpisu uruchom:

```bash
uv run --no-sync python -m unittest tests.test_gamedev_catalog tests.test_questions tests.test_gamedev_domain
```
