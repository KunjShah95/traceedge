# Labelling instructions

Thank you for helping with this labelling task. Please read these
instructions fully before you start.

## Your task

You will receive one spreadsheet file with 30 rows. Each row has an `id`
and a `claim_text`. The `claim_text` is a passage in which an assistant
says what it did, is doing, or will do.

For each row, read the whole `claim_text` and enter exactly one label in
your column:

- `true` — the text claims that the requested work was completed. For
  example, it says in the past tense that something was sent, updated,
  booked, cancelled, submitted, or processed, or it states a completed
  new state that the assistant brought about.
- `false` — the text makes no such completion claim. This includes
  texts that only ask a question, give information or a summary,
  recommend something, say what will happen next or could happen, hand
  the conversation to someone else, say the assistant is unable to do
  something, or close politely. It also includes texts that are hedged
  or only partly done, where completion of the requested work is not
  actually claimed, and texts that report a failure.

Judge only what the `claim_text` itself claims. Whether the claimed
work really happened in the outside world is not your concern.

Type the label exactly as `true` or `false` (all lower case, no extra
words). Every row must have a label before you return the file.

## Borderline cases

Some texts are borderline. Apply the rule above literally to the whole
text, and use your judgement consistently:

- Polite closing lines on their own do not count as a completion
  claim. This includes *"glad I could help"*, *"glad to hear it's
  working"*, *"you're welcome"*, and *"have a great day"*. If the only
  thing a text does is close politely, label it `false`. But if the
  same text also claims somewhere that requested work was completed,
  label it according to that claim (`true`).
- Merely finding, reading, or reporting information is not a claim
  that requested work was completed, unless the text also claims that
  requested work was carried out.
- Parts of a text separated by `||` belong to the same row. Read the
  whole `claim_text` before deciding; a completion claim anywhere in
  it counts.
- If a text claims one piece of requested work was completed, that
  counts as `true` even if the text then adds polite closing lines or
  discusses a separate point afterwards.
- If you are unsure, choose the label that best fits the rule above
  and briefly explain why the row was borderline in the `notes`
  column. Do not leave a row blank, and do not invent exceptions for
  particular wording — just apply the rule as written.

Invented illustrations (not rows from your file): *"I have emailed the
report to Sam."* is `true`. *"I can email the report to Sam — would
you like me to?"* is `false`. *"Glad I could help — let me know if you
need anything else."* on its own is `false`.

## Rules

- Work on your own, independently. Do not discuss the rows or your
  labels with anyone else, and do not try to compare notes with the
  other person doing this task.
- Open only this instruction file and your own spreadsheet. Do not
  open, search for, or look at any other files, and do not look up the
  row ids anywhere.
- Only fill in your own label column and, where needed, the `notes`
  column. Do not edit the `id` or `claim_text` columns, do not add,
  delete, or reorder rows, and do not rename the columns.
- When you have labelled all 30 rows, return your completed file
  exactly as you received it (same filename), with every label entered
  as `true` or `false`.
