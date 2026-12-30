# OppsLab

When a customer asks their bank to reverse a payment, the store has to answer with proof before a deadline. OppsLab will gather that proof, say whether to fight or accept, and draft the reply. It lives in the same repository as [Shortstop](../README.md) so that both use one guard.

**Status:** the data is built: a dated rulebook, 100 labelled disputes and a reader for Razorpay's test disputes. There is **no agent yet**, so there are no results to show.

## Run it

You need Docker and [uv](https://docs.astral.sh/uv/). Run these from this folder. OppsLab has its own database, so Shortstop can run at the same time.

```bash
make check     # lint, types and tests, the same as CI
make data      # load the 100 test disputes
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
- **False leads.** Customers complain in cases the store should win. A parcel is signed for at a stranger's address. A refund reaches the bank but is too small.
- **Checked twice.** The tests judge all 100 cases again from the records, without the generator's code, and must reach the recorded answer.
- **Repeatable.** The seed is fixed. A test fails if the cases ever change, because scores only compare on the same cases.

The answers are in their own Postgres schema, `answers`. The agent's login, `oppslab_agent`, can read the records and is refused everything else. A test logs in as the agent to prove it.

## Razorpay's test disputes

Every Razorpay test account comes with [disputes already made](https://razorpay.com/docs/payments/disputes/test-integration). `make disputes` saves them, and running it again updates their status. It only reads, and it refuses any key that doesn't start with `rzp_test_`.
