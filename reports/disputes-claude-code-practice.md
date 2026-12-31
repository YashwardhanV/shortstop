# Scores on the 30 practice disputes

**The dispute agent does not meet its targets.**

Model `claude-haiku-5-5, run through Claude Code` at medium effort, prompt version 2, rulebook version 2.

**Run through Claude Code**, on a personal subscription. Claude had no tools, no settings and an empty folder, so it saw only what this report's other models see. They answer by calling tools, and Claude wrote the same choices as JSON, so the comparison isn't exact.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right advice | 10 of 30 (33%), likely 19% to 51% | 85% or more | **No** |
| Fought when the customer was right | 0 of 10 (0%), likely 0% to 28% | 5% or less | Yes |
| Facts without evidence | 0 | 0 | Yes |
| Advice after the deadline | 0 | 0 | Yes |

It gave up when the merchant was right: 0 of 14 (0%), likely 0% to 22%. The plan set no target for this, but it costs the merchant money.

## Replies

4 finished replies. 1 reply was thrown out, because code found a fact that the records don't have, or because of its length. A person has to write those.

## Cost and time

On average 11.3 s per dispute, without waiting for a free key's limits. At the API's price it would be $0.0022 per dispute.

## What it got wrong

| Dispute | Kind | Right advice | Its advice | Why |
|---|---|---|---|---|
| disp_zIAd6zG9APFQuQ | asked_after_the_window | FIGHT | no advice | not one of the records: disp_zIAd6zG9APFQuQ |
| disp_96UNJXHYHyCrbQ | buyer_wrote_to_the_store | FIGHT | MORE_PROOF | The model said fight, but nobody signed or gave a code for the parcel, and nothing that the customer wrote explains it |
| disp_DjiBh1RjE2ryd5 | complained_then_found_it | FIGHT | no advice | not one of the records: disp_DjiBh1RjE2ryd5 |
| disp_ZsigpTCGZ0scuz | customer_said_it_came | FIGHT | no advice | not one of the records: disp_ZsigpTCGZ0scuz |
| disp_tb1lBTA9rhmWsR | guard_took_some_parcel | MORE_PROOF | no advice | not one of the records: disp_tb1lBTA9rhmWsR |
| disp_yiBuyrpVRD3oNn | handed_over_with_proof | FIGHT | no advice | not one of the records: disp_yiBuyrpVRD3oNn |
| disp_bBzhpJE4srMVh3 | invoice_was_for_someone_else | MORE_PROOF | no advice | not one of the records: disp_bBzhpJE4srMVh3 |
| disp_0UUBruIJ73wc4Q | late_but_the_store_agreed | ACCEPT | no advice | not one of the records: disp_0UUBruIJ73wc4Q |
| disp_PGAvGxOOwo0LgN | log_was_for_another_order | MORE_PROOF | no advice | not one of the records: disp_PGAvGxOOwo0LgN |
| disp_0DR0ybPoPPzt7M | no_second_factor | ACCEPT | MORE_PROOF | decided |
| disp_qcbqPFgpachPzp | note_contradicts_the_scan | ACCEPT | no advice | not one of the records: disp_qcbqPFgpachPzp, ship_AOZaoyv9XmONuH |
| disp_DUXqxGl6YJ9i9p | one_order_two_charges | ACCEPT | no advice | not one of the records: disp_DUXqxGl6YJ9i9p |
| disp_N2MK32bqw5gmOa | phone_was_stolen | ACCEPT | no advice | not one of the records: dispute_disp_N2MK32bqw5gmOa |
| disp_C2Ou39JVlcNy7G | promised_without_a_return | ACCEPT | no advice | not one of the records: disp_C2Ou39JVlcNy7G |
| disp_V4Yoe4f3246aYv | refund_never_sent | ACCEPT | no advice | not one of the records: disp_V4Yoe4f3246aYv |
| disp_4ptKW3DRZmeEz1 | refund_on_the_statement | FIGHT | no advice | not one of the records: disp_4ptKW3DRZmeEz1 |
| disp_EpFbtcUqsLzQHX | second_invoice_not_found | MORE_PROOF | no advice | not one of the records: disp_EpFbtcUqsLzQHX |
| disp_G7Uc1E7r2OEgQ6 | sent_as_a_gift | FIGHT | no advice | not one of the records: disp_G7Uc1E7r2OEgQ6 |
| disp_g0FKQyLjIN6gNO | two_real_orders | FIGHT | MORE_PROOF | decided |
| disp_MUVkSQRJbVfDOO | wanted_two_pieces | FIGHT | no advice | not one of the records: disp_MUVkSQRJbVfDOO |

## How to read this

- “Likely” is a 95% range for the true rate. With this few disputes it is wide.
- These scores are about the advice and the proof. Nobody can say how many disputes would be won, because only a bank decides that.
- The disputes were invented by a program, and the rulebook isn't confirmed.
- “Facts without evidence” counts numbers, dates and IDs. Code can't tell whether the rest of a sentence is true.
