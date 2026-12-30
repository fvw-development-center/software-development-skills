"""Tickets that go on by themselves, beside whoever started them (ADR-057)."""
import json
from pathlib import Path
import subprocess
import sys
import time

from .panes import herdr, workspace, workspaces
from .record import GOING, Record, Trouble
from .settings import open_job


def listed(home):
    """Every run of this machine and how it stands."""
    for folder, about in home.runs():
        stands, question = Record(folder).stands()
        yield {**about, 'stands': stands, 'question': question}


def go_on(folder, project, ticket):
    """A run in a process of its own. Whoever starts it may end. What it prints is in progress.txt, except its last words."""
    with (folder / 'out.txt').open('w') as out:
        run = subprocess.Popen([sys.executable, '-B', str(Path(__file__).parent), 'run', ticket], cwd=project,
                               stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    while run.poll() is None and not Record(folder).busy():
        time.sleep(0.05)


def start(home, project, tickets):
    # All of them first, so that a wrong name starts none.
    jobs = [open_job(home, project, ticket) for ticket in tickets]
    for job in jobs:
        folder = home.folder(job.project, job.ticket)
        if Record(folder).busy():
            print(f'{job.ticket} is going on already')
            continue
        go_on(folder, job.project, job.ticket)
        print(f'{job.ticket} goes on by itself')


def wait(home, project, pause=2):
    """Until a ticket of the project does not go on by itself any more. What was told once is not told again."""
    path = home.state / Path(project).name / 'told.json'
    while True:
        told, now, works = json.loads(path.read_text()) if path.exists() else {}, {}, False
        for folder, about in home.runs():
            if about['project'] != str(project):
                continue
            record = Record(folder)
            (stands, question), last = record.stands(), record.lines()[-1:]
            works = works or stands == 'works'
            if stands != 'works':
                now[about['ticket']] = (stands, question, last[0] if last else {}, folder)
        news = {ticket: one for ticket, one in now.items() if told.get(ticket) != [one[0], one[2].get('at')]}
        if news:
            path.write_text(json.dumps({ticket: [one[0], one[2].get('at')] for ticket, one in now.items()}))
            for ticket, (stands, question, last, folder) in news.items():
                print(json.dumps({'ticket': ticket, 'stands': stands, 'question': question, 'last': last, 'run': str(folder)},
                                 ensure_ascii=False))
            return
        if not works:
            print('No ticket goes on, and there is nothing new.')
            return
        time.sleep(pause)


def up(home, work):
    """After a start of the container: a place for the orchestrator of each project, and every run that was cut off goes on."""
    there = workspaces().values()
    for project in sorted(path.parent for path in Path(work).glob('*/.git')):
        label = f'{project.name}: orchestrator'
        if label not in there:
            _, pane = workspace(label, project)
            if not pane:
                raise Trouble('Herdr makes no workspace')
            herdr('pane', 'run', pane, 'factory desk')
    for folder, about in home.runs():
        if (folder / GOING).exists() and not Record(folder).busy():
            go_on(folder, about['project'], about['ticket'])
            print(f'{about["ticket"]} goes on')
