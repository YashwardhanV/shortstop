# Handoff

Where things stand on 2026-12-31.

## In one minute

Shortstop explains why a payment settlement doesn't match the books, proposes a fix, and stops unsafe refunds. OppsLab, its second agent, answers payment disputes. **All 11 phases are built.** Two claims are not proved yet:

1. No real model has been run, so there are no scores for either agent.
2. No refund and no dispute answer has gone through Razorpay's own test mode, only through our fake.

The user will add `ANTHROPIC_API_KEY` later, and then the **Score** workflow can run. What Claude can still do without the user is under “Ideas” in `TODO.md`.

## Branches

- `claude/eloquent-mayer-96zwnp`: the working branch, with everything.
- `main`: Phases 0 to 11, with both OppsLab folders side by side. The combined version is only on the working branch until the user says so.
- `claude/charming-gauss-vyfmvv`: the other session's branch, see below. It is on `main` too.
- GitHub's default is still the working branch. Claude isn't allowed to change that setting.

## The other OppsLab folder

Two sessions built a dispute agent at the same time. The user chose to combine them, with `src/oppslab/` as the base. Its disputes, rulebook, plain rules and API examples came from the other one and match it row by row.

`oppslab/` at the top of the repository is that other version. Nothing uses it any more. It stays, with its two workflows (`oppslab.yml` and `oppslab-score.yml`), until the user agrees to delete it. Don't build on it.

Two of its ideas were left out: giving the model one second try after a failed check, and playing back a saved review.

## How a case flows

```text
BalanceTrail mismatch
  -> rules.py            three plain rules; solved cases stop here
  -> investigator.py     Claude Haiku 5.5 picks lookups (tools.py, read-only login)
  -> proof.py            code checks the answer and works out the amounts
  -> proposals.py        code writes the exact action
  -> guard.py            ALLOW, HOLD or BLOCK
  -> approvals.py        a person approves a held action
  -> executor.py         sends refunds; it holds the Razorpay key and has no model
```

`pipeline.py` runs a case from the rules to the guard. `progress.py` moves a proposal between states and writes the audit log. `testdata/` makes the 200 cases, `scoring.py` and `score_run.py` score them, and `attacks/` holds the attack tests. `app/` has the screens: `live.py` reads Postgres, `demo.py` plays `demo.json`, and `record.py` makes that file.

OppsLab is in `src/oppslab/` with its own README. It shares Shortstop's guard, approvals, database and `answers` schema.

```text
dispute
  -> casefile.py    sorts the shop's records; proof.py says which proof is missing
  -> agent.py       fixed steps; rules.py checks the advice, facts.py every reply
  -> propose.py     the exact words, and files.py draws each cited record
  -> guard.py       always HOLD, or BLOCK
  -> approvals.py   a person approves the exact words and files
  -> submit.py      draft first, then submit or accept; it holds the Razorpay key
```

`oppslab/pipeline.py` runs a dispute from the agent to the guard. `oppslab/attacks.py` has the 20 attacks.

## Commands

`make check` runs everything CI runs, in about a minute. The tests run in four processes, each with its own database. `make demo` opens the screens on the recording, and `make start` on the real database. `make data`, `make baseline`, `make attack` and `make recording` need no key. `make investigate` and `make score` need `ANTHROPIC_API_KEY`. The README lists the rest.

In a cloud session Docker may not be running. Start it with `dockerd &` and run `make db`.

## Decisions the user made

- Claude writes all of the code, including the parts the plan kept for the user.
- LangGraph runs the investigator, although the plan said no framework before version 1.
- The model is Claude Haiku 5.5, and it stays.
- The user has no Razorpay account yet, so Phase 6 uses the fake.
- Keep building from phase to phase without stopping to ask.

## Things that are easy to get wrong

- Razorpay's `fee` already includes `tax`. On a payment row the payment is `entity_id`; on a refund row it is `payment_id`.
- BalanceTrail's API returns no item ID. We use the line number or the ledger ID.
- The list of tools must stay the same during a run, because Haiku 5.5 can reject its own earlier thinking otherwise.
- Every guard check locks the one row in `guard_switch`. Without that row the guard blocks everything.
- `proposal`, `guard_decision`, `approval` and `audit_event` refuse UPDATE and DELETE. Tests clear them with TRUNCATE.
- Two tests compare saved reports with a fresh run. After a change that affects them, run `make baseline` or `make attack` and commit the new report.
- Changing the generator changes the locked cases. A test fails if that happens by accident.
- After a change to the guard, the proposals or the screens' data, run `make recording`.
- The migrations change the agent's login, which all databases share. Anything that runs them in a test must do it inside `scratch.only_migration`.
- Advice against the records needs words from the side it hurts. `why_not` in `rules.py` holds that rule, and `test_advice.py` explains it.
- `proof_record` holds every kind of record. Its shapes are in `records.py`, and a new kind also needs the check in a migration.
- Migration `s009` refuses a database with the first test disputes in it. Use an empty one.
- A payment that is in dispute can't be refunded, and the other way round. Both are in `within_payment` in the guard.
- In the screens, show outside text only with `st.code`. As Markdown it could fake a message or load a picture.
- Settings are called `AGENT_...`, because Claude Code sets some `CLAUDE_...` names itself.

## Known weaknesses

- OppsLab's rules for UPI from 25 November 2026 follow news reports. Nobody has read the NPCI circular.
- The 12 kinds of dispute that only the locked set has were in plain sight while the checks were written. The tests of those checks leave them out, but their author had seen them.
- Code can't tell whether a sentence in a reply is true. In the attack test, 6 of 20 got as far as the person who approves.
- One author wrote the disputes, their answers, the checks and the prompt. Real disputes will be harder.
- The guard checks that a refund is within its limits, not that it is deserved. Shortstop is covered by its proof check, but the guard alone let 25 of 100 attacks through.
- Real double charges above ₹10,000 are always blocked.
- Approved changes to the books are recorded, but nothing edits the books.
- All test cases were made by code, so real ones may be harder.

## The plan

The full plan is the user's Claude doc “Shortstop and OppsLab: build plan”. Ask the user for it if you need its details.
