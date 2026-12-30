"""What Claude Code asks once in a new home, in a configuration that Claude Code writes too (ADR-042)."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from factory import trust
from factory.record import Trouble


class TrustTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, HOME=str(self.home)))
        self.config, self.lock = self.home / '.claude.json', self.home / '.claude.json.lock'

    def test_it_waits_for_another_writer_and_keeps_what_that_wrote(self):
        self.lock.mkdir()

        def other(_):
            self.config.write_text(json.dumps({'theme': 'dark', 'projects': {'/b': {'hasTrustDialogAccepted': False}}}))
            self.lock.rmdir()
        with mock.patch.object(trust.time, 'sleep', other):
            trust.trust(Path('/a'))
        self.assertEqual(json.loads(self.config.read_text()), {
            'theme': 'dark', 'hasCompletedOnboarding': True,
            'projects': {'/a': {'hasTrustDialogAccepted': True}, '/b': {'hasTrustDialogAccepted': False}}})
        self.assertFalse(self.lock.exists())

    def test_a_lock_that_stays_and_a_configuration_that_cannot_be_read_are_named_and_left(self):
        self.lock.mkdir()
        with mock.patch.object(trust, 'PATIENCE', -1), self.assertRaisesRegex(Trouble, 'json.lock has been there'):
            trust.trust(Path('/a'))
        self.assertTrue(self.lock.is_dir())
        self.lock.rmdir()
        for broken in ('{', '[]', '{"projects": []}'):
            self.config.write_text(broken)
            with self.subTest(broken=broken), self.assertRaisesRegex(Trouble, 'cannot be read'):
                trust.trust(Path('/a'))
            self.assertEqual(self.config.read_text(), broken)

    def test_a_write_that_fails_leaves_nothing_behind(self):
        with mock.patch.object(trust.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
            trust.trust(Path('/a'))
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
