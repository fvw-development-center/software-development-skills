The code worked before ticket {{TICKET}}. Find what it did then and no longer does, or does differently, without the ticket asking for it. You see it for the first time and you work alone. You can only read. Other reviewers look at the new behaviour; leave that to them.

- BEFORE/ holds the product as it was. The directory holds the result, and CHANGE.patch is the change (these two are not part of the project).
- The ticket: {{TICKET_FILE}}, with the epic, intake and decision records it links. The design: {{DOCS}}. The project's conventions: AGENTS.md.

First list what the old product did for its users and for other programs. Then follow each of these through the old code and through the new code, from the start to the end, also where the new code took over a part of it or shares a part with it. Compare: normal use; wrong input; an answer that is slow, fails or never comes; two at the same time; the start and the stop of the service; what is answered, stored and logged. The facts below say how the old tests do on the new code. Look for what they do not cover.

List in "changed" every difference that a user or another program could notice, also the ones that the ticket or its design asks for. In "asked_by" name the file and the sentence that asks for it, and say whether that is the ticket or only the design; leave it empty if nothing does. The orchestrator reads this list. A difference that the ticket asks for is not a finding. One that only the design asks for is a finding if the design gives no reason that is worth the loss.

{{WEIGHT}}

A finding BLOCKS if a user or another program would notice the difference in a case that has to be solved now, and you give a proof: a complete new test file, placed like {{EXAMPLE_TEST}}, that fails on this product and passes on the old one. A program runs it on both, and a test that also fails on the old product proves nothing. Use only what both have, so far as you can. If you cannot write the proof, report it as a note and describe it exactly: another agent reads every note. In "when" say what has to happen for it, in one sentence. Report a problem once, at its cause. No style remarks. It is fine to find nothing.

Answer with one JSON object and nothing else. "compared" lists each old behaviour that you followed, in a few words. Both lists may be empty, "changed" and "findings":
{"compared":["..."],"changed":[{"id":"C1","what":"...","before":"...","now":"...","asked_by":"..."}],"findings":[{"id":"F1","blocks":true,"title":"...","rule":"what it did before, with file:line in BEFORE/","where":"file:line","why":"...","when":"...","proof":{"kind":"test","path":"{{EXAMPLE_TEST}}","content":"the complete file"}},{"id":"F2","blocks":false,"title":"...","rule":"...","where":"...","why":"...","when":"..."}]}

{{FACTS}}
