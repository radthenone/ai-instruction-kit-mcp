# Samouczek: sklep Lumen w T3 Code

Ten samouczek pokazuje na przykładzie projekt skonfigurowany z kitem i wyjaśnia, czemu ta konfiguracja się opłaca. Sklep „Lumen” jest zmyślony. Kroki działają tak samo w Twoim repo, bo kit zachowuje się według szablonów, a nie według nazw z przykładu.

## Co zbudujemy

Sklep „Lumen” ma trzy funkcje: katalog produktów, koszyk i logowanie. Działa w przeglądarce (web) i w aplikacji mobilnej (mobile). Obie części korzystają z jednego backendu i z jednej paczki tokenów designu.

Stack: Django + DRF (backend), Next.js (web), Expo (mobile) i monorepo. Samouczek nie pokazuje, jak napisać same funkcje sklepu. Pokazuje, jak projekt jest ustawiony, żeby agent znał stack, konwencje i proces, zanim napiszesz pierwsze zdanie.

## Dla kogo

Dla osoby, która ma repo aplikacji i chce, żeby agent AI pracował w nim według zasad zespołu. Nie musisz znać kita. Pojęcia z kitu, np. Profil, Tier czy ADR, mają krótkie wyjaśnienia w [glosariuszu](../koncepcja/glosariusz.md).

## Czego się nauczysz

- zainstalować kit w repo i przejść wywiad [/kit-ai:kit-project-begin](../komendy/zadania-i-konfiguracja.md#kit-project-begin) w T3 Code,
- co zapisuje się w [Profilu](../konfiguracja/profil.md) (`.ai/project.profile.yaml`) i w [overlayu](../konfiguracja/overlay.md) (`.ai/project.md`),
- połączyć repo z designem Claude przez [/kit-ai:design-link](../design/komendy.md#design-link),
- zapisać pierwszą decyzję architektoniczną jako ADR,
- wiedzieć, co agent ma już od startu, a o co nie musisz go pytać.

## Mapa samouczka

- [Projekt „Lumen” krok po kroku](projekt.md): instalacja kita, wywiad, Profil, overlay, połączenie z designem, pierwszy ADR i to, co agent wie sam.
- [Nowy pomysł: od pomysłu do merge](nowy-pomysl.md): jedna funkcja sklepu od `/grill-me` przez podział na karty i design do PR-a, ręcznie albo w nocy.
- [Poprawka: błąd, wygląd i zmiana decyzji](poprawka.md): jak zmienić coś, co już działa w sklepie, ręcznie albo w nocy.
- [Logowanie: auth w sklepie Lumen](logowanie.md): czemu logowanie idzie ostrożniej, jak zrobić je ręcznie albo w nocy i co zostaje dla człowieka.
- [Ściąga: cel → komendy](sciaga.md): jedna tabela z celami, komendami po kolei i tym, co robisz ręcznie, a co zostaje w nocy.

## Jak czytać samouczek

Każdy krok ma ten sam układ:

- **Co robisz:** dokładna komenda albo wiadomość w T3 Code.
- **Co się dzieje:** co kit sprawdza, o co pyta i co pokazuje.
- **Dlaczego tak:** cel kroku w jednym albo dwóch zdaniach.
- **Czemu nie inaczej:** najbliższa alternatywa i powód, dla którego przegrywa.
- **Więcej:** link do strony z pełnym opisem.

Komendy kita zapisujemy z przedrostkiem `/kit-ai:`. Inne klienty mają własny przedrostek, zob. [Klienci](../konfiguracja/klienci.md).

## Co zapamiętać

- Samouczek pokazuje konfigurację na zmyślonym sklepie. Kroki są takie same w Twoim repo.
- Profil i overlay leżą w repo, więc widzi je cały zespół.
- Agent pobiera reguły z serwera MCP. Nie kopiujesz ich ręcznie do każdego narzędzia.
- Agent pyta tylko o to, czego kit nie wykrył w repo. Resztę ma w plikach.
