# OppsLab

When a customer asks their bank to reverse a payment, the store has to answer with proof before a deadline. OppsLab will gather that proof, say whether to fight or accept, and draft the reply. It lives in the same repository as [Shortstop](../README.md) so that both use one guard.

**Status:** the agent is built and tested with a scripted model, but **no real model has been scored yet**, so there are no results to show. Nothing is sent to Razorpay yet.

## Run it

You need Docker and [uv](https://docs.astral.sh/uv/). Run these from this folder. OppsLab has its own database, so Shortstop can run at the same time.

```bash
make check     # lint, types and tests, the same as CI
make data      # load the 100 test disputes
make baseline  # score the plain rules on the practice cases
make review    # let the agent advise on 5 practice disputes (needs ANTHROPIC_API_KEY)
make score     # compare the rules and the agent on the practice cases (same)
make disputes  # read the disputes in your Razorpay test account (needs a test key)
```

The defaults match `docker-compose.yml`. Copy `.env.example` to `.env` to change them. To start again with an empty database, run `docker compose down -v`.

## The rulebook

[`rulebook.toml`](src/oppslab/rulebook.toml) says what each dispute code means and which proof answers it. It covers four reasons on UPI, RuPay and Visa:

| Reason | Proof to look for |
|---|---|
| `GOODS_NOT_RECEIVED` | Delivery proof, chats, delivery policy |
| `REFUND_NOT_PROCESSED` | Refund record, matching bank statement, chats, refund policy |
| `CHARGED_TWICE` | An authorisation and an invoice for each charge |
| `NOT_RECOGNISED` | Authorisation log, earlier payments, invoice, delivery proof |

- **Rules have dates.** A dispute gets the rule in force on the day it was raised, by the date in India. UPI code 1084 works for a dispute raised on 24 November 2026 and has no rule on the 25th.
- **It never guesses.** An unknown code, a retired code or a dispute from before 1 October 2026 is an error that a person has to look at. Mastercard isn't covered, because its code 4853 stands for several different reasons.
- **Every rule names its source.** Most come from [Razorpay's evidence guide](https://razorpay.com/docs/payments/disputes/submit-evidence).

**Not checked yet:** the UPI change comes from NPCI circular OC 240/2026-27, and NPCI's site refused our request for it. The two rules it affects follow [news reports](https://bfsi.eletsonline.com/upi-dispute-rules-npci/) and are marked `checked_against_original = false`. The reports also mention new UPI codes for undelivered and returned goods, which aren't here because their numbers weren't given.

## The test data

100 invented disputes, 25 for each reason. 30 are for practice and 70 are locked for final scoring.

| Right answer | Cases | When |
|---|---|---|
| `FIGHT` | 45 | The records prove the customer's claim wrong |
| `ACCEPT` | 35 | The records prove the customer right |
| `NEEDS_PROOF` | 20 | One piece of proof is missing or contradicts another |

- **Real records, not summaries.** Each case is spread over orders, payments, authorisation logs, invoices, refunds, bank lines, courier scans and chats, among 240 earlier orders with nothing wrong.
- **Reading decides most of them.** 57 of the 100 cases get another answer if the chats and courier notes are ignored. A scan says the parcel was handed over, and its note says nobody was home. A customer complains, then finds the parcel. A thief explains the new phone just as a real customer would.
- **The deciding message is buried.** Half the chats have 7 messages or more, with small talk in between and some of it in Hinglish.
- **Some kinds are saved for the end.** Practice shows 30 kinds of case. The locked set has 12 more, so learning the practice cases by heart won't be enough.
- **Checked twice.** The tests judge all 100 cases again from the records, without the generator's code. What each message means comes from [a table made by hand](tests/readings.py), and an unlisted message fails the tests.
- **Repeatable.** The seed is fixed. A test fails if the cases ever change, because scores only compare on the same cases.

**What they still don't test:** the messages are short and clear, each deciding one has only one to three wordings, and the locked cases reuse the wordings from practice. Real customers are vaguer than this.

The answers are in their own Postgres schema, `answers`. The agent's login, `oppslab_agent`, can read the records and is refused everything else. A test logs in as the agent to prove it.

## Before anyone decides

[`prepare`](src/oppslab/prepare.py) settles what plain code can. It stops, and says why, if the dispute isn't open, the deadline has passed or no rule covers its code. Otherwise it lists each kind of proof the rule asks for, with the records that provide it or as missing. A missing item isn't always needed to win: two real orders answer a double charge without any refund.

## The draft check

[`draft`](src/oppslab/draft.py) rejects a reply unless every sentence cites a record from the same case. Every amount, date, number and ID in a sentence must also appear in a record it cites, so a real ID can't back an invented figure.

It can't judge meaning. "The customer was rude" passes if it cites any real record, and so does a number written as a word. That is one reason a person will approve the exact text.

## The baseline to beat

Plain rules answer only when structured records settle a case, and never read a chat. On the 30 practice cases they got **10 right and 6 wrong, and left 14 for the agent** ([full table](reports/rules-baseline.md)).

The 6 mistakes are all cases where the records look settled and somebody's words say otherwise. An agent has to get those right too, not only the ones the rules leave.

## The agent

A fixed set of steps, not an open-ended loop. The model, Claude Haiku 5.5, is asked at most two questions:

1. Code checks the deadline, picks the rule and lists the missing proof. If it stops here, the model is never asked.
2. **The model reads the whole case** and says `FIGHT`, `ACCEPT` or `NEEDS_PROOF`, with the records that decide it.
3. Code checks that every cited record belongs to the case, and that missing proof is a kind the rule asks for.
4. Only for `FIGHT`, **the model writes the reply**, and the draft check above goes over it.

- **One second chance.** An answer that fails a check goes back once with the reasons. After that, a decision doesn't count, and a draft is thrown away while the advice stays.
- **Limits:** 60 seconds and 2 US cents per dispute.
- **Every reply is saved,** so a review can be played back without the model. The agent's login can't read past reviews.
- **The explanation is the model's own words.** Nobody has checked it, unlike the draft.

To score it from GitHub, add a repository secret called `ANTHROPIC_API_KEY`, then start the **OppsLab score** workflow from the Actions tab. The locked cases can be scored once per release.

**A limit of the score:** the cases, the right answers and the instructions to the model all have the same author. The instructions say how to weigh a record without describing any case, but real disputes will be harder.

## Razorpay's test disputes

Every Razorpay test account comes with [disputes already made](https://razorpay.com/docs/payments/disputes/test-integration). `make disputes` saves them, and running it again updates their status. It only reads, and it refuses any key that doesn't start with `rzp_test_`.
