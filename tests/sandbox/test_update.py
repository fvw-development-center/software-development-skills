"""A stopped factory gets a new container from this checkout's image (src/sandbox/factory-sandbox, ADR-056)."""
import json
import unittest

from support.sandbox_life import FactoryLife


class UpdateTest(FactoryLife):
    def test_an_update_changes_the_container_and_nothing_else(self):
        self.sandbox('create', 'one', '--memory', '12g', '--cpus', '6')
        self.sandbox('update', 'one', fails='one runs. Once its work has ended')
        self.sandbox('stop', 'one')
        before = self.docker()
        with (self.root / 'src/sandbox/factory').open('a') as program:
            program.write('# changed\n')
        self.assertIn('one runs', self.sandbox('update', 'one'))
        after = self.docker()
        self.assertEqual((after['volume'], after['network']), (before['volume'], before['network']))
        self.assertEqual(list(after['container']), ['one'])
        old, new = before['container']['one'], after['container']['one']
        self.assertNotEqual(old['image'], new['image'])
        for kept in ('label', 'labels', 'port', 'env', 'network'):
            self.assertEqual(old[kept], new[kept])
        self.assertEqual((new['memory'], new['cpus']), ('12000000000', '6.0'))
        self.assertEqual(json.loads((self.library / 'log.json').read_text())[-1], ['resume', 'one'])

    def test_an_update_that_fails_leaves_the_earlier_container(self):
        self.sandbox('create', 'one')
        self.sandbox('stop', 'one')
        before = self.docker()['container']
        for changes, reason in ((dict(ready=False), 'one did not start'), (dict(fails=['run']), 'docker run')):
            with self.subTest(changes):
                self.docker(**changes)
                self.sandbox('update', 'one', fails=reason)
                self.docker(ready=True, fails=[])
                self.assertEqual(self.docker()['container'], before)
        tag = before['one']['image']
        self.docker(images={**self.docker()['images'], 'project:1': self.docker()['images'][tag]})
        self.sandbox('update', 'one', '--image', 'project:1')
        self.sandbox('stop', 'one')
        self.sandbox('update', 'one', fails='give the project with --project')
        self.assertEqual(self.docker()['container']['one']['image'], 'project:1')

    def test_an_update_that_was_killed_is_put_right_by_the_next_command(self):
        self.sandbox('create', 'one')
        self.sandbox('stop', 'one')
        old = self.docker()['container']['one']
        self.docker(container={'one-before-update': old})  # Between the two containers.
        self.sandbox('start', 'one')
        self.assertEqual(self.docker()['container'].keys(), {'one'})

    def test_a_factory_that_is_called_like_an_earlier_container_stays_as_it_is(self):
        self.sandbox('create', 'one-before-update')
        self.sandbox('start', 'one', fails='one')
        self.sandbox('create', 'one')
        self.sandbox('stop', 'one')
        before = self.docker()['container']
        self.docker(fails=['rename'])  # As Docker does with a name that is taken.
        self.sandbox('update', 'one', fails='docker rename')
        self.docker(fails=[])
        self.assertEqual(self.docker()['container'], before)

    def test_after_a_killed_update_only_a_new_container_that_is_ready_stays(self):
        self.sandbox('create', 'one')
        good, starts = self.docker()['container']['one'], ['factory-start: ready id']
        for new, stays in ((dict(running=True, starts=starts), 'new'), (dict(running=False, starts=['no luck']), 'old'),
                           (dict(running=False, starts=starts), 'old')):
            with self.subTest(new):
                self.docker(container={'one': {**good, **new, 'id': 'new'},
                                       'one-before-update': {**good, 'id': 'old', 'running': False}})
                self.sandbox('start', 'one')
                (name, left), = self.docker()['container'].items()
                self.assertEqual((name, left['id'], left['running']), ('one', stays, True))


if __name__ == '__main__':
    unittest.main()
