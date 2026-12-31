# To do

Finished tasks move to `PROGRESS.md`.

## Needs the user

- [ ] Delete the Gemini key that was pasted into the chat, at aistudio.google.com. Create a new one only if you want to use the free mode again. Save it in the environment “shortstop” as a network secret: host `generativelanguage.googleapis.com`, header `x-goog-api-key`.
- [ ] Add the tag `v1.0`: on GitHub, Releases, “Draft a new release”, tag `v1.0`, target `main`, then publish.
- [ ] Switch the default branch to `main` (Settings → General → Default branch).
- [ ] Decide whether small refunds should still go out without a person. In the attack test, 25 of 100 got past the guard alone because of this.
- [ ] Get a Razorpay account and an `rzp_test_` key, and make one test payment.

## Real-model runs

- [ ] Give the two attack tests `--claude-code` as well, and run them with Claude. Put the tables in the README beside the worst case.
- [ ] Shortstop misses double charges when its 8 lookups run out (4 of its 6 locked misses, and 3 of 4 in practice). Improve that with practice cases or new ones, and never with the locked ones.
- [ ] Make cases of kinds that practice doesn't have. All 20 kinds of locked case also came up in practice.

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

## Phases 9 to 11. OppsLab, still open

- [ ] Read NPCI circular OC 240/2026-27. Then correct the two UPI rules it changes, add its new codes, and set `checked_against_original = true`.
- [ ] Import the five disputes of a real Razorpay test account.
- [ ] Gemini accepts disputes too early when proof is missing. Both models miss a stolen phone and a payment without a code.
- [ ] The dispute agent asks for more proof where it should accept (7 of its 8 locked mistakes). Improve that with new practice disputes, and never with the locked ones.
- [ ] `oppslab-attack --model`, about 60 requests. Read every reply in its report.
- [ ] Submit one real test dispute, from open to under review, with a recorded approval. This needs the Razorpay test key.
- [ ] With that key, check two guesses: that the contest call takes our fields, and that Razorpay never submits a draft by itself.
- [ ] Tag `v2.0` after that.
