# Ścieżka REST dla chmury Claude (@KIT_CMD_PREFIX@issue-run i @KIT_CMD_PREFIX@git-*)

Instalowana jako `.ai/issue-run-cloud.md`. Używana wyłącznie w sesji chmury Claude
(claude.ai/code), gdzie proxy wstrzykuje token i blokuje GitHub GraphQL (`HTTP 403`).

## Wykrywanie sesji chmury

Sesja chmury = `CLAUDE_CODE_REMOTE=true` albo `GH_TOKEN=proxy-injected` (albo
`GITHUB_TOKEN=proxy-injected`). Poza chmurą używasz zwykłych komend `gh issue` / `gh pr`.

Komendy `kit-ai run`, `kit-ai issue stats`, `kit-ai issue waves` i `kit-ai pr stats`
przełączają się na REST automatycznie.

## Zamienniki `gh` → REST (`gh api repos/{owner}/{repo}/…`)

Zawsze używaj `{owner}/{repo}` w ścieżce `gh api` (CLI sam podstawia repozytorium z remote).
Dla list issue odfiltruj PR-y (`select(.pull_request | not)`).

| Komenda `gh` | Zamiennik REST w chmurze |
| --- | --- |
| `gh repo view --json defaultBranchRef -q .defaultBranchRef.name` | `gh api repos/{owner}/{repo} --jq .default_branch` |
| `gh label list --limit 200 --json name -q '.[].name'` | `gh api 'repos/{owner}/{repo}/labels?per_page=100' --paginate --jq '.[].name'` |
| `gh issue view <N> --json number,title,labels,body,state` | `gh api repos/{owner}/{repo}/issues/<N> --jq '{number,title,labels:[.labels[].name],body,state}'` |
| `gh issue view <N> --comments` | `gh api repos/{owner}/{repo}/issues/<N>` + `gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100'` |
| `gh issue list --state open --label <lbl>` | `gh api 'repos/{owner}/{repo}/issues?state=open&labels=<lbl>&per_page=100' --jq '[.[] \| select(.pull_request \| not)]'` |
| `gh issue create --title T --body-file F --label L` | `gh api repos/{owner}/{repo}/issues -X POST -f title="$T" -F body=@"$F" -f 'labels[]='"$L"` |
| `gh issue edit <N> --title T --body-file F` | `gh api repos/{owner}/{repo}/issues/<N> -X PATCH -f title="$T" -F body=@"$F"` |
| `gh issue edit <N> --remove-label A --add-label B` | `DELETE repos/{owner}/{repo}/issues/<N>/labels/A` + `POST repos/{owner}/{repo}/issues/<N>/labels -f 'labels[]=B'` |
| `gh issue close <N> --comment C` | `POST repos/{owner}/{repo}/issues/<N>/comments -f body="$C"` + `PATCH repos/{owner}/{repo}/issues/<N> -f state=closed` |
| `gh issue develop <N> --name <br> --base <BASE> --checkout` | `git checkout --no-track -b "<br>" "origin/<BASE>"` |
| `gh pr list --state merged --limit 5` | `gh api 'repos/{owner}/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=20' --jq '[.[] \| select(.merged_at != null) \| {number,title,baseRefName:.base.ref,headRefName:.head.ref}][:5]'` |
| `gh pr create --base B --head H --title T --body-file F` | `gh api repos/{owner}/{repo}/pulls -X POST -f base="$B" -f head="$H" -f title="$T" -F body=@"$F"` (+ `POST .../issues/<PR>/labels` dla etykiet) |
| `gh pr view <PR> --json mergeable,statusCheckRollup` | `gh api repos/{owner}/{repo}/pulls/<PR>` (pole `mergeable`, `head.sha`) + `gh api repos/{owner}/{repo}/commits/<SHA>/check-runs` |
| `gh pr checks <PR>` | `gh api repos/{owner}/{repo}/commits/<SHA>/check-runs --jq '.check_runs[] \| {name,status,conclusion}'` + `.../commits/<SHA>/status` |
| `gh pr merge <PR> --merge --match-head-commit <SHA>` | `gh api repos/{owner}/{repo}/pulls/<PR>/merge -X PUT -f merge_method=merge -f sha=<SHA>` |
| `gh run list --branch <BASE> --limit 1` | `gh api 'repos/{owner}/{repo}/actions/runs?branch=<BASE>&per_page=1' --jq '.workflow_runs[0] \| {conclusion,headSha:.head_sha}'` |
| `gh run view <id> --log-failed` | `gh api repos/{owner}/{repo}/actions/runs/<id>/jobs --jq '.jobs[] \| select(.conclusion=="failure") \| {id,name}'` + `gh api repos/{owner}/{repo}/actions/jobs/<job_id>/logs` |

`gh project list` wymaga GraphQL — w sesji chmury pomiń ten krok z jedną linią uwagi.

## Operacje tylko w GraphQL (trasy `ccr`)

Wątki review (`reviewThreads` / resolve), auto-merge i przełączanie draft/ready nie mają
pełnego odpowiednika w publicznym REST. W sesji chmury:

1. Nie zgaduj adresów tras `ccr`. Odczytaj dokładną trasę z treści błędu `HTTP 403`
   zwróconego przez proxy chmury i użyj dokładnie tej trasy.
2. Gdy błąd `403` nie podaje trasy albo trasa nie jest dostępna dla sesji, zakończ krok
   czytelnym `needs-human` (z pełną treścią błędu 403 i operacją, której dotyczył).

## Delegacja, tick i watchdog poza T3

W sesji chmury bez T3 nie ma `delegate_task` ani `schedule_task`:
- sesję ticketu i review prowadzisz sekwencyjnie inline w tej samej sesji (`issue-run` sekcja „Poza T3”),
- brak automatycznego ticku i watchdoga — po przerwie wznawiasz ponownym `@KIT_CMD_PREFIX@issue-run`.
