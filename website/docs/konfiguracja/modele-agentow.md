# Modele agentów

Każdy agent kita ma w szablonie klasę modelu (`model-tier`): `light`, `standard` albo `heavy`. To osobny klucz od `tier:` stacku. Wybór konkretnego modelu zapisujesz w jednym miejscu, bloku `targets:` w Profilu ([ADR-0018](https://github.com/radthenone/ai-instruction-kit-mcp/blob/master/docs/adr/0018-model-choice-comes-from-one-targets-block.md)).

## Klasy modeli

| Klasa | Do czego |
|---|---|
| `light` | tanie, mechaniczne procedury: `git-*`, `pr-stats`, `cleanup` |
| `standard` | większość pracy: `create-task`, `kit-project-*`, `teacher-*`, `subagent-*` |
| `heavy` | mocne review: `review-backend`, `review-frontend`, `review-security`, `review-edge` |
| `takeover` | opcjonalny model zapasowy klienta; `issue-run` przy limicie bierze następny wpis łańcucha targetu |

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
      model: claude-sonnet-5-5
      options: [{ id: effort, value: medium }]
    heavy:
      providerInstanceId: claudeAgent
      model: claude-opus-5-5
      options: [{ id: effort, value: high }]
```

Każdy wpis to `providerInstanceId`, `model` i `options`. Brak wpisu klienta albo klasy oznacza brak pól `model` i `effort`. Agent dziedziczy wtedy model sesji.

## Łańcuch zapasowy

Tier może mieć listę wpisów zamiast jednego. Pierwszy wpis jest domyślny, a kolejne są zapasem: po limicie providera (429 / quota) noc przechodzi o jeden krok w dół, bez pytania i bez `needs-human`.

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
- Pojedynczy wpis bez `-` działa jak dotąd.
- Model podany w celu nocy (`implementacja: target opencode.standard <model>`) idzie na początek łańcucha, a wpisy tieru zostają zapasem. Ten sam model z tieru nie jest w zapasie powtarzany.
- Nadpisanie samego modelu w celu zostawia `options` z pierwszego wpisu tieru, np. effort. Inny poziom podaj przy modelu w celu, np. `@high`.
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

Reload dopisuje brakujących agentów kita do klasy z szablonu i usuwa nazwy spoza kita. Przypisania, które już istnieją, zostają, bo Profil wygrywa.

## Gdzie model trafia

| Klient | Obsługa | Gdzie | Format nazwy |
|---|---|---|---|
| Claude Code (subagenty) | tak | frontmatter `.claude/agents/<agent>.md` | id modelu albo alias: `haiku`, `sonnet`, `opus`, `fable` |
| Claude Code (skille pluginu) | nie (celowo) | `.claude/skills/kit-ai/skills/<agent>/SKILL.md` | działa w sesji głównej; dziedziczy jej `model` i `effort` (bez `model:`, `effort:`, `disallowedTools:`) |
| opencode | tak | `.opencode/commands/kit-ai/<agent>.md` | `provider/model`, a przy `variant` sufiks `#<variant>` |
| Cursor, Codex, VS Code, Kiro, Kilo, Antigravity | nie | pole pomijane | |

Claude przyjmuje alias wyprowadzany z id modelu. Nieznane id oznacza model sesji. Opcje dostawcy: `effort` (Claude), `variant` (opencode), `thought_level` (Antigravity), `reasoningEffort` (Codex). Dla agentów z `readonly: true` kopia w `.claude/agents/<agent>.md` dostaje także `disallowedTools: Write, Edit, MultiEdit, NotebookEdit`.

## Błędy, które przerywają reload

Reload zatrzymuje się z opisem błędu, gdy:

- używasz starych kluczy `models:` albo `t3.targets`,
- klient albo klasa są nieznane,
- wpis nie ma `providerInstanceId` albo `model` jest pusty,
- blok `targets:` zapisano w jednej linii, np. `targets: {…}`,
- klient nie ma klasy `standard` ani `takeover`,
- ten sam agent jest w dwóch klasach.

Bloki pisz z wcięciami, jak w przykładzie. Reload przepisuje blok `agents:` i komentarze w nim giną.

## Takeover

`targets.<klient>.takeover` to opcjonalny wpis zapasowy klienta. Brak wpisu oznacza kopię `standard` tego klienta. `issue-run` nie przejmuje ticketu osobnym modelem: przy limicie providera (429, quota) bierze następny wpis łańcucha zapasowego z targetu ticketu (lista pod tierem), a po wyczerpaniu łańcucha oznacza ticket jako needs-human. Zob. [issue-run](../komendy/issue-run.md).
