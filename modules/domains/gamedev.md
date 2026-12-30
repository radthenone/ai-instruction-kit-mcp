# Domena — gry (przeglądarka: canvas, WebGL)

## Zakres

Grafika, modele 3D, generator świata, ekonomia i zapis stanu gry. Fakty jednej gry (paleta,
skala, liczby) należą do `docs/` i `.ai/project.md` projektu, nie tutaj. Moduł nie obejmuje
silników Godot i Unity.

## Struktura

- **Zasady oddzielone od obrazu.** Kod zasad (np. `src/sim/`) nie importuje grafiki ani DOM.
  Dostaje stan i czas, zwraca stan. Dzięki temu test zasad działa bez przeglądarki.
- **Liczby w jednym pliku** (np. `src/sim/config.ts`): ceny, czasy, limity, koszty. Zmiana
  balansu to zmiana jednego pliku, a kod i testy czytają wartości z niego.
- **Ten sam numer świata = ta sama mapa.** Losowość tylko z generatora z ziarnem, nigdy
  `Math.random()` ani zegar. Drobne detale licz z `hash(seed, x, y)`, żeby nie przesuwały
  kolejnych losowań. Zmiana generatora psuje stare mapy: nadaj nowy numer układu, a starą
  ścieżkę zostaw dla istniejących zapisów.
- **Zapis ma wersję.** Zmiana kształtu stanu = wyższa wersja i przejście ze starej w jednej
  funkcji. Test wczytuje zapis z poprzedniej wersji. Nieznana wersja daje komunikat, nie kasuje
  zapisu gracza.

## Styl

Jeden przewodnik w `docs/` projektu (np. `docs/grafika.md`). Przeczytaj go przed każdą zmianą
grafiki. Nie ma go → zaproponuj szkic i daj do akceptacji, zanim powstaną modele. Zawiera:

- **proporcje:** wysokość postaci, drzwi i piętra w jednej jednostce; rzut i kąt kamery,
- **paletę:** kolory z rolami, także zakazane,
- **światło:** kierunek, siła, cień; ustawienia w jednym pliku wspólnym dla wszystkich modeli,
- **poziom detalu:** co ma być widać w docelowym rozmiarze na ekranie, limit trójkątów,
- **przykłady „tak / nie”:** obrazki z gry, nie same opisy.

## Modele 3D

Kolejność: model, który już jest w projekcie → gotowa paczka → własny model.

| Źródło | Licencja (stan na 2026-12) | Na co uważać |
|---|---|---|
| [Quaternius](https://quaternius.com/) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) albo [QAL 1.0](https://quaternius.com/license.html), zależnie od paczki | QAL zabrania rozpowszechniania samych plików |
| [KayKit](https://kaylousberg.itch.io/) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) podana na stronie paczki | Sprawdź stronę każdej paczki |
| [Kenney](https://kenney.nl/assets) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), [zasady](https://kenney.nl/support) | Dotyczy stron z assetami, nie logo |
| [Poly Haven](https://polyhaven.com/models) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), [zasady](https://polyhaven.com/license) | Modele realistyczne, zwykle ciężkie |
| [Polyfork](https://polyfork.dev/) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) albo własna, [zasady](https://polyfork.dev/licensing) | CC BY tylko dla siatek darmowych modeli (GLB, FBX, USD, OBJ); moduły `.mjs` i wersje HD nie |

- **Sprawdź licencję konkretnej paczki**, na jej stronie i w pliku licencji z archiwum. Tabela
  pokazuje, gdzie szukać, i może być nieaktualna. Brak jasnej licencji = nie używaj.
- **Zapisz pochodzenie** w `assets/CREDITS.md` w tym samym commicie co model: plik, autor, link
  do strony modelu, licencja z linkiem, zmiany. CC BY wymaga podania autora także w grze albo
  obok niej.
- **Publiczne repo:** commituj tylko modele, których pliki wolno rozpowszechniać (CC0, CC BY).
  „Wolno użyć w grze” to za mało: QAL i własna licencja Polyfork zabraniają udostępniania plików.
- Trzymaj tylko modele używane w grze. Różne paczki dopasuj do przewodnika stylu (skala, paleta).

### Sculta: opcja do prostych brył

[Sculta 0.5.1](https://github.com/wrong-nebula/sculta/tree/v0.5.1) (licencja
[GPL-3.0-or-later](https://github.com/wrong-nebula/sculta/blob/v0.5.1/LICENSE)) buduje modele
z krótkiego opisu tekstowego i eksportuje GLB. To opcja, nie domyślne narzędzie.

- **Pasuje:** proste bryły geometryczne, np. skrzynki, beczki, płoty, elementy budynków.
- **Zostaje w Blenderze:** postacie, rig, animacje, UV i tekstury.
- **Instalacja** za zgodą użytkownika, w przypiętej wersji (np. `sculta-3d@0.5.1` z npm). Bez
  `curl | sh` i `irm | iex`. Na VPS nie instaluj.
- **Zanim stanie się regułą projektu:** zrób 3 modele z tej gry i porównaj z obecnym sposobem
  wygląd, czas i koszt. Wynik zapisz w przewodniku stylu.

## Sprawdzanie

- Zmiana widoczna na ekranie wymaga zrzutu z **uruchomionej gry**. Sam render modelu nie
  pokazuje skali, światła ani sąsiedztwa.
- Każdy ekran sprawdź też w szerokości 390 px: tekst się mieści, przyciski dają się trafić
  palcem, nic nie przewija strony w bok.
- Porównaj zrzut z przewodnikiem stylu i powiedz wprost, co się nie zgadza.
- Nie możesz uruchomić gry (np. na VPS) → napisz, że wygląd jest niesprawdzony.
