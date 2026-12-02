PY ?= .venv/bin/python

.PHONY: test eval eval-free

test:
	$(PY) -m pytest -q

# Before/after report over docs/evals/runs.json -> docs/evals/report.md (judges cost about $1-3)
eval:
	$(PY) -m flowscout.cli evals --full

# Code checks only: $0, no model calls
eval-free:
	$(PY) -m flowscout.cli evals --full --no-judge

# Pick the balanced priority set to label first on /evals/label ($0)
label-set:
	$(PY) -m flowscout.cli evals --label-set
