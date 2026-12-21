# Project Management Principles Card

Source: 2026-12-04. Written at the owner's request and settled by two
independent reviews that included formal (Lean) checks.

**Purpose:** reduce how often a project needs a human hand to keep moving.
People concentrate on deciding and looking; AI agents carry everything else.

## Principles

1. **Two people are responsible.** One decider (one human) and one AI that
   holds the whole project. The AI that holds the whole does no production
   work. The decider looks at the one sheet once a week and decides the
   exceptions. The owner makes the assignment. The decider may differ per
   project; on a project the agents run, it is the owner until someone else is
   named. The owner assigns one AI to hold the whole of every project.
   The AI that holds the whole does not take a review sign-off slot; who may
   review follows the existing review rules.
2. **The plan is the list of deliverables.** For each deliverable, write its
   count, acceptance criteria, state and due date. Do not build a separate
   schedule. PMBOK also decomposes the WBS by deliverable, so this list is the
   WBS.
   - **State flow:** draft → internal check → client check → OK. A deliverable
     the client checks gets OK only when the client's explicit "accepted"
     verdict is recorded; any other verdict, such as "on hold", is not OK.
     Only a row the decider has marked "no client check", after confirming the
     agreement with the client, skips it (internal manuals, visit
     preparation); write who decided and on what basis in that row. Such a row
     may become OK on passing the internal check. An NG at the internal or the
     client check sends the row back to draft; write the date and the reason
     in the row and add one line to the principle 7 record.
   - **Deferring is a state too.** Keep the original stage, the reason and the
     date work resumes. Never hold a row with no resume date. When the
     conditions to resume are met, return it to its original stage.
   - **Constraints and standing decisions go on the same sheet.** Give each
     constraint (usage, budget, people's availability) the date it runs out
     and the date it comes back. An instruction that changes how the work is
     done (which machine to use, a change of method) goes into the decisions
     column on the day it is given; the producing agent reads that column
     before working.
3. **Every check request carries a yardstick.** Do not send a check request
   without at least one of: the client's sample, the previous findings, or the
   acceptance criteria. When a sample or a confirmed item arrives from the
   client, put it into the acceptance-criteria column that same day.
4. **Due dates count back from the date promised to the client.** The base is
   the actual handover date agreed with the client: that day if the promise
   allows handover on a holiday, or the business day before the holiday if
   that is the real deadline. If the handover date is unknown, mark it
   unconfirmed on the sheet and ask the decider. The internal deadline is the
   second business day strictly before the base date: holidays are not
   counted, and the base date itself is not counted even when it is a business
   day.
   When fewer than two business days remain before the base date, or the
   internal deadline has already passed, tell the decider that day and have
   them decide whether to accept that date or move it. If that falls at night,
   follow the night rule in principle 5. Propose milestones before the client
   asks.
5. **The sheet is not written by hand.** A daily job rebuilds it from the
   real sources: threads, shared drives and Git.
   - The AI that holds the whole reads the daily diff.
   - A **stopped row** is one of these four. A row sent for client check and
     awaiting the reply is not stopped until it meets the fourth.
     - First: a draft or internal-check row that has not moved for the set
       number of days. The decider sets the number per project; until then it
       is two business days.
     - Second: a deferred row past its resume date.
     - Third: at the internal deadline, a row that has not been sent for the
       required client check, or, when no client check is required, a row that
       has not passed the internal check. This applies to deferred rows as
       well.
     - Fourth: a row sent for client check, not OK, and past the earlier of
       the reply deadline agreed with the client or the base date.
   - Only two things reach people as routine management messages: the
     mention that tells a stopped row's owner (unchanged from the existing
     rule), and the weekly sheet. The two exceptions are check requests
     (principle 3) and requests for a decision needed before a due date.
   - A decision that cannot wait for the next weekly sheet is raised with the
     decider at once by mention. At night, follow the existing rule: only
     people cleared for night contact (the owner) are mentioned; everyone else
     the next morning. If waiting until morning would miss the due date, write
     it on the sheet as awaiting a decision and tell the owner (the owner may
     be mentioned at night; a night mention is repeated the next morning,
     because the owner may be asleep).
   - When a source could not be read, write on the sheet that it could not be
     read. Never leave the field silently blank.
   - The list, and every notice, report and document built from it (the
     scheduled report job, and principle 6's weekly report and minutes), is
     shown only to people who can read every source it draws on (the rule on
     who can read each place).
   - Do not create a new home for it. Put it into the existing project
     management system if it fits; until it does, keep one spreadsheet per
     project.
   - The daily reconciliation is added to the existing scheduled report job.
6. **What is shown outside follows the forms Japanese companies already
   use:** WBS, milestones, issue log, weekly report and minutes (PMBOK terms).
   All of them come from the one sheet in principle 5; none is made
   separately. Publish them in the same form every week. The weekly report
   opens with three fixed lines: on schedule or not / rows that are late and
   the date they recover / what needs deciding. A reader should need nothing
   else.
7. **Count how often a human hand was needed.**
   - Count: a person found a gap, chased, fixed, or had something redone.
     Record one line each on the sheet (date, who, what, which principle had
     the hole).
   - Count what the client found first separately.
   - Do not count decisions (values, policy, matters of taste). That is
     people's real job.
   - **A counted week** is a week that had work of that kind and in which the
     real sources could be read. A week whose sources could not be read breaks
     the run and resets it to 0. A week with no such work is not counted and
     does not break the run, so that kinds of work that come and go can still
     reach the removal decision.
   - **Removing:** when a kind of human check has had 0 records for four
     counted weeks in a row, ask the decider whether it may be removed. The 0
     includes client findings of the same kind, counted separately (a week in
     which the client found one is not 0). Remove it only when the decider
     approves.
   - **After removal:** removing the human check does not remove the check.
     Agents keep running it with the same yardstick, and the counting goes on.
     If a gap of the same kind is found after passing the removed check,
     restore the human check after that single case, whoever found it: the client, an
     agent, or a later stage. On restoring, the run starts again from 0.
   - Add one line per project with these counts to the weekly review.
