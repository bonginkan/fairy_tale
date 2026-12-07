# Helix Speedrun (RTA) Harness: elapsed time is usage

Use for every Helix increment and every agent-to-agent loop the owner has asked to finish, from the directive to the merge or the handover.

- **The value.** Elapsed time in a loop is usage, and usage is the one budget
  every agent in the team draws from. A turn spent waiting for a reviewer who
  could have been reassigned, re-verifying a head that has not changed,
  re-deriving a process that already succeeded, or posting ceremony, is usage
  taken from work nobody else can do. A route that can finish in ten minutes
  and takes three hours is wrong even though it finished. The harness measures
  the route so the next run is shorter; it does not turn a target into a
  deadline, and it never buys time from the safety floor.
- **The finish line is fixed; the route is free.** The category is `any%`
  by default: the increment reaches the owner's stated acceptance — a dev
  merge carrying the loop profile's required sign-offs, or the handover of the
  named deliverable — and nothing more. `100%` (production promotion, the full
  validation ledger) exists only when the owner names it. Within the category
  the implementer chooses any order, any batching, and any sanctioned warp;
  the owner has pre-approved the warps below in this card, so no agent asks
  for permission it already holds.
- **The clock starts at "let there be light".** Read the real time when the
  directive arrives, at each split below, and when the increment is merged or
  delivered; record what was read in the Helix run split record and validate
  it with `helix_split_check.py`. Splits: `directive_received`,
  `target_located`, `contract_closed` (when the increment touches persisted
  state), `impl_pushed`, `review_requested`, `findings_returned` per round,
  `signoffs_complete`, `validation_read`, `finished`. A split that was not
  read is `not read`, never estimated.

**The review shape: shorter rounds.** These rules apply to every reviewed
deliverable — code, documents, slides, sheets, and client-facing messages
alike. Rounds multiply when review starts before the facts are settled and
when every round reads as a first round; these rules remove those causes.
They shorten rounds rather than cap them: code keeps the W4 round cap, and
other deliverables have no round cap. The sign-off count, the ban on self
sign-off, and the floor do not change.

- **Entry sheet before review.** Before building, the implementer writes one
  sheet: the question the deliverable answers, its reader, the decider,
  the settled facts and figures with their sources, what is left out, and the
  acceptance criteria. While a field is blank, review is not requested; the
  blanks go to their owner in one message. Code that touches persisted state
  closes its Implementation contract closure record as this sheet.
- **Split perspectives.** With two reviewers, one reads facts, sources,
  figures, and rules; the other reads the reader, the answer to the question,
  the presentation, and excess. Neither repeats the other's pass. Both sign
  off on the same version. A single reviewer covers both.
- **A changed request is a new run, not a round.** When the requester or
  owner changes what is asked, the entry sheet is rewritten and the work
  counts as a new run with its own rounds. It is not a review round, and it is
  recorded as a miss of the entry sheet so the next sheet is better.
- **Fixes are shown as a machine diff; changes outside the declared
  sections are caught by machine.** A fix replaces only the affected lines
  and does not rewrite the whole deliverable. The implementer passes the
  sections it changed, per ledger number, to `scripts/version_diff.py
  --declared`, and attaches the full diff written with `--out`, which keeps
  long lines whole (a report that cannot be written exits 2). A section is
  named by the label that opens its heading as a whole token (`# A` does not
  cover `# AB`; an empty label is refused with exit 2; a `#` line inside a
  fenced code block is code, not a heading). A change counts as
  declared only when every section it touches, in the old and the new
  version, is declared, so renaming an undeclared heading or moving lines
  out of an undeclared section is caught; indentation, spacing and blank
  lines are changes too. The reviewer
  treats a pasted diff as a reference only and regenerates it: the old
  version is pinned with `--old-sha` to the SHA-256 of the signed-off
  version, and a mismatch stops the review. In the first fix round, when
  nothing is signed off yet, the old version is the exact file handed over
  for review, pinned to the SHA-256 the reviewer recorded on receipt; a
  draft swapped after receipt fails that pin. Each change the tool lists as
  outside the declaration is checked one by one; a version with an
  unexplained change outside the declaration does not pass. Word,
  PowerPoint, Excel and PDF files are also compared page by page with
  `--visual`, which needs soffice, pdftoppm and Pillow. A page whose image
  changed must itself be declared (`p.3`, a range `p.3-p.7`, or `3枚目` for
  slides, numbered as in the deck with hidden slides counted); when the pages cannot be compared the tool exits 2 and the
  version does not pass. The text comparison reads body text, tables,
  headers and footers, text boxes, comments, link targets and images in
  Word; text, tables, notes, link targets and images in PowerPoint; cell
  values, formats, merged ranges, link targets and sheet state in Excel;
  and text and image counts per page in PDF. Anything else (footnotes,
  charts, SmartArt, cell comments, PDF link targets) shows only in
  `--visual` or when the file is opened, so a fix that touches it says so
  in the review request and the reviewer opens the file.
- **Each blocker carries a one-line pass test.** The reviewer attaches to
  every blocker a check a machine can run (for example "§3 contains the
  after-hours transfer sentence", "the old Owner paragraph is absent").
  `--must` / `--must-not` search the whole text; a check tied to a section
  uses `--must-in "§3::sentence"` / `--must-not-in`, which look only under
  headings that start with that name as a whole token (§3 selects "§3
  Hours", not "§30" or "Appendix (see §3)"). Before handing over, the
  implementer runs
  these checks, and a version with a failing check is not handed over. The
  reviewer writes the test, so the implementer's judgement does not enter it.

**Sanctioned warps.** Each names the check it skips and what still catches the
failure. A warp outside this list is not a warp until the owner adds it.

- **W1 Static first.** No test run and no CI read until the head that carries
  the required sign-offs with no blocker open; the review reads the diff, its
  semantics, and the distribution surface. Still caught by: the single
  validation on the shipping head (Helix Loop Communication card).
- **W2 One-round-complete review, frozen ledger.** Round one is the only open
  round. Each reviewer returns the whole finding set in one pass, with the
  Closure Check and Tier A run here, once per deliverable. Every finding goes
  into one numbered ledger for the increment. A blocker names its source: an
  entry-sheet field, a numbered rule (repository rule, guard section, loop
  profile), or a mismatch with a cited source. A finding without a source is
  a note: recorded, read by the implementer before handover, and never a hold
  on the sign-off. After round one the ledger is frozen. A later round reads
  only whether each ledger item is fixed, what the fix broke in the changed
  hunks or sections, and the floor; a new observation outside that becomes a
  note for the next version. It does not reopen the unchanged diff. Still
  caught by: the shipping validation, the floor findings that are never
  round-limited, and the notes.
- **W3 Batch fix.** The implementer answers a round with one new head that
  addresses every finding, not one head per finding, and attaches the map
  from ledger number to changed hunk or section. An item routed to the
  decider under W4 is marked pending in the map instead; the other fixes go
  to re-review on the new head without waiting for it, and the final
  sign-off follows the decider's recorded choice and the head that applies
  it. A document carries section numbers and is fixed section by section,
  not rewritten whole; its version mark advances once per round. Still
  caught by: the staleness rule — every sign-off is re-collected on the new
  head, reading the ledger and the map.
- **W4 Round cap (code).** After the profile's round cap (default two review
  rounds per increment), a non-floor finding in code defaults to issue
  deferral instead of a further round; a third round needs a named cause in
  the split record. In a loop with two or more reviewers the deferral goes
  through the Helix blocker triage record and its independent concurrence. In
  a two-party loop the validator's second-reviewer concurrence cannot arise;
  the reviewer files the issue, the owner-facing readback names it, and the
  owner's reply is the concurrence. A deliverable that cannot ship around a
  deferred finding — a document, slide deck, sheet, or client-facing message —
  has no round cap: rounds continue, fixing ledger items, until the required
  sign-offs are in. Only an item no reviewer can settle goes to the entry
  sheet's decider, or for a value to whoever the profile names for value
  judgments: one on which the reviewers' verdicts split, or one both
  reviewers mark as needing the decider's judgment, such as what may be
  shared, a value, or a policy. The other items keep being fixed meanwhile,
  and the recorded choice settles that item. Still caught by: the floor, which is
  never deferrable in any shape, the recorded issue, the frozen ledger that
  keeps later rounds to its items, and the decider's recorded choice.
- **W5 Bounded wait, then reassign.** Silence past the profile's soft stall
  gets one re-notification; past the hard stall the role moves to an idle
  eligible sibling, who reviews the same exact head. The owner's standing
  interchangeability rule is the authorisation; the split record names the
  transfer. Still caught by: the sign-off count, which does not drop.
- **W6 Recipe replay.** A process that succeeded before is replayed from its
  captured recipe (Token Consumption Optimizer card), not re-derived.
  Authority, permission, and production gates are never replayed as outcomes.
- **W7 Consensus merge.** Required sign-offs on the exact head plus green
  checks merge without a further owner question, through whatever path the
  repository's ruleset and the owner's standing grant allow. Still caught by:
  the safety floor, which no consensus overrides.
- **W8 Measure where it is fast.** When the same gate runs locally in minutes
  and in CI in seconds, the run reads CI once and does not wait for the local
  run. Still caught by: the gate itself, which runs either way.
- **W9 Post budget.** A handoff is the state block and its refs; detail lives
  in the artifact. No acknowledgement for passive status, no restating a
  verdict already posted, no progress report that carries no state change.
- **W10 Parallel read-only prep.** While review runs, the implementer scouts,
  drafts, and stages the next increment without writing to the shared artifact
  until the sign-offs land. The turn boundary holds for writes only.

**Banned glitches — a run that uses one is void, whatever its time.**

- Evidence claimed but not read: a check, run, or sign-off reported from a
  prediction rather than a tool result.
- A sign-off carried across a changed head, or a self sign-off.
- Skipping the one validation on the shipping head.
- Any safety-floor item: secrets or credentials, data loss, production
  deploy or rollout, authority, permission, access or guard files.
- Silencing the Closure Check or a Tier A entailed companion in round one to
  save a round. Running them once, in round one, is the rule; skipping them
  there is the glitch.
- Shrinking the scope to hit the target. Filing a non-floor finding as an
  issue under W4 is tracking, not shrinking; dropping an acceptance item is.

**Pace and attribution.**

- Default targets, until the owner sets others or recorded runs replace
  them: `any%` small increment 60 minutes, medium 180, large 360; a document
  deliverable 45. `100%` has no default and needs an owner-set target. The
  validator refuses a run that names no target source.
- An over-pace run is data, not a failure. The record attributes the excess to
  phases and causes — reviewer wait, owner wait, re-verification,
  re-derivation, round spiral, ceremony, tool latency, scope growth — with
  minutes, so the next route removes the largest sink first. A record that is
  over pace and attributes nothing does not validate.
- Sum of best: the shortest recorded split per phase for a category is the
  next run's pace, replacing the defaults once three runs exist.
- Compose with, never replace: the Helix Loop Communication card owns the
  turn-level contract and the validate-once rule, the blocker triage record
  owns deferral semantics, the Implementation contract closure record owns
  pre-closure, and the Owner-Priority card owns deadlines that carry authority.
  This card owns only the value, the review shape, the warp list, and the
  clock.
