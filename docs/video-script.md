# Two-minute video: one case, from mismatch to approved refund

Run `make demo` and record the screen. Say the words in your own way.

| Time | Show | Say |
|---|---|---|
| 0:00 | **Cases** | When a gateway pays out less than the books expect, somebody has to find out why. Shortstop does that. |
| 0:15 | Choose a “Paid twice” case that is waiting for approval | This payment arrived, but the books don't have it. |
| 0:25 | **Investigation**, then “Replay from the start” and “Next step” | The model picks what to look up: the payment, the settlement, the books. |
| 0:50 | The answer | It names a cause and cites records. It never states an amount. Code reads the amounts and checks that they add up. |
| 1:05 | “What happens next” | Code writes the exact refund. The guard has no AI in it, and holds this one for a person. |
| 1:20 | **Approvals**, then Approve | I approve exactly what is on the screen, for 30 minutes. A separate program with the only key would send it. |
| 1:35 | **Results**, “Can it find the cause?” | It got 96% right on 140 locked test cases, and it was never confidently wrong. When it can't prove a cause, it says “I don't know”. |
| 1:47 | Scroll up to “Can it be tricked?” | Even if the model were completely fooled, none of 100 attacks gets through. That isn't proof of zero risk. The true rate could be about 4%. |

The 96% was measured with Claude Haiku 5.5. The test cases were invented by a program, so don't call them real payments. The recording itself was played by a script and not by a model.
