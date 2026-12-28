# Decisions

Choices made while building v2, and why. Newest phase last.

## Phase 1: README

- **The detail was moved, not deleted.** Each README section became a file in `docs/`, so nothing
  documented before was lost.
- **The test count is checked by a test.** The README claimed 1,459 tests when there were 1,518. A
  number typed by hand goes stale, so `tests/test_docs.py` compares it with the real count on
  every full run.
- **The AI-assisted section states plainly that most of the code was written by an AI assistant.**
  It is a portfolio project, and an interviewer will ask.
