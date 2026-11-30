# OLS Patroller — Specifications

OLS Patroller is a proactive, non-deterministic SRE agent ("resident SRE") for
OpenShift/Kubernetes clusters: on a schedule, an LLM agentically explores a cluster
**read-only**, validates reality against a persistent markdown **wiki** (its memory),
rewrites the wiki, and notifies a human (console / apprise sinks) about anything it thinks is
wrong. These specs cover the current single-file PoC (`patrol.py`) and its planned
evolution.

Tracked as [OLS-4439](https://redhat.atlassian.net/browse/OLS-4439) (research spike).
Roadmap work lives in [GitHub issues and
milestones](https://github.com/thoraxe/ols-patroller/issues) — spec files reference
issue numbers with `[PLANNED: #N]` markers.

## Structure

| Layer | Path | Purpose |
|---|---|---|
| **what/** | `.ai/spec/what/` | System contracts. What the system must do — behavioral rules, tool-guard contract, data formats, configuration surface. |
| **how/** | `.ai/spec/how/` | Codebase map. How the code is organized — module map, engine wiring, reporting pipeline. |
| **decisions/** | `.ai/spec/decisions/` | Architecture decision records (`NNNN-slug.md`). |
| | `.ai/spec/glossary.md` | Domain vocabulary. |
| | `.ai/spec/constraints.md` | Cross-cutting project constraints. |

## Scope

Covered: `patrol.py` (the entire implementation), its runtime artifacts
(the wiki directory — `wiki/cluster-wiki.md` and its git repo [DONE: #3]), the
in-cluster image artifacts (repo-root `Containerfile` + `requirements.txt`, #1),
the in-cluster deployment manifests (repo `manifests/` kustomize root + the
post-merge image CI at `.github/workflows/image.yml`, #2),
`docs/prior-art.md` positioning, and planned behavior tied to
GitHub issues.

Out of scope: the OpenShift Lightspeed (OLS) service itself, AgenticRun internals,
the contents of any observed cluster, and the k8sgpt/HolmesGPT ecosystems
(positioning only — see `docs/prior-art.md`).

## Audience

AI agents. Content is optimized for precision and machine consumption.

## Quick Start

| Task | Start here |
|---|---|
| Understand the system | `what/system-overview.md` |
| What one patrol does | `what/patrol-engine.md` |
| Read-only safety guarantees | `what/safety-model.md`, `what/kubectl-guard.md` |
| The wiki (agent memory) contract | `what/wiki-memory.md` |
| The in-cluster container image | `what/container-image.md` |
| Run it in-cluster (manifests + CI-published image) | `what/in-cluster-deployment.md` |
| Report & notification formats | `what/reporting-notifications.md` |
| Prevent data exfiltration (egress allowlist) | `what/egress-control.md` |
| Reference an operator's runbooks (external docs) | `what/runbooks.md` |
| Where code lives | `how/project-structure.md` |
| How the deepagents engine is wired | `how/agent-engine.md` |
| How the typed report is produced | `how/reporting-pipeline.md` |
| Why things are this way | `decisions/` |

## Cross-Reference

| what/ | how/ |
|---|---|
| `what/patrol-engine.md` | `how/agent-engine.md` |
| `what/reporting-notifications.md` | `how/reporting-pipeline.md` |
| `what/kubectl-guard.md`, `what/wiki-memory.md` | `how/project-structure.md` (all symbols live in `patrol.py`) |
| `what/container-image.md` | `how/project-structure.md` (Containerfile + `requirements.txt` path entries) |
| `what/in-cluster-deployment.md` | `how/project-structure.md` (`manifests/` + `.github/workflows/` path entries) |
| `what/egress-control.md` | `how/project-structure.md` (the egress derivation/render symbols + the `--egress-policy` mode) |
| `what/runbooks.md` | `how/agent-engine.md` (the in-memory runbook file the agent reads) + `how/project-structure.md` (the runbook symbols) |

A row that maps planned behavior points at the `how/` file the implementation
commit syncs. The symbol inventory does not exist before that commit.

## Writing rules

The human reviewer approves behavior from the specs. New and changed text follows
these rules. ASD-STE100 (Simplified Technical English) is the model.

1. Write a maximum of 20 words in a rule or an instruction. Write a maximum of 25
   words in a description. A description is text that is not a rule, an
   instruction, or an example.
2. Write one idea in each sentence.
3. Use the active voice. Write "The patrol writes the wiki", not "The wiki is
   written".
4. Use the simple present, past, and future. Do not use the perfect tenses.
5. Use one word for one thing. Use the word that `glossary.md` gives.
6. Use simple, common words. Write "use", not "utilize". Do not use idioms or
   slang.
7. Put technical names in `code` style. Explain each name at first use, or link
   to `glossary.md`.
8. Put the plain rule first. Put exact fields and limits after it.
9. Every behavioral rule must be testable.
10. Write what the change will not do.
11. Keep every table row at most 500 characters. Put longer detail in a
    bulleted list below the table.
12. Keep each table cell on one line. Escape a literal `|` as `\|`. Use the same
    number of cells in every row of a table block. A pipe inside a code span is
    still a separator.
13. Keep each non-fenced line at most 500 characters in `.ai/spec/` (except the
    gitignored `verification/` reports) and the top-level docs.
14. Put behavior in `what/`. Put function names, signatures, and module internals
    in `how/`. Put history and rationale in `decisions/`.
15. Never change a rule's meaning in a readability edit. A wording change that
    alters behavior needs its own spec-first PR. A readability PR states what it
    moved and what it rewrote.

Rules 11–13 apply outside fenced code blocks to every `.ai/spec/` file and the
top-level docs. Rules 1–10 and 14–15 apply to new and changed text in `what/`
files, `glossary.md`, `constraints.md`, the ADRs, and the PR body. A `how/` file
uses the same sentence rules with the exact names from the code.

Rules 11–13 are pinned by `tests/test_spec_docs.py`. Rules 14–15 are
review-checked. Rule 11's table-row cap is the row half of rule 13's line cap.

The line cap in rule 13 covers every `.ai/spec/` file and the top-level docs
(`README.md`, `ARCHITECTURE.md`, `AGENTS.md`). The gitignored `verification/`
reports are exempt. The #124 cleanup [DONE: #124] brought the corpus under rules
11–13.
Moving existing code-map detail out of `what/` is deferred: rule 14 applies to
new and changed text, and existing signatures are contract text. A line over the
cap splits into a short table row plus a bulleted list below the table, or into
wrapped prose.

When a spec PR touches a rule, simplify that rule and its immediate neighbors in
the same section. Do not migrate whole files for the sentence rules. Rules 11–13
are the exception: the #124 cleanup brings the existing corpus under them.

## Conventions

- **Rule numbering:** behavioral rules are numbered sequentially within each what/
  file. Numbers are stable identifiers — do not renumber when a rule is removed (leave
  a gap) or inserted (use sub-numbers like 16a, 16b). This keeps external references
  (issue comments, PR descriptions) valid.
- **Planned changes lifecycle:** unimplemented behavior is marked `[PLANNED]` or
  `[PLANNED: #N]` inline next to the rule it affects (tickets are GitHub issues).
  Under the spec-first PR workflow (`AGENTS.md`), planned behavior is **fully
  specified before implementation**: `/skill:spec-first` expands the marker into
  complete, testable contract rules plus failing tests; a human approves the spec;
  a context-clear agent (`/skill:spec-implement`) implements and flips the marker to
  `[DONE: #N]`. `[DONE]` markers are cleanup candidates — remove them in a
  subsequent pass once the rule text fully reflects the shipped behavior. In Planned
  Changes tables, strike through completed entries (`~~#N~~`) rather than deleting
  them, so readers can see what changed recently.
- **Constraints:** component-specific constraints go in the relevant what/ file's
  Constraints section, co-located with behavioral rules. Cross-cutting project-wide
  rules live in `constraints.md`. Development conventions go in `AGENTS.md`.
- **Authority:** what/ specs are authoritative for behavior. how/ specs are
  authoritative for implementation. When they conflict, what/ wins.
- **When to create a new file vs. extend an existing one:** if the new concern has its
  own lifecycle, configuration surface, and can be understood independently, it gets
  its own file. If it's a capability added to an existing component, it goes in that
  component's file.
