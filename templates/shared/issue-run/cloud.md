# Ścieżka REST dla chmury Claude (@KIT_CMD_PREFIX@issue-run i @KIT_CMD_PREFIX@git-*)

Instalowana jako `.ai/issue-run-cloud.md`. Używana wyłącznie w sesji chmury Claude
(claude.ai/code), gdzie proxy wstrzykuje token i blokuje GitHub GraphQL (`HTTP 403`).

## Wykrywanie sesji chmury

Sesja chmury = `CLAUDE_CODE_REMOTE=true` albo `GH_TOKEN=proxy-injected` (albo
`GITHUB_TOKEN=proxy-injected`). Poza chmurą używasz zwykłych komend `gh issue` / `gh pr`.

Komendy `kit-ai run`, `kit-ai issue stats`, `kit-ai issue waves` i `kit-ai pr stats`
przełączają się na REST automatycznie (i same wyliczają `GH_REPO` z URL `origin`, jeśli
remote idzie przez proxy). Gdy ręczne `gh api repos/{owner}/{repo}/…` zgłosi
`none of the git remotes ... point to a known GitHub host`, ustaw raz w powłoce:

```bash
export GH_REPO=<owner>/<repo>
```

## Zamienniki `gh` → REST (`gh api repos/{owner}/{repo}/…`)

Zawsze używaj `{owner}/{repo}` w ścieżce `gh api` (CLI podstawia `GH_REPO` albo repo z remote).
Dla list issue odfiltruj PR-y (`select(.pull_request | not)`). Komendy zawierające potok `|`
w `--jq` są niżej w blokach kodu (bez escape'owania z tabeli).

| Komenda `gh` | Zamiennik REST w chmurze |
| --- | --- |
| `gh repo view --json defaultBranchRef -q .defaultBranchRef.name` | `gh api repos/{owner}/{repo} --jq .default_branch` |
| `gh label list --limit 200 --json name -q '.[].name'` | `gh api 'repos/{owner}/{repo}/labels?per_page=100' --paginate --jq '.[].name'` |
| `gh issue view <N> --json number,title,labels,body,state` | `gh api repos/{owner}/{repo}/issues/<N> --jq '{number,title,labels:[.labels[].name],body,state}'` |
| `gh issue view <N> --comments` | `gh api repos/{owner}/{repo}/issues/<N>` + `gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100'` |
| `gh issue list --state open --label <lbl>` | patrz blok „Listy i checks (jq z potokiem)” niżej |
| `gh issue create --title T --body-file F --label L` | `gh api repos/{owner}/{repo}/issues -X POST -f title="$T" -F body=@"$F" -f 'labels[]='"$L"` |
| `gh issue edit <N> --title T --body-file F` | `gh api repos/{owner}/{repo}/issues/<N> -X PATCH -f title="$T" -F body=@"$F"` |
| `gh issue edit <N> --remove-label A --add-label B` | `DELETE repos/{owner}/{repo}/issues/<N>/labels/A` + `POST repos/{owner}/{repo}/issues/<N>/labels -f 'labels[]=B'` |
| `gh issue close <N> --comment C` | `POST repos/{owner}/{repo}/issues/<N>/comments -f body="$C"` + `PATCH repos/{owner}/{repo}/issues/<N> -f state=closed` |
| `gh issue develop <N> --name <br> --base <BASE> --checkout` | `git checkout --no-track -b "<br>" "origin/<BASE>"` |
| `gh pr list --state merged --limit 5` | patrz blok „Listy i checks (jq z potokiem)” niżej |
| `gh pr create --base B --head H --title T --body-file F` | `gh api repos/{owner}/{repo}/pulls -X POST -f base="$B" -f head="$H" -f title="$T" -F body=@"$F"` (+ `POST .../issues/<PR>/labels` dla etykiet) |
| `gh pr view <PR> --json mergeable,statusCheckRollup` | `gh api repos/{owner}/{repo}/pulls/<PR>` (`mergeable`, `head.sha`) + blok checks niżej |
| `gh pr checks <PR>` / `gh pr checks <PR> --watch` | patrz blok „Obserwacja checks (zamiennik `--watch`)” niżej |
| `gh pr merge <PR> --merge --match-head-commit <SHA>` | `gh api repos/{owner}/{repo}/pulls/<PR>/merge -X PUT -f merge_method=merge -f sha=<SHA>` |
| `gh run list --branch <BASE> --limit 1` | patrz blok „Listy i checks (jq z potokiem)” niżej |
| `gh run view <id> --log-failed` | patrz blok „Listy i checks (jq z potokiem)” niżej |

`gh project list` wymaga GraphQL — w sesji chmury pomiń ten krok z jedną linią uwagi.

### Listy i checks (`jq` z potokiem)

```bash
# gh issue list --state open --label <lbl>
gh api 'repos/{owner}/{repo}/issues?state=open&labels=<lbl>&per_page=100' \
  --jq '[.[] | select(.pull_request | not)]'

# gh pr list --state merged --limit 5
gh api 'repos/{owner}/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=20' \
  --jq '[.[] | select(.merged_at != null) | {number,title,baseRefName:.base.ref,headRefName:.head.ref}][:5]'

# gh run list --branch <BASE> --limit 1
gh api 'repos/{owner}/{repo}/actions/runs?branch=<BASE>&per_page=1' \
  --jq '.workflow_runs[0] | {conclusion,headSha:.head_sha}'

# gh run view <id> --log-failed
gh api 'repos/{owner}/{repo}/actions/runs/<id>/jobs' \
  --jq '.jobs[] | select(.conclusion=="failure") | {id,name}'
gh api 'repos/{owner}/{repo}/actions/jobs/<job_id>/logs'
```

### Obserwacja checks (zamiennik `gh pr checks <PR> --watch`)

Pusta lista checków to **nie** sukces (checki mogą rejestrować się z opóźnieniem albo nie istnieć).
Ograniczona czasowo pętla po `head.sha`, licząca po stronie `gh api --jq` (bez `--argjson` i bez
osobnego `jq`) oraz objęta subshell `( ... )`, żeby `exit` nie zamykał powłoki przed `EXIT=`:

```bash
(
  PR=<PR>
  DEADLINE=$(( $(date +%s) + 1800 ))  # 30 min
  SHA=$(gh api "repos/{owner}/{repo}/pulls/$PR" --jq '.head.sha // empty' 2>/dev/null) || SHA=""
  if [ -z "$SHA" ]; then
    echo "CI API ERROR (brak head.sha) -> needs-human"
    exit 3
  fi
  while true; do
    if ! RUNS_COUNTS=$(gh api "repos/{owner}/{repo}/commits/$SHA/check-runs?per_page=100" --jq '
      (.check_runs | length),
      ([.check_runs[] | select(.status=="completed" and (.conclusion | IN("failure","timed_out","action_required","cancelled","startup_failure","stale")))] | length),
      ([.check_runs[] | select(.status!="completed")] | length)' 2>/dev/null)       || ! STATUS_COUNTS=$(gh api "repos/{owner}/{repo}/commits/$SHA/status" --jq '
      (.statuses | length),
      ([.statuses[] | select(.state | IN("failure","error"))] | length),
      ([.statuses[] | select(.state=="pending")] | length)' 2>/dev/null); then
      if [ "$(date +%s)" -ge "$DEADLINE" ]; then
        echo "CI API ERROR (błąd odczytu checków po deadline) -> needs-human"
        exit 3
      fi
      sleep 20
      continue
    fi
    { read -r R_TOTAL; read -r R_FAIL; read -r R_PENDING; } <<< "$RUNS_COUNTS"
    { read -r S_TOTAL; read -r S_FAIL; read -r S_PENDING; } <<< "$STATUS_COUNTS"
    TOTAL=$(( R_TOTAL + S_TOTAL ))
    FAIL=$(( R_FAIL + S_FAIL ))
    PENDING=$(( R_PENDING + S_PENDING ))
    [ "$FAIL" -gt 0 ] && { echo "CI FAIL ($FAIL)"; exit 1; }
    [ "$TOTAL" -gt 0 ] && [ "$PENDING" -eq 0 ] && { echo "CI OK ($TOTAL)"; exit 0; }
    if [ "$(date +%s)" -ge "$DEADLINE" ]; then
      echo "CI TIMEOUT (TOTAL=$TOTAL, PENDING=$PENDING) -> needs-human"
      exit 2
    fi
    sleep 20
  done
)
```

Kody wyjścia: `0` → zielone CI; `1` → czerwone CI (pobierz log z `/actions/runs/<id>/jobs`);
`2` → timeout albo stale pusta lista checków (`needs-human`, bez merge);
`3` → błąd API albo brak `head.sha` (`needs-human`, nie mylić z czerwonym CI).

## Operacje tylko w GraphQL (trasy `ccr`)

Wątki review (`reviewThreads` / resolve), auto-merge i przełączanie draft/ready nie mają
pełnego odpowiednika w publicznym REST. W sesji chmury:

1. Nie zgaduj adresów tras `ccr`. Odczytaj dokładną trasę z treści błędu `HTTP 403`
   zwróconego przez proxy chmury i użyj dokładnie tej trasy.
2. Gdy błąd `403` nie podaje trasy albo trasa nie jest dostępna dla sesji, zakończ krok
   czytelnym `needs-human` (z pełną treścią błędu 403 i operacją, której dotyczył).

## Delegacja, tick i watchdog poza T3

W sesji chmury bez T3 nie ma `delegate_task` ani `schedule_task`:
- stosujesz sekcję „Poza T3” z `@KIT_CMD_PREFIX@issue-run` — w Claude Code delegujesz ticket i review
  subagentem `Agent` (`issue-run-ticket` oraz agenci review); tryb inline stosujesz wyłącznie wtedy,
  gdy narzędzie `Agent` jest niedostępne,
- brak automatycznego ticku i watchdoga — po przerwie wznawiasz ponownym `@KIT_CMD_PREFIX@issue-run`.
