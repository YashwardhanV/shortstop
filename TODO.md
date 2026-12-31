# To do

Finished tasks move to `PROGRESS.md`.

## Needs the user

- [ ] Give the Streamlit app a Gemini key of its own, from a new project. Then the two apps no longer share the free requests.
- [ ] For the free mode, create a Gemini key at aistudio.google.com and put it in `.env`.
- [ ] Choose a licence. The repository is public and has none, so nobody may reuse the code.
- [ ] Decide whether small refunds should still go out without a person. In the attack test, 25 of 100 got past the guard alone because of this.
- [ ] Get a Razorpay account and an `rzp_test_` key, and make one test payment.

## Real-model runs

- [ ] Shortstop misses double charges when its 8 lookups run out: 4 of its 6 locked misses, and half the tries on the live demo's own sample files. With 12 it found that one every time (4 of 4, Claude Haiku). Raise the limit, score practice again, and release it as v1.1. Never tune with the locked cases.
- [ ] Let somebody else write new attacks. All 200 and all 20 have been seen by now, also the 30 that were held back.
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
- [ ] Search the shop's policies with pgvector. Not needed yet, because each shop has one short policy.

## Phase 8. Release, still open

- [ ] When real runs exist, replace the scripted recording with them.

## Phases 9 to 11. OppsLab, still open

- [ ] Read NPCI circular OC 240/2026-27. Then correct the two UPI rules it changes, add its new codes, and set `checked_against_original = true`.
- [ ] Import the five disputes of a real Razorpay test account.
- [ ] Gemini accepts disputes too early when proof is missing. Both models miss a stolen phone and a payment without a code.
- [ ] The dispute agent asks for more proof where it should accept (7 of its 8 locked mistakes). Improve that with new practice disputes, and never with the locked ones.
- [ ] Submit one real test dispute, from open to under review, with a recorded approval. This needs the Razorpay test key.
- [ ] With that key, check two guesses: that the contest call takes our fields, and that Razorpay never submits a draft by itself.
- [ ] Tag `v2.0` after that.
