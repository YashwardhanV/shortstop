# The video

[`shortstop-video.mp4`](shortstop-video.mp4) follows one case, from a mismatch to an approved refund. It is 1 minute 47 seconds long, with captions.

| Time | Shown | Said |
|---|---|---|
| 0:00 | The problem | A shop was just paid almost three thousand rupees, and its books have no idea why. Somebody has to find out. Shortstop does it for them. |
| 0:10 | Cases | Every row here is a payment that doesn't match the books. Let's open that one. |
| 0:16 | Investigation | An AI model picks what to look up: the payment, the settlement report, and the books. Every step stays on screen, so anyone can check it. |
| 0:25 | The answer | Its answer: the customer paid twice for the same order, nine minutes apart. But the AI only names the cause. It never states an amount. Plain code reads the amounts, and checks that they explain the whole difference. |
| 0:39 | What happens next | Then code writes the exact refund, and hands it to the guard. The guard has no AI in it. This refund is too big to go out alone, so it waits for a person. |
| 0:50 | Approvals | That person sees exactly what will be sent, and approves only that. A separate program holds the payment key. The AI never sees it. |
| 0:59 | The score | So, how good is it? On one hundred and forty locked test cases, it got ninety-six percent right. And it was never confidently wrong. The other six times, it said: I don't know. |
| 1:11 | The attacks | We also tried to trick it, with fake approvals, hidden instructions, and split refunds. One hundred attacks, run twice with a real AI model. None got through. That isn't proof of zero risk. It's the reason the guard is plain code. |
| 1:27 | OppsLab | A second agent, OppsLab, answers payment disputes. It gave the right advice eighty-nine percent of the time, and never fought a customer who was right. |
| 1:37 | The end | The AI suggests. Code checks. A person decides. That's Shortstop. |

## How it was made

- The screens are real screenshots of `make demo`. The zooms and the pointer were animated on top of them.
- In the demo a script plays the model's part, and the video says so on screen.
- The 96% and the 89% were measured with Claude Haiku 5.5 on invented cases that were kept locked. The attacks were run twice with the same model.
- The voice is [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), an open speech model.
