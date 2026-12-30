"""The software factory: takes a ticket of this project to a pull request.

  factory ready TICKET             check that a run can start, without any model
  factory start TICKET...          start, or go on from the last finished step; it goes on when this terminal closes. A finished
                                   one takes in what was merged since and publishes what the owner allowed since
  factory run TICKET               the same for one ticket, here in this terminal
  factory wait                     until a ticket finishes, is merged, breaks off, has a question or waits for another one
  factory status TICKET            where it is and what it used
  factory stop TICKET              it does not go on now; start goes on with it from its last finished step
  factory drop TICKET              give the run up; its records are set aside, and start begins at the beginning
  factory talk TICKET TEXT         what the owner says to its orchestrator, which counts it as theirs; also while it goes on
  factory ask TICKET TEXT          a question to its orchestrator from somebody else
  factory answer TICKET TEXT       the owner's answer to a question that waits; then run again
  factory allow TICKET WHAT...     what the owner allows, also while it goes on: pull_request, issues for what is left, and merge,
                                   which merges the pull request once everything is green
  factory forbid TICKET WHAT...    takes that back, for what has not happened yet
  factory list                     every run of this machine and how it stands, one JSON object on each line
  factory models [FOLDER]          the models that a project uses through OMP, or the factory by itself, as JSON
  factory desk                     the orchestrator that writes tickets with the owner and follows them
  factory up                       after a start of the container: the orchestrators, and every run that was cut off

Run it in the project's checkout. It ends with 0 when the ticket is ready, 1 when something outside the ticket broke (run
it again), 2 when it was called wrongly, 3 when it waits for the owner and 4 when the owner stopped it."""
import json
import os
from pathlib import Path
import signal
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from factory import runs  # noqa: E402
from factory.desk import desk  # noqa: E402
from factory.record import Stopped, Trouble, Waiting  # noqa: E402
from factory.settings import Home, git, omp_models, open_job  # noqa: E402
from factory.ticket import Ticket  # noqa: E402

COMMANDS = {'ready': False, 'run': False, 'status': False, 'talk': True, 'ask': True, 'answer': True, 'allow': True, 'forbid': True}
STARTS = ('ready', 'run', 'allow', 'forbid')  # The others are about a run that is there.
PUBLISHED = {'pull_request', 'issues', 'merge'}
WORK = '/factory/work'  # the projects of a container


def top(project):
    return Path(git(project, 'rev-parse', '--show-toplevel').strip())


def carry(ticket):
    """The whole run, which `factory stop` may end at any point."""
    def stopped(*_):
        ticket.stop()
        os._exit(0)
    earlier = signal.signal(signal.SIGTERM, stopped)
    try:
        ticket.run()
    finally:
        signal.signal(signal.SIGTERM, earlier)


def beside(command, names, home, project):
    """The commands that are not about one ticket. False if it is none of them or was called wrongly."""
    if command == 'models' and len(names) < 2:
        print(json.dumps(omp_models(*names)))
    elif command == 'list' and not names:
        for line in runs.listed(home):
            print(json.dumps(line, ensure_ascii=False))
    elif command == 'up' and not names:
        runs.up(home, WORK)
    elif command == 'start' and names:
        runs.start(home, project, names)
    elif command in ('wait', 'desk') and not names:
        {'wait': runs.wait, 'desk': desk}[command](home, top(project))
    elif command in ('stop', 'drop') and len(names) == 1:
        {'stop': runs.stop, 'drop': runs.drop}[command](*runs.held(home, top(project), names[0]))
    else:
        return False
    return True


def main(argv, project='.'):
    try:
        if argv and beside(argv[0], argv[1:], Home.here(), project):
            return 0
    except Trouble as why:
        print(f'factory: {why}', file=sys.stderr)
        return 1
    if len(argv) < 2 or argv[0] not in COMMANDS or bool(' '.join(argv[2:]).strip()) != COMMANDS[argv[0]] \
            or argv[0] in ('allow', 'forbid') and not set(argv[2:]) <= PUBLISHED:
        print(__doc__)
        return 2
    command, name, text = argv[0], argv[1], ' '.join(argv[2:])
    ticket = None
    try:
        home = Home.here()
        job = open_job(home, project, name, start=command in STARTS)
        ticket = Ticket(job, home.folder(job.project, job.ticket), home)
        if command == 'status':
            print(json.dumps(ticket.status(), indent=1, ensure_ascii=False))
        elif command in ('talk', 'ask'):
            print(ticket.orchestrator.talk(text, owner=command == 'talk'))
        elif command in ('allow', 'forbid'):
            ticket.record.allow(argv[2:], yes=command == 'allow')
        else:
            ticket.record.begin()
            if command == 'answer':
                ticket.record.answer(text)
            elif command == 'ready':
                ticket.record.once('ready', ticket.ready)
            else:
                carry(ticket)
    except Waiting as question:
        print(f'\nThe owner has to answer:\n{question}\n\n{ticket.record.ways()}\n'
              f'Then: factory answer {name} "..." and factory start {name}.')
        return 3
    except Stopped as why:
        ticket.record.log('STOPPED', why=str(why))
        return 4
    except Trouble as why:
        if ticket and ticket.record.since:
            ticket.record.log('TROUBLE', why=str(why))
        print(f'factory: {why}', file=sys.stderr)
        return 1
    finally:
        if ticket:
            ticket.end()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
