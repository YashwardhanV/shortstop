# Rules baseline

On the 60 practice cases, three plain rules got 17 right and 0 wrong, and left 43 for the agent.

| Main cause | Right | Wrong | Left for the agent |
|---|---|---|---|
| FEE_DEDUCTED | 6 | 0 | 2 |
| REFUND_NETTED | 3 | 0 | 5 |
| DISPUTE_DEDUCTED | 0 | 0 | 8 |
| SETTLED_LATER | 8 | 0 | 0 |
| PAID_TWICE | 0 | 0 | 7 |
| WRONG_REFERENCE | 0 | 0 | 7 |
| LEDGER_ERROR | 0 | 0 | 7 |
| UNKNOWN | 0 | 0 | 7 |
| **Total** | **17** | **0** | **43** |

An answer is right only if it names every cause of the case. The 140 locked cases were not used.

Made by `make baseline`. A test fails if this file is out of date.
