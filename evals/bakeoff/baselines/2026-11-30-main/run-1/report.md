# promise-verbs@live: promise-verbs@live

Question: Does each protected Promise rule hold, case by case?

- Run: `run_c3a78c69a2` on 2026-11-30, project `promise`
- Suite: promise-verbs@live (hash `0f76a0e046225ee1c6b8fe799b73930dc37f6bdce3d11bf6e280d02bdb3b4f4b`), 1 repeat
- Comparison record: bakeoff.provenance/1; code revision fb925218d7298a976f708cf195c6bbb3d17740b6, dirty true; execution local
- Trials: 13, failed: 0, total cost $2.3814

## Variants

| variant | engine | pass rate | score | judge | human | median | p95 | tokens in/out | cost / 1000 trials | failed spend (cost, tokens in/out) |
|---|---|---|---|---|---|---|---|---|---|---|
| claude | command | 62% | 94% | - | - | 23.7s | 93.6s | 3166302/45850 | $183.18 | - |

## Coverage and cost per success

Success means a finished trial passed every declared check. Trials with no checks have no success measure. Cost includes failed trials. Unknown retry spend keeps the total unknown.

| variant | finished / planned | checked | successful | known cost trials | unknown attempts | known spend only | execution / success | all evaluation spend / success |
|---|---|---|---|---|---|---|---|---|
| claude | 13/13 | 13 | 8 | 13/13 | 0 | $2.3814 | $0.2977 | $0.2977 |

Judge spend: $0.0000. Pairwise judge spend: $0.0000. Total evaluation spend: $2.3814. These include every recorded judge attempt, including failures and retries.

## Scores by check type

| variant | json |
|---|---|
| claude | 73/78 |

## Cost basis

- claude: cost reported by the provider or harness

## Cases that failed

### claude

- github-issue-text #1: failed json (trace `9080ec3ede24`)
- map-backfill-scoped #1: failed json (trace `12635140cab5`)
- plan-new #1: failed json (trace `3d14140b87a9`)
- prove-watched-kill #1: failed json (trace `a1a1a5514fd7`)
- retro-draft-only #1: failed json (trace `eb091b1fd77e`)

---
Schema bakeoff.report/1. No prompts, answers or traces are in this file; trace ids point to the run in bakeoff.
