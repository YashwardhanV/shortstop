# To do

Finished tasks move to `PROGRESS.md`.

## Needs the user

- [ ] Choose which OppsLab to keep. `HANDOFF.md` compares them. Claude suggests keeping `src/oppslab/`, because it can submit answers safely, and moving the other one's harder disputes and rulebook into it.
- [ ] Later, as the user said: add the repository secret `ANTHROPIC_API_KEY` (Settings → Secrets and variables → Actions). It unlocks the three real-model runs below.
- [ ] Switch the default branch to `main` (Settings → General → Default branch).
- [ ] Decide whether small refunds should still go out without a person. In the attack test, 25 of 100 got past the guard alone because of this.
- [ ] Get a Razorpay account and an `rzp_test_` key, and make one test payment.

## Real-model runs, once the key is there

- [ ] **Score** workflow on `practice`. This also covers Phase 3's “solves 10 practice cases”.
- [ ] Read the failures and fix the prompt or tools. Raise `PROMPT_VERSION` if the prompt changes.
- [ ] **Attack** workflow. Put its table in the README beside the worst case.
- [ ] **Score** workflow on `locked`, once, for the first release. Commit its report straight away.

## Phase 6, still open

- [ ] A small command that loads one real Razorpay test payment as a case.
- [ ] One real refund in Razorpay's test mode.
- [ ] Confirm with a real call that a dispute row carries `payment_id`, and that `X-Refund-Idempotency` works.

## Ideas, not agreed yet

- [ ] Let the guard check for itself that a refund is deserved, by finding the second payment for the same order.
- [ ] Add 30–50 messier cases, because the current ones were made by code and are clean.
- [ ] Raise the ₹500 limit for bookkeeping only. About half of those fixes wait for a person today.
- [ ] Offer the seven read-only tools as an MCP server.
- [ ] Record runs in Langfuse.
- [ ] Add a font with Hindi letters, so that records in Hindi can go to the bank as files.
- [ ] Search the shop's policies with pgvector. The user's other chat suggested it, but each shop has one short policy today.

## Phase 8. Release, still open

- [ ] **User:** put the demo online. On share.streamlit.io choose this repository, `main` and `streamlit_app.py`, then set the app to public. It plays the recording, so it needs no secrets.
- [ ] **User:** record the two-minute video. The script is in `docs/video-script.md`.
- [ ] When real runs exist, replace the scripted recording with them.
- [ ] Tag `v1.0` after the locked cases have been scored.

## Phases 9 to 11. OppsLab, still open

- [ ] Find a source for the receipt rule (UPI disputes from 25 November 2026), or drop it. The other session looked and found none.
- [ ] Read the original sources of the rulebook (Razorpay's evidence guide and NPCI circular OC 240/2026-27), correct the rules and set `confirmed = true`.
- [ ] Import the five disputes of a real Razorpay test account, and map its reason codes to our reasons.
- [ ] Score the dispute agent on `practice`: the **Score** workflow with `oppslab`. Then fix what it shows, and score the 70 locked ones once.
- [ ] Run the **Attack** workflow. It covers the 20 dispute attacks too. Read every reply in its report.
- [ ] Submit one real test dispute, from open to under review, with a recorded approval. This needs the Razorpay test key.
- [ ] With that key, check two guesses: that the contest call takes our fields, and that Razorpay never submits a draft by itself.
- [ ] Tag `v2.0` after that.
