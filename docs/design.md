# Design notes

The detail behind the README's tradeoffs.

## Verify, then ship

- An unverified quote scores 0, and a number no source states is removed.
- A **shipping gate** keeps only claims with the quote on the page (or a company page fetched in the last 30 days),
  a date within 12 months, and a judge verdict "supported" and not "overstated". The rest are folded under
  "Unverified (not counted)" and leave the score; an idea with no claim left is dropped from the plan.
- The gate runs **inside every live run** (`verify_gate`, after `ground`, before `rank`): rank, the emails, the
  brief, Slack and HubSpot only see shipped claims. It fails closed: a judge error or an uncached page means the
  claim does not ship. Verdicts are saved under the run id, so evals read the same decisions.
  Test: `tests/test_live_gate.py`.

## Ranking

- Realism over novelty: feasibility and actionability weigh more than how new an idea sounds.
- Ideas are grouped **Act now** (a live campaign or dated trigger), **Plan next** (confirmed, no current trigger) and
  **Needs confirmation** (rests on an unconfirmed future event, with "Needs: what to confirm"), by score within each.

## Segment triggers

Official rules and events in [industries.md](industries.md), each with its official page, date and exact quote. A
trigger becomes an idea only when a shipped claim shows the company is affected; the idea cites both sources (the rule
and the company fact) and stays under "Needs confirmation" until a source dates the rule for that company. Results:
[evals/triggers-2026-11-29.md](evals/triggers-2026-11-29.md).

## People

- Public, work-related sources only: press releases, newsroom and leadership pages, speaker pages, trade press. Never
  LinkedIn or people-search sites. A person named with a title in a public source is "confirmed (public source)".
- Optional: Apollo People Search (`APOLLO_API_KEY`, no credits) suggests names and titles only, labelled "likely
  (Apollo)", never emails or phones. Apollo masks last names; a masked name is completed only when a public source
  confirms it.
- An unknown person stays "role only".

## Emails

Drafts for review: one per top idea, to that idea's owner, at most 110 words.

1. Dated, sourced activity.
2. One question, specific to the idea.
3. The Flowcode play with a real flowcode.com case study, its number and its link (or "no direct precedent").
4. One pilot with one metric and one date.

A draft that breaks a rule is rewritten once, then replaced by a grounded template.
