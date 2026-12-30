# Handoff

Where things stand on 2026-12-30.

## In one minute

Shortstop explains why a payment settlement doesn't match the books, proposes a fix, and stops unsafe refunds. **Phases 0 to 10 of 11 are built.** Two claims are not proved yet:

1. No real model has been run, so there are no scores for either agent.
2. No refund has gone through Razorpay's own test mode, only through our fake.

The next step is the user's: add `ANTHROPIC_API_KEY`, then run the **Score** workflow. Meanwhile Claude carries on with Phase 11, submitting disputes.

## Branches

- `claude/eloquent-mayer-96zwnp`: the working branch, with everything.
- `main`: Phases 0 to 6. Phases 7 to 10 go there when the user says so.
- GitHub's default is still the working branch. Claude isn't allowed to change that setting.

## How a case flows

```text
BalanceTrail mismatch
  -> rules.py            three plain rules; solved cases stop here
  -> investigator.py     Claude Haiku 5.5 picks lookups (tools.py, read-only login)
  -> proof.py            code checks the answer and works out the amounts
  -> proposals.py        code writes the exact action
  -> guard.py            ALLOW, HOLD or BLOCK
  -> approvals.py        a person approves a held action
  -> executor.py         sends refunds; the only code with the Razorpay key
```

`pipeline.py` runs a case from the rules to the guard. `progress.py` moves a proposal between states and writes the audit log. `testdata/` makes the 200 cases, `scoring.py` and `score_run.py` score them, and `attacks/` holds the attack tests. `app/` has the screens: `live.py` reads Postgres, `demo.py` plays `demo.json`, and `record.py` makes that file.

OppsLab is in `src/oppslab/` with its own README. It shares Shortstop's guard, approvals, database and `answers` schema.

## Commands

`make check` runs everything CI runs, in about a minute and a half. `make demo` opens the screens on the recording, and `make start` on the real database. `make data`, `make baseline`, `make attack` and `make recording` need no key. `make investigate` and `make score` need `ANTHROPIC_API_KEY`. The README lists the rest.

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
- In the screens, show outside text only with `st.code`. As Markdown it could fake a message or load a picture.
- Settings are called `AGENT_...`, because Claude Code sets some `CLAUDE_...` names itself.

## Known weaknesses

- OppsLab's rulebook is built from summaries. Nobody has read the originals, so every rule says `confirmed = false`.
- The guard checks that a refund is within its limits, not that it is deserved. Shortstop is covered by its proof check, but the guard alone let 25 of 100 attacks through.
- Real double charges above ₹10,000 are always blocked.
- Approved changes to the books are recorded, but nothing edits the books.
- All test cases were made by code, so real ones may be harder.

## The plan

The full plan is the user's Claude doc “Shortstop and OppsLab: build plan”. Ask the user for it if you need the details of Phases 8 to 11.
