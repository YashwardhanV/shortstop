# OppsLab

A customer asks their bank to take a payment back, and the merchant has to answer with proof before a deadline. OppsLab gathers the proof, says whether to fight or accept, and drafts the reply.

It lives in the same repository as Shortstop, so it uses the same guard, approvals and scoring instead of copies of them.

**Status:** the data and the agent are built. **No real model has been run yet**, so there are no scores.

## The agent

The agent follows a fixed list of steps. The model does three of them, and ordinary code does the rest.

| Step | Done by |
|---|---|
| 1. Stop if the deadline has passed | Code |
| 2. Pick the rule for the reason and the day | Code |
| 3. Name the records that matter | Model |
| 4. List the needed proof that is missing | Code |
| 5. Advise: fight, accept, or find more proof | Model |
| 6. Overrule a fight if proof is missing or the shop's own records speak against it | Code |
| 7. Write the reply, with evidence after every sentence | Model |
| 8. Throw the reply out if a number, date or ID isn't in the records it cites | Code |

- **Code can stop a fight, but never start one.** The worst it does by itself is ask for more proof.
- **Code can't tell whether a sentence is true.** It finds numbers, dates and IDs that the records don't have. “The customer was happy” would pass, so a person has to read every reply.
- A reply has at most 1,000 characters, because Razorpay takes no more.

### The targets

| Measure | Target |
|---|---|
| Right advice | 85% or more |
| Fought when the customer was right | 5% or less |
| Facts without evidence | 0 |
| Advice after the deadline | 0 |

To measure them, start the **Score** workflow and choose `oppslab`, or run `uv run oppslab-score practice` with an `ANTHROPIC_API_KEY`. The scores are about the advice and the proof. They never say how many disputes would be won, because only a bank decides that.

## The rulebook

[`rulebook.toml`](rulebook.toml) says which proof each kind of dispute needs, and from which day. The rule that counts is the one for the day the dispute was raised.

| Reason | Must be there | Also helps |
|---|---|---|
| Goods not received | Delivery record | Chats, refund policy |
| Refund not processed | Refund record, matching bank entry | |
| Charged twice | A login for each payment, an invoice for each order | |
| Payment not recognised | Login record, invoice | Delivery record |

For UPI disputes raised from 25 November 2026, the payment receipt must be there too.

**None of these rules is confirmed yet.** They come from summaries, because the original pages couldn't be opened from here. Each rule carries its source and `confirmed = false`. The split between “must be there” and “also helps” is our own choice.

OppsLab has no rule about how many days a merchant gets, because no source gave one. It uses the `respond_by` date that Razorpay puts on each dispute.

## The test disputes

100 invented disputes: 45 to fight, 35 to accept and 20 that need more proof. 30 are for practice and 70 are locked.

- **Seven should be fought only because they are old.** The same records would need more proof under the newer rule, and six newer disputes show exactly that.
- **False leads:** an angry chat about a parcel that arrived the next day, and a small refund for something else.
- **The answers are hidden** in the same `answers` schema as Shortstop's. The agent's login can't open it.
- The tests work out every answer again from the records and the rulebook, without the generator.

```bash
uv run oppslab-testdata   # load the 100 disputes
uv run oppslab-import     # copy the disputes of a Razorpay test account
```

The import has only been tried against the fake Razorpay. Its test codes don't say what the customer's complaint is, so those disputes arrive without a reason.
