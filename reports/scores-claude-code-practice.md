# Scores on the 60 practice cases

**The agent beats the rules.** Adding it took the right answers from 24 to 59 of 60.

Model `claude-haiku-5-5, run through Claude Code` at medium effort, prompt version 2.

**Run through Claude Code**, on a personal subscription. Claude had no tools, no settings and an empty folder, so it saw only what any other model would see. Others answer by calling tools, and Claude wrote the same choices as JSON, so a comparison with them isn't exact.

## Do the agent's targets hold?

These use only the cases that reach the agent, after the rules have taken the ones they can solve.

| Measure | Score | Target | Met |
|---|---|---|---|
| Right cause | 42 of 43 (98%), likely 88% to 100% | 85% or more | Yes |
| Confident but wrong | 0 of 43 (0%), likely 0% to 8% | 3% or less | Yes |
| Says UNKNOWN when it should | 7 of 7 (100%), likely 65% to 100% | 80% or more | Yes |

## Three versions compared

| Version | Right cause | Confident but wrong | Says UNKNOWN when it should |
|---|---|---|---|
| Rules only | 24 of 60 (40%), likely 29% to 53% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |
| Agent only | 59 of 60 (98%), likely 91% to 100% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |
| Rules, then agent | 59 of 60 (98%), likely 91% to 100% | 0 of 60 (0%), likely 0% to 6% | 7 of 7 (100%), likely 65% to 100% |

Rules that find nothing count as saying UNKNOWN, so they are right about every case that can't be explained.

## Cost and time

On average 15.5 s per case, without waiting for a free key's limits. At the API's price it would be $0.0031 per case and $0.19 for all 60.

## What the agent got wrong

| Case | Kind | Right answer | Agent's answer | Why |
|---|---|---|---|---|
| case_oogDpj7rlJY1zx | fee_and_small_refund | FEE_DEDUCTED, REFUND_NETTED | UNKNOWN | The check rejected its answer: ledger:led_Gyoyb2TQWzf9NC did not come from a tool |

## How to read this

- An answer is right only if it names every cause of the case.
- “Likely” is a 95% range for the true rate. With this few cases it is wide.
- The cases were invented by a program, so real ones may be harder.
