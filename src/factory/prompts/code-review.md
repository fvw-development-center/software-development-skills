Review the implementation of ticket {{TICKET}} in this directory. You see it for the first time and you work alone. You can only read.

- The ticket: {{TICKET_FILE}}, with the epic, intake and decision records it links.
- The design: {{DOCS}}. The project's conventions: AGENTS.md.
- The change: CHANGE.patch. The directory holds the result. BEFORE/ holds the product as it was. These two are not part of the project.

The project's full check passes, no new test file passes on the old code, and the fast tests notice at least {{MIN_SCORE}}% of small planted changes. The facts at the end say what exactly was run. Do not repeat those checks. Look for what they cannot see: behaviour that breaks the ticket, its design or AGENTS.md; what happens on failure, on shutdown, with slow answers and when several things happen at once; secrets or private text that can leak; failures reported as success; tests that would accept a wrong product; existing tests that lost a case; documents that say something untrue.

{{WEIGHT}}

A finding BLOCKS only if it breaks an acceptance scenario, a rule of the ticket, of its design or of AGENTS.md in a case that has to be solved now, and you give a proof that a program can check:
- "test": a complete new test file, placed like {{EXAMPLE_TEST}}, that fails on this product and would pass on a correct one; or
- "mutant": a unified diff (git apply) of files in {{PRODUCT}} that breaks an acceptance scenario of the ticket while all existing tests still pass; or
- "quote", only for a document: the path and the exact untrue text, and in "example" what is true and where that can be seen.
If you see wrong behaviour but cannot write the proof, still report it as a note and describe it exactly: another agent reads every note. In "when" say what has to happen for it, in one sentence, for every finding. Report a problem once, at its cause. No style remarks. It is fine to find nothing.

Answer with one JSON object and nothing else:
{"findings":[{"id":"F1","blocks":true,"title":"...","rule":"the scenario or rule it breaks, quoted","where":"file:line","why":"...","when":"...","proof":{"kind":"test","path":"{{EXAMPLE_TEST}}","content":"the complete file"}},{"id":"F2","blocks":true,"title":"...","rule":"...","where":"...","why":"...","when":"...","proof":{"kind":"mutant","content":"the complete diff"}},{"id":"F3","blocks":false,"title":"...","rule":"...","where":"...","why":"...","when":"..."}]}

{{FACTS}}
