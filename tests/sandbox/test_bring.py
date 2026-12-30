"""Bringing a local project into a factory without changing it here (src/sandbox/sandboxlib/project.py, ADR-047)."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from support import ROOT
from support.sandbox_docker import SandboxFixture
from support.unfinished import Project, git

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import project as bringing
from sandboxlib.host import Refused



def bytes_of(*folders):
    """Every file and link below these folders, with what tells whether somebody wrote to it."""
    return {path: (path.lstat().st_mode, path.lstat().st_mtime_ns, os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None)
            for folder in folders for path in [folder, *folder.rglob('*')]}


class BringTest(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.factories(one=dict(agents=[]))
        self.project = Project(self.base / 'local/shop')
        self.root = self.project.root
        self.place = self.inside('one', 'work/shop')

    def bring(self, *options, **kwargs):
        """Bring it, and check that every byte of this side is as it was."""
        before = bytes_of(self.root.parent)
        said = self.sandbox('bring', 'one', self.root, *options, **kwargs)
        self.assertEqual(bytes_of(self.root.parent), before)
        self.assertEqual([path.name for path in self.inside('one', 'work').glob('.bring-*')], [])
        return said

    def test_everything_committed_travels_and_the_rest_is_named(self):
        self.project.write('.gitignore', '/.sdlc/\nnode_modules/\n.env\n')
        self.project.commit('Ignore')
        tree = self.project.worktree('side', 'feature/side')
        side = self.project.commit('Side', self.project.write('side.txt', 'x', tree).parent)
        git(self.root, 'tag', '-m', 'One', 'v1')
        git(self.root, 'notes', 'add', '-m', 'A note')
        self.project.write('packages/api/.env', 'SECRET=never-shown')
        self.project.write('.env', '', tree)
        self.project.write('.env', 'SECRET=never-shown')
        self.project.write('node_modules/x/index.js', '')
        self.project.write('draft.txt', 'uncommitted-text')
        self.project.write('other.txt', '', tree)
        git(self.root, 'config', 'filter.trace.clean', f'touch {self.base}/ran; cat')
        git(self.root, 'config', 'core.fsmonitor', f'touch {self.base}/ran')
        (self.root / '.gitattributes').write_text('* filter=trace\n')
        said = self.bring()
        self.assertFalse((self.base / 'ran').exists())
        for named in (f'in {self.root}: .env, packages/api/.env, node_modules/', f'ignored files and folders in {tree}: .env', 'refs/notes/commits', 'draft.txt', 'other.txt', 'feature/side (', 'local configuration of Git'):
            self.assertIn(named, said)
        for hidden in ('never-shown', 'uncommitted-text'):
            self.assertNotIn(hidden, said)
        self.assertEqual(git(self.place, 'rev-parse', 'feature/side'), side)
        self.assertEqual((git(self.place, 'cat-file', '-t', 'v1'), git(self.place, 'symbolic-ref', '--short', 'HEAD')), ('tag', 'main'))
        self.assertEqual([name for name in ('.env', 'node_modules', 'draft.txt', '.software-factory') if (self.place / name).exists()], [])
        self.assertIn('has no origin', said)
        self.sandbox('bring', 'one', self.root, fails='already exists')

    def test_what_only_this_checkout_ignores_is_ignored_there_too(self):
        (self.root / '.git/info/exclude').write_text('private-notes')
        self.bring()
        self.assertEqual((self.place / '.git/info/exclude').read_text().split()[-1], 'private-notes')

    def test_a_project_without_settings_for_the_factory_is_told(self):
        self.assertIn('it has no factory.json on main', self.bring())
        self.empty('one')
        self.project.write('factory.json', '{}')
        self.project.commit('Settings')
        self.assertNotIn('factory.json', self.bring())

    def test_its_orchestrator_opens_and_a_failure_of_that_does_not_undo_it(self):
        mine = '0000000a-0000-4000-8000-00000000000a'
        self.inside('one', 'factory-id').write_text(mine)
        self.assertIn('Its orchestrator was not opened', self.bring())  # The stand-in does not know the command.
        self.empty('one')
        for original, said in ((mine, True), ('another', False)):
            self.inside('one', 'factory-id').write_text(original)
            self.factories(one={'goes on': 'SHOP-T-001 goes on'})
            with self.subTest(original):
                self.assertEqual('SHOP-T-001 goes on' in self.bring(), said)
            self.empty('one')

    def test_what_cannot_be_copied_whole_is_refused_before_anything(self):
        for change, undo, reason in (
                (('config', 'extensions.partialClone', 'origin'), ('config', '--unset', 'extensions.partialClone'), 'partial clone'),
                (('checkout', '-q', '--detach'), ('checkout', '-q', 'main'), 'no branch with a commit')):
            git(self.root, *change)
            with self.subTest(reason=reason):
                self.bring(fails=reason)
            git(self.root, *undo)
        self.project.commit('Two', self.project.write('two', '').parent)
        shallow = self.base / 'shallow'
        subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{self.root}', shallow], check=True, capture_output=True)
        self.sandbox('bring', 'one', shallow, fails='shallow')
        subprocess.run(['git', 'clone', '-q', '--bare', self.root, self.base / 'bare'], check=True, capture_output=True)
        for path, reason in ((self.base / 'bare', 'not the checkout'), (self.base, 'not the checkout'), (self.root / 'obsidian-vault', "project's own folder")):
            self.sandbox('bring', 'one', path, fails=reason)
        self.sandbox('bring', 'none', self.root, fails='docker container failed')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])

    def test_a_change_while_it_is_copied_publishes_nothing(self):
        # Somebody works in the project between the reading of it and its publication.
        self.script('inside/mkdir', f'#!/bin/sh\ngit -C {self.root} branch late 2>/dev/null\nexec {shutil.which("mkdir")} "$@"\n')
        self.sandbox('bring', 'one', self.root, fails='changed while it was brought')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])
        self.sandbox('bring', 'one', self.root)
        self.assertEqual(git(self.place, 'rev-parse', 'late'), git(self.root, 'rev-parse', 'late'))

    def test_a_folder_that_appears_meanwhile_is_never_replaced(self):
        self.script('inside/sync', f'#!/bin/sh\nmkdir {self.place}; echo mine > {self.place}/file\n')
        self.bring(fails='docker exec')
        self.assertEqual([path.name for path in self.place.iterdir()], ['file'])

    def test_an_interruption_leaves_nothing_and_a_repeat_starts_clean(self):
        self.interrupt('mkdir')
        self.bring(fails='interrupted')
        self.assertEqual(list(self.inside('one', 'work').iterdir()), [])
        (self.base / 'inside/mkdir').unlink()
        self.bring()

    def interrupt(self, step):
        """End the command on this side while the factory runs a step, which goes on there."""
        self.script(f'inside/{step}', f'#!/bin/sh\npkill -TERM -f "factory-sandbox bring one {self.root}"\nexec {shutil.which(step)} "$@"\n')

    def test_a_second_command_waits_for_nobody_and_disturbs_nothing(self):
        said = self.base / 'second'
        self.script('inside/sync', f'#!/bin/sh\n{sys.executable} {ROOT}/src/sandbox/factory-sandbox bring one {self.root} 2> {said}\n'
                                  f'exec {shutil.which("sync")} "$@"\n')
        self.bring()
        self.assertIn('another project is being brought', said.read_text())

    def test_the_publication_happens_whole_or_not_at_all(self):
        self.interrupt('sync')
        self.bring()
        self.assertTrue((self.place / '.gitignore').exists())

    def test_the_remote_is_asked_from_the_factory(self):
        remote = self.base / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', remote], check=True)
        git(self.root, 'push', '-q', remote, 'main')
        git(self.root, 'branch', 'private')
        git(self.root, 'checkout', '-q', 'private')
        git(self.root, 'tag', 'private')  # The same short name as the branch.
        self.project.commit('Private', self.project.write('private.txt', '').parent)
        git(self.root, 'remote', 'add', 'origin', 'https://name:secret@example.test/acme/shop.git?token=secret')
        (self.inside('one', 'home') / '.gitconfig').write_text(f'[url "file://{remote}"]\n\tinsteadOf = https://example.test/acme/shop.git\n')
        said = self.bring()
        self.assertNotIn('secret', said)
        self.assertIn('origin is https://example.test/acme/shop.git, whose default branch is main', said)
        self.assertIn('origin lacks 1 commits of private', said)
        self.assertEqual(git(self.place, 'config', 'remote.origin.url'), 'https://example.test/acme/shop.git')
        self.assertEqual(git(self.place, 'symbolic-ref', 'refs/remotes/origin/HEAD'), 'refs/remotes/origin/main')
        self.empty('one')
        remote.rename(self.base / 'gone')
        self.assertIn('could not read it', self.bring())
        self.assertTrue((self.place / 'private.txt').exists())

    def test_an_origin_never_keeps_what_may_be_a_secret(self):
        for address, kept in (('https://github.com/a/b.git', 'https://github.com/a/b.git'), ('https://x:y@github.com/a/b?t=1#z', 'https://github.com/a/b'),
                              ('git@github.com:a/b.git', 'https://github.com/a/b.git'), ('ssh://git@github.com/a/b.git', 'https://github.com/a/b.git'),
                              ('ssh://git@github.com:22/a/b', 'https://github.com/a/b'), ('git@gitlab.com:a/b.git', None), ('/srv/git/b', None),
                              ('http://github.com/a/b', None), ('ssh://git@github.com.example/a/b', None), ('https://host.test:8443/b', 'https://host.test:8443/b')):
            with self.subTest(address=address):
                self.assertEqual(bringing._origin(address), kept)

    def test_the_owner_is_told_before_a_factory_is_made(self):
        git(self.root, 'checkout', '-q', '--detach')
        self.sandbox('create', 'two', '--project', self.root, fails='no branch with a commit')
        self.assertFalse((self.base / 'calls').exists())

    def test_a_factory_is_made_for_the_project_as_it_was_seen(self):
        program = runpy.run_path(str(ROOT / 'src/sandbox/factory-sandbox'))
        made = []

        def create(*args):
            made.append(args)
            if len(made) == 2:
                self.project.commit('Meanwhile', self.project.write('late', '').parent)
            if len(made) == 3:
                git(self.root, 'checkout', '-q', 'other')
            return 'one runs'
        program['create_for'].__globals__['create'] = create
        with patch.dict(os.environ, self.environment), contextlib.redirect_stdout(io.StringIO()) as said:
            program['create_for']('one', str(self.root), 'image', '8g', '4')
            self.assertTrue((self.place / '.gitignore').exists())
            self.empty('one')
            git(self.root, 'branch', 'other')
            for _ in ('a commit', 'another branch'):
                with self.assertRaisesRegex(program['Refused'], 'changed while it was brought.*one runs.*factory-sandbox bring one'):
                    program['create_for']('one', str(self.root), 'image', '8g', '4')
        self.assertIn('one runs', said.getvalue())
        self.assertEqual(made[0], ('one', 'image', '8g', '4'))
        self.assertFalse(self.place.exists())


if __name__ == '__main__':
    unittest.main()
