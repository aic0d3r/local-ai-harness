---
description: Explore read-only and write a concrete step-by-step plan before editing any files
argument-hint: "[task]"
---
Create an implementation plan for: ${@:-the task I describe next.}

Rules:
1. **Read-only first:** Inspect the relevant files (prefer `semble` for search and `serena` for symbols) to ground every step in the actual codebase. Do **not** edit or write project files yet.
2. **Keep the plan tight:**
   - **Goal:** One sentence.
   - **Files to touch:** Exact paths and what changes in each.
   - **Steps:** Ordered, concrete steps (smallest complete change).
   - **Verification:** The exact test or command that proves it works.
   - **Risks / open questions:** Anything uncertain or potentially breaking.
3. **Wait for approval:** End by asking for my go-ahead (or edits to the plan) before making any changes.
