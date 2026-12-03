# Use cases (mode and pattern)

Each section names the mode and the pattern. Read the section before you draft.
The mode is Plain unless the reader names STE, ASD-STE100, or compliance. Rule
numbers refer to `rule-catalog.md`.

## Error message

Mode: Plain. Pattern: what failed, why, and what to do next.

Bad: "An unexpected error occurred."
Good: "The request failed because `OPENROUTER_API_KEY` is not set. Set the
environment variable, and try again."

Rules that matter most: 18, 27, and 44.

## Runbook or procedure

Mode: Plain. Pattern: one instruction per sentence, numbered, in run order.

- Name the host and the prior step.
- Give the exact command.
- Give the output of a correct run.

## Incident report

Mode: Plain, past tense. Pattern: what happened, the impact, the cause, the fix,
and what is left.

Do not soften the report, and do not blame a person. Name the system and the
action.

## Release notes

Mode: Plain. Pattern: one line per change, grouped as added, changed, fixed, and
removed.

Write the effect that the user sees, not the internal refactor.

## Commit message

Mode: Plain. Pattern: a Conventional Commit type, then a short imperative
subject.

Good: `fix(api): reject a chat request with no model`. Keep the body short, and
state why.

## Agent prompt or instructions file

Mode: Plain. Pattern: one imperative rule per bullet, with the condition first.

- Name the command and the file path.
- State the check that proves the change works.
- Do not narrate history.

## UI copy

Mode: Plain. Pattern: name the object and the action, in fewer than four words.

Bad: "Submit". Good: "Save the search".

## Translation preparation

Mode: Plain. Pattern: short sentences, one meaning per word, and no idiom.

Avoid humor, a figure of speech, and a cultural reference. Keep one term per
concept for the whole text.

## Reply in chat

Mode: Plain, in every mode. Pattern: answer in prose, and answer first.

- No heading, no bullet list, and no bold.
- A code block is legal when the reader must copy it.
- Define a concept term at the first use, in a few words.
- No contraction, no opener, and no closer.
