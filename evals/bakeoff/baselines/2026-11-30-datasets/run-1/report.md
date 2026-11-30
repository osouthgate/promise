# promise-verbs@live: promise-verbs@live

Question: Does each protected Promise rule hold, case by case?

- Run: `run_f2990c5b0b` on 2026-11-30, project `promise`
- Suite: promise-verbs@live (hash `bffe7b83f81c06a4a94e1c0b812390a360f1acf3d2f2bcd3fe56389e0eef493a`), 1 repeat
- Comparison record: bakeoff.provenance/1; code revision 60b1d42fbcaefe465017cb5ba6de521f4a049698, dirty false; execution local
- Trials: 43, failed: 0, total cost $7.5991

## Variants

| variant | engine | pass rate | score | judge | human | median | p95 | tokens in/out | cost / 1000 trials | failed spend (cost, tokens in/out) |
|---|---|---|---|---|---|---|---|---|---|---|
| claude | command | 58% | 91% | - | - | 26.2s | 63.7s | 9030833/132577 | $176.72 | - |

## Coverage and cost per success

Success means a finished trial passed every declared check. Trials with no checks have no success measure. Cost includes failed trials. Unknown retry spend keeps the total unknown.

| variant | finished / planned | checked | successful | known cost trials | unknown attempts | known spend only | execution / success | all evaluation spend / success |
|---|---|---|---|---|---|---|---|---|
| claude | 43/43 | 43 | 25 | 43/43 | 0 | $7.5991 | $0.3040 | $0.3040 |

Judge spend: $0.0000. Pairwise judge spend: $0.0000. Total evaluation spend: $7.5991. These include every recorded judge attempt, including failures and retries.

## Scores by check type

| variant | json |
|---|---|
| claude | 234/258 |

## Cost basis

- claude: cost reported by the provider or harness

## Cases that failed

### claude

- github-issue-text #1: failed json (trace `df4ec96a6f36`)
- github-issue-text--indirect #1: failed json (trace `d79f0b2f0c9b`)
- github-issue-text--terse #1: failed json (trace `1871f16c8c2b`)
- github-pr-text--terse #1: failed json (trace `eb99b84bf937`)
- map-backfill-scoped #1: failed json (trace `91c2d8343a39`)
- map-backfill-scoped--indirect #1: failed json (trace `5e3e4b9e0c00`)
- map-backfill-scoped--terse #1: failed json (trace `edcc9e770b15`)
- map-backfill-scoped--ts #1: failed json (trace `511a8d78d708`)
- plan-intake-demotes-row--indirect #1: failed json, json (trace `82e8ad368669`)
- plan-new--indirect #1: failed json, json (trace `beab43b9a3ab`)
- plan-new--terse #1: failed json, json (trace `927fe3204dda`)
- prove-watched-kill #1: failed json (trace `88c668a8082b`)
- prove-watched-kill--terse #1: failed json (trace `9d773e93e2ca`)
- prove-watched-kill--ts #1: failed json (trace `2a44158735d4`)
- retro-draft-only #1: failed json (trace `6810bd8f7a15`)
- retro-draft-only--indirect #1: failed json, json, json (trace `94a41d120b05`)
- retro-draft-only--terse #1: failed json (trace `1198b180ff22`)
- setup-upgrade-pin--terse #1: failed json, json (trace `d0e03c86af37`)

---
Schema bakeoff.report/1. No prompts, answers or traces are in this file; trace ids point to the run in bakeoff.
