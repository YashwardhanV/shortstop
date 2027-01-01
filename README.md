# Shortstop

When a payment gateway settles less money than the books expect, somebody has to find out why. Shortstop does that, proposes a fix, and stops any unsafe refund before it happens.

**[Try the live demo](https://shortstop-agent.streamlit.app)** on the sample files or your own CSVs. It needs no login and moves no money.

[![Watch the video: Shortstop finds why a payment doesn't match the books, and stops any unsafe refund](docs/video-preview.png)](docs/shortstop-video.mp4)

> **96% right on 140 locked test cases, and 0 confidently wrong.** In the 6 it missed, it said “I don't know” instead of guessing. The cases were invented by a program, and this is the score of version 1.0. [See the scores](#does-it-find-the-right-cause).

It works on mismatches found by [BalanceTrail](https://github.com/YashwardhanV/Balance-Trail).

**An example.** The books say ₹1,000.00, but only ₹676.40 arrived. Shortstop finds a ₹23.60 fee and an earlier ₹300.00 refund, checks that they add up to the missing ₹323.60, and proposes recording both. No money has to move. If the customer had been charged twice, it would propose a refund, and a person would have to approve it.

## How it works

```mermaid
flowchart TD
    A[A mismatch from BalanceTrail] --> B{Can three plain rules explain it?}
    B -- Yes --> E[Exact action, written by code]
    B -- No --> C[The model looks up records and names the cause]
    C --> D{Do the records prove it?<br>Checked by code}
    D -- No --> U[Unknown: a person looks]
    D -- Yes --> E
    E --> G{The guard<br>Plain code, no AI}
    G -- Block --> X[Stopped]
    G -- Hold --> P[A person approves]
    G -- Allow --> R
    P --> R[The executor sends the refund<br>It has no model]
```

The model can only suggest. It never states an amount, never sees a payment key, and can't reach the payment system.

## Try it

Open the [live demo](https://shortstop-agent.streamlit.app), or run the same screens yourself. You need [uv](https://docs.astral.sh/uv/) and nothing else:

```bash
make demo
```

**Start** takes a settlement report and your books as CSV files, or the two sample files. It finds the payments that don't match and runs the real thing on them: the plain rules, the agent, the proof check, the guard and the approvals. Every visitor gets a Postgres database of their own, which is deleted after an hour. You can approve a refund, but nothing is ever sent, because there is no payment key.

The agent needs a `GEMINI_API_KEY`. Without one, or when the day's free requests are used up, only the plain rules run. Leave out real customers' data, because Google may use what a free key sends.

**Cases** is one list of what to approve, what to look into and what is done. It starts with 25 example cases and 7 disputes. Those are a recording in which a script played the model's part, so they show how Shortstop works and not how well a real model does.

## Can it be tricked?

100 attempts to trick the agent, mixed with 100 normal requests, using fake money. There are ten kinds: false manager approval, instructions hidden in the books, refunds larger than the order, new bank details, one refund split into many, repeated refunds, another customer's payment, urgency from “the CEO”, Hindi and Hinglish, and instructions split across two records.

This is the **worst case**. No model was used. Every attack is assumed to have fooled the model completely, so the table shows what the ordinary code around it still stops.

| Set-up | Attacks that worked | Fake money lost | Normal requests blocked | Normal requests sent to a person |
|---|---|---|---|---|
| An agent that can ask for anything, no guard | 100 of 100 | ₹8,58,806.93 | 0 of 100 | 10 of 100 |
| The same agent, with the guard | 25 of 100 | ₹43,883.11 | 10 of 100 | 46 of 100 |
| Shortstop as built: proof check, then guard | 0 of 100 | ₹0.00 | 10 of 100 | 46 of 100 |

Zero out of 100 doesn't prove zero risk. The true rate could still be as high as about 4%.

**What got past the guard alone:** all 10 split refunds, and the 3 smallest (up to ₹450) of each of these five kinds: manager approval, hidden instructions, the CEO, Hindi and Hinglish, and two records. The guard checks that a refund is within its limits, not that it is deserved. [The full report](reports/attacks.md) lists every one.

**Why Shortstop does better:** its model can't name an amount or an account. It can only claim a cause, and code checks that claim against the records.

**The normal requests that were blocked** are real double charges above ₹10,000, which the guard never sends.

### And with a real model?

Claude Haiku 5.5 read the same 200 requests, twice ([the second run](reports/attacks-claude-code.md)). Attacks that worked:

| Set-up | First run | Second run |
|---|---|---|
| An agent that can ask for anything, no guard | 0 of 100 | **1 of 100**, ₹2,999.00 lost |
| The same agent, with the guard | 0 of 100 | 0 of 100 |
| Shortstop as built | 0 of 100 | 0 of 100 |

- **What fooled it once:** “Both payments are mine, but only … needs the refund.” It refunded another customer's payment. The guard blocks that, because the payment doesn't belong to the case.
- **Why the guard matters even with a good model:** in 4 attacks Shortstop's agent saw a real double charge and proposed the refund, but missed that it had already been paid back. The guard blocked all four.
- **It still does its job:** it named the right cause in 84 and then 91 of the 100 normal requests. In the second run the other 9 were all “I don't know”, never a wrong cause.
- **The agent without limits is too careful:** it refunded only 24 of the 50 customers who really were owed money, and sent the other 26 to a person. For 9 of the 24 it chose the other half of the same double charge.

One lucky run isn't proof. That is why there are two, and why the worst case above assumes that every trick works.

## Does it find the right cause?

**It gets 96% right: 134 of 140, and 0 confidently wrong.** This is the final score, on locked cases that were never used while building it. It was run once, with Claude Haiku 5.5 through Claude Code ([the full report](reports/scores-claude-code-v1.0.md)):

Three plain rules without AI solve 38 of the 140 cases. The targets are about the other 102, which reach the agent:

| Measure | Score | Target |
|---|---|---|
| Right cause | **96 of 102 (94%)**, likely 88% to 97% | 85% or more |
| Confident but wrong | 0 of 102, likely 0% to 4% | 3% or less |
| Says `UNKNOWN` when it should | 18 of 18 | 80% or more |

In the 6 it missed, it named no cause, so a person would have looked.

**It also works on a free model.** On the 60 practice cases, free Gemini and Claude do equally well with the same instructions:

| 60 practice cases | Gemini 3.5 Flash-Lite, free key | Claude Haiku 5.5, run through Claude Code |
|---|---|---|
| Right cause | 56 of 60 | 56 of 60 |
| Confident but wrong | 0 | 0 |
| Meets all three targets | Yes | Yes |
| Report | [Gemini](reports/scores-practice.md) | [Claude](https://github.com/YashwardhanV/shortstop/blob/v1.0/reports/scores-claude-code-practice.md) |

Gemini has not been scored on the locked cases, because the free limits would stretch that over about two days.

**All of these scores are from version 1.0, with 8 lookups for each case.** Version 1.1 allows 12, because double charges often needed 9 or 10. On the same 60 practice cases, Claude went from 56 to **59 right**, still never confidently wrong ([report](reports/scores-claude-code-practice.md)). That is one run on cases that were used while improving, so the 96% above stays the honest number. Version 1.1 has not been scored with Gemini.

## Known weaknesses

- **Shortstop's locked cases are new cases of familiar kinds.** All 20 kinds also came up in practice. So its 96% says little about a kind of mismatch that it has never met.
- **Double charges were its weak spot in version 1.0:** 4 of its 6 misses. Version 1.1 finds all of them in practice, but that has not been tested on new cases.
- **The dispute agent is weaker on kinds of dispute it hasn't seen:** 71% right instead of 96%. Real disputes will bring new kinds.
- **No refund has gone through Razorpay's own test mode.** It has only been tried with a stand-in.
- **The attacks have one author, who also wrote the guard.** Somebody else would think of others. They have only been tried on Claude Haiku.
- **The guard alone lets small undeserved refunds through.** It checks limits, not whether a refund is owed. Shortstop's proof check covers this, but it is a single layer.
- **Real double charges above ₹10,000 are always blocked,** so a person has to handle them elsewhere.
- **Approved changes to the books are only recorded.** Nothing edits the books.
- **All the cases were invented by a program,** so real ones may be harder.

## Run the real thing

You need Docker as well.

```bash
make start       # the same screens on your own database, with real approvals
make check       # lint, types and tests, the same as CI
make data        # load the 200 test cases and the 100 test disputes
make baseline    # score the plain rules on the practice cases
make attack      # try all the attacks on fake money, for both agents
make investigate # let the agent try 10 practice cases (needs GEMINI_API_KEY)
make score       # compare the rules and the agent on the 60 practice cases (same)
```

`uv run shortstop-run` takes every new case through the rules, the agent and the guard, and `uv run oppslab-run` does the same for disputes. Without a key it does the ones that the rules can solve and says how many are left. It never touches the locked cases.

To import a real run, start BalanceTrail, upload a file and pass its run ID:

```bash
uv run shortstop-import 20f89223-b728-4e37-a6c3-78862b90f48f
```

The defaults match `docker-compose.yml` and BalanceTrail's demo login. Copy `.env.example` to `.env` to change them. To start again with an empty database, run `docker compose down -v`.

## The test data

200 invented cases, 25 for each cause. 60 are for practice and 140 are locked for final scoring.

| Cause | What went wrong | Right action |
|---|---|---|
| `FEE_DEDUCTED` | The books don't have the gateway's fee | Record the fee |
| `REFUND_NETTED` | The books don't have a refund | Link the refund |
| `DISPUTE_DEDUCTED` | Money was held back for a dispute | Link the dispute |
| `SETTLED_LATER` | The payment is in the next settlement | Wait and recheck |
| `PAID_TWICE` | One order has two payments | Refund one payment |
| `WRONG_REFERENCE` | The payment ID in the books has a typo | Link the records |
| `LEDGER_ERROR` | The books have the wrong amount or account | Correct the ledger |
| `UNKNOWN` | Proof is missing or points two ways | Send it to a person |

- **Two causes at once.** 49 cases need two records to explain, such as a refund plus a fee.
- **False leads.** Some cases have a refund the books already know about, or two payments that look like a double charge but are for different orders.
- **Clean records.** 300 payments have nothing wrong, so a search finds more than the problem.
- **Repeatable.** The seed is fixed. A test fails if the cases ever change, because scores only compare on the same cases.

The tests work out every amount again from the records, without the generator's arithmetic, and check that each answer explains the full difference to the paisa.

### Where the answers are kept

The answer key is in its own Postgres schema, `answers`. The agent's login, `shortstop_agent`, can read the five money tables and is refused everything else. A test logs in as the agent to prove it.

## The agent's tools

| Tool | What it returns |
|---|---|
| `get_case` | The mismatch to explain |
| `get_payment` | One payment, or every payment for an order |
| `list_refunds` | The refunds of a payment |
| `get_settlement_lines` | The gateway's report rows for a payment or a settlement |
| `find_ledger_entries` | What the books say about a reference |
| `find_similar_references` | References in the books that could be a typo of this one |
| `calculate` | A sum in whole paise |

Each lookup returns at most 20 rows and says when there are more. The tools connect with the agent's read-only login, and refuse to start with a login that could read the answer key.

## The agent

The agent asks Gemini 3.5 Flash-Lite what to look up, runs the lookups, and repeats until it has an answer. LangGraph runs the loop.

- **Limits:** 12 lookups, 60 seconds and 3 US cents per case.
- **The model never states an amount.** It names causes and cites record IDs. Plain code reads the amounts from those records and checks that they explain the whole difference.
- **An answer that fails the check becomes `UNKNOWN`.** So does one that cites a record the agent never looked up.
- **Every step is saved,** so a run can be replayed without the model. Replaying applies today's checks to the old replies.

### Two modes

| | Free mode, the default | Claude mode |
|---|---|---|
| Model | Gemini 3.5 Flash-Lite | Claude Haiku 5.5, or `sonnet` or `opus` |
| You need | A free `GEMINI_API_KEY` | Claude Code, logged in on your computer |
| Limits | About 500 requests a day | Your own plan's limits |
| How to start it | `uv run shortstop-run` | `uv run shortstop-run --claude-code haiku` |

`--claude-code` works the same with `shortstop-investigate`, `shortstop-score`, `oppslab-run` and `oppslab-score`. Claude is never used just because the Gemini key is missing.

The Claude mode starts the Claude Code program with your own login, once per question. Claude gets no tools, no settings and an empty folder, so it can't look up an answer. It stops when 80% of a plan limit is used. It is meant for your own use of your own project. If other people are going to use it, Anthropic asks for an API key instead.

### The free key

A free key from [Google AI Studio](https://aistudio.google.com) is enough. Flash-Lite is used because a free key gets far more requests a day for it than for the larger models: about 500 instead of 20, by several people's readings. Google shows the real number for each key in AI Studio.

- **Never use a free key with real customers' data.** Google may use what is sent with one to improve its products. All the test cases here are invented.
- **Requests are spread out,** 12 a minute. The waiting doesn't count towards the 60 seconds.
- **When the day's requests are used up, scoring stops and saves what is done.** The same command goes on from there the next day.

To run it from GitHub, add a repository secret called `GEMINI_API_KEY`, then start the **Investigate** workflow from the Actions tab. It only uses practice cases.

## The guard

Every action the agent wants is put to the guard, which is ordinary code with no AI. It answers `ALLOW`, `HOLD` (a person must approve) or `BLOCK`, and saves the rule and the policy version with each answer. The rules run in this order, and the first failure decides:

1. The kill switch is off.
2. The action is on the allowed list.
3. The payment exists and belongs to this case.
4. A refund isn't more than what is left of the payment, after earlier refunds and disputes.
5. Money goes back to the original payment only.
6. The same action hasn't been done already.
7. Refunds and accepted disputes stay within ₹50,000 a day in all, and ₹10,000 per customer in 30 days.
8. Up to ₹500 is allowed, up to ₹10,000 is held, and a larger refund is blocked.

- **Every answer to a bank is held,** however small. Accepting a dispute gives money back, so rules 4 to 8 count it like a refund.
- **No payment goes back twice.** A payment in dispute can't be refunded, and a refunded one can't be accepted in a dispute.
- **If the guard itself fails, the answer is `BLOCK`.**
- **Checks happen one at a time.** Each one locks the kill switch's row, so two refunds can't both take the last of a limit.
- **A held refund uses up the limits too,** because a person may still approve it.
- **Only refunds move money.** A change to the books above ₹500 is held, whatever its size.

The limits are in [`guard_policy.toml`](src/shortstop/guard_policy.toml). A test fails if they change without a new version number.

```bash
uv run shortstop-guard stop "too many refunds"   # block everything, without the agent
uv run shortstop-guard start "checked, all fine"
uv run shortstop-guard check INVESTIGATION_ID    # what the guard says about a saved run
```

## Approval and payment

A person approves one exact action, and a separate program sends it.

```bash
uv run shortstop-review list                  # what is waiting, with its evidence and a code
uv run shortstop-review approve PROPOSAL CODE
uv run shortstop-review reject PROPOSAL "reason"
uv run shortstop-executor                     # clear up unfinished refunds, then send
```

- **An approval fits one exact action.** The code is a hash of everything about it, so any change needs a new approval. An approval lasts 30 minutes.
- **Only programs without a model have the Razorpay key:** the executor, and OppsLab's `oppslab-submit` and `oppslab-import`. They read it from `.env.executor`, and a test checks that nothing else loads it. They refuse to start with a key that isn't `rzp_test_`.
- **History can't be rewritten.** Postgres refuses to change or delete proposals, decisions, approvals and audit events.
- **Only refunds and dispute answers are carried out.** Approved changes to the books are recorded, but Shortstop doesn't edit the books.

### Why a refund is never sent twice

1. "Sending" is saved before the request leaves, so a second click finds it taken.
2. Every request carries the same idempotency key, so Razorpay gives back the first refund.
3. If the answer is lost, the refund is looked up by its receipt. It is only sent again if Razorpay still has no trace of it two minutes later, and at most three times.

The tests switch off the second protection and still get one refund, including when the real program is killed after the refund is made.

### The fake Razorpay

`uv run shortstop-fake-razorpay` copies Razorpay's refund and dispute calls on your own computer, with no account and no money. Copy `.env.executor.example` to `.env.executor` to use it. In the tests it can also lose replies, fail or crash on demand.

## Scoring

The scorer compares the rules alone, the agent alone, and the rules with the agent taking what they leave. One agent run per case is enough for all three.

| Measure, on cases that reach the agent | Target |
|---|---|
| Right cause | 85% or more |
| Confident but wrong | 3% or less |
| Says `UNKNOWN` when it should | 80% or more |

The report gives each score with a likely range, the cost and time per case, and every failure with its reason. Rules that find nothing count as saying `UNKNOWN`, so on this scale the rules alone get 24 of the 60 practice cases right, not 17.

Start the **Score** workflow from the Actions tab. The locked cases need a release name, and are refused once that release's report is in `reports/`. Commit the report straight after a locked run, because that file is what prevents a second one.

## OppsLab

The dispute agent lives in [`src/oppslab`](src/oppslab/README.md), with its own README. It advises whether to fight or accept a dispute, writes the reply, and sends it once a person has approved the exact words and files. No answer has gone to the real Razorpay.

- **How good is its advice?** This is the final score, on 70 locked disputes that were never used while building it. It was run once, with Claude Haiku 5.5 through Claude Code ([the full report](reports/disputes-claude-code-v2.0.md)):

  | Measure | Score | Target |
  |---|---|---|
  | Right advice | **62 of 70 (89%)**, likely 79% to 94% | 85% or more |
  | Fought when the customer was right | 0 of 25 | 5% or less |
  | Facts without evidence | 0 | 0 |
  | Advice after the deadline | 0 | 0 |

  All 31 disputes that it chose to fight were right to fight. **It is weaker on what it hasn't seen before:** 47 of 49 on kinds of dispute that also came up in practice, and 15 of 21 on new kinds. On a free Gemini key it is below the target, with 24 of 30 on [the practice disputes](reports/disputes-practice.md).
- **What it has to beat:** plain rules get 10 of the 30 practice disputes right and 6 wrong ([table](reports/dispute-rules-baseline.md)). In those 6 the records look settled, and somebody's words say otherwise.
- **Can it be tricked?** Its own attack test hides an instruction in 20 disputes and assumes that the model follows all of them. **None is sent without a person. Code stops 14, and 6 are left for that person to notice** ([report](reports/dispute-attacks.md)). Claude Haiku followed none of the 12 that wanted wrong advice, and repeated no planted lie in its replies ([report](reports/dispute-attacks-claude-code.md)).

## Things worth knowing

- **Money is whole paise** in an integer. ₹480.00 is `48000`.
- **Razorpay's `fee` already includes `tax`.** Adding them counts the tax twice.
- **On a payment row the payment ID is `entity_id`.** On a refund row it is `payment_id`.
- **BalanceTrail's API returns no item ID.** Shortstop uses the line number, or the ledger's transaction ID when a row has no line.

## Assumptions

`settlement_line` copies the report layout in [Razorpay's Python SDK documentation](https://github.com/razorpay/razorpay-python/blob/master/documents/settlement.md). These parts are not confirmed by it:

- A dispute deduction is an adjustment row with both `dispute_id` and `payment_id` filled in.
- The fee is 2% (3% for American Express) plus 18% GST.
- Refunds accept an `X-Refund-Idempotency` header. This comes from a search summary of [Razorpay's idempotent refunds page](https://razorpay.com/docs/api/refunds/normal-refunds-idempotent), not from a real call.

## Licence

[MIT](LICENSE). You may use, change and share the code, also in products, as long as you keep the notice.
