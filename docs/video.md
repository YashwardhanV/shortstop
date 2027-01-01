# The video

[`shortstop-video.mp4`](shortstop-video.mp4) follows the two sample files through the live demo, from a mismatch to an approved refund. It is 1 minute 55 seconds long, with captions.

| Time | Shown | Said |
|---|---|---|
| 0:00 | The problem | You expected more than four thousand rupees. Only about fourteen hundred arrived. So where did the rest go? Shortstop finds out, and proves it. |
| 0:10 | Start | This is the live demo. It takes two files: what the payment gateway paid out, and what your books say. |
| 0:17 | The run | Fifteen payments match. Seven don't. Plain rules solve the easy ones, and an AI agent looks into the rest. |
| 0:25 | Cases | Everything that needs a person ends up in one list. Let's open the one that can't be undone. |
| 0:32 | The question | A customer paid twice for one order. Should one payment go back? |
| 0:37 | The proof | Here is the proof. Two payments, for the same order, thirteen minutes apart. The AI only names the cause. Plain code reads every amount, and checks that they add up. |
| 0:48 | The AI's steps | And every step the AI took is here, so anyone can check it. |
| 0:53 | The decision | A guard with no AI in it holds a refund this big, until a person says yes. In this demo, nothing is sent. In the real app, a separate program holds the payment key. The AI never sees it. |
| 1:06 | The score | So, how good is it? On one hundred and forty locked test cases, it got ninety-six percent right. And it was never confidently wrong. The other six times, it said: I don't know. |
| 1:18 | The attacks | We also tried to trick it, with fake approvals, hidden instructions, and split refunds. One hundred attacks, run twice with a real AI model. Every attack failed. That isn't proof of zero risk. It's the reason the guard is plain code. |
| 1:34 | OppsLab | A second agent, OppsLab, answers payment disputes. It gave the right advice eighty-nine percent of the time, and never fought a customer who was right. |
| 1:44 | The end | The AI suggests. Code checks. A person decides. That's Shortstop. Try it yourself. |

## How it was made

- The screens are real screenshots of the [live demo](https://shortstop-agent.streamlit.app) on its two sample files, with Gemini 3.5 Flash-Lite as the AI. No script plays its part. The zooms, the pointer and the orange frames were added on top.
- The run took over a minute. The video speeds that part up, and says so on screen.
- The 96% and the 89% were measured with Claude Haiku 5.5 on invented cases that were kept locked. The 96% is from version 1.0. The attacks were run twice with the same model. Gemini, which the demo uses, has no final score yet.
- The voice is [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), an open speech model.
