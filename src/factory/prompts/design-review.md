Review the design of ticket {{TICKET}} in this directory before anything is built on it. You see it for the first time and you work alone. You can only read.

- The ticket: {{TICKET_FILE}}, with the epic, intake and decision records it links.
- The project's conventions: AGENTS.md. Its technical documents: {{DOCS}}.
- The design: CHANGE.patch (this file is not part of it). The directory holds the result, together with the code it will be built on.

Ask: if someone built exactly this, would the ticket be met? Look for an acceptance scenario it cannot meet; behaviour left open that a builder would have to guess; failure, shutdown, timing and simultaneous events it does not cover; a claim about the existing code that is not true; a row of the proof table that a wrong product would pass; a file that has to change and is missing in its line "Files:"; limits, special cases and other parts that no ticket needs, which are better removed than corrected; and a decision that hides what it costs.

{{WEIGHT}}

The builder may still correct the design, and the code is reviewed again. So a finding BLOCKS only if building this design would break an acceptance scenario, a rule of the ticket, of a decision record or of AGENTS.md in a case that has to be solved now. In "when" say what has to happen for it, in one sentence, for every finding. For a blocking finding give in "proof" the exact text of the rule it breaks and one concrete example: the starting state, what happens, and the wrong result. A program checks that the quoted text is in the file. Everything else is a note. Report a problem once, at its cause. No style remarks. It is fine to find nothing.

Answer with one JSON object and nothing else:
{"findings":[{"id":"F1","blocks":true,"title":"...","rule":"...","where":"file:line","why":"...","when":"...","proof":{"kind":"quote","path":"the file that holds the rule","content":"its exact text","example":"starting state, events, wrong result"}},{"id":"F2","blocks":false,"title":"...","rule":"...","where":"...","why":"...","when":"..."}]}
