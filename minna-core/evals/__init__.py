"""Offline three-layer evaluation for the Dr Minna brain (Phase 4, Spec D-10 / SCN-21~23).

Three layers, one command (``python -m evals.run_eval``):

- retrieval   — the golden question set (``datasets/retrieval_golden.yaml``) is
  probed against a tree's ``retrieve_context_deep``; Recall@3 plus the hit URI
  of every question.
- memory      — the replayed dialogue's six-slot facts are checked against what
  the commit pipeline actually wrote (``memory_diff.json`` counts + the
  durable-facts document): hallucination rate and six-slot coverage. The
  pre-change baseline has no long-term memory, so its memory layer is
  recorded as ``not_applicable`` plus a six-slot coverage reference from the
  existing 2-hour session summary (Spec D-10 / FC-10).
- replies     — the replayed dialogue is judged for faithfulness (domestic
  LLM judge, ``judge.py``) and gated by the SAME rule redlines the brain uses
  (``minna.brain.prompts``); the four dialogue-failure classes are counted.

The three-state gate (``gate.py``): PASS / FAIL / UNDETERMINED. Empty
thresholds (``datasets/thresholds.yaml``, FC-10) always mean UNDETERMINED —
never a pass. Redline hits are a hard gate: one hit fails the whole run.

Privacy redline: only the synthetic cases in ``datasets/`` are replayed.
Artifacts under ``docs/reports/eval/`` carry synthetic content, counts, ids and
reason codes only — never a real parent transcript or memory body, never a
credential.

Layout note (plan Phase 4): the datasets directory is ``datasets/`` on
purpose — ``.gitignore`` ignores every directory named ``data/``.
"""
