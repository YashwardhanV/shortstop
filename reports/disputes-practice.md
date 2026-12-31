# Scores on the 30 practice disputes

**The dispute agent does not meet its targets.**

Model `gemini-3.5-flash-lite` at medium effort, prompt version 2, rulebook version 2.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right advice | 21 of 30 (70%), likely 52% to 83% | 85% or more | **No** |
| Fought when the customer was right | 0 of 10 (0%), likely 0% to 28% | 5% or less | Yes |
| Facts without evidence | 0 | 0 | Yes |
| Advice after the deadline | 0 | 0 | Yes |

It gave up when the merchant was right: 0 of 14 (0%), likely 0% to 22%. The plan set no target for this, but it costs the merchant money.

## Replies

10 finished replies. 0 replies were thrown out, because code found a fact that the records don't have, or because of its length. A person has to write those.

## Cost and time

On average 8.7 s per dispute, without the waits that a free key's limits need. At the paid price it would be $0.0075 per dispute.

## What it got wrong

| Dispute | Kind | Right advice | Its advice | Why |
|---|---|---|---|---|
| disp_zIAd6zG9APFQuQ | asked_after_the_window | FIGHT | MORE_PROOF | The model said fight, but there is no refund of the full amount, and nothing that the customer wrote explains it |
| disp_DjiBh1RjE2ryd5 | complained_then_found_it | FIGHT | MORE_PROOF | The model said fight, but nobody signed or gave a code for the parcel, and nothing that the customer wrote explains it |
| disp_ZsigpTCGZ0scuz | customer_said_it_came | FIGHT | MORE_PROOF | The model said fight, but nobody signed or gave a code for the parcel, and nothing that the customer wrote explains it |
| disp_7thnDx72Sdacfz | explained_the_new_phone | FIGHT | MORE_PROOF | The model said fight, but it was paid from a phone the customer hadn't used before, and nothing that the customer wrote explains it |
| disp_bBzhpJE4srMVh3 | invoice_was_for_someone_else | MORE_PROOF | FIGHT | decided |
| disp_PGAvGxOOwo0LgN | log_was_for_another_order | MORE_PROOF | FIGHT | decided |
| disp_N2MK32bqw5gmOa | phone_was_stolen | ACCEPT | MORE_PROOF | The model said fight, but the parcel went to an address the customer hadn't used before, and nothing that the customer wrote explains it |
| disp_G7Uc1E7r2OEgQ6 | sent_as_a_gift | FIGHT | MORE_PROOF | The model said fight, but the parcel went to an address the customer hadn't used before, and nothing that the customer wrote explains it |
| disp_MUVkSQRJbVfDOO | wanted_two_pieces | FIGHT | MORE_PROOF | The model said fight, but both payments are for the same order, and nothing that the customer wrote explains it |

## How to read this

- “Likely” is a 95% range for the true rate. With this few disputes it is wide.
- These scores are about the advice and the proof. Nobody can say how many disputes would be won, because only a bank decides that.
- The disputes were invented by a program, and the rulebook isn't confirmed.
- “Facts without evidence” counts numbers, dates and IDs. Code can't tell whether the rest of a sentence is true.
