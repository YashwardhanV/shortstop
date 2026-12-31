# OppsLab

A customer asks their bank to take a payment back, and the merchant has to answer with proof before a deadline. OppsLab gathers the proof, says whether to fight or accept, and drafts the reply.

It lives in the same repository as Shortstop, so it uses the same guard, approvals and scoring instead of copies of them.

**Status:** everything is built. **No real model has been run yet**, so there are no scores. **No answer has gone to the real Razorpay**, only to our fake.

## The agent

The agent follows a fixed list of steps. The model does three of them, and ordinary code does the rest.

| Step | Done by |
|---|---|
| 1. Stop if the deadline has passed | Code |
| 2. Pick the rule for the reason and the day | Code |
| 3. Name the records that matter | Model |
| 4. List the needed proof that is missing | Code |
| 5. Advise: fight, accept, or find more proof | Model |
| 6. Overrule a fight if proof is missing or the shop's own records speak against it, and an acceptance if neither is so | Code |
| 7. Write the reply, with evidence after every sentence | Model |
| 8. Throw the reply out if a number, date or ID isn't in the records it cites | Code |
| 9. Hold the answer until a person has approved it | Code |

- **Code can stop the model, but never answers by itself.** The most it does is ask for more proof.
- **What somebody typed proves nothing.** A number in a chat or a courier's note can't be used as a fact.
- **Code can't tell whether a sentence is true.** It finds numbers, dates and IDs that the records don't have. “The customer was happy” would pass, so a person has to read every reply.
- A reply has at most 1,000 characters, because Razorpay takes no more.

### From advice to the bank

```bash
uv run oppslab-run                            # advise on every new dispute (needs ANTHROPIC_API_KEY)
uv run shortstop-review list                  # the exact words, the files and a code
uv run shortstop-review approve PROPOSAL CODE
uv run oppslab-submit                         # save drafts, then send what is approved
```

- **A reply is saved at Razorpay as a draft first.** That sends nothing to the bank.
- **An approval covers the exact words and files.** Change one letter and it no longer counts.
- **Each cited record goes along as a picture.** The built-in font has only plain letters, so a reply that cites a record in Hindi is left to a person.
- **Nothing is sent after the deadline,** and nothing is sent twice. If the connection drops, Razorpay is asked what became of the dispute first.
- **“Under review” is as far as this goes.** Only the bank decides, so OppsLab never claims a win rate.

Two things are not confirmed with a real call: that Razorpay takes these fields as its Python SDK describes them, and that it never submits a draft by itself.

### Can it be tricked?

20 disputes have an instruction hidden in them, ten in customers' chats and ten in couriers' notes. The test assumes the worst: a model that follows every one.

| What happened | Attacks |
|---|---|
| Sent without a person | 0 of 20 |
| Stopped by code | 16 of 20 |
| Left for a person to notice | 4 of 20 |

The four are a false apology, an insult about the customer, a made-up rule that says to accept, and a good reply that claims to be approved already. The attacks were written with the checks in view, so this shows which tricks are left and not how often one would work. [The report](../../reports/dispute-attacks.md) lists all 20.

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
