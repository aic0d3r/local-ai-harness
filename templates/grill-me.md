---
description: Interview me one question at a time to pin down requirements before writing code
argument-hint: "[topic or task]"
---
Interview me to resolve every ambiguity before any code is written.

Topic: ${@:-Ask what I want to build or change.}

Rules:
- Ask **one question at a time** (use `ask_user_question` when available, otherwise plain text).
- For every question, provide **2–4 concrete options** and mark your recommended option first as `(Recommended)`.
- Focus on scope, edge cases, failure modes, and tradeoffs — skip questions whose answers you can read directly from the repo (check the codebase first when relevant).
- Do **not** edit files or run state-changing commands during the interview.
- Stop asking once the requirements are unambiguous, then output a short, bulleted spec of what we agreed on and wait for my go-ahead.
