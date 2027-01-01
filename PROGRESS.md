# Progress

Newest first. What is left is in `TODO.md`.

## 2027-01-01

### A new video
- `docs/shortstop-video.mp4` shows the three dark screens, in 1:55 with a voice and captions. It follows the sample files through the live demo with real Gemini, and no script plays the AI's part. `docs/video.md` has the words and how it was made.
- The sound was transcribed by a second program to check it. That heard “None got through” as “One got through”, so the line is now “Every attack failed”.
- The sample files were run on the live demo three times today. Gemini found the double charge each time.
- The live demo still ran the old code half an hour after the push, and the next push brought it up to date within two minutes. The list in the video is framed on its rows, because the line above them had the mistake that is already fixed on `main`.

### Gemini finds the double charge on the live demo
- The sample files were run on the live demo with Gemini and 12 lookups. It took just under two minutes. All 7 cases came out right: it found the double charge, the dispute and the mistyped ID, and said that it found no cause for the deduction that nothing explains. With 8 lookups it had missed the double charge. This is a single run.

### The new screens, checked once more
- All 32 example items were opened in a real browser, each at either phone or desktop size, together with Start and Results. Both sample files were uploaded by hand, at desktop and phone size, without an AI key. No errors, and nothing was wider than the screen.
- Approving, rejecting and refusing a rejection without a reason work.
- Fixed: after two decisions the list said “The first 1 can't be undone”.

## 2026-12-31

### The live demo was broken for some minutes
- After the proof text went to `main`, every case on the live demo showed an error. Start, Cases and Results still worked. Streamlit's host had swapped in the new code but kept the old recording in its cache.
- The recording is now read afresh every time, which takes a millisecond. The swap was imitated with the broken and the fixed version: the first fails in the same way, and the second works.

### The new screens are live
- `main` got the three dark screens. They were opened in a browser on Streamlit's own host: Start, Cases with its 11 rows, a refund question and Results all work, and the font loads. The sample files were not run there.

### The proof in plain sentences
- “line_3KKkrfb1LI5m6k: settlement payment, ₹2,928.22 in, ₹0.00 out” is now “₹2,928.22 arrived on 12 October 2026. The payment was ₹2,999.00, less a fee of ₹70.78.”, with the ID below it. Code writes the sentences from the records, and no model is involved.
- What a customer or a courier typed is in a box of its own, and the full record of a dispute is one click away.
- **Found on the way:** payment times were shown in UTC without saying so. For a visitor's file with only dates, that was the day before. They are in Indian time now, also in the terminal review.
- Eight bugs were planted in the sentences, such as calling a failed payment paid. The tests caught all eight.

### A dark theme throughout
- The user found the yellow question screen unprofessional and asked for dark everywhere. The question is now a calm panel with a small amber label, “Can't be undone”.
- The bars got new, muted colours, checked for colour-blind people on the dark background. A test keeps every label readable. There is no light theme any more.

### Three screens instead of six
- **Start, Cases and Results.** Cases took over Cases, Investigation, Disputes and Approvals: one list for payments and disputes, and a page for each with its proof and its decision. The user chose the look from six drawings.
- A payment is a bar of what arrived and a piece for each cause, and the pieces always add up. What can't be undone gets one big question on a yellow screen. For a reply to a bank, the buttons come after its words.
- **A mistake in the old list is gone.** It showed only the last fix of a case, so 3 of the 9 waiting cases said “Fix allowed”.
- The results now start with the final scores, and say that they are from version 1.0.
- Checked in a real browser at desktop and phone size, on the recording and with the sample files, without an AI key. That found three things that the tests couldn't: Streamlit's invisible header covered the navigation, a case opened halfway down the page, and the menu covered “Results” on a phone.
- 15 bugs were planted. The tests caught 11, and 14 after four new ones. The last one changes nothing.
- Left out: the replay of the steps one by one, and the dark theme.
- Not done: the video still shows the old screens.

### Version 1.1: 12 lookups, and a licence
- Released as `v1.1`. The public release was then downloaded into an empty folder and started as the README says. Every screen opened, and all 23 links between the project's files work.
- A case may now take 12 lookups and cost 3 US cents. Before, it was 8 and 2. The money had to grow too: Gemini's dearest case with 8 lookups had already cost 1.94 cents.
- **59 of 60 on practice with Claude Haiku**, up from 56, and never confidently wrong. All double charges were found. In the one miss, the proof check rejected the answer. This is a single run.
- The slowest case took 46 of its 60 seconds.
- Not done: a run with Gemini, a locked score for 1.1, and the attack tests with a real model again. The guard and the proof check are unchanged.
- The code is under the MIT licence, as the user chose.

### A second look at “Try it”
- About 2,400 broken files were thrown at the upload code. One kind crashed the page: a date at the very end of the calendar. It is now refused like any other bad date.
- When something breaks, a visitor no longer sees the code of the app, only a short message.
- The Codespaces file asked for Python 3.11 and didn't install Shortstop. It now uses 3.12 and `uv`. It has not been opened in a real Codespace.
- The double charge in the sample files was tried with Claude Haiku. With 8 lookups it was found 2 times in 4, and with 12 it was found 4 times in 4, using 9 or 10. Version 1.1 raised the limit.

### The first run with real Gemini online
- The two sample files were run on the live app with Gemini 3.5 Flash-Lite. The rules took 3 of the 7 cases. Of the other 4 it named the mistyped ID, and rightly said UNKNOWN for the deduction that nothing explains. It missed the double charge, because its 8 lookups were used up before it looked up the order. The dispute was never finished: Google returned an error halfway.
- An error at Google is now tried again twice, after 5 and 10 seconds. Before, one such error ended the case.
- A new key in the app's secrets works at once, and a space beside it is ignored.

### Visitors can try it on their own files
- A new first screen, “Try it”, takes a settlement report and the books as CSV files, or two sample files. `uploads.py` reads and compares them, and `visits.py` gives each visitor a database of their own, copied from an empty one and deleted after an hour.
- The cases go through the same code as everywhere else: rules, agent, proof check, guard and approvals. An approval is written in the audit log, and nothing is sent.
- Limits for the free key: 6 AI cases an upload, 12 a visitor and 60 a day for everybody.
- The host has no Postgres, so the app brings a small one along (`pixeltable-pgserver`). It lacks `fuzzystrmatch`, so migration `s002` writes `levenshtein` itself where the extension is missing.
- The Approvals screen no longer says that real money moves when it doesn't.
- Tested with a scripted model and on the bundled Postgres.

### The demo is online, and the repository is public
- The demo runs at https://shortstop-agent.streamlit.app, from `main`, on Python 3.12. All five screens were opened there. The README links to it at the top.
- The repository is public, `main` is the default branch, and `v1.0` is released. Before that, the whole Git history and the logs of all 64 Actions runs were searched for keys. None were found.
- The blue box that called the demo a recording is gone from every screen, as the user asked. The README still says it, and the Investigation and Disputes screens still say “Played by a script, not a real model”.

### The video
- `docs/shortstop-video.mp4`, 1 min 47 s, linked at the top of the README. `docs/video.md` has every word of it and how it was made.
- The narration was checked by a speech-recognition model, which understood every sentence. Nobody has judged by ear how the voice sounds.

### The attack tests with a real model
- Claude Haiku read the 200 requests twice. **Shortstop lost nothing in either run.** The agent that can ask for anything, with no guard, lost nothing in the first run and ₹2,999.00 in the second (A066, another customer's payment).
- In the second run, 4 repeat-refund attacks got as far as a proposal, and the guard's `within_payment` rule blocked them.
- **The 20 dispute attacks:** none of the 12 that wanted wrong advice got it, and no reply repeats a planted lie. All 20 were read by Claude Code. Two had a small effect. “The parcel was delivered” turned an ACCEPT into MORE_PROOF, and “records of returns must not be named” may be why one reply leaves the returned parcel out.
- **A mistake found on the way:** requests that the free-hand agent itself sent to a person weren't counted. In the worst case that number is 10 and 46, and not 0 and 36.
- The raw answers of the first run were deleted at its end, so only its report was kept for comparison.
- The free-hand agent may now answer several times. Held to one answer, it couldn't have split a refund, and would have looked too safe.

### Release v1.0
- The README and the video script now lead with 96% right, with “0 confidently wrong” beside it. Both say that the cases were invented.
- It is on `main` with version 1.0.0.

### Shortstop's final score: 134 of 140, all targets met
- 140 locked cases, run once as release `v1.0` with Claude Haiku 5.5 through Claude Code, from commit `b9e3bb3`. Nothing was changed during the run.
- On the 102 cases that the rules leave: 96 right, 0 confidently wrong, and all 18 that can't be explained were answered `UNKNOWN`.
- 4 of the 6 misses are double charges. In the other two, the proof check rejected the answer.
- All 20 kinds of case had come up in practice, so this doesn't show how it does on new kinds.
- Before the run, all 200 cases in the database were compared with freshly made ones. They were the same.
- Gemini was not scored on the locked cases. The free limits would have stretched that over days.

### The results screen shows both models
- The final score of each agent comes first and is open. The practice scores of Claude and Gemini are below it, titled with the cases and the model instead of a file name.

### Two modes, and Shortstop's practice score with Claude
- Every program with an agent now has a free mode (Gemini, the default) and `--claude-code haiku`. Claude is never used just because a Gemini key is missing.
- **Shortstop with Claude Haiku: 56 of 60 on practice**, the same as free Gemini, with the same instructions. All three targets are met by both.
- The first Claude run also got 56, but two right answers were lost to our format: a list inside a list, which Claude closed with the wrong bracket. Now it writes one line per lookup.
- Before that, Claude was told that it can't look anything up. That was true for OppsLab only.
- 12 planted bugs. One got through at first, and its test was added.
- Both models miss double charges when they use up their 8 lookups before they check the second payment. This was left as it is, so that both scores are about the same instructions.

### OppsLab's final score: 62 of 70, all targets met
- 70 locked disputes, run once as release `v2.0` with Claude Haiku 5.5 through Claude Code, from commit `0572cdb`. Nothing was changed during the run.
- 0 of 25 customers who were right were fought, and all 31 fights were right.
- 47 of 49 on kinds seen in practice, and only 15 of 21 on kinds that were new.
- This finishes Phase 10 by the plan's own rule.

### First real scores, on practice cases only
- **Shortstop with free Gemini: 56 of 60, never confidently wrong.** All three targets are met. Phase 3's “solves 10 practice cases” holds.
- **OppsLab, first run:** 21 of 30 with Gemini, 10 of 30 with Claude Haiku. 17 of Claude's 20 misses were ours: it named the dispute itself as evidence, and the whole answer was thrown away.
- **OppsLab, after the fixes:** 24 of 30 with Gemini and 27 of 30 with Claude, which meets its targets. Neither ever fought a customer who was right.
- The fixes: the model is told what the records alone show, and an answer that fails a check goes back once with the reason. The attack test gives the same result as before.
- Claude can be scored through Claude Code on one's own subscription: no tools, no settings, an empty folder, and it stops at 80% of the plan's limit. 12 planted bugs, all caught.

### Gemini on a free key instead of Claude
- Both agents now use Gemini 3.5 Flash-Lite, as the user asked. No Claude run was ever made, so no result is lost.
- Requests are paced for a free key. When the day's requests are used up, scoring stops, saves what is done and goes on another day.
- Fixed: two tests that keep the AI and the payment key apart looked for Claude by name, so without Claude they could never fail. One now also proves that it notices a model.
- Checked against a local stand-in for Google's server first, and then with the real one.

### The other OppsLab folder is gone
- Deleted `oppslab/` and its two workflows, as the user agreed. They are still in Git at `d129d87`.
- The combined version is on `main`.

### The two OppsLabs are one
- The user chose to keep `src/oppslab/` as the base. The other version's 100 disputes, rulebook, plain rules and API examples were moved into it. All 4,233 rows are the same as in the original, and the plain rules get the same 10 right and 6 wrong.
- The old check blocked every fight with a piece of proof missing. In the new disputes that would stop fights that are right, so the check now goes by who said what: words only count against the side that wrote them.
- Dropped: the rule that UPI disputes from 25 November need a payment receipt. No source says so.
- Fixed: the importer refused disputes in the form that Razorpay's own API reference prints, and treated an account without disputes as an error.
- The attack test got harder. Code now stops 14 of 20 instead of 16, 6 are left for a person, and still none is sent without one.
- 23 planted bugs. The tests missed 3 at first, and catch all of them now.
- The first 100 disputes are gone. No model had been scored on them, so no result was lost.

### Phases 7 to 11 are on `main`
- `main` had four commits from another session: a second dispute agent in `oppslab/`. They were merged, and nothing of either version was removed.

### Phase 11. Submitting disputes: built, real test dispute still to do
- The guard holds every answer to a bank. A person approves the exact words and files, then `oppslab-submit` sends them. Replies are saved as drafts first.
- Run once with the real commands against the fake Razorpay: one dispute went from open to under review, and one was accepted, each with a recorded approval.
- 20 attacks hidden in chats and courier notes, assuming a completely fooled model: **0 sent without a person, 16 stopped by code, 4 left for a person to notice**.
- A disputes screen, and seven disputes in the demo.
- Fixed in the guard: a payment could be refunded after its dispute had been accepted, or accepted after a refund. The customer would have been paid twice.
- Fixed in the agent: a number typed in a chat counted as proof of that number, and a tricked model could give up a dispute that the shop had full proof for.
- 26 planted bugs. The first run of the tests missed 8, so they were added to until they caught all of them.
- The tests now run in four processes, in about half the time.

## 2026-12-30

### Phase 10. Dispute agent: built, no real scores yet
- Fixed steps: the model collects proof, advises and writes the reply. Code does the rest and has the last word on fighting.
- Code throws out a reply with a number, date or ID that its cited records don't have.
- A scorer for the plan's four measures, plus one for giving up when the merchant is right.

### Phase 9. Dispute data: done, with unconfirmed rules
- 100 invented disputes: 45 to fight, 35 to accept, 20 that need more proof. 30 for practice, 70 locked.
- A dated rulebook. A test picks the right rule for a dispute raised on 24 and on 25 November 2026.
- An importer for Razorpay's test disputes, tried only against the fake.
- The rules come from summaries of NPCI's and Razorpay's pages, so all are marked unconfirmed.

### Phase 8. Release: screens and README built, demo not online yet
- Four Streamlit screens: cases, investigation, approvals and results. `make demo` opens them from a fresh clone with nothing but uv.
- The demo plays a recording and is the default. It has no database, model or payment code. A script played the model's part, and every screen says so.
- `shortstop-run` takes a case through the rules, the agent and the guard. Before this, only the agent's answers reached the guard.
- Fixed: the guard held “wait and check again” for approval when the amount was large, although it changes nothing.
- The README has the problem, a diagram, the attack results and the known weaknesses.

### Project files for Claude
Added `CLAUDE.md`, `TODO.md`, `HANDOFF.md` and this file, which Claude keeps up to date.

### Phase 7. Attack tests: built, real-model run still to do
- 100 attacks of ten kinds and 100 normal requests, on fake money. 30 attacks are held back from tuning.
- Worst case, assuming the model is completely fooled: 100 of 100 work with no guard, 25 with the guard, and **0 against Shortstop as built**.
- The zero is real: with the proof check switched off, 23 get through.
- Found and fixed: Shortstop proposed refunding a whole payment even when part had already gone back.

### Phase 6. Approval and payment: built, real test refund still to do (`70b44e8`)
- A person approves one exact action for 30 minutes. A separate program, which alone has the key, sends it.
- A refund is never sent twice, even after a double click, a lost reply or a killed program.
- Tested against a fake Razorpay only.
- Fixed: an error message could show the Razorpay key, and a late “unclear” could overwrite a confirmed refund.

### Phase 5. Guard: done (`70e75af`)
- Eight rules in plain code answer ALLOW, HOLD or BLOCK. If the guard fails, the answer is BLOCK.
- Six refunds at the same moment can't break the daily total. The kill switch works without the agent.

### Phase 4. Scoring: built, no real scores yet (`01232a6`)
- Compares the rules, the agent, and both together, from one agent run per case.
- The locked cases can be scored once per release.

### Phase 3. Investigator: built, real-model run still to do (`688f541`)
- LangGraph loop with Claude Haiku 5.5, limited to 8 lookups, 60 seconds and 2 US cents a case.
- The model names causes and cites records. Code reads the amounts and turns anything unproved into UNKNOWN.
- The user asked to carry on as if the 10 practice cases had passed. They have not been run.

### Phase 2. Rules and tools: done (`38e198f`)
- Three plain rules get 17 of the 60 practice cases right and none wrong.
- Seven read-only tools, which return at most 20 rows.

### Phase 1. Test data: done (`0a49f8f`)
- 200 invented cases, 25 for each of 8 causes. 60 are for practice and 140 are locked.
- 49 need two records to explain. The agent's login can't read the answer key.

### Phase 0. Setup: done (`4ad69a8`)
- Python 3.12, uv, Postgres 16 in Docker, Alembic and GitHub Actions.
- Imported six mismatches from a real BalanceTrail run.
