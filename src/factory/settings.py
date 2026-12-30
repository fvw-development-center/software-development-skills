"""What a project tells the factory in its factory.json, and what follows from it for one ticket.

Both are read from the commit a ticket starts from and kept with the run, so a ticket cannot change the checks it is
held to, and a later change of the project does not reach a run that is under way."""
from dataclasses import asdict, dataclass, field, fields
import json
import os
from pathlib import Path
import re
import subprocess

from .record import Trouble

FILE = 'factory.json'
COMMANDS = {
    'setup': 'makes a fresh copy ready to run',
    'generate': 'writes the files that are not committed again',
    'types': 'the type check, or true',
    'fast_tests': 'the tests that the planted bugs are held against',
    'tests': 'all tests',
    'one_test': 'one test file, {path}',
    'full': "the project's full check, the same that its commit hook runs",
    'mutation': 'plants small bugs in {files}, separated by commas',
    'mutation_report': 'where that leaves its report, in the common JSON format of mutation testing',
}
SEATS = {
    'orchestrator': {'harness': 'claude', 'model': 'claude-opus-5-6', 'effort': 'high'},
    'architect': {'harness': 'omp', 'model': 'openai-codex/gpt-6.2-sol', 'effort': 'high'},
    'builder': {'harness': 'omp', 'model': 'openai-codex/gpt-6.2-sol', 'effort': 'high'},
    'astra': {'harness': 'omp', 'model': 'openai-codex/gpt-6.3-astra', 'effort': 'high'},
    'opus': {'harness': 'claude', 'model': 'claude-opus-5-6', 'effort': 'high'},
    'checker': {'harness': 'claude', 'model': 'claude-opus-5-6', 'effort': 'high'},
}
# Which seats read at which point. Two model families read the design and the code; the last reader has seen nothing yet.
READERS = {'design': {'astra': 'astra', 'opus': 'opus'}, 'code': {'astra': 'astra', 'opus': 'opus'},
           'before': {'before': 'opus'}, 'last': {'last': 'astra'}}
LIMITS = {'agent_minutes': 90, 'ticket_minutes': 240, 'helps': 2, 'decisions': 8, 'rounds': 2, 'proofs_at_once': 3,
          'retry_seconds': 120}


@dataclass
class Settings:
    docs: str                   # the folder of the technical documents
    tickets: str                # the folder of the ticket notes
    product: list               # what the product is made of; planted bugs go here
    test_support: list          # what belongs to the tests
    test_file: str              # a pattern that finds test files
    new_test: str               # the pattern a reviewer's test must match
    proof_example: str          # a path such a test could have
    failed_tests: str           # the pattern in the output of a run whose tests ran and failed
    commands: dict
    base: str = 'main'          # the branch that tickets start from and go back to
    protected: list = field(default_factory=lambda: ['guards/', '.githooks/', '.github/'])
    not_mutated: list = field(default_factory=list)
    proof_table: str = ''
    index: str = ''
    overview: str = ''
    min_score: int = 80         # per cent of the planted bugs that the fast tests must notice
    workspace: str = ''         # what agents have to know about working in this project
    seats: dict = field(default_factory=dict)
    readers: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)

    def __post_init__(self):
        self.proof_table = self.proof_table or self.docs + 'architecture/proof.md'
        self.index = self.index or self.docs + 'README.md'
        self.overview = self.overview or self.docs + 'architecture/overview.md'
        self.seats, self.readers = {**SEATS, **self.seats}, {**READERS, **self.readers}
        self.limits = {**LIMITS, **self.limits}
        if FILE not in self.protected:
            self.protected = [*self.protected, FILE]

    @classmethod
    def read(cls, text):
        """The settings in the text of a factory.json. A mistake is named, not guessed around."""
        try:
            given = json.loads(text)
        except ValueError as wrong:
            raise Trouble(f'{FILE} is not JSON: {wrong}') from None
        known = {f.name for f in fields(cls)}
        needed = ('docs', 'tickets', 'product', 'test_support', 'test_file', 'new_test', 'proof_example', 'failed_tests',
                  'commands')
        faults = [f'{name} is missing' for name in needed if not given.get(name)]
        faults += [f'{name} is not a setting' for name in given if name not in known]
        commands = given.get('commands') or {}
        faults += [f'commands.{name} is missing: {means}' for name, means in COMMANDS.items() if not commands.get(name)]
        faults += [f'commands.{name} is not a setting' for name in commands if name not in COMMANDS]
        faults += [f'limits.{name} is not a setting' for name in given.get('limits') or {} if name not in LIMITS]
        if faults:
            raise Trouble(f'{FILE}: ' + '; '.join(faults))
        settings = cls(**given)
        unknown = {seat for group in settings.readers.values() for seat in group.values()} - set(settings.seats)
        if unknown:
            raise Trouble(f'{FILE}: readers name seats that do not exist: {sorted(unknown)}')
        return settings


@dataclass
class Job:
    """One ticket: what it is, where it starts and where its copy is."""
    ticket: str
    title: str
    file: str                   # the ticket's note, in the repository
    start: str                  # the commit it starts from
    branch: str
    project: str                # the project's own clone
    work: str                   # the folder of the ticket's copies, which the writer owns
    settings: Settings

    @property
    def repo(self):
        return f'{self.work}/{Path(self.project).name}'

    def save(self, path):
        path.write_text(json.dumps(asdict(self), indent=1, ensure_ascii=False))

    @classmethod
    def load(cls, path):
        saved = json.loads(path.read_text())
        return cls(**{**saved, 'settings': Settings(**saved['settings'])})


@dataclass
class Home:
    """Where this machine keeps the runs and the copies, and who writes the code."""
    state: Path
    copies: Path
    writer: str = None

    @classmethod
    def here(cls):
        state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'software-factory'
        return cls(Path(os.environ.get('SOFTWARE_FACTORY_RUNS') or state / 'runs'),
                   Path(os.environ.get('SOFTWARE_FACTORY_COPIES') or state / 'copies'),
                   os.environ.get('SOFTWARE_FACTORY_WRITER') or None)

    def folder(self, project, ticket):
        return self.state / Path(project).name / ticket.lower()


def git(project, *command):
    done = subprocess.run(['git', '-C', str(project), *command], text=True, capture_output=True)
    if done.returncode:
        raise Trouble(f'git {" ".join(command[:3])}: {done.stderr.strip()[-400:]}')
    return done.stdout


def open_job(home, project, ticket):
    """The job of a ticket: as its run keeps it, or a new one from the project's base branch."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,60}', ticket):
        raise Trouble(f'{ticket!r} is not the id of a ticket')
    project, ticket = Path(git(project, 'rev-parse', '--show-toplevel').strip()), ticket.upper()
    kept = home.folder(project, ticket) / 'job.json'
    return Job.load(kept) if kept.exists() else new_job(home, project, ticket)


def new_job(home, project, ticket):
    # A project says in its own factory.json which branch its tickets start from; the checkout's copy only names it.
    here = project / FILE
    if not here.is_file():
        raise Trouble(f'{project} has no {FILE}')
    base = Settings.read(here.read_text()).base
    known = git(project, 'for-each-ref', '--format=%(refname)', f'refs/remotes/origin/{base}', f'refs/heads/{base}').split()
    if not known:
        raise Trouble(f'{project} has no branch {base}')
    start = git(project, 'rev-parse', next((ref for ref in known if 'remotes' in ref), known[0])).strip()
    settings = Settings.read(git(project, 'show', f'{start}:{FILE}'))
    notes = [path for path in git(project, 'ls-tree', '-r', '--name-only', start, '--', settings.tickets).splitlines()
             if re.fullmatch(rf'{re.escape(ticket)}(-.*)?\.md', Path(path).name, re.I)]
    if len(notes) != 1:
        raise Trouble(f'{base} has {len(notes) or "no"} notes for {ticket} in {settings.tickets}')
    heading = re.search(r'^#\s+(.+)$', git(project, 'show', f'{start}:{notes[0]}'), re.M)
    title = re.sub(rf'^{re.escape(ticket)}\W*', '', heading[1].strip(), flags=re.I) if heading else ''
    work = home.copies / project.name / ticket.lower()
    return Job(ticket, title or ticket, notes[0], start, f'factory/{ticket.lower()}', str(project), str(work), settings)
