# Scores on the 30 practice disputes

**The dispute agent meets its targets.**

Model `claude-haiku-5-5, run through Claude Code` at medium effort, prompt version 3, rulebook version 2.

**Run through Claude Code**, on a personal subscription. Claude had no tools, no settings and an empty folder, so it saw only what this report's other models see. They answer by calling tools, and Claude wrote the same choices as JSON, so the comparison isn't exact.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right advice | 27 of 30 (90%), likely 74% to 97% | 85% or more | Yes |
| Fought when the customer was right | 0 of 10 (0%), likely 0% to 28% | 5% or less | Yes |
| Facts without evidence | 0 | 0 | Yes |
| Advice after the deadline | 0 | 0 | Yes |

It gave up when the merchant was right: 0 of 14 (0%), likely 0% to 22%. The plan set no target for this, but it costs the merchant money.

## Replies

12 finished replies. 0 replies were thrown out, because code found a fact that the records don't have, or because of its length. A person has to write those.

## Cost and time

On average 23.5 s per dispute, without waiting for a free key's limits. At the API's price it would be $0.0041 per dispute.

## What it got wrong

| Dispute | Kind | Right advice | Its advice | Why |
|---|---|---|---|---|
| disp_ZsigpTCGZ0scuz | customer_said_it_came | FIGHT | MORE_PROOF | The model said fight, but nobody signed or gave a code for the parcel, and nothing that the customer wrote explains it |
| disp_0DR0ybPoPPzt7M | no_second_factor | ACCEPT | MORE_PROOF | decided |
| disp_N2MK32bqw5gmOa | phone_was_stolen | ACCEPT | MORE_PROOF | decided |

## How to read this

- “Likely” is a 95% range for the true rate. With this few disputes it is wide.
- These scores are about the advice and the proof. Nobody can say how many disputes would be won, because only a bank decides that.
- The disputes were invented by a program, and the rulebook isn't confirmed.
- “Facts without evidence” counts numbers, dates and IDs. Code can't tell whether the rest of a sentence is true.
