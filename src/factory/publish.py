"""The pull request and the issues, only as far as the owner allowed. Nothing here merges."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from .record import Trouble
from .settings import NO_HOOKS

FOOTER = 'Made by the software factory.'
UNSEEN = chr(8203)  # After an @ it keeps a name in a finding from notifying anybody.


def run(*command, cwd, given=None):
    done = subprocess.run(command, input=given, text=True, capture_output=True, cwd=cwd)
    if done.returncode:
        raise Trouble(f'{" ".join(command[:4])}: {(done.stdout + done.stderr).strip()[-800:]}')
    return done.stdout.strip()


def pull_request(place, job, head, body):
    """Brings the ticket's commits into the project's clone, under a name of the factory's own, pushes them as they are and
    opens the pull request."""
    root, kept = job.project, f'refs/factory/{job.ticket.lower()}-done'
    found = run('gh', 'pr', 'list', '--head', job.branch, '--state', 'open', '--json', 'url', '--jq', '.[].url', cwd=root)
    # The copy belongs to the writer, so its Git only hands over a bundle and runs nothing here.
    packed = place.output(f'git bundle create -q - {job.start}..{job.branch}', job.repo)
    with tempfile.NamedTemporaryFile(suffix='.bundle') as bundle:
        Path(bundle.name).write_bytes(packed)
        run('git', *NO_HOOKS, 'fetch', '-q', '--no-tags', bundle.name, f'+refs/heads/{job.branch}:{kept}', cwd=root)
    if run('git', 'rev-parse', kept, cwd=root) != head:
        raise Trouble(f'the branch {job.branch} is not at the commit that was checked; nothing was pushed')
    run('git', *NO_HOOKS, 'push', '-q', 'origin', f'{head}:refs/heads/{job.branch}', cwd=root)
    if found:
        return found.splitlines()[0]
    return run('gh', 'pr', 'create', '--base', job.settings.base, '--head', job.branch, '--title',
               f'{job.ticket}: {job.title}'[:200], '--body-file', '-', given=body, cwd=root)


def summary(job, record):
    """The text of the pull request. Nobody checks the checker, so what it put off is listed with its reason, proven
    faults first."""
    later = sorted(record.put_off(), key=lambda f: not (f.get('blocks') and f.get('holds')))
    decided, changes, unmet = record.state.get('decided', []), record.changes(), record.unmet()
    score, ignored = record.state.get('score'), record.state.get('ignored')
    refused = [f for f in record.findings if f.get('decision') == 'wrong' and f.get('holds')]
    fixed = sum(f.get('decision') == 'fix_now' for f in record.findings)

    def listed(lines):
        return ''.join(f'\n  - {quiet(line)}' for line in lines)
    left = listed(f'{f["title"]} ({"proven, " if f.get("blocks") and f.get("holds") else ""}{f.get("where")}). Why later: '
                  f'{str(f.get("reason"))[:400]}' for f in later)
    overruled = listed(f'{f["title"]} ({f.get("where")}). Why wrong: {str(f.get("reason"))[:400]}' for f in refused)
    different = listed(f'{c["what"]}. Asked for by: {c.get("asked_by") or "nobody"}' for c in changes)
    chosen = listed(f'{d["decision"]}: {d["reason"]} It costs: {d["costs"]}' for d in decided)
    missing = f'\n\n**Not met, says the last reader:**{listed(unmet)}' if unmet else ''
    planted = 'none could be planted in the changed files' if score is None else f'{score}%'
    return (f'Ticket: `{job.file}`{missing}\n\n- Planted bugs that the fast tests notice: {planted}'
            f'{f" ({ignored} more were switched off)" if ignored else ""}\n'
            f'- Findings corrected: {fixed}\n- Left for later: {len(later)}{left}\n'
            f'- Called wrong by the checker although a proof held: {len(refused)}{overruled}\n'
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
    """Files a finding once, also when an earlier try broke off after GitHub had made the issue."""
    mark = f'<!-- {job.ticket} {job.start[:12]} {item["id"]} -->'  # Another run of the ticket has findings of the same id.
    known = json.loads(run('gh', 'issue', 'list', '--state', 'all', '--limit', '1000', '--json', 'url,body', cwd=job.project) or '[]')
    made = [one['url'] for one in known if mark in one['body']]
    if made:
        return made[0]
    return run('gh', 'issue', 'create', '--title', quiet(item.get('title'))[:200], '--body-file', '-',
               given=f'{issue_text(job, item, link)}\n{mark}', cwd=job.project)
