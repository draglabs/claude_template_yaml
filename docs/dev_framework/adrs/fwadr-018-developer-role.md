# FWADR-018: Developer role (hands-on, user-in-loop coding)

**Status:** accepted
**Date:** 2026-04-25
**Deciders:** David (template author), Template Developer session

## Context

The framework has a single dispatch model: User ↔ Orchestrator → Executor → merge → QA subagent → Refactor Developer. It is well-suited to autonomous batch work where the user wants to be hands-off. It is poorly suited to work where the user wants to be in the loop — driving the test cadence personally, talking to the coding agent conversationally, calling pivots in real-time.

Three specific frictions surfaced:

1. **Conversational coding has no first-class shape.** The user can talk to a Claude Code session and code with it directly, but doing so leaves the framework's plan ledger behind — Status doesn't flip, branches aren't tracked, the artifacts the framework expects (W-item file references, lessons learned in commits, plan-side Notes) aren't produced. The user-in-the-loop mode exists in practice as ad-hoc work outside the SOP.

2. **Code review for hands-on work.** Orchestrator mode runs a Refactor Developer over every merged item that has passed QA; Developer mode needs the same pass, spawned by the persistent Developer (the user is the QA gate and dispatches nothing).

3. **QA-loop context bloat.** A persistent session linearly accumulates the full feature-build context plus every QA round-trip's investigation, and nothing in the loop sheds that mid-item. `/clear`-per-W-item bounds the cost but burns a full bootstrap reload (~12K tokens of Layer 0+1) per item. `/compact` is cheaper, but only workable if the session has a durable on-disk record to re-establish working state from — the role doc alone is not enough.

## Decision

Add a fourth product-side persistent role, **Developer**, that operates as a parallel mode to Orchestrator dispatch. The Developer is user-invoked, drives one W-item at a time conversationally, builds it behind a feature flag, tests its own work and merges its own PR to `main`, runs a user-mediated QA loop on dev within `merged`, keeps a working log that survives `/compact`, and on the user's QA approval spawns a Refactor Developer subagent for the one code review, which removes the flag ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md)). Its gates are, in order: its own self-test and green CI, the merge, the user's QA approval, the refactor pass. No code review and no QA stands in front of the merge. The Developer remains the persistent owner of each W-item end-to-end.

### Mode field is advisory, not binding

The Developer and the Orchestrator both write Status to `plan.md`. The collision concern is per-W-item, not per-plan: both modes take the same Status path (`pending → in_progress → merged → done`), and the first mode to flip an item `pending → in_progress` owns it through `done`.

A `**Mode**` field in the plan's Executive summary records the Strategist's recommended execution style — `orchestrator`, `developer`, or absent for no recommendation. **The field is advisory.** Either mode can claim any `pending` item on any plan. Per-plan exclusivity (binding Mode, refuse-on-mismatch) was tried and failed in field testing: it locked the Developer out of plans the Strategist had drafted with Orchestrator in mind, even when no W-item had been claimed and no collision was possible. It added friction without reducing collision risk.

Both bootstraps read the field on session start:

- The Orchestrator's STEP 0 MODE AWARENESS (in `orchestrator-bootstrap.md`) reads `Mode`. If `developer` (explicit), it **prompts the user** to confirm proceeding in Orchestrator mode anyway. If `orchestrator` or absent, proceeds normally.
- The Developer's bootstrap (in `developer.md`) reads `Mode`. If `orchestrator` (explicit), prompts the user to confirm proceeding in Developer mode anyway. If `developer` or absent, proceeds normally.

Items lock into a mode at claim time: the claim flip and its attribution line say which mode holds the item. Per-W-item collision is enforced by the claim; no plan-level lock is needed. **Mixed-mode phases are allowed** — a single plan can have some items running under Orchestrator dispatch and others running under Developer mode in parallel. The cost is historical asymmetry (Orchestrator-mode items have no Implementation log; Developer-mode items do), which is tolerable.

Claim attribution lives in the plan's Notes section (`"W-A1 — claimed by Developer YYYY-MM-DD"`), written atomically with the `pending → in_progress` flip. This gives a fresh session unambiguous attribution for in-flight items at every Status.

### State machine: one path, shared with Orchestrator mode

Developer-mode items take the same lifecycle as Orchestrator-mode items:

```
pending → in_progress → merged → done → shipped
              │           (on main behind its flag; QA, then refactor pass outstanding)
              │
              ├─(unblockable)──→ blocked
              │
              └─(acceptance ambiguity; claim)──→ held ──→ in_progress / blocked (Strategist)
```

`merged` means the item is on `main` behind its flag with the user's QA, the refactor pass or both outstanding; `done` means QA has passed and the refactor pass has finished.

**No `qa` state.** User-mediated QA happens inside `merged`, on what `main` deployed to dev (on `main` itself where the project has no dev). `in_progress` exits when the Developer has tested its own work, CI is green and the item's PR merges. A `qa` state would never be observed long enough to matter — the user is personally pushing items through QA, with no automatic bounce and no asynchronous wait.

**Nothing returns from `merged` to `in_progress`.** A QA fail is fixed forward by a new PR to `main` while the item stays `merged`; each fix counts against the item's retries, and at the cap the item is `blocked` with its flag off and nothing reverted. The refactor pass sends nothing back for the Developer to re-code: it acts, or it returns a claim for a new W-item. The merged item is never reverted on the pass's word.

### Merge on the self-test, the user's QA on dev, then a spawned Refactor Developer

When the Developer has built the item behind its flag and tested its own work:

1. **Sync the feature branch with `origin/main` by local rebase.** Conflicts surface to the user before anything lands; if the rebase changed what the Developer tested, it tests again.
2. **Write the Implementation log** on the W-item file, distilled from the working log, and commit it on the feature branch.
3. **Land by PR.** The branch is pushed for the first time when its PR opens — never force-pushed. The PR carries the W-item summary and the self-test; with CI green the Developer merges it and gives the user the link. The self-test and green CI are the only gate in front of this merge.
4. **Plan-write Status flip `in_progress → merged`**, visible to other sessions immediately (§"Developer as fourth Status writer").
5. **The user's QA on dev.** Once dev runs the merge commit the user tries the feature there. A fail is fixed forward by a new PR to `main`; the item stays `merged`.
6. **`/compact` (recommended)** at the user's QA-complete confirmation — collapses the QA-loop journey from session memory; the working log keeps the durable record. Optional, not required for correctness.
7. **Spawn a Refactor Developer subagent** on a branch of its own cut from `main` — the same brief Orchestrator mode uses ([`refactor-developer-brief.md`](../templates/refactor-developer-brief.md)). It gets the fresh-eyes property by being a separate process, not by context manipulation in the same session. It reads the item's whole diff once against the canonical docs and the coding standards, decides per finding before it changes anything and is expected to decline most, fixes what it keeps, trims the tests, runs the scope check, reports each `doc-conflict`, and removes the item's flag in a commit of its own. The Developer remains owner: it spawned the pass, reads the return, lands the pass's PR, files its claims.

The pass has four returns, and the Developer acts on each:

- **A change** — always, for a flagged item: at least the flag's removal. It lands by its own PR. The user checks again what the pass touched, with the feature now on; on their word the PR merges, then `merged → done`.
- **Nothing to change** — only on a `flag: none` item; no PR; `merged → done`.
- **A `doc-conflict`** — the code follows the user's instruction and an ADR says otherwise. The Developer never re-codes; it rewrites the ADR or asks ([FWADR-027](fwadr-027-living-architecture.md)).
- **Something it cannot settle** — a wrong approach, a change of scope, a doc that must change. The Developer files a claim for a new W-item; the item still goes to `done`.

The Implementation log lands on `main` with the item's merge, so it is part of the diff the Refactor Developer reads. The working log is not.

### Developer as fourth Status writer

Status writers expand from three to four:

- **Orchestrator** — owns Orchestrator-mode transitions (unchanged).
- **Integrator-QA** — owns `in_progress → held` in batch mode (unchanged).
- **Strategist** — owns `held → in_progress / blocked` (unchanged).
- **Developer** — owns Developer-mode transitions: `pending → in_progress`, `in_progress → merged` (with the item's PR merge), `in_progress → held` (rare), `in_progress → blocked`, `merged → blocked` (retry cap), `merged → done` (QA passed and refactor pass finished), `done → shipped` (when phase is Developer-driven).

PLAN-WRITE DISCIPLINE applies at every Developer write site, same form as the other three writers: read fresh, edit, single commit alongside trigger event, verify pushed.

**Plan-writes never go on the feature branch.** Every Developer plan-write (claim flip, Status transitions, Notes lines) commits on `main` and pushes to `origin/main`, matching the Orchestrator's plan-write pattern; feature branches carry only code commits. A Status flip committed on the feature branch is invisible from `origin/main`, so a concurrent plan-reader (a second Developer, an Orchestrator bootstrapping a mixed-mode phase, the Strategist auditing claims) could not see the in-flight claim — defeating PLAN-WRITE DISCIPLINE's visibility purpose. The Parallel Developer leaves its worktree for the main checkout to make plan-writes. (Under split layout, where the plan lives outside the code repo, the visibility mechanism follows [FWADR-021](fwadr-021-split-layout.md); the rule — never on the feature branch — is unchanged.)

### Implementation log on W-item file

Adds a fourth section to the W-item file template — appended by the Developer before the item's PR opens, landing with the merge, distilled from the working log (§"Working log and phase discipline"):

```markdown
## Implementation log

**Approach:** One paragraph on how the work was actually done.
**Key decisions:** ...
**Pivots:** ...
**Surprises:** ...
**Followups / loose ends:** ...
```

This is **Developer-mode-specific**. `/compact` collapses the persistent session's journey, and the spawned Refactor Developer subagent never sees the journey — the Implementation log is the curated retrospective on the W-item itself. Other modes (Orchestrator-dispatched Executor) capture journey in commit messages and the plan's Notes section already.

The Implementation log does NOT violate FWADR-017's "static SOW" principle for the W-item file. The log is appended once, at the merge, and is then static for the lifetime of the project. FWADR-017 was about preventing Status drift via mid-flight runtime mutations of the W-item file. A one-time append at the merge is a different shape and does not reintroduce drift bait.

### Working log and phase discipline

1. **Live working log file.** Each Developer-claimed W-item gets a sibling `w-<id>.log.md` in the plan folder, separate from the W-item SOW. Created lazily at the `pending → in_progress` claim. Freeform chronological — the Developer appends decisions, dead ends, fixes, retest outcomes, and **phase-transition markers** (`merged, ready for QA`, `QA complete`, `refactor done`) at every meaningful state change. Distilled into the Implementation log at the merge; the log file persists in the plan folder and archives with the plan. It is the durable artifact that lets the session `/compact` aggressively mid-item without losing the journey.

   **Why a separate file:** the W-item file's 200-line limit is structural — it gates per-dispatch context cost (the Refactor Developer reads it, Strategist re-reads it on triage, fresh sessions re-bootstrap it). A QA cycle with 10+ rounds easily exceeds 200 lines of chronological log. Embedding the log would force either softening the limit (degrading the cost model for every reader) or truncating the log (losing the honest record). A separate file keeps the W-item file bounded and reader-cheap while the log grows freely, read only by the Developer that owns the item — and gives the Refactor Developer a clean exclusion (it reads diff + W-item file + canonical docs + `coding-standards.md`, never the working log).

2. **Session-level phase discipline.** `in_progress` is the **Build** phase, which ends at the merge. `merged` covers two session-level phases — **QA** (the user on dev) and **Refactor**. The QA/Refactor split is a session-level convention — QA → Refactor has no Status flip. `developer.md` §"Phase discipline" has one subsection per phase, each a re-read target after `/compact`. The user `/compact`s at the merge and again at QA complete; the agent re-reads the matching subsection plus the working log to recover phase and working state.

3. **Reorient hook differentiation.** The `compact` branch of `.claude/hooks/session-reorient.sh` tells a Developer to read its active W-item's working log in addition to the role doc, and to ask the user which phase is current if unclear (the latest timestamped header in the log names it). Other roles and other reorient sources are unaffected.

The QA back-and-forth (change-this-not-that, scope creep, refinement) is **acknowledged but not formalized** — the working log absorbs it as it happens; the discipline doc says "user leads, you investigate, log as you go," not a round-trip protocol. The working log is Developer-mode only: Executor subagents are stateless and per-task, so a persistent log has no consumer there.

### Invocation patterns: Default and Parallel

The Developer has two named invocations sharing one role doc, lifecycle, and discipline:

- **Default Developer** (`"you are the Developer"`) — works in the user's main checkout on a feature branch (`w-<id>/<slug>`). Bootstrap proposes the top critical-path `pending` item. The session the user collaborates with most actively.
- **Parallel Developer** (`"you are the parallel developer"`) — works in a worktree at `/tmp/worktrees/<project>/w-<id>-<slug>` (same path scheme as Orchestrator-mode Executors per FWADR-013). Bootstrap does a **non-competing scan** that reads the index alone:
  1. Note claimed items' (Status `in_progress` or `merged`) stream letters (the letter in `W-<stream><number>`).
  2. For each `pending` item in critical-path order: skip if its stream letter matches a claimed item's; skip if any `Blocked by` entry on the index isn't `done`/`shipped`; otherwise propose.

The scan depends on FWADR-017's single-source dependency data (the index's `Blocked by` column) and makes the W-id stream-letter convention load-bearing: same letter = assumed code-path overlap; different letter = assumed non-competing. `Touches` and `Parallel-safe considered` are not scan inputs; the `Parallel-safe` field gates Orchestrator batch-mode dispatch (FWADR-016) only. The asymmetry is intentional: batch mode is autonomous and benefits from explicit infra-collision curation; Parallel Dev is user-supervised, and a rare cross-stream infra collision surfaces as a merge conflict the user catches in the loop. Canonical procedure: `dev_framework/developer.md` §"Non-competing scan (Parallel Developer)"; data model: `execution-plans/README.md` §"Summary table" + §"Index fields".

Why two invocations instead of one role with conditional behavior: the working-directory model is fundamentally different (in-place vs worktree) and the bootstrap scan is fundamentally different (critical-path vs non-competing). Conditional behavior in one role would require the session to ask "am I parallel or not?" at boot — fragile. Two named triggers make the user's intent unambiguous and the session's behavior deterministic from session start.

**Concurrent claim safety** is handled by PLAN-WRITE DISCIPLINE — read-fresh + commit + verify-pushed catches simultaneous claims at the push step, and the loser pulls + re-scans + picks something else. No new mechanism needed.

**N-Parallel sessions** (a third or fourth Parallel Developer alongside the Default) are mechanically supported — each in its own worktree, each does its own non-competing scan at boot. Diminishing returns past two because user attention serializes through the QA loop; documented but not optimized for.

**The "check main" handoff** (Default Dev pulling Parallel's merged work into its own feature branch) is standard git: `git fetch origin && git merge origin/main`. No framework-special protocol.

### Five-surface role-add

Per the framework-change doctrine: adding a role updates five surfaces in one PR.

1. `docs/dev_framework/developer.md` — the role doc itself, including §"Phase discipline" (Build / Merge / QA / Refactor).
2. `CLAUDE.md` §Roles table — two rows (Default + Parallel) pointing at the same role doc.
3. `docs/dev_framework/dev_framework.md` §Role docs — role row + brief mention in agent stack.
4. `docs/dev_framework/context-management.md` Layer 1 — bootstrap reading set, including `coding-standards.md` (Developer writes code, unlike Orchestrator/Strategist) + the active plan's `plan.md`.
5. `.claude/hooks/session-reorient.sh` — both Developer triggers in the role-list strings in all four sources (startup / resume / compact / clear), plus the Developer-specific `compact` re-read target (working log + matching phase subsection).

Plus the spec/doc updates:

6. `docs/execution-plans/README.md` — `merged` state (seven Status values: `pending`, `in_progress`, `merged`, `held`, `blocked`, `done`, `shipped`), Developer-owned transitions, Developer as Status writer and claim filer, Implementation log section template, Mode field as advisory recommendation, §"Mode signaling (per item, not per phase)", working log files (§"Working log files").
7. `docs/dev_framework/session-policy.md` §"Status ledger" — Developer as fourth writer.
8. `docs/dev_framework/strategist.md` and `templates/orchestrator-bootstrap.md` — claim-filer set (Integrator-QA OR Developer), four-writer note, STEP 0 MODE AWARENESS (prompt on explicit `Mode: developer`).

Half-shipping any of these creates an incoherent state — agents read a role doc that names a state the spec doesn't define, or vice versa. The mechanism and the rule ship together.

## Consequences

**What this buys:**

- **First-class shape for conversational coding.** The user-in-the-loop mode now produces the same plan ledger, branches, and persistent record as Orchestrator mode. Work no longer has to fall outside the framework to be done conversationally.
- **Fresh-eyes code review without losing ownership, and without holding the merge.** The Refactor Developer subagent gives fresh-eyes review by being a separate process, after the merged feature has the user's approval; the Developer remains the persistent owner because it merged the item, spawned the pass, reads its return, and lands its PR. Same brief Orchestrator mode uses (no new mechanism).
- **Documented journey on the project.** The working log records what actually happened chronologically; the Implementation log curates it next to the W-item — pivots, advisor calls, decisions reversed — in places that survive session resets. Commit messages alone don't aggregate this.
- **Cheap mid-item context shedding.** `/compact` at phase boundaries recovers from the working log + phase subsection instead of a full bootstrap reload.
- **Disciplined escalation.** The Developer follows an **80/20 confidence ladder** at decision forks (self ≥80% → act; self <80% → advisor or consultant subagent; advisor <80% → escalate to user), consistent with Integrator-QA's claim-filing threshold. Mechanizes "when to interrupt the user" so the dialogue stays high-signal. Detail in `developer.md` §"Confidence-driven escalation (80/20 rule)".

**What this costs:**

- **Fourth Status writer.** PLAN-WRITE DISCIPLINE now applies at four agent-types' write sites instead of three. Each must hold the discipline. Drift risk extends.
- **Two parallel modes for the same kind of work (coding).** Newcomers to the framework have to learn both. Mitigated by per-plan Mode field as the Strategist's recommendation + prompt-on-explicit-mismatch in both bootstraps. Per-W-item collision is prevented by the claim: the first mode to flip an item owns it.
- **W-item file template grows.** Fourth section (Implementation log) on the SOW file — unused in Orchestrator mode (or used optionally), populated in Developer mode. Adopters reading the template see a section that may not apply to their mode.
- **One more artifact per Developer item.** The working log file sits beside the SOW in the plan folder.
- **One more field on `plan.md`.** Mode adds a single line in the Executive summary. Cheap, advisory — Strategists set it explicitly when they have a recommendation; absent means no recommendation expressed, with no penalty.

**What this does NOT do:**

- **Does not change Orchestrator dispatch.** FWADR-013 sequential mode and FWADR-016 batch mode flow unchanged. Both modes share one Status path.
- **Does not change claim semantics.** FWADR-016's claim shape and FWADR-017's claim location unchanged. Developer becomes a second filer (after Integrator-QA), but the protocol is identical.
- **Does not add a second kind of code review.** The Refactor Developer is spawned by the Orchestrator once a merged sequential item has passed QA (FWADR-013), once per batch after the merged batch has passed QA (FWADR-016), AND by the Developer once the user has approved its merged item. Same brief, three invocation points. What it reads (diff + W-item file + canonical docs + `coding-standards.md`) does not include the working log.
- **Does not spawn a QA subagent.** In Developer mode the user answers for QA, on dev after the merge and again on what the refactor pass touched.
- **Does not change phase exit gates.** Phase exit still requires QA against the dev environment + user authorization, regardless of mode. The Developer can run the phase-exit smoke pass itself or coordinate with the user to run it; the gate is not waived.

## Alternatives considered

1. **Developer as Orchestrator-dispatched Executor variant.** Rejected — subagents are stateless invocations; the user-mediated QA loop and the persistent Implementation-log discipline both require a session the user talks to directly across many turns. Developer must be a persistent role, not a dispatched subagent.
2. **Per-W-item `Mode` field on plan.md.** Rejected — once items lock into a mode at claim time, an explicit per-item field would be redundant. Notes-section claim attribution (`"W-A1 — claimed by Developer YYYY-MM-DD"`) covers at-a-glance ownership for in-flight items.

   **Per-plan binding Mode field with refuse-on-mismatch.** Tried as the mechanism behind per-phase mode-exclusivity and abandoned after field testing: it locked the Developer out of Strategist-drafted Orchestrator plans even when no W-item had been claimed. The actual collision boundary is per-W-item (enforced by the claim), not per-plan. Mode is advisory with prompt-on-explicit-mismatch instead (§"Mode field is advisory, not binding").
3. **Code review via chat-rewind + blind self-review.** Tried and retired after field testing. The Developer would produce a structured rewind summary, the user would rewind chat to a pre-coding anchor and paste it, and the Developer would self-review from the clean context — "same persistent session, different context." In practice it was cumbersome (multi-step UI gymnastics — rewind chat, paste summary, re-prompt — on every W-item), easy to skip under time pressure, and coupled to Claude Code's chat-rewind affordance. A spawned subagent gets the same fresh-eyes property via a separate process at lower workflow cost. The objection that a subagent "loses project context" was overstated — its brief reconstructs project context from the W-item file + diff, the same artifacts a rewound self would read; the real difference is same-session vs different-session, not context-aware vs context-blind. Workflow simplicity wins.
4. **A Reviewer subagent gating the PR, its verdict deciding the merge.** Rejected ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md)): it holds a built feature behind round trips over the diff, and the Developer re-codes from findings a fresh reader could have acted on itself. The Refactor Developer reads the code once, after the user has approved the merged feature, and acts.
5. **Add a `qa` state.** Rejected — the user is the QA gate in real-time. State doesn't bounce between `qa` and `merged`; `merged` covers the whole loop until user confirmation and the refactor pass. A separate `qa` state would never be observed long enough to matter. The QA/Refactor split is carried by session-level phase discipline instead.
6. **Universal Implementation log (all modes).** Deferred — Developer-mode-specific because that's where `/compact` collapses the persistent session's journey and the spawned Refactor Developer never sees it. Easy to extend to Orchestrator mode if usage shows benefit.
7. **Skip ADR; document in role doc only.** Rejected — adding a role + state machine extension + new write authority is a load-bearing decision touching eight framework surfaces. Future readers need a single decision record explaining why.
8. **Plan-writes on the feature branch** (Status flip committed alongside the sync). Rejected — invisible from `origin/main`, so concurrent plan-readers cannot see the claim. See §"Developer as fourth Status writer".
9. **Push the rebased feature branch to `origin/<feature>` before its PR opens.** Rejected — nothing reads it there before the PR, and after a rebase it requires force-push, conflicting with the destructive-ops doctrine.
10. **Working log embedded in the W-item file** — either distilled then removed at done (option A) or kept alongside the Implementation log (option B). Rejected in favor of a separate file (option C): A loses the honest chronological record; B breaks the W-item file's 200-line limit. See §"Working log and phase discipline".
11. **Non-competing scan reading W-item files (`Touches` + Parallel-safe shared surfaces).** Rejected — it forced the Parallel Developer to fan out across multiple W-item files at boot, defeating the context-budget rationale of FWADR-017's index/SOW split, and the bulk content couldn't be selectively evicted from the persistent session by `/compact`. The index-only scan (stream letter + `Blocked by`) replaced it.
