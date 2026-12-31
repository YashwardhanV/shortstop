# Handoff

Where things stand on 2026-12-31.

## In one minute

Shortstop explains why a payment settlement doesn't match the books, proposes a fix, and stops unsafe refunds. OppsLab, its second agent, answers payment disputes. **All 11 phases are built.** Both agents have their final score, with Claude Haiku through Claude Code, and both meet all of their targets:

- **Shortstop: 134 of 140 (96%)**, never confidently wrong. With free Gemini it gets 56 of 60 on practice, and so does Claude.
- **OppsLab: 62 of 70 (89%)**. With free Gemini it is below its target on practice (24 of 30).

Both attack tests were run with Claude Haiku, Shortstop's twice. Shortstop lost nothing. The agent without a guard was fooled once in 200 tries.

One thing is not proved yet: no refund and no dispute answer has gone through Razorpay's own test mode, only through our fake.

The user pasted a first Gemini key into the chat, so it has to be replaced. The new one is to be saved outside the chat. In a cloud session it goes into the environment “shortstop” as a network secret for `generativelanguage.googleapis.com`, in the header `x-goog-api-key`. Then start the programs with any made-up `GEMINI_API_KEY`, because the proxy puts the real one in. For GitHub Actions it would be a repository secret called `GEMINI_API_KEY`. What Claude can still do without the user is under “Ideas” in `TODO.md`.

## Branches

- `claude/eloquent-mayer-96zwnp`: the working branch, with everything.
- `main`: New work goes there only when the user says so. Compare the two branches to see what is waiting.
- A cloud session can push branches but not tags, so the user adds the tag `v1.0` on GitHub.
- `claude/charming-gauss-vyfmvv`: the branch of the other OppsLab session. Everything on it is in `main`'s history. Don't build on it.
- GitHub's default is still the working branch. Claude isn't allowed to change that setting.

## Where OppsLab came from

Two sessions built a dispute agent at the same time. The user chose to combine them, with `src/oppslab/` as the base, and then to delete the other one. Its disputes, rulebook, plain rules and API examples live on in `src/oppslab/`. The rest is in Git at commit `d129d87`, in the folder `oppslab/`.

One of its ideas was left out: playing back a saved review.

## How a case flows

```text
BalanceTrail mismatch
  -> rules.py            three plain rules; solved cases stop here
  -> investigator.py     the model picks lookups (tools.py, read-only login)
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

`make check` runs everything CI runs, in about a minute. The tests run in four processes, each with its own database. `make demo` opens the screens on the recording, and `make start` on the real database. `make data`, `make baseline`, `make attack` and `make recording` need no key. `make investigate` and `make score` need `GEMINI_API_KEY`. Their programs also take `--claude-code haiku`, which needs no key. The README lists the rest.

In a cloud session Docker may not be running. Start it with `dockerd &` and run `make db`.

## Decisions the user made

- Claude writes all of the code, including the parts the plan kept for the user.
- LangGraph runs the investigator, although the plan said no framework before version 1.
- There are two modes. Free Gemini is the default, so that the project works on a free model. `--claude-code haiku` uses Claude through Claude Code, on the user's own subscription. `modes.py` chooses. The user doesn't want Gemini runs that take days.
- The 140 locked cases were used for release `v1.0`, with Claude. They must not be used again for it. Don't tune anything to its six mistakes.
- For OppsLab the user chose Claude for the final score. The 70 locked disputes were used for release `v2.0` and must not be used again for it. Don't tune anything to its eight mistakes.
- Claude must get no tools and no project files in those runs. `tests/test_claude_code.py` checks this.
- The user has no Razorpay account yet, so Phase 6 uses the fake.
- Lead with the 96% when presenting Shortstop, and mention “0 confidently wrong” with it.
- Keep building from phase to phase without stopping to ask.

## Things that are easy to get wrong

- Razorpay's `fee` already includes `tax`. On a payment row the payment is `entity_id`; on a refund row it is `payment_id`.
- BalanceTrail's API returns no item ID. We use the line number or the ledger ID.
- Gemini signs its thoughts and wants them back unchanged. So the conversation only grows, and the list of tools stays the same during a run.
- A free key gets about 500 Flash-Lite requests a day. One practice run of both agents needs about 350, the 210 locked cases about 900, and the large attack test about 1,000. `resume.py` saves finished cases in `reports/progress`. If a run needs a second day, commit that folder, and delete it when the report is done.
- Claude Code draws on the same limits as the user's own chats. A cloud session like this one uses them too. One dispute takes less than 1% of the 5-hour limit. The 140 locked cases took about 12 minutes with three workers.
- In `claude_code.py`, an agent with lookups and one with only forms get different words. Told that it can't look anything up, Shortstop's agent would give up.
- A model's answers change from run to run. The attack test gave 0 of 100 and then 1 of 100, so never quote a single run as proof.
- `shortstop-attack` deletes the raw answers when it is done. Copy `reports/progress` first if you want to read them.
- `reports/progress` doesn't notice changes to the code. After one, start again with `--fresh`.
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
- Never send real customers' data with a free key. Google may use it.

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
