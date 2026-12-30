"""The texts that agents get: prompts/*.md with the names of this ticket filled in."""
from pathlib import Path
import re

from .settings import Settings

FOLDER = Path(__file__).resolve().parent / 'prompts'
# What agents, programs or the owner said. It is filled in last and left as it is, whatever it holds.
GIVEN = ('FACTS', 'SAID', 'FINDINGS', 'PROBLEM', 'SETTLED', 'EARLIER', 'MINE', 'LATEST')


class Prompts:
    def __init__(self, job, run_folder):
        c = job.settings
        workspace = (f'It is a copy of the repository made for this ticket, on its own branch {job.branch}, with no remote. '
                     f'It starts at the newest commit that {c.base} had when the ticket was started, so where the project says which branch to start from, '
                     f'that is done. Commit on this branch. {c.workspace}')
        self.values = {
            'TICKET': job.ticket, 'TICKET_FILE': job.file, 'DOCS': c.docs, 'PROOF_TABLE': c.proof_table, 'INDEX': c.index,
            'OVERVIEW': c.overview, 'PROTECTED': ', '.join(c.protected), 'MIN_SCORE': str(c.min_score),
            'EXAMPLE_TEST': c.proof_example, 'PRODUCT': ', '.join(c.product), 'WORKSPACE': workspace.strip(),
            'RUN': str(run_folder), 'WEIGHT': self.text('weight.md'), 'OWNER': self.text('owner.md'),
            'WORKFLOW': self.text('workflow.md')}

    @staticmethod
    def text(name):
        return (FOLDER / name).read_text().strip()

    @classmethod
    def plain(cls, name, **values):
        """A text that belongs to no ticket."""
        values = {'WORKFLOW': cls.text('workflow.md'), 'INTAKE': cls.text('intake.md'), 'MIN_SCORE': str(Settings.min_score), **values}
        text = cls.text(name)
        for _ in range(2):  # The workflow and the intake hold names themselves.
            text = re.sub(r'\{\{([A-Z_]+)\}\}', lambda found: values[found[1]], text)
        return text

    def fill(self, name, **more):
        text, values = self.text(name), {**self.values, **more}
        for _ in range(2):  # A text that is filled in may hold a name itself.
            for key in [key for key in values if key not in GIVEN]:
                text = text.replace('{{' + key + '}}', values[key])
        return re.sub(r'\{\{([A-Z_]+)\}\}', lambda found: values.get(found[1], found[0]), text)
