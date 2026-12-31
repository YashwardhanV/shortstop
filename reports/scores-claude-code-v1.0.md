# Scores on the 140 locked cases

**The agent beats the rules.** Adding it took the right answers from 56 to 134 of 140.

Model `claude-haiku-5-5, run through Claude Code` at medium effort, prompt version 1.

**Run through Claude Code**, on a personal subscription. Claude had no tools, no settings and an empty folder, so it saw only what this report's other models see. They answer by calling tools, and Claude wrote the same choices as JSON, so the comparison isn't exact.

## Do the agent's targets hold?

These use only the cases that reach the agent, after the rules have taken the ones they can solve.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right cause | 96 of 102 (94%), likely 88% to 97% | 85% or more | Yes |
| Confident but wrong | 0 of 102 (0%), likely 0% to 4% | 3% or less | Yes |
| Says UNKNOWN when it should | 18 of 18 (100%), likely 82% to 100% | 80% or more | Yes |

## Three versions compared

| Version | Right cause | Confident but wrong | Says UNKNOWN when it should |
|---|---|---|---|
| Rules only | 56 of 140 (40%), likely 32% to 48% | 0 of 140 (0%), likely 0% to 3% | 18 of 18 (100%), likely 82% to 100% |
| Agent only | 134 of 140 (96%), likely 91% to 98% | 0 of 140 (0%), likely 0% to 3% | 18 of 18 (100%), likely 82% to 100% |
| Rules, then agent | 134 of 140 (96%), likely 91% to 98% | 0 of 140 (0%), likely 0% to 3% | 18 of 18 (100%), likely 82% to 100% |

Rules that find nothing count as saying UNKNOWN, so they are right about every case that can't be explained.

## Cost and time

On average 13.7 s per case, without waiting for a free key's limits. At the API's price it would be $0.0028 per case and $0.39 for all 140.

## What the agent got wrong

| Case | Kind | Right answer | Agent's answer | Why |
|---|---|---|---|---|
| case_NOvrR3K8B8JzC3 | dispute_and_fee | DISPUTE_DEDUCTED, FEE_DEDUCTED | UNKNOWN | The check rejected its answer: the records explain ₹147.19 of the ₹2,933.05 difference |
| case_1qpm1lZmPyZI1e | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_HXmiKLCp0TTHNz | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_bdhXBBbGKV46zM | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_tqkqsCoydmItYP | one_order_paid_twice | PAID_TWICE | UNKNOWN | Said UNKNOWN when the records prove a cause |
| case_sp64eFR7oiEU3M | reference_mistyped_and_fee | FEE_DEDUCTED, WRONG_REFERENCE | UNKNOWN | The check rejected its answer: the records explain -₹2,044.00 of the -₹1,995.76 difference |

## How to read this

- An answer is right only if it names every cause of the case.
- “Likely” is a 95% range for the true rate. With this few cases it is wide.
- The cases were invented by a program, so real ones may be harder.
