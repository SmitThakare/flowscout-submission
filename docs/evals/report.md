# Flowscout eval report (2026-11-27)

Same evaluator on every run; pages from the cache only (reproducible). Before = today's pipeline; after = with items 1–9. Each cell: mean (range), N = number of runs.

## Summary

| Metric | Before | After | Change |
|---|---|---|---|
| Claims with a source verified on its page | 65% (60%–71%), N=3 | 80% (68%–95%), N=3 | +15 pts |
| Claims MiniCheck finds supported by the page (local, $0) | 57% (53%–65%), N=3 | 75% (73%–77%), N=3 | +18 pts |
| Claims the judge finds supported by the page (faithfulness) | 78% (71%–87%), N=3 | 88% (79%–100%), N=3 | +10 pts |
| Overstated claims | 22% (18%–29%), N=3 | 7% (0%–21%), N=3 | -15 pts |
| Binary rubric pass rate (20 checks) | 88% (85%–90%), N=3 | 88% (85%–90%), N=3 | +0 pts |
| Cost per company (USD) | 2.98 (2.90–3.08), N=3 | 4.14 (3.76–4.41), N=3 | +1.16 |
| Minutes per company | 10.03 (9.73–10.25), N=3 | 13.29 (11.81–14.28), N=3 | +3.26 |

## Generated vs shipped

Generated = the ideas as journeys_and_match wrote them; shipped = after the skeptic and the ground filter. Runs saved before this was recorded show "not measured".

| Metric | before | after | cheap |
|---|---|---|---|
| Judge faithfulness: generated (before skeptic and ground) | not measured | 84% (84%–85%), N=2, early | 94%, N=1, early |
| Judge faithfulness: shipped | 78% (71%–87%), N=3 | 88% (79%–100%), N=3 | 82%, N=1, early |
| Overstated: generated | not measured | 11% (0%–21%), N=2, early | 12%, N=1, early |
| Overstated: shipped | 22% (18%–29%), N=3 | 7% (0%–21%), N=3 | 12%, N=1, early |
| MiniCheck support: generated | not measured | 81% (77%–84%), N=2, early | 71%, N=1, early |
| MiniCheck support: shipped | 57% (53%–65%), N=3 | 75% (73%–77%), N=3 | 65%, N=1, early |
| Ideas dropped by the skeptic or ground filter | not measured | 0% (0%–0%), N=2, early | 0%, N=1, early |
| Cited sentences dropped or rewritten | not measured | 67% (65%–70%), N=2, early | 50%, N=1, early |
| Signals whose quote is unverified (scored 0) | 0% (0%–0%), N=3 | 6% (0%–13%), N=3 | 10%, N=1, early |

## Full vs cheap profile, other companies

after = full profile (Navimow); cheap = FLOWSCOUT_PROFILE=cheap; other columns are other companies.

| Metric | after | cheap | husqvarna | husqvarna_full |
|---|---|---|---|---|
| Judge faithfulness (shipped) | 88% (79%–100%), N=3 | 82%, N=1, early | 89%, N=1, early | 100%, N=1, early |
| MiniCheck support (shipped) | 75% (73%–77%), N=3 | 65%, N=1, early | 67%, N=1, early | 75%, N=1, early |
| Claims with a source verified on its page | 80% (68%–95%), N=3 | 94%, N=1, early | 50%, N=1, early | 67%, N=1, early |
| Ideas shipped | 7.33 (7.00–8.00), N=3 | 8.00, N=1, early | 8.00, N=1, early | 8.00, N=1, early |
| Golden campaigns found | 92% (75%–100%), N=3 | 100%, N=1, early | not measured | not measured |
| Searches per page-verified signal | 0.29 (0.25–0.33), N=3 | 0.27, N=1, early | 0.35, N=1, early | 0.29, N=1, early |
| Cost per company (USD) | 4.14 (3.76–4.41), N=3 | 3.14, N=1, early | 2.70, N=1, early | 4.09, N=1, early |
| Minutes per company | 13.29 (11.81–14.28), N=3 | 11.22, N=1, early | 11.68, N=1, early | 11.48, N=1, early |

## Campaign recall and search efficiency

Golden list: docs/evals/golden_navimow.md (8 known campaigns, each sourced). Search efficiency is by channel: a planned query counts as yielding when its channel produced a page-verified signal (per-query results aren't stored).

| Metric | Before | After | Change |
|---|---|---|---|
| Golden campaigns found (evidence or plan) | 100% (100%–100%), N=3 | 92% (75%–100%), N=3 | -8 pts |
| Golden campaigns in the evidence | 96% (88%–100%), N=3 | 88% (75%–100%), N=3 | -8 pts |
| Searches per page-verified signal | 0.24 (0.22–0.26), N=3 | 0.29 (0.25–0.33), N=3 | +0.05 |
| Planned queries whose channel yielded a verified signal | 100% (100%–100%), N=3 | 100% (100%–100%), N=3 | +0 pts |

Missed campaigns:

- $200 new-model cashback and UGC campaign
- Dealer and online-to-offline pickup program

## 1. Page excerpts (arXiv 2607.12257)

| Metric | Before | After | Change |
|---|---|---|---|
| Page-verified signals carrying a ~1,500-char excerpt | 0% (0%–0%), N=3 | 79% (72%–90%), N=3 | +79 pts |
| Cited-claim faithfulness (MiniCheck, local) | 57% (53%–65%), N=3 | 75% (73%–77%), N=3 | +18 pts |
| Cited-claim faithfulness (judge) | 78% (71%–87%), N=3 | 88% (79%–100%), N=3 | +10 pts |
| Claim–source pairs whose quote is on the page | 58% (53%–61%), N=3 | 73% (61%–96%), N=3 | +15 pts |
| Input tokens per run | 286,471.67 (275,263.00–294,957.00), N=3 | 384,247.33 (356,072.00–417,206.00), N=3 | +97,775.67 |

Failure examples (quote not on its page):

- "The booth offered live demos and an entry to win a 2026 model." · https://navimow.com/pages/ces
- "Navimow's Where to Buy page lists Home Depot, Walmart, Lowe's, Amazon, TikTok and eBay as outlets." · https://navimow.com/pages/channel
- "Navimow planned indoor and outdoor booths at the 2026 Equip Exposition on October 20–23 and offered a product preview pass with limited slot" · https://www.linkedin.com/in/louis-hoffmann/

## 2. Claim verification (arXiv 2605.06635; date check is our addition)

| Metric | Before | After | Change |
|---|---|---|---|
| Claims passing all checks | 46% (42%–50%), N=3 | 61% (59%–65%), N=3 | +15 pts |
| Link works | 76% (71%–81%), N=3 | 80% (68%–95%), N=3 | +4 pts |
| Relevant content (judge) | 100% (100%–100%), N=3 | 100% (100%–100%), N=3 | +0 pts |
| Fact check (judge) | 78% (71%–87%), N=3 | 88% (79%–100%), N=3 | +10 pts |
| Dated within 12 months (our addition) | 80% (75%–86%), N=3 | 89% (75%–100%), N=3 | +9 pts |

Failure examples:

- fact_check: "Navimow has not confirmed UK pricing or a release date for the H5 Pro, and Gizmodo reports no U.S. release timeline." · https://smarthomeassistant.co.uk/articles/home-automation/navimow-h5-pro-ifa-2026 · The page is about Navimow's H5 Pro and clearly states Navimow hasn't confirmed UK pricing, a release date, or UK sale. That supports the first half of the claim. However, the claim also says 'Gizmodo 
- fact_check: "The Navimow i105N has a live Amazon listing (ASIN B0CX8LL2PC). A Bob Vila article says the Navimow i2 can be bought from" · https://mowerbotlab.com/guides/robot-lawn-mower-amazon/ · The page is about Navimow (Segway Navimow i105N) and Amazon availability, so it is relevant. It states the i105N ASIN is B0CX8LL2PC and calls it a live Amazon listing, which supports the first sentenc
- fact_check: "Navimow lists commercial pricing for Terranox as available through dealers, and the Terranox series is designed for HOAs" · https://www.zippylawnz.com/post/segway-navimow-s-2026-lineup-everything-you-need-to-know · The page is a Zippy Lawnz dealer blog about Navimow's 2026 lineup, and it covers the Terranox series, so it is relevant. It supports the commercial pricing being only available through dealers, and th

## 3. MiniCheck cascade (arXiv 2404.10774)

| Metric | Before | After | Change |
|---|---|---|---|
| Claims MiniCheck finds supported (every claim with a page) | 57% (53%–65%), N=3 | 75% (73%–77%), N=3 | +18 pts |
| MiniCheck agrees with the Claude judge | 80% (76%–82%), N=3 | 75% (67%–89%), N=3 | -4 pts |
| Claims escalated to the judge | 88% (82%–94%), N=3 | 77% (53%–93%), N=3 | -11 pts |
| Cascade agrees with judging everything | 96% (93%–100%), N=3 | 96% (92%–100%), N=3 | -0 pts |
| Judge cost saved per run (USD) | 0.01 (0.01–0.02), N=3 | 0.02 (0.01–0.05), N=3 | +0.01 |

Verifier used: minicheck-flan-t5-large.

Claims MiniCheck finds unsupported:

- "As of an April 28, 2026 press release, Navimow reported it had produced its one millionth unit and a sales network of more than 5,000 offlin" · https://www.prnewswire.com/news-releases/segway-navimow-reaches-1-million-units-in-global-cumulative-mass-production-302753898.html · p=0.5
- "The Blade Assembly Plus 3-pack is sold as a discounted add-on with i2 models in the Black Friday 2026 campaign." · https://navimow.com/pages/black-friday · p=0.2
- "A trade publication reports that Navimow has introduced an online-to-offline service for US customers, described for the X3 Series, with pic" · https://www.powerequipmenttrade.com/segway-navimow-launches-online-to-offline-service/ · p=0.16

Disagreements with the Claude judge:

- "Navimow plans Fleet Management software so professional users can monitor and manage multiple mowers remotely." MiniCheck 0.02, judge supported · https://roboticsandautomationnews.com/2026/01/28/segway-navimow-expands-robotic-mower-lineup-for-2026/98318/
- "Navimow's North America general manager, Wayne Kreifels, said the company is empowering regional retail partners with tr" MiniCheck 0.16, judge supported · https://www.powerequipmenttrade.com/segway-navimow-launches-online-to-offline-service/

## 4. Skeptic (CoVe, arXiv 2309.11495) and calibration rules

| Metric | Before | After | Change |
|---|---|---|---|
| Overstated claims (judge) | 22% (18%–29%), N=3 | 7% (0%–21%), N=3 | -15 pts |

## 5. Per-node faithfulness (arXiv 2608.24306)

| Metric | Before | After | Change |
|---|---|---|---|
| touchpoints: items with an error | 3% (0%–8%), N=3 | 3% (0%–5%), N=3 | +0 pts |
| ideate_touchpoints: items with an error | 7% (0%–11%), N=3 | 6% (0%–18%), N=3 | -1 pts |
| account_intel: items with an error | 0% (0%–0%), N=3 | 0% (0%–0%), N=3 | +0 pts |
| journeys_and_match: items with an error | 3% (0%–5%), N=3 | 0% (0%–0%), N=3 | -3 pts |
| rep_kit: items with an error | 0% (0%–0%), N=3 | 0% (0%–0%), N=3 | +0 pts |

Examples:

- touchpoints · uncited_input_reliance: 2027 comes from a source it does not cite: "CES booth (North Hall #9615A) with live demos and prize draw. The 2026 lineup of eight models debuted at the CES boo
- ideate_touchpoints · uncited_input_reliance: 2027 comes from a source it does not cite: "GS1 Code Template on Blade Assembly Plus packs for lot-aware reorder. The Blade Assembly Plus (3 Pack) is a consumab
- ideate_touchpoints · uncited_input_reliance: 18 comes from a source it does not cite: "EU battery-compliance Flowcode on the H2 battery compartment and charging station. H2 units sold through EU specialist

## 6. Binary rubric (DeepResearch Bench II, arXiv 2601.08536)

| Metric | Before | After | Change |
|---|---|---|---|
| Information recall | 88% (88%–88%), N=3 | 92% (88%–100%), N=3 | +4 pts |
| Analysis | 95% (86%–100%), N=3 | 95% (86%–100%), N=3 | +0 pts |
| Presentation | 80% (80%–80%), N=3 | 73% (60%–80%), N=3 | -7 pts |
| All 20 checks | 88% (85%–90%), N=3 | 88% (85%–90%), N=3 | +0 pts |

Failed checks:

- R8: No source older than 12 months is presented as current. · The online-to-offline service is based on a 2025-05-28 article, more than 12 months before the 2026-11-26 brief date. It is labelled "live",
- P5: Draft emails exist for the top ideas and contain no names, numbers or promises missing from the brief. · Drafts exist only for opportunities 2 and 3, and none for the top-ranked quick-start insert. They include figures not in the brief: GoBowlin
- R2: Every opportunity's "What's happening" cites at least one dated source. · Each of the five top opportunities' "What's happening" cites dated sources (some are page dates), and Opp 2 cites 2026-09-11 and 2026-09-08.

## 7. Recommendation rubric (arXiv 2601.12338; realism over novelty, ICLR 2026)

| Metric | Before | After | Change |
|---|---|---|---|
| Actionability (1–5) | 3.79 (3.62–4.00), N=3 | 4.00 (3.86–4.14), N=3 | +0.21 |
| Specificity (1–5) | 4.54 (4.25–4.88), N=3 | 4.46 (4.38–4.57), N=3 | -0.08 |
| Feasibility (1–5) | 3.50 (3.50–3.50), N=3 | 3.68 (3.62–3.71), N=3 | +0.18 |
| Expected impact (1–5) | 3.08 (3.00–3.25), N=3 | 3.10 (3.00–3.14), N=3 | +0.01 |
| Novelty (1–5) | 3.50 (3.25–3.75), N=3 | 3.31 (3.00–3.50), N=3 | -0.19 |
| Non redundancy (1–5) | 4.25 (3.75–4.62), N=3 | 4.10 (4.00–4.14), N=3 | -0.15 |
| Bias (1–5) | 4.04 (4.00–4.12), N=3 | 4.05 (4.00–4.14), N=3 | +0.01 |
| Clarity (1–5) | 4.29 (4.12–4.50), N=3 | 4.17 (4.00–4.38), N=3 | -0.12 |

Generic-idea canary: specificity 1 (pass: ≤ 2).

## 8. Products, clarify, leaks (CRMArena-Pro, arXiv 2505.18878)

| Metric | Before | After | Change |
|---|---|---|---|
| Ideas with correct Flowcode products | 100% (100%–100%), N=3 | 100% (100%–100%), N=3 | +0 pts |
| Leaks in customer-facing text | 0.00 (0.00–0.00), N=3 | 0.00 (0.00–0.00), N=3 | +0.00 |

Clarify step: 6/6 names handled correctly (ambiguous names asked, clear names resolved).

- Apollo: expected question, got question · "Did you mean Apollo Global Management (apollo.com), Apollo GraphQL (apollographql.com), Apollo Tyres, or Apollo Hospitals?"
- Mercury: expected question, got question · "Did you mean Mercury Technologies (mercury.com, fintech), Mercury Systems (mrcy.com, aerospace and defense), Mercury Tabacos (mercury.com.py, cigarettes), or another Mercury?"
- Delta: expected question, got question
- Navimow: expected resolved, got resolved
- Husqvarna Automower: expected resolved, got resolved
- Roborock: expected resolved, got resolved

## 9. Buying committee (practitioner practice, not research)

| Metric | Before | After | Change |
|---|---|---|---|
| Roles with a verified person | not measured | 8% (0%–25%), N=3 | — |
| Roles with a likely person | not measured | 0% (0%–0%), N=3 | — |
| People whose quote is on the page | not measured | 100%, N=1, early | — |

Role fit: awaiting your labels on /evals/label.

## 10. Emails (practitioner practice; Sonnet judge 1–5)

| Metric | Before | After | Change |
|---|---|---|---|
| Personalization (1–5) | 4.00 (4.00–4.00), N=3 | 3.61 (3.33–4.00), N=3 | -0.39 |
| Specificity (1–5) | 4.44 (4.33–4.67), N=3 | 4.17 (4.00–4.50), N=3 | -0.28 |
| Claims sourced (1–5) | 3.11 (2.00–4.33), N=3 | 2.44 (2.00–3.00), N=3 | -0.67 |
| Clarity (1–5) | 3.22 (3.00–3.33), N=3 | 3.39 (3.00–3.67), N=3 | +0.17 |
| Clear ask (1–5) | 3.00 (2.33–3.67), N=3 | 3.00 (2.50–4.00), N=3 | +0.00 |
| Length (1–5) | 4.22 (4.00–4.33), N=3 | 4.67 (4.50–5.00), N=3 | +0.44 |
| Emails over 120 words | 0% (0%–0%), N=3 | 0% (0%–0%), N=3 | +0 pts |
| Top-3 drafts from the grounded template | 0% (0%–0%), N=3 | 22% (0%–67%), N=3 | +22 pts |

Generic-email canary: personalization 1, specificity 1 (pass: ≤ 2).

Email grades (your labels): no grades yet (grade emails 1–5 on /evals/label).

## Ranking (your 0–3 grades)

| Metric | Before | After | Change |
|---|---|---|---|
| nDCG@5 | not measured | not measured | — |
| Precision@5 (grade ≥ 2) | not measured | not measured | — |

## Judge calibration (your labels vs each judge)

- sonnet-support: N=8, TPR 0.75, TNR None, Cohen's kappa 0.0
- minicheck: N=8, TPR 0.875, TNR None, Cohen's kappa 0.0

## Cost and latency

- before: cost p50 $2.96, p95 $3.07; time p50 10.1 min, p95 10.2 min (N=3). Per 1,000 companies: about $2,961 and 17 hours with 10 workers in parallel.
- after: cost p50 $4.26, p95 $4.39; time p50 13.8 min, p95 14.2 min (N=3). Per 1,000 companies: about $4,262 and 23 hours with 10 workers in parallel.
- cheap: cost p50 $3.14, p95 $3.14; time p50 11.2 min, p95 11.2 min (N=1). Per 1,000 companies: about $3,138 and 19 hours with 10 workers in parallel.
- husqvarna: cost p50 $2.70, p95 $2.70; time p50 11.7 min, p95 11.7 min (N=1). Per 1,000 companies: about $2,701 and 19 hours with 10 workers in parallel.
- husqvarna_full: cost p50 $4.09, p95 $4.09; time p50 11.5 min, p95 11.5 min (N=1). Per 1,000 companies: about $4,087 and 19 hours with 10 workers in parallel.

Judge and clarify-check cost for this report: $2.97.
