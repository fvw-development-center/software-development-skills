"""What Claude Code asks once in a new home, answered by the factory in a container of its own (ADR-042)."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import time

from .record import Trouble

PATIENCE = 30  # seconds for another Claude Code that writes its configuration


@contextmanager
def _alone(config):
    """Claude Code's own lock on its configuration: a folder beside it. It is never taken from its holder. The start of a
    container removes one that an earlier start left."""
    lock, until = config.with_name(f'{config.name}.lock'), time.monotonic() + PATIENCE
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() > until:
                raise Trouble(f'{lock} has been there for {PATIENCE} seconds. If no Claude Code changes its configuration now, '
                              'remove it') from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.rmdir()


def trust(*folders):
    """Record that its first screens were seen, and that these folders are trusted, as Claude Code documents doing by hand
    (https://code.claude.com/docs/en/permissions). Everything else in its configuration stays."""
    config = Path.home() / '.claude.json'
    with _alone(config):
        try:
            kept = json.loads(config.read_text()) if config.exists() else {}
            known = [kept.setdefault('projects', {}).setdefault(str(folder), {}) for folder in folders]
            if kept.get('hasCompletedOnboarding') is True and all(one.get('hasTrustDialogAccepted') is True for one in known):
                return
            kept['hasCompletedOnboarding'] = True
            for one in known:
                one['hasTrustDialogAccepted'] = True
        except (AttributeError, TypeError, ValueError):
            raise Trouble(f'{config} cannot be read, so Claude Code does not open') from None
        with tempfile.NamedTemporaryFile('w', dir=config.parent, prefix=f'{config.name}.', delete=False) as new:
            try:
                json.dump(kept, new, indent=2)
                new.flush()
                os.replace(new.name, config)
            except BaseException:
                os.unlink(new.name)
                raise
