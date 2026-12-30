"""What a project tells the factory in its factory.json, and what follows from it for one ticket.

Both are read from the commit a ticket starts from and kept with the run, so a ticket cannot change the checks it is
held to, and a later change of the project does not reach a run that is under way."""
from dataclasses import asdict, dataclass, field, fields
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess

from .record import Trouble, alone

FILE = 'factory.json'
STARTS = ('Ready', 'In Progress')  # The status of a note in its frontmatter, if it has one.
NO_HOOKS = ('-c', 'core.hooksPath=/dev/null')  # The project's hooks would run with the factory's logins.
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
    merge: str = 'squash'       # how a pull request is merged, if the owner allows that: squash, merge or rebase
    protected: list = field(default_factory=lambda: ['guards/', '.githooks/', '.github/'])
    not_mutated: list = field(default_factory=list)
    shared: list = field(default_factory=lambda: ['CHANGELOG.md', 'docs/DEVELOPMENT-LOG.md'])  # every ticket adds lines there
    mutated: str = ''           # a pattern of the files that the tool for planted bugs can read; empty for all
    proof_table: str = ''
    index: str = ''
    overview: str = ''
    min_score: int = 80         # per cent of the planted bugs that the fast tests must notice
    workspace: str = ''         # what agents have to know about working in this project
    seats: dict = field(default_factory=dict)
    readers: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)

    def __post_init__(self):
        self.docs, self.tickets = f'{self.docs.rstrip("/")}/', f'{self.tickets.rstrip("/")}/'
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
        faults += ['merge has to be squash, merge or rebase'] if given.get('merge', 'squash') not in ('squash', 'merge', 'rebase') else []
        if faults:
            raise Trouble(f'{FILE}: ' + '; '.join(faults))
        settings = cls(**given)
        unknown = {seat for group in settings.readers.values() for seat in group.values()} - set(settings.seats)
        if unknown:
            raise Trouble(f'{FILE}: readers name seats that do not exist: {sorted(unknown)}')
        for name in READERS:
            models = {settings.seats[seat]['model'] for seat in settings.readers[name].values()}
            if len(models) < (2 if name in ('design', 'code') else 1):
                raise Trouble(f'{FILE}: readers.{name} needs {"two different models" if name in ("design", "code") else "a reader"}')
        shared = settings.readers['before'].keys() & {*settings.readers['code'], *settings.readers['last']}
        if shared:  # They read together, each in a conversation of its own.
            raise Trouble(f'{FILE}: readers.before needs names of its own, not {sorted(shared)}')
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
        new = path.with_suffix('.new')
        new.write_text(json.dumps(asdict(self), indent=1, ensure_ascii=False))
        os.replace(new, path)

    @classmethod
    def load(cls, path):
        """As it was kept, without what this version of the factory does not know any more: an update goes on with every run."""
        def known(kind, saved):
            return {name: value for name, value in saved.items() if name in {f.name for f in fields(kind)}}
        saved = json.loads(path.read_text())
        return cls(**{**known(cls, saved), 'settings': Settings(**known(Settings, saved['settings']))})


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

    def runs(self):
        """Every run of this machine: its folder, and which ticket of which project it is. It has a title once it is ready."""
        for owner in sorted(self.state.glob('*/*/project')):
            folder, title = owner.parent, ''
            with contextlib.suppress(OSError, ValueError, KeyError):
                title = json.loads((folder / 'job.json').read_text())['title']
            yield folder, {'project': owner.read_text(), 'ticket': folder.name.upper(), 'title': title}


def git(project, *command):
    done = subprocess.run(['git', *NO_HOOKS, '-C', str(project), *command], text=True, capture_output=True,
                          env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if done.returncode:
        raise Trouble(f'git {" ".join(command[:3])}: {done.stderr.strip()[-400:]}')
    return done.stdout


def newest(project):
    """The commit that a ticket would start from now, its branch, and the text of its factory.json, if it has one."""
    base = None  # The checkout only names it. What else is wrong in its file may be corrected on GitHub already.
    with contextlib.suppress(OSError, ValueError, AttributeError):
        base = json.loads((project / FILE).read_text()).get('base', 'main')
    if not isinstance(base, str):
        head = subprocess.run(['git', '-C', str(project), 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD'],
                              text=True, capture_output=True).stdout.strip()
        base = head.removeprefix('origin/') or 'main'
    if 'origin' in git(project, 'remote').split():
        with alone(project):  # Two at once would lock each other out.
            git(project, 'fetch', '-q', 'origin', f'+refs/heads/{base}:refs/remotes/origin/{base}')
    known = git(project, 'for-each-ref', '--format=%(refname)', f'refs/remotes/origin/{base}', f'refs/heads/{base}').split()
    if not known:
        raise Trouble(f'{project} has no branch {base}')
    start = git(project, 'rev-parse', next((ref for ref in known if 'remotes' in ref), known[0])).strip()
    held = git(project, 'ls-tree', '--name-only', start, '--', FILE).strip()
    return start, base, git(project, 'show', f'{start}:{FILE}') if held else None


def omp_models(folder=None):
    """The models that a project's next ticket uses through OMP, or without a project or a factory.json the factory's own."""
    text = newest(Path(folder))[2] if folder else None
    seats = Settings.read(text).seats if text else SEATS
    return sorted({seat['model'] for seat in seats.values() if seat['harness'] == 'omp'})


def open_job(home, project, ticket, start=True, claim=True):
    """The job of a ticket: as its run keeps it, or a new one from the project's base branch. Without claim nothing is kept."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,60}', ticket):
        raise Trouble(f'{ticket!r} is not the id of a ticket')
    project, ticket = Path(git(project, 'rev-parse', '--show-toplevel').strip()), ticket.upper()
    kept = home.folder(project, ticket) / 'job.json'
    owner = kept.with_name('project')  # Whose run this is, also before it has kept its settings: a permission is for one.
    if owner.exists() and owner.read_text() != str(project):
        raise Trouble(f'{ticket} has a run already in another folder with the same name, {owner.read_text()}')
    if kept.exists():
        job = Job.load(kept)
        return job
    if not start:
        raise Trouble(f'{ticket} has no run in {project.name}; factory run {ticket} starts one')
    job = new_job(home, project, ticket)
    if claim:
        owner.parent.mkdir(parents=True, exist_ok=True)
        owner.write_text(str(project))
    return job


def new_job(home, project, ticket):
    if not re.fullmatch(r'[\w./+@:-]+', str(project)):
        raise Trouble(f'{str(project)!r} has a character that shell commands would take apart; move the project')
    start, base, text = newest(project)
    if not text:
        raise Trouble(f'{base} of {project} has no {FILE}')
    settings = Settings.read(text)
    notes = [path for path in git(project, 'ls-tree', '-r', '--name-only', start, '--', settings.tickets).splitlines()
             if re.fullmatch(rf'{re.escape(ticket)}(-.*)?\.md', Path(path).name, re.I)]
    if len(notes) != 1:
        raise Trouble(f'{base} has {len(notes) or "no"} notes for {ticket} in {settings.tickets}')
    note = git(project, 'show', f'{start}:{notes[0]}')
    head = re.match(r'---\n(.*?)\n---\n', note, re.S)
    status = head and re.search(r'^status:[ \t]*[\'"]?([A-Za-z ]+?)[\'"]?[ \t]*$', head[1], re.M)
    if status and status[1] not in STARTS:
        raise Trouble(f'{ticket} is {status[1]} on {base}; a ticket is built when it is {" or ".join(STARTS)}')
    heading = re.search(r'^(?:#\s+|Title:\s*)(\S.*)$', note, re.M)
    title = re.sub(rf'^{re.escape(ticket)}\W*', '', heading[1].strip(), flags=re.I) if heading else ''
    work = home.copies / project.name / ticket.lower()
    return Job(ticket, title or ticket, notes[0], start, f'factory/{ticket.lower()}', str(project), str(work), settings)
