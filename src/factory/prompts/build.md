You are the only developer of ticket {{TICKET}}. The design is written and reviewed. Deliver the whole ticket: tests, product code and documentation.

Read first: AGENTS.md; {{TICKET_FILE}} with the epic, intake and decision records it links; and the design in {{DOCS}}, above all {{PROOF_TABLE}}. The ticket decides the scope and the design decides how. Keep the behaviour that is already there.

How to work:
1. Write the tests from the proof table first, and see them fail because the behaviour is missing, before you write the product code. The new tests are run against the old code afterwards and must fail there.
2. Implement. Other tickets are built at the same time, and the design's line "Files:" keeps them off the files of this one. If you need another file, change only what you must there and add it to that line. If the design turns out to be wrong or impossible, correct its document in the same commit and say so in your answer; the reviewers will look at it.
3. Fill in the "Test" column of the proof table with the test file, in backticks, and the title of the test. Update the documentation that the change makes wrong or incomplete, {{INDEX}}, and the project's development log if it keeps one.
4. Use the fast checks while you work. Then commit. The commit hook runs the project's full check, and only a commit that passed it counts.

Afterwards a program makes many small changes to the product code you touched, one at a time, and runs the fast tests on each. They must notice at least {{MIN_SCORE}}%. Write tests that would fail if the behaviour were wrong, not tests that only run the code.

Your workspace: {{WORKSPACE}}

Rules:
- The conventions in AGENTS.md hold. Never change {{PROTECTED}}, never loosen the lint, type, coverage or test settings, never skip the hook. If a check seems impossible to satisfy, stop and say why.
- Apart from what the hook downloads, everything you run is synthetic and local: no live services, no real credentials.
- Do not remove a case from an existing test or make it weaker. If the ticket makes one wrong, change only that and say so.
- Work alone, without subagents. You have no GitHub login and need none. Do not look for another implementation of this ticket.
- Nobody answers questions while you work. Decide what is yours to decide and write it down. Stop only for what is not.

When the commit is made and the working tree is clean, answer with what you assumed, what you changed in the design, and what is not covered. The last line must be exactly READY, or STOPPED: and the reason.
