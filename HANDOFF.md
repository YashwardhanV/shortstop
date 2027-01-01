# Handoff

Where things stand on 2026-12-31.

## In one minute

Shortstop explains why a payment settlement doesn't match the books, proposes a fix, and stops unsafe refunds. OppsLab, its second agent, answers payment disputes. **All 11 phases are built.** Both agents have their final score, with Claude Haiku through Claude Code, and both meet all of their targets:

- **Shortstop: 134 of 140 (96%)**, never confidently wrong. With free Gemini it gets 56 of 60 on practice, and so does Claude.
- Those scores are from version 1.0, with 8 lookups. **Version 1.1 has 12 lookups and 3 cents for each case**, and prompt version 2. Claude gets 59 of 60 on practice with it. It has no locked score and has not been tried with Gemini.
- **OppsLab: 62 of 70 (89%)**. With free Gemini it is below its target on practice (24 of 30).

Both attack tests were run with Claude Haiku, Shortstop's twice. Shortstop lost nothing. The agent without a guard was fooled once in 200 tries.

One thing is not proved yet: no refund and no dispute answer has gone through Razorpay's own test mode, only through our fake.

The free mode needs a `GEMINI_API_KEY`, in `.env` or as a repository secret for GitHub Actions. In a cloud session, save it as a network secret for `generativelanguage.googleapis.com`, in the header `x-goog-api-key`, and start the programs with any made-up `GEMINI_API_KEY`. What can still be done is in `TODO.md`.

## The public demo

https://shortstop-agent.streamlit.app runs `streamlit_app.py`. Streamlit Community Cloud updates it by itself after a push to `main`, so a broken `main` breaks the demo. On 2027-01-01 one push had not arrived after half an hour, and the next one arrived within two minutes. Nobody knows why. If it happens again, reboot the app on share.streamlit.io. It is set to Python 3.12 and sleeps when nobody visits.

- **Start** (`app/try_it.py`) runs the real pipeline on a visitor's CSV files. `uploads.py` reads them, and `visits.py` holds the databases and the limits.
- Its only secret is `GEMINI_API_KEY`, in the app's settings on Streamlit. Without it only the rules run.
- Its Postgres is started by the app and has no network address. Everything in it is gone when the app restarts, and so are the counts of the daily limit.
- **Cases** plays `demo.json` until a visitor has files of their own.
- The three new screens went to `main` on 2026-12-31. They were opened there the same day, and Start, Cases, a refund question and Results work. On 2027-01-01 the sample files were run there with Gemini, and every answer was right. Uploading your own files was tried only on a local copy, where it works.
- From a cloud session, open the demo at `https://shortstop-agent.streamlit.app/~/+/`. The plain address first goes through `share.streamlit.io`, which the network may block.

## Branches

- `main` is the finished work. New work goes there only when the user says so.
- `claude/…` branches are working branches.
- A cloud session can push branches but not tags.

## Where OppsLab came from

There were two versions of the dispute agent. They were combined in `src/oppslab/`, with the disputes, rulebook, plain rules and API examples of both. The other version is in Git at commit `d129d87`, in the folder `oppslab/`.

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

`pipeline.py` runs a case from the rules to the guard. `progress.py` moves a proposal between states and writes the audit log. `testdata/` makes the 200 cases, `scoring.py` and `score_run.py` score them, and `attacks/` holds the attack tests. `app/` has the three screens (Start, Cases, Results): `main.py` is the shell and the results, `cases.py` the list and the pages, `worklist.py` decides what needs a person and splits a payment into the pieces of its bar, `proof_text.py` writes the proof in plain sentences, and `draw.py` holds all the HTML and CSS. `live.py` reads Postgres, `demo.py` plays `demo.json`, and `record.py` makes that file.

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
- There are two modes. Free Gemini is the default, so that the project works on a free model. `--claude-code haiku` uses Claude through Claude Code, on one's own subscription. `modes.py` chooses. Long scoring runs use Claude, because the free limits would stretch them over days.
- The 140 locked cases were used for release `v1.0`, with Claude. They must not be used again for it. Don't tune anything to its six mistakes.
- For OppsLab the user chose Claude for the final score. The 70 locked disputes were used for release `v2.0` and must not be used again for it. Don't tune anything to its eight mistakes.
- Claude must get no tools and no project files in those runs. `tests/test_claude_code.py` checks this.
- There is no Razorpay account yet, so Phase 6 uses the fake.
- The look, chosen from six drawings: bars that show where the money went, and one question in a panel of its own for what can't be undone. **Dark throughout, calm and professional.** The user rejected a bright yellow screen. The design is in `docs/superpowers/specs/2026-12-31-three-screens-design.md`.
- Lead with the 96% when presenting Shortstop, and mention “0 confidently wrong” with it.
- Keep building from phase to phase without stopping to ask.

## Things that are easy to get wrong

- Razorpay's `fee` already includes `tax`. On a payment row the payment is `entity_id`; on a refund row it is `payment_id`.
- BalanceTrail's API returns no item ID. We use the line number or the ledger ID.
- Gemini signs its thoughts and wants them back unchanged. So the conversation only grows, and the list of tools stays the same during a run.
- A free key gets about 500 Flash-Lite requests a day. One practice run of both agents needs about 350, the 210 locked cases about 900, and the large attack test about 1,000. `resume.py` saves finished cases in `reports/progress`. If a run needs a second day, commit that folder, and delete it when the report is done.
- Claude Code draws on the same plan limits as ordinary chats. One dispute takes less than 1% of the 5-hour limit. The 140 locked cases took about 12 minutes with three workers.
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
- In the screens, show outside text only with `st.code`, or with `st.text` for an ID inside a proof sentence. As Markdown it could fake a message or load a picture. `draw.py` is the only place that writes HTML, and it gets only our own labels and amounts.
- The CSS in `draw.py` relies on class names of Streamlit 1.69. After an update, open the screens in a browser: the tests can't see that something covers a button.
- A sentence in `proof_text.py` may never say more than its record. What somebody typed stays out of it, and an unknown kind of record gets no sentence of its own.
- Show times in India. A file with only a date is saved as midnight in India, which is the day before in UTC.
- Streamlit's host swaps in new code while the app runs, and keeps everything in `st.cache_resource`. Never cache data there whose shape can change. After every push to `main`, open a case on the live demo.
- A case can have several fixes. Never judge it by the last one.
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

The build plan is a separate document that isn't in this repository. `PROGRESS.md` lists what was built in each of its 11 phases.
