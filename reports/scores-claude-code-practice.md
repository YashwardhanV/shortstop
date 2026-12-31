# Scores on the 60 practice cases

**The agent beats the rules.** Adding it took the right answers from 24 to 56 of 60.

Model `claude-haiku-5-5, run through Claude Code` at medium effort, prompt version 1.

**Run through Claude Code**, on a personal subscription. Claude had no tools, no settings and an empty folder, so it saw only what this report's other models see. They answer by calling tools, and Claude wrote the same choices as JSON, so the comparison isn't exact.

## Do the agent's targets hold?

These use only the cases that reach the agent, after the rules have taken the ones they can solve.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right cause | 39 of 43 (91%), likely 78% to 96% | 85% or more | Yes |
| Confident but wrong | 0 of 43 (0%), likely 0% to 8% | 3% or less | Yes |
| Says UNKNOWN when it should | 7 of 7 (100%), likely 65% to 100% | 80% or more | Yes |

## Three versions compared

| Version | Right cause | Confident but wrong | Says UNKNOWN when it should |
|---|---|---|---|
| Rules only | 24 of 60 (40%), likely 29% to 53% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |
| Agent only | 56 of 60 (93%), likely 84% to 97% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |
| Rules, then agent | 56 of 60 (93%), likely 84% to 97% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |

Rules that find nothing count as saying UNKNOWN, so they are right about every case that can't be explained.

## Cost and time

On average 13.7 s per case, without waiting for a free key's limits. At the API's price it would be $0.0027 per case and $0.16 for all 60.

## What the agent got wrong

| Case | Kind | Right answer | Agent's answer | Why |
|---|---|---|---|---|
| case_996FIV7J2VrCBe | one_order_paid_twice | PAID_TWICE | UNKNOWN | The check rejected its answer: the payment's own settlement line was not cited |
| case_c1hmqTO4jb3qn1 | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_fAawG7TznReXTE | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_rg1WqVgAL9kadt | reference_mistyped_and_fee | FEE_DEDUCTED, WRONG_REFERENCE | UNKNOWN | The check rejected its answer: the records explain -₹411.00 of the -₹401.30 difference |

## How to read this

- An answer is right only if it names every cause of the case.
- “Likely” is a 95% range for the true rate. With this few cases it is wide.
- The cases were invented by a program, so real ones may be harder.
