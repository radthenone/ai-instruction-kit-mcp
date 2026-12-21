# Polityka bezpieczeństwa

## Zgłaszanie luk

**Nie otwieraj publicznego issue z opisem luki.** Zgłoś ją prywatnie przez
[GitHub Security Advisories](https://github.com/radthenone/ai-instruction-kit-mcp/security/advisories/new)
(prywatne zgłoszenie w tym repozytorium). W zgłoszeniu podaj:

- dotknięty komponent (np. serwer MCP, CLI `kit-ai`, guard, skrypt bootstrap) i wersję/tag,
- kroki reprodukcji oraz oczekiwane i rzeczywiste zachowanie,
- wpływ (np. wyciek sekretów, obejście guarda, zapis poza katalogiem projektu).

Maintainer potwierdza przyjęcie i uzgadnia termin naprawy oraz ujawnienia.
Poprawka jest wydawana tagiem `vX.Y.Z` (zob. `CHANGELOG.md`); po publikacji
advisory jest ujawniane publicznie z numerem CVE, jeśli dotyczy.

## Zakres ochrony

To repo jest serwerem MCP i CLI, które **instalują pliki instrukcji/hooków do innych
projektów** (`kit-ai install` / `reload`) i odczytują je na żywo przez MCP.
Guardy w `templates/shared/guards/` są hookami klienta AI (Claude Code / Cursor /
OpenCode itd.), a nie sandboxem ani kontrolą dostępu serwera:

| Guard | Co blokuje | Czego nie gwarantuje |
| --- | --- | --- |
| `git-guard.mjs` | destrukcyjne operacje gita: `reset --hard`, `clean -f`, force-push i push na `main`/`master`/`dev`, `branch -D`, `checkout .`, szerokie `rm -rf`, mutacje w katalogach systemowych | nie chroni przed poprawnie sformatowanymi, ale szkodliwymi poleceniami dopuszczonymi przez reguły; nie jest zamiennikiem review kodu |
| `sensitive-files-guard.mjs` | odczyt/zapis plików sekretów (klucze, `.env`, credenciale) oraz ręczną edycję lockfile'ów | nie wykryje sekretu wpisanego w inny plik ani nie zastąpi skanera sekretów w CI |
| `server-guard.mjs` (tylko host VPS) | kontenery, instalację pakietów i buildy poza lockfile-only poza dozwolonymi wrapperami projektu | aktywny tylko przy profilu hosta `vps`; lokalnie nie ogranicza komend |
| `bash-guard.mjs`, `linters-guard.mjs`, `rtk-check.mjs`, `read-range-guard.mjs` | wymuszają właściwą powłokę (Git Bash na Windows), uruchamiają format+lint po edycji, przypominają o `rtk init -g`, blokują odczyt dużego pliku bez zakresu | to guardy higieny pracy agenta, nie granica bezpieczeństwa |

## Model zagrożeń i granice

- **Zaufany jest kod kita pobrany z tego repo** (tag `vX.Y.Z` albo gałąź `dev`).
  Instalacja `uv tool install git+…@vX.Y.Z` pobiera kod źródłowy z GitHub —
  zweryfikuj tag przed przypięciem wersji w projekcie.
- Serwer MCP działa lokalnie, w procesie klienta AI, z uprawnieniami użytkownika.
  Nie ma własnego uwierzytelniania ani sieciowego interfejsu — bezpieczeństwo
  połączenia zależy od klienta AI.
- Guardy działają tylko po stronie klienta, który je zainstalował, i tylko dla
  komend/edycji przechodzących przez hooki tego klienta. Agent z bezpośrednim
  dostępem do powłoki poza hookiem guardów nie jest przeciwnikiem, przed którym
  guardy bronią — one chronią głównie przed przypadkowymi, destrukcyjnymi
  działaniami agenta.
- Treść modułów (`modules/`) i szablonów (`templates/`) jest wykonywana/wklejana
  jako instrukcje dla agenta i skrypty instalowane w projekcie użytkownika;
  przeglądaj zmiany w tych katalogach jak kod.
- Poza zakresem: bezpieczeństwo samego klienta AI, `uv`, `node`, `bash` i
  zewnętrznych MCP/Context7 — zgłaszaj je ich dostawcom.

## Wspierane wersje

Poprawki bezpieczeństwa trafiają do najnowszego wydanego taga `vX.Y.Z`
w `CHANGELOG.md`. Starsze tagi nie są łatane osobno — aktualizuj do najnowszej
wersji (`uv tool install --force git+…@vX.Y.Z`, potem `kit-ai reload`).
