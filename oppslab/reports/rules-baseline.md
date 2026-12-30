# Rules baseline

On the 30 practice cases, plain rules got 25 right and 0 wrong, and left 5 for the agent. Customers who were right but would have been fought: 0.

| What the customer says | Right | Wrong | Left for the agent |
|---|---|---|---|
| GOODS_NOT_RECEIVED | 6 | 0 | 2 |
| REFUND_NOT_PROCESSED | 7 | 0 | 1 |
| CHARGED_TWICE | 7 | 0 | 0 |
| NOT_RECOGNISED | 5 | 0 | 2 |
| **Total** | **25** | **0** | **5** |

The rules never read a chat. The 70 locked cases were not used.

Made by `make baseline`. A test fails if this file is out of date.
