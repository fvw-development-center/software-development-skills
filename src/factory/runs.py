"""Tickets that go on by themselves, beside whoever started them (ADR-057)."""
from contextlib import suppress
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from .others import fate, unmerged
from .panes import herdr, workspace, workspaces
from .record import GOING, MERGED, Record, Trouble
from .settings import newest, open_job


def listed(home):
    """Every run of this machine and how it stands."""
    for folder, about in home.runs():
        stands, question = Record(folder).stands()
        yield {**about, 'stands': stands, 'question': question}


def go_on(folder, project, ticket):
    """A run in a process of its own. Whoever starts it may end. What it prints is in progress.txt, except its last words.
    Says whether it goes on; what goes wrong later is for wait()."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'out.txt').open('w') as out:
        run = subprocess.Popen([sys.executable, '-B', str(Path(__file__).parent), 'run', ticket], cwd=project,
                               stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    while run.poll() is None and not Record(folder).busy():
        time.sleep(0.05)
    if run.poll() == 1:
        print(f'{ticket} does not go on: {(folder / "out.txt").read_text().strip()[-600:]}')
        return False
    print(f'{ticket} goes on by itself')
    return True


def begun(home, job):
    folder = home.folder(job.project, job.ticket)
    return folder.exists() and (Record(folder).busy() or Record(folder).begun())


def renewed(home, job):
    """A run in which no agent has done anything starts from the newest commit, also if `factory ready` checked an older one."""
    kept = home.folder(job.project, job.ticket) / 'job.json'
    if not kept.exists() or begun(home, job) or newest(Path(job.project))[0] == job.start:
        return job
    record = Record(kept.parent)
    record.state['done'].pop('ready', None)
    record.save()
    kept.unlink()
    return open_job(home, job.project, job.ticket, claim=False)


def start(home, project, tickets):
    # All of them first, so that a wrong name starts none.
    jobs = [renewed(home, open_job(home, project, ticket, claim=False)) for ticket in tickets]
    for job in jobs:
        first, without = ([], []) if begun(home, job) else unmerged(home, job, {one.ticket for one in jobs})
        if first:
            raise Trouble(f'{job.ticket} depends on {", ".join(first)}, not merged yet; start it after that. Nothing was started')
        if without:
            print(f'{job.ticket} depends on {", ".join(without)}, which has no run here. It starts as if that were on the main branch; '
                  f'if it is not, use factory stop {job.ticket}')
    ways = []
    for job in jobs:
        folder = home.folder(job.project, job.ticket)
        if folder.exists() and Record(folder).busy():
            print(f'{job.ticket} is going on already')
        else:
            ways.append(go_on(folder, job.project, job.ticket))
    if not all(ways):
        raise Trouble('not every ticket goes on')


def held(home, project, ticket):
    """The folder of a run that is there."""
    folder = home.folder(project, ticket)
    if folder.parent != home.state / Path(project).name or not (folder / 'project').exists():
        raise Trouble(f'{ticket} has no run in {Path(project).name}')
    return folder, ticket.upper()


def stop(folder, ticket, patience=60):
    """End the program of a run and its agents. It stands still then, and goes on from its last finished step if it is started."""
    record, going, until, asked = Record(folder), folder / GOING, time.monotonic() + patience, False
    while record.busy():
        if not asked and going.exists():
            number = int(going.read_text())
            with suppress(OSError):
                # The number of a program that was cut off could belong to another one by now.
                words = Path(f'/proc/{number}/cmdline').read_text().upper().split('\0')
                if words[-3:-1] == ['RUN', ticket]:
                    os.kill(number, signal.SIGTERM)
                    asked = True
        if time.monotonic() > until:
            raise Trouble(f'{ticket} did not end; see its progress.txt')
        time.sleep(0.05)
    going.unlink(missing_ok=True)
    print(f'{ticket} does not go on. factory start {ticket} goes on with it, factory drop {ticket} gives this run up')


def drop(folder, ticket):
    """Give a run up. Its records are set aside, and another start begins at the beginning, with the ticket as it is then."""
    if Record(folder).busy():
        raise Trouble(f'{ticket} goes on; stop it first')
    published = Record(folder).state.get('link') and not (folder / MERGED).exists()
    branch = published and json.loads((folder / 'job.json').read_text())['branch']
    aside = folder.parent / 'given-up' / f'{folder.name}-{datetime.now():%Y%m%d-%H%M%S-%f}'
    aside.parent.mkdir(exist_ok=True)
    folder.rename(aside)
    print(f'{ticket} has no run any more. Its records are in {aside}' + (
        f'\nIts pull request is still there. Close it and delete the branch {branch} on GitHub before another run ends, or '
        'that cannot publish. What was allowed has to be allowed again.' if branch else ''))


def wait(home, project, pause=2, look=60):
    """Until a ticket of the project does not go on by itself any more, waits for another one, or is merged. What was told
    once is not told again."""
    path, looked, gone = home.state / Path(project).name / 'told.json', None, set()
    while True:
        told, now, more = json.loads(path.read_text()) if path.exists() else {}, {}, False
        due = looked is None or time.monotonic() - looked > look
        looked = time.monotonic() if due else looked
        for folder, about in home.runs():
            if about['project'] != str(project):
                continue
            if due and Record(folder).stands()[0] == 'finished' and folder not in gone:
                with suppress(Trouble):  # GitHub may answer the next time.
                    if fate(folder, project) == 'gone':
                        gone.add(folder)
            record = Record(folder)
            (stands, question), lines = record.stands(), record.lines()
            more = more or record.busy() or stands == 'finished' and bool(record.state.get('link')) and folder not in gone
            if stands not in ('works', 'not started'):
                now[about['ticket']] = {'stands': stands, 'question': question, 'last': (lines or [{}])[-1], 'run': str(folder),
                                        'lines': len(lines)}
        # Another run of the ticket, after one was given up, has a folder of the same name.
        seen = {ticket: [one['stands'], one.pop('lines'), Path(one['run'], 'project').stat().st_mtime_ns] for ticket, one in now.items()}
        if news := [ticket for ticket in now if told.get(ticket) != seen[ticket]]:
            path.write_text(json.dumps(seen))
            for ticket in news:
                print(json.dumps({'ticket': ticket, **now[ticket]}, ensure_ascii=False))
            return
        if not more:
            print('No ticket goes on, and there is nothing new.')
            return
        time.sleep(pause)


def up(home, work):
    """After a start of the container: every run that was cut off goes on, and each project has a place for its orchestrator."""
    ways = [go_on(folder, about['project'], about['ticket']) for folder, about in home.runs()
            if (folder / GOING).exists() and not Record(folder).busy()]
    there = workspaces().values()
    for project in sorted(path.parent for path in Path(work).glob('*/.git')):
        label = f'{project.name}: orchestrator'
        if label not in there:
            _, pane = workspace(label, project, 'orchestrator')
            if not pane:
                raise Trouble('Herdr makes no workspace for the orchestrator')
            herdr('pane', 'run', pane, 'factory desk')
    if not all(ways):
        raise Trouble('not every ticket goes on')
