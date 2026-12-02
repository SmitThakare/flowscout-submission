"""The research behind Flowscout, for the "Papers & results" page. Before = 3 Segway Navimow runs on the v1 pipeline
(docs/evals/report.md, Nov 27 judge pass); final = 3 runs on the final code (docs/evals/final-2026-11-29.md); shipped =
the same final runs after the four-check shipping gate. Each value: mean (range), N=3, unless stated otherwise."""

HEADER = ("Before: 3 runs (v1) · Final: 3 runs (final code) · Shipped: after the 4-check gate. "
          "Judge is a different Claude model, not independent.")
COST_LINE = ("About $4.50 and 13 minutes per company (final runs). Early numbers: one company, N=3 per column; the "
             "judge's own pass-to-pass variation is up to about 8 points.")
RETRIEVAL = [
    {"name": "Flowcode knowledge", "what": "What Flowcode sells", "steps": ["flowcode.com", "Catalog", "Prompt",
                                                                             "Code check"],
     "facts": [("< 12,000", "characters of catalog summary in every prompt"),
               ("100%", "product names checked in code; 0 leaks"),
               ("Number + link", "required on every case study code picks")]},
    {"name": "Company facts", "what": "What the company is doing now", "steps": ["Search", "Fetch",
                                                                                "Read around quote", "Gate"],
     "facts": [("≤ 23", "searches per company, planned by channel"),
               ("~1,500", "characters read around each quote; the judge reads ~3,000"),
               ("4 of 4", "checks a claim must pass to ship")]},
]
RETRIEVAL_LEAD = "Every fact a rep reads is retrieved, quoted and checked against its source page."
RETRIEVAL_FOOT = ("Why no vector database: the catalog fits in one prompt, so search could only miss the right "
                  "product, and company pages are new on every run. Vector search comes in when the catalog or "
                  "past runs outgrow a prompt.")
CAPTION = ['Measured on Segway Navimow: 3 final runs; each card shows the best run (averages and v1 comparison in '
           'Full results). "Shipped" = claims that passed the 4-check gate.',
           "Judge: a different Claude model (not independent); its scores vary up to ~8 points between passes. "
           "Cost: about $4.50 and 13 minutes per company."]
TRIGGER_LINE = ("Segment triggers (added after the final eval): 2 ideas on de29, 4 claims, 4 supported, 0 overstated; "
                "not in the cohort numbers.")

PAPERS = [
    {"title": "On-Device Deep Research at 4B", "who": "Chaganti", "venue": "arXiv, 2026",
     "url": "https://arxiv.org/abs/2607.12257", "arxiv": ["2607.12257"],
     "about": "Research agents write more faithfully when they read more of each source page, not a short snippet.",
     "built": "The writers read about 1,500 characters of the real page around every quote.",
     "metric": "Claims supported by their source page", "result": "89%", "shipped": "100%",
     "full": "78% → 83% (before 71–87%, final 70–89%) · shipped 100% (by construction)",
     "means": "Most statements in a plan check out against the page they cite; the gate ships only those that do."},
    {"title": "Cited but Not Verified", "who": "Onweller et al.", "venue": "arXiv, 2026",
     "url": "https://arxiv.org/abs/2605.06635", "arxiv": ["2605.06635"],
     "about": "Deep-research agents often cite pages that don't support the claim; each citation should be checked.",
     "built": "Every claim gets four checks: the link works, it's relevant, it states the fact, and it's dated "
              "within 12 months.",
     "metric": "Claims passing all four checks", "result": "79%", "shipped": "100%",
     "full": "46% → 67% (before 42–50%, final 57–79%) · shipped 95% (92–100%)",
     "means": "Fewer dead links and stale or off-topic sources reach a rep."},
    {"title": "MiniCheck: Efficient Fact-Checking of LLMs on Grounding Documents", "who": "Tang, Laban, Durrett",
     "venue": "EMNLP 2024", "url": "https://arxiv.org/abs/2404.10774", "arxiv": ["2404.10774"],
     "about": "A small local model checks facts against a document almost as well as GPT-4, at a fraction of the cost.",
     "built": "A free, local second fact-checker; only hard cases go to the paid judge.",
     "metric": "Claims the local checker finds supported", "result": "71%", "shipped": "75%",
     "full": "57% → 70% (before 53–65%, final 68–71%) · shipped 65% (57–75%)",
     "means": "A second check agrees the plans got more accurate, for $0. It is stricter than the judge on what the "
              "gate ships, so the two still disagree on some claims."},
    {"title": "Chain-of-Verification Reduces Hallucination in Large Language Models", "who": "Dhuliawala et al. (Meta)",
     "venue": "arXiv, 2023", "url": "https://arxiv.org/abs/2309.11495", "arxiv": ["2309.11495"],
     "about": "A model that questions its own draft and answers from the evidence makes fewer things up.",
     "built": "A skeptic step re-checks every sentence of an idea against its evidence and tones down overclaims.",
     "metric": "Overstated claims", "result": "11%", "shipped": "0%",
     "full": "22% → 12% (before 18–29%, final 11–15%) · shipped 0%",
     "means": "Ideas say \"plans to\" when a source says plans, not \"launched\": safer to send to a prospect."},
    {"title": "Who is the Agent to Blame? Localizing Faithfulness and Citation Mistakes in Agentic Deep Research",
     "who": "Hirsch et al.", "venue": "EMNLP 2026", "url": "https://arxiv.org/abs/2608.24306", "arxiv": ["2608.24306"],
     "about": "Most errors in a final report start at one step; checking each step's output finds where.",
     "built": "Each step's output is checked against its own inputs, and any number no source states is removed.",
     "metric": "Errors in opportunity writing", "result": "0%",
     "full": "Opportunity writing 3% → 1% (before 0–5%, final 0–4%) · idea writing 7% → 0%",
     "means": "Almost no invented numbers in the ideas that reach a rep."},
    {"title": "DeepResearch Bench II", "who": "Li et al.", "venue": "arXiv, 2026",
     "url": "https://arxiv.org/abs/2601.08536", "arxiv": ["2601.08536"],
     "about": "Grade research reports with many simple yes/no checks instead of one overall score.",
     "built": "20 yes/no checks on every plan: recall, analysis and presentation.",
     "metric": "Checks passed (full plan)", "result": "90%",
     "full": "Full plan 88% → 87% (before 85–90%, final 85–90%) · verified-only plan 78% (75–80%)",
     "means": "Holds steady: the accuracy gains didn't cost completeness or readability.",
     "tradeoff": "Trade-off: scored on the verified-only plan (after the gate) it is 80%: dropping "
                 "unverified claims costs completeness."},
    {"title": "Actionable Advice (8-dimension rubric) + The Ideation-Execution Gap",
     "who": "Bhandari et al.; Si, Hashimoto, Yang", "venue": "arXiv, 2026; ICLR 2026",
     "url": "https://arxiv.org/abs/2601.12338", "arxiv": ["2601.12338", "2506.20803"],
     "about": "Ideas that sound novel often fail when executed; rank by how realistic and actionable they are.",
     "built": "Ranking weighs feasibility and actionability, not novelty.",
     "metric": "Actionability · Feasibility (out of 5)", "result": "4.0 / 5 · 3.6 / 5",
     "full": "Feasibility 3.50 → 3.54 (final 3.50–3.62) · actionability 3.79 → 3.88 (final 3.75–4.00)",
     "means": "The top ideas are ones a rep can actually pitch; a small gain, within judge noise."},
    {"title": "CRMArena-Pro", "who": "Huang et al. (Salesforce)", "venue": "arXiv, 2025",
     "url": "https://arxiv.org/abs/2505.18878", "arxiv": ["2505.18878"],
     "about": "Business agents need checks for the right product, asking when unsure, and not leaking private data.",
     "built": "Checks that each idea names real Flowcode products, asks when a company name is ambiguous, and never "
              "leaks internal data.",
     "metric": "Correct products · clarifying questions · leaks", "result": "100% · 6 of 6 · 0",
     "full": "100% · 6 of 6 · 0 in every run: products and leaks before and final, N=3 each; clarify: 6 fixed cases (Nov 27)",
     "means": "Every idea names a real Flowcode product, and nothing internal reaches a prospect."},
    {"title": "Buying committee and owner per idea", "who": "Sales practice", "venue": "Practitioner practice, not a "
     "paper", "url": "", "arxiv": [],
     "about": "B2B deals are won through the person who owns the touchpoint, not a generic contact.",
     "built": "A roster of the company's people from public sources and Apollo; each idea gets an owner by idea "
              "type and region.",
     "metric": "People found: confirmed (public source) · likely (Apollo)", "result": "5 confirmed · 14 likely",
     "full": "Per run 4–5 · 14; final runs: 13 of 55 people confirmed (public source), 42 likely (Apollo)",
     "means": "Reps get a named owner for most ideas; most names are still Apollo suggestions to confirm."},
    {"title": "Shipping gate (our addition)", "who": "Flowscout", "venue": "Our addition, not a paper", "url": "",
     "arxiv": [],
     "about": "A plan should only show claims that pass every check, and say what it left out.",
     "built": "A claim ships only with its quote on the page (or a live navimow.com page fetched in the last 30 days), "
              "a date within 12 months, a judge verdict \"supported\" and no \"overstated\"; the rest move to a folded "
              "\"Unverified (not counted)\" list and out of the score.",
     "metric": "Shipped claims judged supported", "result": "100%",
     "full": "Generated → shipped (final, N=3): faithfulness 83% → 100% · overstated 12% → 0% · all checks "
             "62% → 95% · 35% (26–48%) moved to Unverified",
     "means": "What a rep reads is checked; about a third of what the agent wrote is held back as unverified."},
]
