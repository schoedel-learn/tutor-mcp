# Design note: declined responses ("Not sure") as a first-class disposition

**Status:** design draft for the schoedel-learn fork · 2026-12-17
**Source:** Hosty Tutor Adaptation Ledger, rule 8 (deployed in Hosty v1.1.16 → v1.1.17)
**Files inspected:** `tools/interaction.go`, `tools/interaction_apply.go`, `tools/tools.go`, `algorithms/bkt.go`, `engine/bkt_policy.go`, `engine/mastery_status.go`, `engine/calibration_policy.go`

## Problem

Hosty Tutor presents a final **Not sure** option on every scored item. Its instruction,
not the engine, defines the semantics:

- it counts **against** mastery — recorded with `success=false` so the mastery estimate
  falls as it would for a wrong answer;
- it is **misconception-exempt** — never tagged as a misconception, never counted
  toward the twice-rule;
- after **two in-session declines on one concept**, the tutor teaches before re-testing.

The engine cannot represent this. `record_interaction` accepts only `success` (bool)
plus optional `misconception_type` / `misconception_detail`; the server ignores those
fields only when `success=true`. As a result:

1. A decline is indistinguishable from a wrong answer in persisted interaction history,
   open-learner-model views, misconception queries, alerts and replay.
2. A host that tags a declined answer with a misconception is accepted, because
   `success=false` permits the tag.
3. The "two declines in one session → re-teach" rule is prompt-only; other MCP clients
   have nothing to rely on.

## Proposal

Add an optional enum `response_disposition` to `record_interaction`:

| Value | Meaning |
|---|---|
| `""` (omitted) | Legacy behaviour: infer from `success` (correct if true, incorrect if false) |
| `correct` | Learner answered and the response was correct |
| `incorrect` | Learner answered and the response was wrong |
| `declined` | Learner selected the not-sure option |

Register the closed vocabulary in `toolInputEnums` (`tools/tools.go`), matching how
`error_type` is pinned.

### Default semantics for `declined`

| Aspect | Behaviour | Rationale |
|---|---|---|
| Mastery (BKT) | Same observation branch as incorrect; learning transition applied when the activity type is a learning opportunity | Hosty rule 8: declining to demonstrate mastery is evidence of not yet having mastered it; closes the "decline every hard item" exploit |
| Misconception fields | Rejected when `response_disposition=declined` (correctable error naming the constraint); no misconception record, frequency or active/resolved status | A decline is an unformulated gap, not a wrong mental model (Hosty rule 8) |
| Evidence claims | Never counts as retained, demonstrated or transferred evidence; cannot pass a mastery challenge or transfer probe | The learner did not answer |
| FSRS | Treated as a failed review (lapse) exactly as an incorrect answer is today | Consistent with "counts against mastery"; document as explicit policy |
| Session signal | Per-concept session count exposed; two declines on one concept in a session produce the re-teach flag in the next activity context | Hosty rule 8's teach-before-retest rule becomes engine state |
| Legacy clients | Omitted field behaves exactly as today; no backfill | Backward compatible |

## Storage and interfaces

- `models/`: add a disposition field and constants to the interaction model
  (`ResponseDisposition`, `ResponseDispositionCorrect`, `ResponseDispositionIncorrect`,
  `ResponseDispositionDeclined`).
- Schema: add `response_disposition TEXT NOT NULL DEFAULT ''` to `interactions`
  (SQLite + Postgres migration path).
- `tools/interaction.go`: add the param, validate the enum, require
  `success == false` for `declined` (or derive it and reject a contradiction), reject
  misconception fields on a declined call.
- `tools/interaction_apply.go`: persist the disposition in the interaction and the
  observation snapshot; route `declined` through the incorrect observation branch.
- `tools/learner_state.go` / `engine/olm.go`: expose `declined_count` per concept
  separately from misconception counts.
- `get_misconceptions`: unchanged — a decline never has a misconception row.
- Replay and decision traces: add the disposition to the observation keys.

## Why not the alternatives

- `error_type="not_sure"` or a notes string: untyped, unvalidated, invisible to
  queries, OLM and alerts.
- "No evidence" (skip the BKT update): Hosty tried it and rejected it — it rewards
  declining hard items and breaks the honest-record incentive.
- Treating a decline as success: loses the signal entirely.

## Acceptance criteria

- A declined response lowers mastery exactly as an incorrect answer does from the same
  state (unit test on the BKT path).
- `declined` with `misconception_type` or `misconception_detail` is rejected with a
  correctable error naming the constraint.
- `get_misconceptions` returns no row after a declined response.
- Learner-state progress exposes declined counts separately from misconceptions.
- Two declined responses for one concept in one session produce the re-teach signal in
  the next activity context.
- `success=false` with no `response_disposition` behaves exactly as today (regression).
- Idempotency and existing schema-validation tests pass.

## Notes and open questions

- The field is additive and opt-in; no client is required to use it.
- Naming follows the `disposition` vocabulary already used in `adminapi/assessment_review.go`.
- Open: should `declined` be allowed with `attempt_id` + `rubric_score` (a submitted
  assessment where the learner selected Not sure)? Recommendation: yes, with a zero
  rubric score, with the disposition overriding misconception fields. This needs
  validation rules in the attempt-evaluation path.
- Open: should the twice-in-session signal be a dedicated alert or a pedagogical-contract
  field only?
