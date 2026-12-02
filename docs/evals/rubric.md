# Account-plan rubric (binary)

Twenty yes/no checks a reviewer can verify from the brief alone, in the three dimensions of DeepResearch Bench II
(Li et al., arXiv 2601.08536): Information Recall, Analysis, Presentation. That paper scores each rubric item
independently as pass/fail; even its strongest deep-research systems pass fewer than 50% of their rubrics. It reports
how closely its judge model agrees with human labels (Gemini-2.5-Pro: 91.75% accuracy on 10 reports); it does not
compare binary with holistic scoring, so we claim neither.

The judge (Sonnet) writes its reasoning before each yes/no. Lines below are parsed by `flowscout/evals/rubric.py`:
`- [group] id: check`.

## Information Recall
- [recall] R1: Names at least two of the company's campaigns or initiatives from the last 12 months, each with a date.
- [recall] R2: Every opportunity's "What's happening" cites at least one dated source.
- [recall] R3: Names how the company sells: its own site and at least one named retailer, dealer or distributor.
- [recall] R4: Names the company's product lines or flagship products.
- [recall] R5: Identifies at least one live or upcoming campaign, event or launch with a date.
- [recall] R6: Lists at least one public contact with a title and a source.
- [recall] R7: Names at least one partner (retailer, distributor, sponsor or agency).
- [recall] R8: No source older than 12 months is presented as current.

## Analysis
- [analysis] A1: Each opportunity explains why Flowcode fits that specific touchpoint.
- [analysis] A2: Opportunities name only real Flowcode products (Flowcodes, FlowHubs, FlowID, Smart Rules, FlowURLs, GS1 Code Templates, Conversion Pixel, CRM sync and similar).
- [analysis] A3: The top-ranked or lead opportunity is tied to something live or upcoming, not a past event.
- [analysis] A4: The opportunities are specific to this company, not generic advice that would fit any brand.
- [analysis] A5: FlowID volumes state their inputs and are labelled as estimates.
- [analysis] A6: No two opportunities are the same play on the same touchpoint.
- [analysis] A7: Where evidence is thin or dates are unclear, the brief says so.

## Presentation
- [presentation] P1: A rep can see the next action (who, what, when) near the top of the brief.
- [presentation] P2: Each top opportunity names a buyer or role to approach.
- [presentation] P3: Sources are linked next to the claims they support.
- [presentation] P4: Estimates and model notes are visibly labelled as such.
- [presentation] P5: Draft emails exist for the top ideas and contain no names, numbers or promises missing from the brief.
