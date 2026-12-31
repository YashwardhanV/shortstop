# Three screens, bars and one big question

The user chose this on 31 December 2026 from six drawn designs: “E”, with the big question of “D”.

## Why
One refund was spread over Cases, Investigation and Approvals, and a visitor had to connect them. The case list also hid work: a case with two fixes showed only the last one, so 3 of 9 waiting cases said “Fix allowed”.

## What it becomes
| Screen | Holds | Replaces |
|---|---|---|
| Start | Two files, or the samples | Try it |
| Cases | One list for payments and disputes: Approve, Look into, Done. A case opens on its own page, with the proof and the decision together | Cases, Investigation, Disputes, Approvals |
| Results | Is it right, and can it be tricked | Results |

- **Bars.** A payment is a bar: what arrived, and a piece for each cause. The pieces always add up to the bar. What nobody has explained is a piece of its own.
- **One big question.** What can't be undone (a refund, a reply to a bank, an accepted dispute) gets one question in a panel of its own, with the label “Can't be undone”. A reply's exact words come before its buttons.
- **Live mode** has no Start, and a fourth group for what the agent hasn't looked at.

## Rules it must keep
- Outside text is only ever shown with `st.code`. The bars hold only our own labels and amounts, and are escaped all the same.
- Everything that waits for approval can be reached, also when it belongs to an earlier investigation.
- Approving sends back the code of exactly what was shown. A rejection needs a reason.
- No screen loads the payment key.

## Approaches
1. **Streamlit with its theme and some CSS** (chosen): keeps the free hosting, the tests and the code behind the screens.
2. A separate web front end: closer to the drawing, but needs an API, a login and new hosting.
3. Only new colours on the six screens: cheap, but keeps the real problem.

## Left out
The step-by-step replay, because all steps are now in one place. A light theme.

## Changed after the user saw it
The question first had a bright yellow screen, and the rest was white. The user found the yellow unprofessional and asked for a dark theme throughout. What arrived is now a quiet slate, only what is missing has a colour, and amber means “can't be undone”. The colours of the bars were checked for colour-blind people on the dark background.
