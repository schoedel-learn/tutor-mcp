# Design note: premature advancement — diagnosis and fix

**Status:** design analysis for the schoedel-learn fork · 2026-12-17
**Question:** why does the tutor advance after a few correct answers, and how can the
fork fix it?
**Files inspected:** `models/collective_weights.go`, `models/learner.go`,
`algorithms/bkt.go`, `algorithms/thresholds.go`, `engine/bkt_policy.go`,
`engine/placement.go`, `engine/concept_selector.go`, `engine/action_selector.go`,
`engine/phase_fsm.go`, `engine/orchestrator.go`, `engine/mastery_status.go`,
`engine/gate.go`, `tools/interaction_apply.go`, `docs/algorithms.md`,
`docs/bkt-parameter-policy.md`

## Short version

Advancement is driven by one signal: the BKT routing estimate reaching
`MasteryThreshold = 0.85`. With the shipped reference parameters (learn 0.15,
forget 0.05, slip 0.10, guess 0.20) and a bootstrap prior of 0.10, **three consecutive
unaided correct practice answers** take a cold concept to 0.898 and out of the
instruction fringe. From the placement prior (0.50), **two** correct answers do it
(0.805 → 0.909). A placement success already sets the concept and all its prerequisites
to 0.82, so **one** further practice correct reaches 0.913 and retires it. A simulated
learner who knows nothing and guesses at 25% on four-option items crosses 0.85 within
40 items **55% of the time**.

This is both an uncalibrated parameter set and a design flaw: the engine already
computes evidence-gated stages (`Retained`, `Demonstrated`) but routing does not use
them. Reaching 0.85 means "estimated", never "mastered" — yet "estimated" is what
removes a concept from instruction and moves the learner on.

## How it happens, with numbers

Reference parameters, learning-opportunity mode (`BKTObserve` then `BKTTransition`):

| Start (source) | After correct answers | Crosses 0.85 at |
|---|---|---|
| 0.10 (new-concept bootstrap, `models/learner.go:76`) | 0.417 → 0.760 → 0.898 | 3rd correct |
| 0.50 (placement prior, `engine/placement.go`) | 0.805 → 0.909 | 2nd correct |
| 0.82 (placement success propagated to a concept and its prerequisites) | 0.913 | 1st correct |
| 0.94 | one failure → 0.680 | — |
| repeated corrects | ceiling ≈ 0.939 | never reaches 0.95 |

Monte Carlo (5,000 trials, independent items, reference parameters, no FSRS, no
intervening reviews; reproduce with `docs/design-notes/premature-advancement-sim.py`):

| Simulated learner | P(cross 0.85 within 40 items) | Median items to first cross |
|---|---|---|
| True master, p(correct) = 0.90 | 100% | 3 |
| Pure guesser, p(correct) = 0.25 on 4-option items | 55% (70% within 60) | 23 (of those who crossed) |

The model's guess probability is fixed at 0.20 for every item, though a four-option
item's true guess rate is 0.25 and a constructed response's is near zero. The model
is not format-aware.

## Root causes (code)

1. **Fixed, unfitted parameters.** `models/collective_weights.go:50`
   (`BKTReferenceParams`: learn 0.15, forget 0.05, slip 0.10, guess 0.20).
   `docs/bkt-parameter-policy.md` calls the estimator "a documented heuristic, not a
   maximum-likelihood fit". New concepts start at mastery 0.10 (`models/learner.go:76`).

2. **Routing reads the estimate directly.** `MasteryThreshold = 0.85`
   (`algorithms/thresholds.go`):
   - concept selector — any concept with mastery ≥ 0.85 is excluded from the
     instruction fringe (`engine/concept_selector.go`, `externalFringeVerified`);
   - phase FSM — INSTRUCTION → MAINTENANCE once every goal-relevant estimate is
     ≥ 0.85 (`engine/phase_fsm.go`);
   - action selector — p ≥ 0.85 with three interactions above the threshold opens the
     high-mastery rotation (`engine/action_selector.go`);
   - `MasteryStatus.Estimated` = p ≥ 0.85 (`engine/mastery_status.go`).

3. **Evidence-gated stages exist but do not gate advancement.** `AssessMasteryStatus`
   computes `Retained` (requires a linked successful recall after `minimumDelayedRecallGap`
   = 24 h) and `Demonstrated` (estimated plus a trusted passed mastery challenge or
   transfer probe). `ReadyForMasteryChallenge` and the `MASTERY_READY` alert use them.
   None of them changes instruction-fringe membership, the phase transition or
   prerequisite unlocking — those use only the estimate. Prerequisite unlocking does cap
   an *unverified* prerequisite at 0.84 (`engine/gate.go`, `PrerequisiteRoutingMastery`),
   but a passed `host_llm` assessment attempt marks it verified.

4. **Placement amplifies it.** `PlacementPrior = 0.50`; one hint-free success moves it
   to 0.82 and this is propagated to the concept and all its prerequisites; a failure
   moves to 0.11; classification stops after at most two items per concept
   (`engine/placement.go`). Hosty's own instruction adds "one placement item per
   tier-1 concept". One lucky answer therefore places a whole prerequisite chain at
   0.82, one step below the routing threshold.

5. **Guess ignores item format and difficulty.** IRT and item-difficulty calibration
   were removed from the runtime (`docs/algorithms.md`); tasks are LLM-generated; there
   is no item bank. `P(guess) = 0.20` is applied to multiple choice and constructed
   response alike. The ceiling under repeated corrects is ≈ 0.939, so Corbett and
   Anderson's 0.95 mastery criterion is unreachable with these parameters — raising the
   threshold alone would stall every learner below it.

6. **Forgetting is per-transition, not time-based.** `P(forget) = 0.05` applies per
   transition; a long absence does not lower the estimate by itself. FSRS decay is
   computed separately and does not feed advancement. Hosty's irregular-access rule 9
   compensates in the prompt only.

7. **The observation is host-graded.** Success comes from the host LLM's own rubric
   evaluation (`evaluation_method = host_llm`). The trust model treats that as
   unverified for claims, yet BKT routing updates from it identically.

## Fix

### P0 — evidence-gated advancement (routing)

Do not retire a concept or unlock successors on `Estimated` alone. Introduce:

`AdvancementReady(cs, status, evidence) = status.Estimated AND (status.Retained OR status.Demonstrated)`

- Apply it where advancement happens: instruction-fringe exclusion, phase maintenance
  entry, high-mastery rotation, prerequisite unlocking.
- A concept that is `Estimated` but not evidence-ready stays in the instruction/practice
  rotation. The action selector schedules a mastery challenge or a spaced confirmation
  instead of moving on.
- `Retained` already requires an assessment-linked successful recall after 24 h;
  `Demonstrated` already requires a trusted passed mastery challenge or transfer probe.
  Both reuse `AssessMasteryStatus`; this is a routing change, not a new model.
- Strong-prior learners are not stuck: a passed mastery challenge in the first session
  retires the concept immediately via `Demonstrated`.

### P0 — item-format-aware guess (calibration)

- Record `item_format` (or `options_count`) on assessment attempts/interactions; host
  supplies it, optional for legacy.
- `P(guess)`: single-answer multiple choice with *k* options = 1/*k* (possibly reduced
  for authored distractors); constructed response = a low constant (e.g. 0.05); keep
  0.20 when the host supplies nothing.
- Keep slip 0.10 and learn 0.15 as defaults. If a ≥ 0.95 criterion is wanted, the
  parameters must change, not just the threshold: the reference-parameter ceiling is
  0.939. The observation audit keys already record `bkt_effective_params`, so changes
  are traceable.
- Allow per-domain BKT parameter overrides in the fork; personal domains are currently
  fixed to the reference (`docs/bkt-parameter-policy.md`).

### P1 — unaided, varied, spaced evidence

- Count only **unaided** successes: `hints_requested == 0` and no worked example or
  lower representation rung shown. Hosty's representation ladder already models the
  rungs; a `support_level` field on `record_interaction` would make it engine state.
- Require at least two unaided successes on distinct occasions (different sessions or
  ≥ 1 day apart), or one passed mastery challenge, before retirement.
- Placement: do not propagate one success to 0.82 across all prerequisites. Cap
  propagated estimates below the routing threshold (e.g. 0.70), or keep them
  "unknown" until the prerequisite itself is served; require two items before
  classifying a concept as known when it unlocks successors.

### P2 — observability and tests

- OLM and replay: expose "estimated but not evidence-ready" per concept and as a count.
- Add a policy-evaluation simulation with known ground truth (per-item correct
  probability, guess model, session schedule) reporting false-advance rate and delayed
  retention per policy. Acceptance example: under the evidence gate, a pure guesser is
  never evidence-ready on in-session answers alone; a true master still advances within
  one delayed session or a passed challenge.
- Pin the current numbers (the tables above) as characterization tests so any
  parameter or threshold change visibly moves them.
- E2E: a correct streak without delayed evidence stays in the instruction fringe; a
  ≥ 24 h linked successful recall retires the concept; a passed mastery challenge
  retires it; prerequisite unlocking uses the same gate; legacy clients unchanged.

## Open questions

- Should evidence-gated advancement be the default in the fork, or opt-in via a
  configuration flag to stay compatible with upstream defaults?
- `Retained` requires an assessment-linked delayed recall. Is a `host_llm` attempt
  enough for the routing gate, or should it accept only trusted (human, external,
  deterministic) evaluation?
- Is `hints_requested` sufficient to mark "unaided", or is a representation-level field
  needed (Hosty rule 5)?
- If placement propagation is capped, does Hosty's "one placement item per tier-1
  concept" policy change?
