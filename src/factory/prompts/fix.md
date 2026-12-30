The reviewers read your commit. Another agent decided that the findings below have to be fixed now, and a program checked the proof of each: it holds. A "test" proof fails on your product. A "mutant" proof breaks the product while your tests still pass. A "quote" is a text that is wrong or a rule that is broken.{{LAST}}

Prefer the correction that makes things simpler: take out the limit, the special case or the promise that causes the problem before you add another rule. Every new rule brings failure cases of its own.

Fix each cause, not only the proof, and keep a test for it where it is about behaviour. Look for the same mistake elsewhere in your change. Check that the fix does not break what worked before.

If you are sure that a finding is wrong, change nothing for it and write a line that starts with "OBJECTION" and its id, a colon and your evidence. Somebody else decides then.

Commit through the hook as before, and end with READY, or STOPPED: and the reason.

{{FINDINGS}}
