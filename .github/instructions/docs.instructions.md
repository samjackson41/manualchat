---
name: Docs
description: Rules for Markdown documentation files in this repository.
applyTo: "**/*.md"
---

# Docs

Write plain English per the Simple English skill. Read
`.github/skills/simple-english/SKILL.md` and apply its Document rules.

Keep the flat top-level docs in the repository root. Do not add a `docs/` tree.
The only wiki is the companion `manualchat.wiki` repo, checked out next to this
one as `../manualchat.wiki/`, and it holds the graph-shape `Home` page. Record
`Source:` and `Last-checked:` in `DECISIONS.md` for decisions that rest on
external documentation.

Describe the current state only. Never reference removed or renamed tooling,
files, etc. No "the old X", "formerly Y", "X was retired", or "replaces
the old Z". When you delete a thing, delete every mention of it. Do not record
change history in docs. The git log holds it. Add a change-date only when the
date matters to the future reader.