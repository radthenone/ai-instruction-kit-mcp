# Modele agentów

Każdy agent kita ma w szablonie klasę modelu (`model-tier`): `tiny`, `light`, `standard`, `heavy` albo `ultra`. To osobny klucz od `tier:` stacku. Wybór konkretnego modelu zapisujesz w jednym miejscu, bloku `targets:` w Profilu ([ADR-0018](https://github.com/radthenone/ai-instruction-kit-mcp/blob/master/docs/adr/0018-model-choice-comes-from-one-targets-block.md)).

## Klasy modeli

| Klasa | Do czego |
|---|---|
| `tiny` | opcjonalna: najtańsze procedury; bez wpisu w `targets:` działa jak `light` |
| `light` | tanie, mechaniczne procedury: `git-*`, `pr-stats`, `cleanup` |
| `standard` | większość pracy: `create-task`, `kit-project-*`, `teacher-*`, `subagent-*`; tanie review `review-bugbot`, `review-edge` |
| `heavy` | planowanie dużego pomysłu `create-prompt`; mocne review: `review-backend`, `review-frontend`, `review-security`, `open-code-review-delegate` |
| `ultra` | opcjonalna: najmocniejsze review, np. `review-security`; bez wpisu w `targets:` działa jak `heavy` |

Szablony kita używają trzech środkowych klas. Do `tiny` i `ultra` przypisujesz agentów sam w bloku `agents:`. Profil z trzema klasami działa bez zmian.

## Blok `targets:`

```yaml title=".ai/project.profile.yaml"
targets:                  # ręczny; reload tego bloku nie rusza
  claude:
    light:
      providerInstanceId: claudeAgent
      model: claude-haiku-5-5
      options: [{ id: effort, value: low }]
    standard:
      providerInstanceId: claudeAgent
      model: claude-sonnet-5-6
      options: [{ id: effort, value: medium }]
    heavy:
      providerInstanceId: claudeAgent
      model: claude-opus-5-6
      options: [{ id: effort, value: high }]
```

Każdy wpis to `providerInstanceId`, `model` i `options`. Brak wpisu klienta albo klasy oznacza brak pól `model` i `effort`. Agent dziedziczy wtedy model sesji.

## Łańcuch zapasowy

Tier może mieć listę wpisów zamiast jednego, np. modele kilku dostawców dostępnych przez opencode. Pierwszy wpis jest domyślny, a kolejne są zapasem: po porażce wykonawcy (limit, błąd providera, sesja bez hand-backu, utknięcie, model niedostępny w T3) noc przechodzi do następnego wpisu, bez pytania. Wpisy konta, które jest na [zapamiętanym limicie](../komendy/issue-run.md#pamiec-limitow), pomija. Zapas kontynuuje pracę w tym samym worktree i na tym samym branchu. Gdy łańcuch się skończył, `issue-run` pauzuje ticket do resetu limitu, a przy innym powodzie daje `needs-human` ([issue-run](../komendy/issue-run.md#porazka-wykonawcy)). `kit-ai run plan` pokazuje cały łańcuch.

```yaml title=".ai/project.profile.yaml"
targets:
  opencode:
    standard:
      - providerInstanceId: opencode
        model: nvidia/moonshotai/kimi-k3.1-pro
        options: [{ id: variant, value: max }]
      - providerInstanceId: opencode
        model: nvidia/qwen/qwen4-35b-a3b
```

- Każdy wpis listy ma te same pola co pojedynczy wpis: `providerInstanceId`, `model`, `options`. Kolejność w liście to kolejność zapasu.
- Wpis pisz blokowo, jak w przykładzie. Forma inline `- { providerInstanceId: …, model: … }` przerywa reload błędem ze ścieżką `[i]`.
- `options` podawaj przy każdym wpisie osobno, bo wariant zależy od modelu. Wpis bez `options` nie dziedziczy ich z sąsiada.
- Pojedynczy wpis bez `-` działa jak dotąd.
- Jawny model w argumencie `issue-run` (`implementacja: target opencode:<model>`, per ticket `#N implementacja: …`) idzie na początek łańcucha, a wpisy tieru zostają zapasem. Ten sam model z tieru nie jest w zapasie powtarzany.
- Jawny model bez poziomu zostawia `options` z pierwszego wpisu tieru, np. effort. Inny poziom podaj przy modelu, np. `opencode:<model>@high`.
- Błąd w wpisie listy wskazuje jego ścieżkę z indeksem od zera, np. `targets.opencode.standard[1]`.
- Zapas z tym samym providerem jest dozwolony, gdy model jest inny. Ta sama para `providerInstanceId` + `model` nie może się powtórzyć w jednym tierze: Profil zostanie odrzucony ze ścieżką `[i]`.

Procedurę przejścia opisuje [Praca nocna i headless](../komendy/praca-nocna-i-headless.md).

## Blok `agents:`

```yaml title=".ai/project.profile.yaml"
agents:                   # synchronizowany przez reload
  light: git-start,git-commit,git-end,git-check,cleanup
  standard: create-task,create-skill
  heavy: issue-run,review-edge
```

Reload dopisuje brakujących agentów kita do klasy z szablonu i usuwa nazwy spoza kita. Wyjątek to skille zewnętrzne review (`open-code-review-delegate`): zostają w klasie, którą im wpiszesz. Przypisania, które już istnieją, zostają, bo Profil wygrywa.

Klasa agenta review wybiera też jego model w `/issue-run`: plan daje każdemu agentowi z zestawu rozmiaru ticketu `ref` = `<klient>.<klasa>`. Agent review spoza `agents:` jedzie na `heavy`. Pole `sizes.<rozmiar>.review` nadpisuje klasę wszystkich agentów review tego rozmiaru ([issue-run](../komendy/issue-run.md)).

## Gdzie model trafia

| Klient | Obsługa | Gdzie | Format nazwy |
|---|---|---|---|
| Claude Code (subagenty) | tak | frontmatter `.claude/agents/<agent>.md` | id modelu albo alias: `haiku`, `sonnet`, `opus`, `fable` |
| Claude Code (`issue-stats` i `pr-stats` jako skille) | tak | `.claude/skills/kit-ai/skills/<agent>/SKILL.md` | `context: fork`: osobny kontekst na modelu z Profilu, wynik wraca do rozmowy |
| Claude Code (pozostałe skille pluginu) | nie (celowo) | `.claude/skills/kit-ai/skills/<agent>/SKILL.md` | działa w sesji głównej; dziedziczy jej `model` i `effort` (bez `model:`, `effort:`, `disallowedTools:`) |
| opencode | tak | `.opencode/commands/kit-ai/<agent>.md` | `provider/model`, a przy `variant` sufiks `#<variant>` |
| Codex, Antigravity | nie | pole pomijane | |

Claude przyjmuje alias wyprowadzany z id modelu. Nieznane id oznacza model sesji. Opcje dostawcy: `effort` (Claude), `variant` (opencode), `thought_level` (Antigravity), `reasoningEffort` (Codex). Dla agentów z `readonly: true` kopia w `.claude/agents/<agent>.md` dostaje także `disallowedTools: Write, Edit, MultiEdit, NotebookEdit`.

## Błędy, które przerywają reload

Reload zatrzymuje się z opisem błędu, gdy:

- używasz starych kluczy `models:` albo `t3.targets`,
- klient albo klasa są nieznane,
- wpis nie ma `providerInstanceId` albo `model` jest pusty,
- blok `targets:` zapisano w jednej linii, np. `targets: {…}`,
- ten sam agent jest w dwóch klasach.

Bloki pisz z wcięciami, jak w przykładzie. Reload przepisuje blok `agents:` i komentarze w nim giną.

## Wycofany `takeover`

Klasa `targets.<klient>.takeover` nie jest już czytana (#778). Reload pomija ją bez błędu, więc starszy Profil działa, ale wpis nic nie zmienia i możesz go usunąć. Zapas po limicie zapisujesz jako listę pod tierem (sekcja „Łańcuch zapasowy” wyżej).
