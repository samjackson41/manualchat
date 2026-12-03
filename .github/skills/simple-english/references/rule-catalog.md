# Rule catalog (working list for CHECK mode)

This is ManualChat's own working list for checking text. The wording is ours. It
is not the text of ASD-STE100, and no tool can guarantee compliance with that
standard. The standard is a free download at asd-ste100.org.

Open this file before you check text. Report each violation as the rule number,
the offending text, and a compliant rewrite. Do not cite a rule number from
memory.

## Sentences and structure

1. Keep a procedural sentence to 20 words or fewer. A procedure tells the reader
   what to do. Split a longer sentence.
2. Keep a descriptive sentence to 25 words or fewer. A description explains
   something. Split a longer sentence.
3. Write one instruction per sentence. Bad: "Open the file and change the port
   and save it." Good: "Open the file. Change the port. Save the file."
4. Put the condition before the command, and use a comma. Bad: "Restart the
   service if the queue is full." Good: "If the queue is full, restart the
   service."
5. Keep one topic per paragraph, and six sentences at most.
6. Start a vertical list with a colon. Use a list for three or more parallel
   items or steps. Start each item with an uppercase letter.
7. Do not write a heading that covers fewer than three sentences.

## Verbs and time

8. Use the active voice, and name the actor. Bad: "The row is deleted by the
   job." Good: "The job deletes the row."
9. Use the simple present, the simple past, or the simple future.
10. Do not use the present perfect. Bad: "The job has finished." Good: "The job
    finished."
11. Do not start a clause with an "-ing" verb. Bad: "The request failed, causing
    a retry." Good: "The request failed. The client retried it."
12. Use only the modals "can", "will", and "must". Do not use "should",
    "would", "may", "might", or "could". Turn a required "should" into "must",
    and delete an optional one.
13. Write a command in the imperative mood. Bad: "You should run the tests."
    Good: "Run the tests."

## Words

14. Use one word for one meaning for the whole document. Use "make sure that"
    for check, verify, confirm, and validate.
15. Use "configuration" for config, settings, and options.
16. Keep a noun chain to three words or fewer. Break a longer chain with a
    preposition. Bad: "the connection pool timeout value". Good: "the timeout
    value for the connection pool".
17. Define a concept term at the first use, in fewer than ten words, one term per
    sentence. Do not define a product name or a standard name such as Postgres,
    S3, or HTTP.
18. Delete a word that carries no fact: "simply", "seamlessly", "robust",
    "powerful", "comprehensive", "leverage", "crucial", "in order to", and "it is
    worth noting".
19. Do not write "not just X, it is Y".
20. Do not use a decorative triplet. Bad: "fast, reliable, and secure".
21. Do not use a contraction. Bad: "Don't run the job." Good: "Do not run the
    job."
22. Keep the articles "a", "an", and "the".
23. Keep "that" when it introduces a clause. Bad: "Make sure the file exists."
    Good: "Make sure that the file exists."
24. Do not use a semicolon. Write two sentences.
25. Do not use an em-dash. Write two sentences, or name the relation with
    "because", "but", or "for example".
26. Use American spelling.

## Named facts

27. Name the host, the flag, or the prior step that a command needs. Bad:
    "Restart the service." Good: "Restart the `sync` service on the host that
    runs the job."
28. Give the exact command, the exact flag, and the exact file path.
29. Do not paraphrase a quoted error, a security warning, or a confirmation
    before a destructive action. Copy it exactly.
30. Give a number when the reader needs a limit, a timeout, or a count. If the
    source gives no number, keep the general statement.

## Warnings

31. Put the command or the condition first, and the risk second. Bad: "This
    deletes rows, so do not run it against production." Good: "Do not run this
    against production. The command deletes rows."
32. State the risk in its own sentence.
33. Do not soften a warning with "please" or "we recommend".

## Formatting

34. Do not use bold for emphasis.
35. Do not use a bold lead-in on a paragraph or a list item.
36. Do not use an emoji.
37. Do not use a heading or bold as decoration.
38. Keep code, an identifier, a command, a flag, and a file path in a code span,
    and do not change them.
39. Put a command in a code block when the reader must copy it.

## Describing state

40. Describe the current state only. Do not reference a removed or a renamed
    tool, file, or setting.
41. Do not write "the old X", "formerly Y", "X was retired", or "replaces the old
    Z". When you delete a thing, delete every mention of it.
42. Do not record change history in a document. The version control log holds it.
43. Add a change date only when the date matters to the reader.

## Software specifics

44. In an error message, state what failed, why, and what to do next.
45. In a commit message, use a Conventional Commit type and a short imperative
    subject.
46. In UI copy, name the object and the action. Bad: "Submit". Good: "Save the
    search".
47. In a procedure, put the steps in the order that the reader runs them.
48. For translation, avoid an idiom, humor, and a figure of speech.
49. Do not use "etc.". Name the items, or write "and other items of the same
    kind".
50. Do not use a slash as a shortcut for "or". Write "or".
51. Do not use "and/or". Write the two cases.
52. Put a unit after the number, with a space. Bad: "10s". Good: "10 s".
53. Do not start a sentence with "There is" or "There are" when a named actor
    reads better. Bad: "There is a retry in the client." Good: "The client
    retries the call."
