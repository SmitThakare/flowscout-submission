# Output schema

## Opportunity
```json
{
  "rank": 1,
  "title": "Shelf QR for 2026 robot mower launch at Home Depot",
  "touchpoint": "retail shelf/display",
  "controlled_by": "brand | retailer | media | partner",
  "lifecycle_stage": "discover | consider | buy | set_up | own | repurchase_refer",
  "whats_happening": "One or two sentences, factual, from the source.",
  "why_flowcode": "Why Flowcode fits, in Flowcode's terms.",
  "flowcode_products": ["GS1 Code Templates", "FlowHub", "FlowID", "Smart Rules"],
  "play_type": "proven | adjacent | new",
  "precedent": {"brand": "Waterpik", "industry": "Retail & CPG", "result": "76% conversion", "source_url": "https://www.flowcode.com/customer-stories/..."},
  "journey_steps": [
    {"order": 1, "touchpoint_id": "tp-1", "action": "Shopper takes the shelf quiz", "flowcode_products": ["FlowHub"], "data_captured": ["quiz answer", "store"]}
  ],
  "sources": [
    {"url": "https://...", "date": "YYYY-MM-DD", "quote": "short exact quote"}
  ],
  "score": 0,
  "score_breakdown": {"recency": 0, "fit": 0, "evidence": 0, "deal_size": 0},
  "fit_rationale": "Why the fit score is what it is.",
  "est_monthly_flowids": {
    "low": 0, "mid": 0, "high": 0,
    "assumptions": [
      {"name": "units_per_year (method)", "value": 0, "source_url": "https://... | null", "is_estimate": true},
      {"name": "reach (method)", "value": 0.0, "source_url": null, "is_estimate": true},
      {"name": "identify_rate (benchmark, discount)", "value": 0.0, "source_url": null, "is_estimate": true}
    ]
  },
  "suggested_package": "e.g., 1 Enterprise unit (20 workspaces + 20K FlowIDs/mo)",
  "buyer_role": "e.g., Director of Retail Marketing",
  "next_step": "One concrete action for the sales rep.",
  "confidence": "high | medium | low"
}
```

- `play_type`: `proven` = Flowcode runs this play in this segment; `adjacent` = proven in another Flowcode industry (`precedent` cites the customer story); `new` = no precedent (`precedent` is null).
- `journey_steps`: ordered touchpoints linked by one FlowID; each `touchpoint_id` is a touchpoint of the run (`tp-*` existing, `new-*` invented). Empty for a single-touchpoint opportunity.
- `est_monthly_flowids`: `mid = units_per_year × reach × identify_rate ÷ 12`, `low = mid × 0.5`, `high = mid × 1.5`. Each assumption carries a verifiable `source_url` (a signal URL for units/reach, a Flowcode customer story for identify_rate) or `is_estimate: true`.

## Scoring (0–100)
- Recency (0–25): newer signal = higher
- Fit (0–30): how directly a Flowcode product solves it
- Evidence (0–25): number + quality of dated primary sources
- Deal size (0–20): estimated FlowIDs / workspaces

## Rules
- Every claim needs a dated source URL + short quote.
- Sources must be ≤ 12 months old unless marked as background.
- Verify the company's current owner/parent.
- Note who controls the touchpoint (brand / retailer / media / partner).
- Thin evidence → mark "low fit", never invent.
- Use Flowcode's product names and terms (docs/flowcode.md).

## Segment leaderboard (segment mode)
```json
{
  "segment": "Home Robotics & Connected Durables",
  "prospects": [
    {"rank": 1, "company": "", "total_score": 0, "top_opportunity": "", "opportunity_count": 0,
     "est_monthly_flowids": 0, "suggested_package": "", "confidence": "high | medium | low"}
  ]
}
```
- `total_score` = sum of the company's opportunity scores (top 5); ties broken by est. FlowIDs.

## Segment insights (segment mode)
```json
{
  "common_touchpoints": [{"touchpoint": "", "companies": [], "sources": []}],
  "white_space": [{"gap": "", "why_it_matters": "", "companies": [], "sources": []}],
  "why_now": [{"trigger": "", "date": "YYYY-MM-DD", "sources": []}]
}
```
- Insights follow the same sourcing rules as opportunities.

## Run outputs
- `outputs/{company}.json` / `.md` — ranked opportunities + run metadata
- `outputs/segments/{segment}.json` / `.md` — leaderboard + insights + per-company links
- Web dashboard, Slack message, HubSpot-ready lead (company + contact role + opportunity as deal)

## Run metadata
```json
{"company": "", "segment": "", "run_at": "", "searches": 0, "tokens": 0, "cost_usd": 0.0, "duration_s": 0}
```
Segment runs add: `companies_discovered`, `companies_run`, `total_cost_usd`, `cost_per_company_usd`.
