# Queue Activity - Letter B

## Application 1: Auto Typer

1. What application did you choose?

Auto Typer, a desktop app that automatically types text into the active window.

2. How does the queue work in that application?

The app places each typing action into a FIFO queue. Characters, enter keys, tabs, backspaces, and typo corrections enter the queue in the exact order they need to be sent. The sender then processes the first action first, followed by the next action, until the script is complete.

3. What could happen if the queue system did not exist?

The typed output could become disorganized. Characters might appear in the wrong order, corrections could happen before the mistake is typed, or backspaces could delete the wrong text. The auto typer would look unreliable because the actions would no longer follow the intended sequence.

4. Is a static queue or a dynamic queue more appropriate? Explain your answer.

A dynamic queue is more appropriate because the number of typing actions can change while the app is running. The script length can vary, and human-like behavior can add extra actions such as false starts, backspaces, and corrections. A dynamic queue can grow or shrink as needed without requiring a fixed size.
