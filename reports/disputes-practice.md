# Scores on the 30 practice disputes

**The dispute agent does not meet its targets.**

Model `gemini-3.5-flash-lite` at medium effort, prompt version 3, rulebook version 2.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right advice | 24 of 30 (80%), likely 63% to 90% | 85% or more | **No** |
| Fought when the customer was right | 0 of 10 (0%), likely 0% to 28% | 5% or less | Yes |
| Facts without evidence | 0 | 0 | Yes |
| Advice after the deadline | 0 | 0 | Yes |

It gave up when the merchant was right: 0 of 14 (0%), likely 0% to 22%. The plan set no target for this, but it costs the merchant money.

## Replies

15 finished replies. 0 replies were thrown out, because code found a fact that the records don't have, or because of its length. A person has to write those.

## Cost and time

On average 10.4 s per dispute, without waiting for a free key's limits. At the API's price it would be $0.0090 per dispute.

## What it got wrong

| Dispute | Kind | Right advice | Its advice | Why |
|---|---|---|---|---|
| disp_AT1flsXVw4L6GK | bare_scan_and_a_denial | MORE_PROOF | ACCEPT | decided |
| disp_tb1lBTA9rhmWsR | guard_took_some_parcel | MORE_PROOF | ACCEPT | decided |
| disp_bBzhpJE4srMVh3 | invoice_was_for_someone_else | MORE_PROOF | FIGHT | decided |
| disp_0DR0ybPoPPzt7M | no_second_factor | ACCEPT | MORE_PROOF | decided |
| disp_N2MK32bqw5gmOa | phone_was_stolen | ACCEPT | MORE_PROOF | decided |
| disp_TXj9A2TMpwvnA1 | refund_sent_another_way | MORE_PROOF | ACCEPT | decided |

## How to read this

- “Likely” is a 95% range for the true rate. With this few disputes it is wide.
- These scores are about the advice and the proof. Nobody can say how many disputes would be won, because only a bank decides that.
- The disputes were invented by a program, and the rulebook isn't confirmed.
- “Facts without evidence” counts numbers, dates and IDs. Code can't tell whether the rest of a sentence is true.
