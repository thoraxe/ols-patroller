# 0046. Retune the report bounds on the #137 soak

Date: 2026-12-16 · Status: proposed

> Amends the values of [0036](0036-retune-the-report-bound-to-28k.md)
> (`REPORT_MAX_TOKENS` 28000) and [0045](0045-chunked-reporting-pass.md)
> (`REPORT_PATROL_TOKENS` 60000). Everything else in both records — the
> per-call-shape split, the chunked pass, the 900 s request bound, the
> budget's accounting and stop semantics — stays in force. This record
> exists because ADR 0034's rule holds for every retune: a retune is a
> spec change with a fresh soak, never a hotfix.

## Context

The #137 chunked pass merged and was deployed to ols-demo-2
(`sha-bc8605d`, `glm-5-3`). Four patrols ran. The machinery behaved as
specced — per-call labels, per-call retries, budget accounting, graceful
degradation, the wiki-repair net recovering 3 of 4 patrols — but the
soak's numbers say both new bounds are wrong for this model:

| Patrol | Failed calls (all `out 28000, bound 28000`) | Elapsed | Spend | Budget stop |
|---|---|---|---|---|
| 186 | wiki chunk 1 ×2 | 281/266 s | 72,548 | no |
| 187 | wiki chunk 1 ×2 + wiki-repair ×2 | 215/186/188/196 s | 73,287 | no |
| 188 | wiki chunk 1 | 179 s | 82,509 | **yes** |
| 189 | report head + wiki chunk 1 | 210/194 s | 66,620 | **yes** |

Three facts drive the retune:

1. **The per-call bound, not the clock, binds.** Every failed call
   exhausted 28000 completion tokens at 179–281 s — far inside the ~900 s
   gateway window. The pre-#137 504s (901–902 s) are gone; the truncations
   remain.
2. **The model can finish a call under the bound.** The wiki-repair
   calls that parsed completed at `out` 15,511–23,317. The chunk calls
   need more than 28000. Chunking shrank the required emission (~2.5k
   tokens per chunk) but not the model's reasoning appetite — the
   reasoning baseline spends the whole allowance before emitting.
3. **The patrol budget is exceeded every patrol** (66–83k vs 60000), and
   the stop fired on 2 of 4 — cutting the chunk sequence short and
   pushing recovery onto the wiki-repair net, which was designed as a
   last resort, not the report path.

A feedback risk compounds: the over-budget prune instruction rides the
chunk calls that never complete, so the wiki grew 20,122 → 21,865 chars
across the four patrols — bigger chunks truncate worse.

## Decision

- **`REPORT_MAX_TOKENS` 28000 → 40000.** The two constraints every value
  must satisfy, restated on the post-#137 measurements: above the
  exhausted bound with headroom (40000 is 43% over the 28000 every
  chunk call exhausted), and inside the window at the slowest rate
  measured on the payload the bound governs — ~100 output tok/s on the
  chunked shape (28000 / 179–281 s), where 40000 needs ~400 s. #101's
  35 tok/s assumption predates the chunked pass; the guard moves to the
  honest planning number for this payload shape.
- **`REPORT_PATROL_TOKENS` 60000 → 100000.** The measured spend under
  the OLD per-call bound already ran 66–83k; with a 40000 per-call
  bound the same patrol shape needs more room. 100000 is the top of the
  50–100k range issue #137 named, and the window guard holds:
  `2 × 40000 ≤ 100000 ≤ 4 × 40000`.

Nothing else moves: `REPORT_TIMEOUT` 900 s, `REPORT_CHUNK_CHARS` 10000,
`REPORT_WIKI_CHUNKS` 3, the budget's accounting/stop semantics, and every
rule-33/7i net are unchanged. The verbatim stop and spend lines follow
their constants (rule 8c's "only the constant may change").

## Consequences

- A chunk call with the observed reasoning appetite gets ~43% more room
  before truncation, and a patrol gets a budget its measured spend
  actually fits — the stop should become the tail event it was designed
  to be, not a 2-of-4 occurrence.
- Worst-case wall time per call rises to ~400 s at 100 tok/s — still
  inside the window; the pre-#137 504 failure mode (a single call
  racing the clock) cannot return at this rate.
- The value is a hypothesis with a required 3–5 patrol soak, exactly as
  ADR 0036 required of #101: chunk calls completing under the bound, the
  budget stop not firing, the spend line stating the budget, and the
  wiki shrinking back under `WIKI_CHAR_BUDGET`. If 40000 still
  truncates, the next rung is another spec change with a fresh soak —
  and the honest question becomes whether `glm-5-3`'s reasoning baseline
  fits any window-bounded call, at which point the lighter-model data
  in issue #137's comments is the operational answer.
