# References: research behind Flowscout's design

Each paper below shaped one part of the agent. The README's "Design grounded in research" section links here.

## 1. Architecture: deep research agents

| Paper | Link | What it says | How Flowscout uses it |
|---|---|---|---|
| Deep Research: A Survey of Autonomous Research Agents (Zhang et al., Aug 2025) | https://arxiv.org/abs/2508.12752 | Pipeline = planning → question developing → web exploration → report generation | Graph: resolve → research (by channel) → source_check → match → rank → output |
| Deep Research Agents (arXiv 2506.18096) | https://arxiv.org/abs/2506.18096 | DR agents call tools via toolkits or standard interfaces like MCP | Future: expose Flowscout as an MCP tool for Flowcode sales/RevOps |
| Deep Research: A Systematic Survey (Shi et al., Nov 2025) | https://arxiv.org/abs/2512.02038 | Roadmap, components, implementation techniques, open challenges | General reference for design choices and open problems |
| Plan-and-Act (arXiv 2503.09572) | https://arxiv.org/abs/2503.09572 | Separate planning from execution for long-horizon tasks | Plan channel queries first, then run research in parallel |
| DRAGged into Conflicts (arXiv 2506.08500) | https://arxiv.org/abs/2506.08500 | Detecting and handling conflicting sources in search-augmented LLMs | Flag conflicting signals; lower confidence instead of picking one silently |
| DeepResearch Bench (arXiv 2506.11763) | https://arxiv.org/abs/2506.11763 | Benchmark for deep research agents | Model for our golden-set evals |
| DeepResearchGym (arXiv 2505.19253) | https://arxiv.org/abs/2505.19253 | Reproducible evaluation sandbox for deep research | Cache/snapshot sources so eval runs are reproducible |

Curated list: https://github.com/ai-agents-2030/awesome-deep-research-agent

## 2. Grounding: every claim has a source

| Paper | Link | What it says | How Flowscout uses it |
|---|---|---|---|
| Generation-Time vs. Post-hoc Citation (Saxena et al., arXiv 2509.21557) | https://arxiv.org/abs/2509.21557 | Recommends retrieval-centric, post-hoc citation first for high-stakes use; retrieval drives attribution quality | Dedicated `source_check` node after research (URL loads, quote present, ≤12 months) |
| FRONT: Fine-Grained Grounded Citations (arXiv 2408.04568) | https://arxiv.org/abs/2408.04568 | Select supporting quotes first, then generate conditioned on them | Every signal stores `quote`; opportunities are written from quotes only |
| ALCE benchmark (Gao et al., 2023) | https://arxiv.org/abs/2305.14627 | Citation recall and precision, checked with an NLI model | Eval metrics: citation precision/recall per opportunity |
| Attribution, Citation, and Quotation survey (arXiv 2508.15396) | https://arxiv.org/abs/2508.15396 | Taxonomy across 134 papers and 300 evaluation metrics | Reference for choosing eval metrics |
| Automatic Evaluation of Attribution by LLMs (Yue et al., arXiv 2305.06311) | https://arxiv.org/abs/2305.06311 | Attribution error types; automatic checks via prompting LLMs or fine-tuned small models | Cheap model (Haiku) as the attribution checker |
| CiteGuard (arXiv 2510.17853) | https://arxiv.org/abs/2510.17853 | LLM-as-a-judge alone is unreliable for citation checks | Pair LLM judge with deterministic checks (quote string match on fetched page) |

## 3. Applied: B2B sales and lead generation

| Paper | Link | What it says | How Flowscout uses it |
|---|---|---|---|
| A review of AI-based business lead generation: Scrapus as a case study (Frontiers in AI, 2025) | https://www.frontiersin.org/journals/artificial-intelligence/articles/10.3389/frai.2025.1606431/full | RL + transformer NLP + knowledge-enhanced analysis can automate B2B lead generation from web data | Supports segment mode: discover and qualify brands at scale |
| LLM-Powered Agents for B2B Sales Pipeline (INFORMS 2025 poster) | https://matthewalanham.github.io/Students/2025/2025_INFORMS_LLM-Powered_Agents_for_B2B_Sales_Pipeline.pdf | Compares AI agents vs human-led pipeline stages; seeks the right automation/human balance | Human-in-the-loop: agent drafts leads, rep reviews before HubSpot |

## One-line summary for the README

> Flowscout follows the deep research pattern (plan → search → synthesize), checks citations after drafting (post-hoc citation), writes from quotes (FRONT), and is evaluated with citation precision and recall (ALCE).
