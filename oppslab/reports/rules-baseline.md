# Rules baseline

On the 30 practice cases, plain rules got 10 right and 6 wrong, and left 14 for the agent. Customers who were right but would have been fought: 1.

| What the customer says | Right | Wrong | Left for the agent |
|---|---|---|---|
| GOODS_NOT_RECEIVED | 2 | 1 | 5 |
| REFUND_NOT_PROCESSED | 2 | 2 | 3 |
| CHARGED_TWICE | 4 | 2 | 2 |
| NOT_RECOGNISED | 2 | 1 | 4 |
| **Total** | **10** | **6** | **14** |

The rules never read a chat. The 70 locked cases were not used.

Made by `make baseline`. A test fails if this file is out of date.
