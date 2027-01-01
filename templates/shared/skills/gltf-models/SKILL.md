---
name: gltf-models
description: >-
  Sprawdzanie i zmniejszanie modeli 3D glTF/GLB w grze przez glTF-Transform. Użyj zawsze,
  gdy w projekcie pojawia się albo zmienia plik `.glb` lub `.gltf`: po eksporcie z Blendera
  lub Sculpta, po pobraniu paczki modeli, gdy model nie wczytuje się w grze, gdy jest za
  ciężki na telefon, albo gdy pada „zwaliduj model”, „zmniejsz GLB”, „skompresuj tekstury”,
  „meshopt”, „Draco”. Nie dla samego modelowania i eksportu (to `scripting-blender-scenes`).
---

# Modele glTF/GLB: sprawdzanie i zmniejszanie

Każdy nowy lub zmieniony model sprawdź. Zmniejszaj tylko te modele, o które chodzi
w zadaniu, i tylko gdy gra wczytuje je w trakcie działania. Nie przerabiaj hurtem całego repo.

## Instalacja

Narzędzie: `@gltf-transform/cli@4.5.1` (licencja MIT, Node ≥ 20). Zawiera glTF-Validator,
więc osobny walidator jest zbędny.

Najpierw sprawdź host przez `kit-ai host`. Na hoście `vps` niczego nie instaluj, nawet za zgodą:
sprawdzenie robi CI gry albo `kit-ai cloud run`. Chmura zwraca tylko wynik, pliki z niej nie
wracają do repo, więc zmniejszony model trzeba przygotować na komputerze użytkownika.

Na pozostałych hostach:

1. Sprawdź, czy gra ma je już w zależnościach deweloperskich. Ma, także w innej wersji →
   używaj wersji z projektu i sprawdź jej opcje przez `--help`.
2. Nie ma → powiedz, co i po co chcesz dodać. Zależność dodaj dopiero po zgodzie użytkownika,
   menedżerem pakietów tej gry, z dokładną wersją, np.:

   ```bash
   npm install --save-dev --save-exact @gltf-transform/cli@4.5.1
   ```

3. Bez zgody nie pobieraj pakietu także przez `npx -y` ani `npm install -g`. Zgłoś, że model
   nie został sprawdzony.

Komendy niżej uruchamiaj z katalogu gry przez `npx --no-install`, które niczego nie dociąga
(w pnpm, yarn i bun użyj odpowiednika).

## Sprawdzanie

```bash
npx --no-install gltf-transform validate model.glb
```

- Błędy (wpisy w sekcji `ERROR`, kod wyjścia 1) blokują oddanie modelu. Sam nagłówek `ERROR`
  pojawia się zawsze. Popraw eksport albo źródło i sprawdź ponownie. Nie ukrywaj błędów przez `--ignore`.
- Ostrzeżenia wypisz użytkownikowi z kodem i krótkim znaczeniem. Nie blokują oddania.
- Komunikat `could not detect glTF format` znaczy, że plik nie jest modelem glTF (np. urwane
  pobieranie albo wskaźnik Git LFS).

Poprawny plik może nadal źle wyglądać: skalę, osie i materiały widać dopiero w grze.

## Zmniejszanie

Najpierw ustal, czy gra wczytuje GLB w trakcie gry (loader w kodzie, pliki modeli w buildzie).
Jeśli modele służą tylko do wyrenderowania obrazków, skończ na sprawdzaniu: gracz ich nie
pobiera, więc zmniejszanie nic nie daje, a może pogorszyć render.

1. Obejrzyj model: `npx --no-install gltf-transform inspect model.glb`. Zobaczysz, czy waży
   geometria, tekstury czy animacje, oraz `extensionsRequired` i `extensionsUsed`.
2. Zapisz wynik do nowego pliku `.glb`; źródło zostaje bez zmian. Nie podawaj tej samej ścieżki
   dwa razy i nie nadpisuj istniejącego pliku. Wyjście `.gltf` zapisuje też osobne tekstury
   i `.bin`, które mogą nadpisać pliki źródła.

   ```bash
   npx --no-install gltf-transform optimize model.glb model.opt.glb --compress false --texture-size 1024
   ```

   Limit `--texture-size` weź z dokumentacji gry. Gdy go tam nie ma, zacznij od 1024 dla telefonu
   i powiedz, że to założenie. `--texture-compress false` wyłącza także ten limit.
   Domyślnie `optimize` upraszcza geometrię (`--simplify true`); dla siatek kolizji dodaj
   `--simplify false`.
3. Jeśli gra używa węzłów, siatek lub materiałów po nazwie albo model ma puste węzły i punkty
   zaczepienia (np. `muzzle_socket`), dodaj `--flatten false --join false --palette false
   --prune false --instance false`. Domyślnie `optimize` łączy i usuwa węzły, a `validate`
   tego nie zgłasza. Identyczne siatki i materiały scala nawet z tymi opcjami, więc gdy gra
   rozróżnia je po nazwie, nie używaj `optimize` dla tego modelu.
4. Uruchom `validate` na nowym pliku. Błąd → nie podmieniaj modelu.
5. Porównaj oba pliki. Animacje w `inspect` muszą być te same. Nazwy węzłów, siatek i materiałów
   wypisz dla obu plików komendą niżej, bo `inspect` nie pokazuje węzłów (dla źródła `.gltf`
   odczytaj je wprost z pliku JSON). Brak nazwy, której używa gra → nie podmieniaj modelu.

   ```bash
   node -e 'const b=require("fs").readFileSync(process.argv[1]);const j=JSON.parse(b.subarray(20,20+b.readUInt32LE(12)));for(const k of ["nodes","meshes","materials"])console.log(k+":",(j[k]||[]).map(x=>x.name).sort().join(", "))' model.glb
   ```

6. Wczytaj nowy plik w grze i zrób zrzut, np. skillem `web-game-playtest`. Plik większy od
   źródła albo widocznie gorszy odrzuć.

## Dekodery

`optimize` bez opcji włącza kompresję meshopt, a gra bez dekodera takiego pliku nie wczyta.
Kompresję włącz dopiero po sprawdzeniu, że gra ma dekoder podpięty do loadera w kodzie;
sama paczka w zależnościach nie wystarcza. Bez dekodera zostań przy `--compress false`.

| Opcja | Co musi mieć gra (przykład: three.js) |
|---|---|
| `--compress meshopt` | `GLTFLoader.setMeshoptDecoder(...)` |
| `--compress draco` | Draco: `GLTFLoader.setDRACOLoader(...)` i dostępne pliki dekodera |
| `--compress quantize` | obsługę `KHR_mesh_quantization` w loaderze |
| `--texture-compress webp` | WebP: obsługę `EXT_texture_webp` w loaderze i na docelowych urządzeniach |
| `--texture-compress ktx2` | `GLTFLoader.setKTX2Loader(...)` i dostępny transkoder Basis |

Po zapisie sprawdź w `inspect` pola `extensionsRequired` i `extensionsUsed`: każde rozszerzenie
z `extensionsRequired` gra musi obsługiwać, a w `extensionsUsed` wypatruj m.in.
`EXT_mesh_gpu_instancing` (domyślne `--instance true` dopisuje je tylko tam). Bez obsługi w silniku
wyłączysz je przez `--instance false`.
Walidator nie zagląda do danych meshopt i zgłasza wtedy informację `UNSUPPORTED_EXTENSION`,
więc dla takiego pliku dowodem jest dopiero wczytanie w grze.

Dodanie dekodera do gry to osobna zmiana w kodzie. Zaproponuj ją, nie rób jej przy okazji.

## Raport

Na końcu podaj:

- wynik `validate`: liczba błędów i lista ostrzeżeń, dla źródła i nowego pliku,
- rozmiar przed i po (bajty i procent) oraz użytą komendę,
- użytą kompresję i miejsce w kodzie, gdzie gra ma dekoder,
- zrzut z gry z nowym modelem albo wprost: „nie sprawdzono w grze” i powód.

<!-- instruction-kit:managed domain-skill -->
