"""The pull request and the issues, only as far as the owner allowed. Nothing here merges."""
import re
import subprocess
import tempfile
from pathlib import Path

from .record import Trouble

FOOTER = 'Made by the software factory.'
UNSEEN = chr(8203)  # After an @ it keeps a name in a finding from notifying anybody.


def run(*command, cwd, given=None):
    done = subprocess.run(command, input=given, text=True, capture_output=True, cwd=cwd)
    if done.returncode:
        raise Trouble(f'{" ".join(command[:4])}: {(done.stdout + done.stderr).strip()[-800:]}')
    return done.stdout.strip()


def pull_request(place, job, head, body):
    """Brings the ticket's commits into the project's clone, pushes them as they are and opens the pull request."""
    root = job.project
    found = run('gh', 'pr', 'list', '--head', job.branch, '--state', 'open', '--json', 'url', '--jq', '.[].url', cwd=root)
    # The copy belongs to the writer, so its Git only hands over a bundle and runs nothing here.
    packed = place.output(f'git bundle create -q - {job.start}..{job.branch}', job.repo)
    with tempfile.NamedTemporaryFile(suffix='.bundle') as bundle:
        Path(bundle.name).write_bytes(packed)
        run('git', 'fetch', '-q', '--no-tags', bundle.name, f'+refs/heads/{job.branch}:refs/heads/{job.branch}', cwd=root)
    if run('git', 'rev-parse', f'refs/heads/{job.branch}', cwd=root) != head:
        raise Trouble(f'the branch {job.branch} is not at the commit that was checked; nothing was pushed')
    # The project's hooks ran on the commit already. Here they would run with the factory's logins.
    run('git', '-c', 'core.hooksPath=/dev/null', 'push', '-q', 'origin', f'{head}:refs/heads/{job.branch}', cwd=root)
    if found:
        return found.splitlines()[0]
    return run('gh', 'pr', 'create', '--base', job.settings.base, '--head', job.branch, '--title',
               f'{job.ticket}: {job.title}'[:200], '--body-file', '-', given=body, cwd=root)


def summary(job, record):
    """The text of the pull request. Nobody checks the checker, so what it put off is listed with its reason, proven
    faults first."""
    later = sorted(record.put_off(), key=lambda f: not (f.get('blocks') and f.get('holds')))
    decided, changes = record.state.get('decided', []), record.changes()
    fixed = sum(f.get('decision') == 'fix_now' for f in record.findings)

    def listed(lines):
        return ''.join(f'\n  - {quiet(line)}' for line in lines)
    left = listed(f'{f["title"]} ({"proven, " if f.get("blocks") and f.get("holds") else ""}{f.get("where")}). Why later: '
                  f'{str(f.get("reason"))[:400]}' for f in later)
    different = listed(f'{c["what"]}. Asked for by: {c.get("asked_by") or "nobody"}' for c in changes)
    chosen = listed(f'{d["decision"]}: {d["reason"]} It costs: {d["costs"]}' for d in decided)
    return (f'Ticket: `{job.file}`\n\n- Planted bugs that the fast tests notice: {record.state.get("score")}%\n'
            f'- Findings corrected: {fixed}\n- Left for later: {len(later)}{left}\n'
            f'- Works differently than before: {len(changes)}{different}\n'
            f'- Decided by the orchestrator for the owner: {len(decided)}{chosen}\n\n{FOOTER}')


def quiet(text):
    return re.sub(r'(?<!\w)@(?=\w)', '@' + UNSEEN, str(text or ''))


def issue_text(job, item, link):
    proof, shown = item.get('proof') or {}, ''
    if proof.get('content') and item.get('holds'):
        named = proof.get('kind') + (f', {proof["path"]}' if proof.get('path') else '')
        shown = f'\n\n**Proof** ({named}):\n\n~~~\n{str(proof["content"])[:20000]}\n~~~'
    return (f'Found while {job.ticket} was reviewed. The ticket is met without it.\n\n{quiet(item.get("why"))}\n\n'
            f'**Where:** {quiet(item.get("where"))}\n\n**Why later:** {quiet(item.get("reason"))}{shown}\n\n'
            f'Pull request: {link or "not opened yet"}\n\n{FOOTER}')


def issue(job, item, link):
    return run('gh', 'issue', 'create', '--title', quiet(item.get('title'))[:200], '--body-file', '-',
               given=issue_text(job, item, link), cwd=job.project)
