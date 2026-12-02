# Value

Business value of each component and the metric that backs it. Every input marked **(assumption)** is ours, not Flowcode's: validate it with Flowcode's own numbers before using it in a forecast. Measured numbers come from `docs/evals/report.md`, each with its N.

## Component → value → metric

| Component | Business value | Metric today | Assumptions |
|---|---|---|---|
| Company research + source check | A rep gets a sourced account plan without desk research | Judge faithfulness 88% after vs 78% before (N=3 each); claims passing all 4 checks 61% vs 46% | Rep time saved is not measured **(assumption: 2 hours per account)** |
| Skeptic + number filters | Fewer overstated or invented claims reach a prospect | Overstated 22% → 7% (judge, N=3 each) | The skeptic's own effect is mixed at N=1 per config |
| Campaign coverage (must-cover queries) | No live promotion or dealer program is missed | Golden campaigns found 100% before, 92% after (N=3); the v2.1 run found 8 of 8 | 8 known Navimow campaigns; other companies have no golden list |
| Rank + timeliness | The rep pitches what is live now first | Feasibility 3.50 → 3.68, actionability 3.79 → 4.00 (1–5, judge); nDCG@5 needs your grades | Timing drives reply rates **(assumption)** |
| Who to contact | The rep writes to a named person with proof, not a guess | 25% of roles with a verified person in the v2.1 runs (N=2), 0% before | Only public, work-related sources; no LinkedIn or people-search |
| Emails | Ready-to-edit outreach for the top 3 ideas, two audiences | Email judge: claims sourced 2.4/5, clear ask 3.0/5 (N=3); generic canary passes | A human edits before sending |
| Segment leaderboard | Picks which accounts to work first | $0 per refresh | Sum of the top-5 idea scores tracks deal potential **(assumption)** |
| Watch mode | Plans stay current without paying again | $0 per check; paid re-research only after a yes | One re-research per company per quarter **(assumption)** |

## Unit economics (measured cost, labelled arithmetic)

| | Value | Source |
|---|---|---|
| Cost per company (full profile) | $4.14 ($3.76–4.41) | measured, N=3 |
| Time per company | 13.3 min | measured, N=3 |
| Per 1,000 companies | about $4,140 once, about 22 hours with 10 workers | mean-based projection (cohort mean $4.14; shipped sample run $4.41) |
| Staying current | $0 in model calls per watch check; hosting and approved re-research are separate | measured |
| Self-serve Growth plan | $250 / month ($3K / year) | flowcode.com pricing (public) |
| AWS Marketplace Enterprise Elite | $144K / year list, 20 workspaces, 20K FlowIDs / month | `docs/flowcode.md` |

**Payback example:** one Enterprise Elite deal at the public $144K list price covers the agent cost of researching about 34,800 companies ($144,000 ÷ $4.14). Even one self-serve Growth account ($3K / year) covers about 725. Real enterprise deal sizes vary and are not public; Flowcode can plug in its own.

## ROI formula

```
ROI = (rep hours saved × hourly cost) + (approved ideas × win rate × deal tier) − agent cost
```

| Input | Example value | Status |
|---|---|---|
| Accounts researched | 1,000 | choice |
| Rep hours saved per account | 2 h | **assumption**: time a rep spends today on account research |
| Loaded hourly cost of a rep | $75 | **assumption** |
| Approved ideas per account | 1 | **assumption**: the approve rate is collected by the Approve/Reject buttons but not measured yet |
| Win rate per approved idea | 2% | **assumption** |
| Deal tier | $30K | **assumption**: a mid-size enterprise deal, between the public $3K self-serve and $144K list prices; replace with Flowcode's real average |
| Agent cost | $4,140 | measured $4.14 × 1,000 |

Worked example (illustrative only): 2,000 h × $75 = $150,000 time value; 1,000 × 1 × 2% × $30,000 = $600,000 pipeline value; minus $4,140 agent cost ≈ **$746,000**.

Break-even, with no time saved at all: agent cost ÷ (accounts × approved ideas × deal tier) = 4,140 ÷ 30,000,000 ≈ **0.014% win rate**: about 1 won $30K deal per 7,250 accounts researched.

## What to validate with Flowcode

1. Rep hours spent today on account research, before a first touch.
2. Approve rate on Flowscout ideas (from the Approve/Reject buttons and Slack).
3. Win rate and deal size by tier for outbound accounts.
4. Whether "Who to contact" and the email drafts shorten time to first reply.
