import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / 'tyrell-zero-development-diagnostics'
loader = importlib.machinery.SourceFileLoader('tyrell_development_diagnostics', str(SOURCE))
spec = importlib.util.spec_from_loader(loader.name, loader)
api = importlib.util.module_from_spec(spec)
loader.exec_module(api)
BOOT = '01234567-89ab-cdef-0123-456789abcdef'


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def put(self, name, data):
        path = self.root / name.lstrip('/')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def private_log_parent(self):
        # pathlib's parents=True applies mode only to the final directory.
        # Create each trusted fixture ancestor explicitly, regardless of the
        # caller's umask; never repair an existing unsafe ancestor with chmod.
        for parent in (self.root / 'var', self.root / 'var/log'):
            parent.mkdir(mode=0o700, exist_ok=True)
        return self.root / 'var/log'

    def store(self):
        parent = self.private_log_parent()
        return api.Storage(parent / 'tyrell-zero-development', uid=os.getuid(), boundary=self.root)

    def name(self, index, kind='snapshot', boot=None):
        return '%s-%s-20261201T0000%02d000000Z-%08x.%s' % (
            kind, boot or BOOT.replace('-', ''), index, index,
            'json' if kind == 'snapshot' else 'tar.gz')

    def test_snapshot_fixture_does_not_query_host_and_records_missing_data(self):
        self.put('/proc/sys/kernel/random/boot_id', BOOT + '\n')
        self.put('/etc/tyrell-image.json', b'x' * 300000)
        self.put('/.env', 'password=do-not-read')
        with patch.object(api, 'clock', return_value=46.0):
            value = api.snapshot(root=self.root, runner=lambda *a, **k: self.fail('host command queried'))
        self.assertTrue(value['single_boot'])
        self.assertEqual(value['files']['/etc/tyrell-image.json']['status'], 'ok')
        self.assertEqual(value['files']['/run/tyrell-zero/boot-state.json']['status'], 'missing')
        self.assertTrue(all(row['status'] == 'fixture-root-not-collected' for row in value['commands'].values()))
        self.assertNotIn('do-not-read', json.dumps(value))

    def test_read_refuses_symlinks_and_oversized_inputs(self):
        target = self.put('/secret', 'secret-value')
        self.put('/etc/placeholder', '')
        (self.root / 'etc/tyrell-image.json').symlink_to(target)
        self.assertEqual(api.read_file(self.root, '/etc/tyrell-image.json')['status'], 'unavailable')
        self.put('/etc/large', '0123456789')
        self.assertEqual(api.read_file(self.root, '/etc/large', 4)['status'], 'oversized')

    def test_owner_shell_exposes_disabled_login_without_account_or_password_data(self):
        self.put('/etc/passwd', 'root:private-root:0:0:private-name:/root:/bin/bash\n'
                 'private-owner:private-token:1000:1000:private-gecos:/private-home:/usr/sbin/nologin\n')
        value = api.owner_shell(self.root)
        self.assertEqual(value, {'status': 'ok', 'uid': 1000, 'shell': '/usr/sbin/nologin',
                                 'matches_project_shell': False, 'login_disabled': True})
        self.assertNotIn('private', json.dumps(value))
        self.put('/etc/passwd', 'owner:x:1000:1000::/home/owner:/bin/bash\n')
        self.assertTrue(api.owner_shell(self.root)['matches_project_shell'])
        self.assertFalse(api.owner_shell(self.root)['login_disabled'])
        self.put('/etc/passwd', 'owner:x:1000:1000::/home/owner:/private-shell\n')
        self.assertEqual(api.owner_shell(self.root)['shell'], 'other')
        self.assertIsNone(api.owner_shell(self.root)['login_disabled'])

    def test_owner_shell_missing_ambiguous_invalid_or_unreadable_stays_explicit(self):
        self.assertEqual(api.owner_shell(self.root)['status'], 'missing')
        self.put('/etc/passwd', 'owner:x:1000:1000::/home/owner:/bin/bash\n'
                 'other:x:1000:1000::/home/other:/bin/bash\n')
        self.assertEqual(api.owner_shell(self.root)['status'], 'ambiguous')
        self.put('/etc/passwd', 'owner:x:1000\n')
        self.assertEqual(api.owner_shell(self.root)['status'], 'invalid-owner-entry')
        (self.root / 'etc/passwd').unlink()
        (self.root / 'etc/passwd').symlink_to('/etc/passwd')
        self.assertEqual(api.owner_shell(self.root)['status'], 'unavailable')

    def test_display_scan_records_only_display_fds_or_known_processes(self):
        self.put('/proc/100/status', 'Name:\tfb_load\nState:\tS\nUid:\t0 0 0 0\nGid:\t0 0 0 0\nGroups:\t0\nSecret:\tpassword\n')
        self.put('/proc/100/cmdline', 'password=do-not-read')
        (self.root / 'proc/100/exe').symlink_to('/usr/sbin/fb_load')
        (self.root / 'proc/100/fd').mkdir()
        (self.root / 'proc/100/fd/3').symlink_to('/dev/dri/card1')
        (self.root / 'proc/100/fd/4').symlink_to('/etc/shadow')
        self.put('/proc/101/status', 'Name:\tunrelated\n')
        (self.root / 'proc/101/exe').symlink_to('/usr/bin/unrelated')
        (self.root / 'proc/101/fd').mkdir()
        (self.root / 'proc/101/fd/3').symlink_to('/home/pi/.ssh/id_ed25519')
        value = api.display_owners(self.root)
        self.assertEqual(len(value['processes']), 1)
        self.assertEqual(value['processes'][0]['display_fds'], [{'fd': '3', 'device': '/dev/dri/card1'}])
        serialized = json.dumps(value)
        for private in ('shadow', 'password', 'id_ed25519', 'unrelated'):
            self.assertNotIn(private, serialized)

    def test_command_output_is_capped(self):
        value = api.run_command([sys.executable, '-c', 'import os;os.write(1,b"x"*1000000)'], seconds=2, limit=4096)
        self.assertEqual(value['status'], 'truncated')
        self.assertEqual(value['bytes'], 4096)

    def test_deadline_kills_descendant_group(self):
        marker = self.root / 'descendant-survived'
        child = 'import pathlib,time;time.sleep(0.5);pathlib.Path(%r).write_text("survived");time.sleep(30)' % str(marker)
        parent = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",%r]);print("ready",flush=True);time.sleep(30)' % child
        began = time.monotonic()
        value = api.run_command([sys.executable, '-c', parent], seconds=0.15, limit=4096)
        self.assertEqual(value['status'], 'deadline')
        self.assertLess(time.monotonic() - began, 2)
        time.sleep(0.6)
        self.assertFalse(marker.exists())

    def test_incomplete_worker_returns_explicit_missing_collection(self):
        with patch.object(api, 'run_command', return_value={'status': 'deadline', 'exit_code': -9, 'elapsed_seconds': 12.1, 'bytes': 20}), \
             patch.object(api, 'read_file', return_value={'status': 'ok', 'text': BOOT + '\n'}):
            value = api.bounded_snapshot()
        self.assertTrue(value['collection_incomplete'])
        self.assertEqual(value['worker']['status'], 'deadline')
        self.assertIn('/proc/sys/kernel/random/boot_id', value['files'])

    def test_storage_refuses_symlink_hardlink_and_unexpected_files(self):
        store = self.store()
        try:
            target = self.put('/source', 'private')
            name = self.name(1)
            (store.root / name).symlink_to(target)
            with store.transaction():
                with self.assertRaises(RuntimeError):store.inventory()
            (store.root / name).unlink()
            os.link(target, store.root / name)
            with store.transaction():
                with self.assertRaises(RuntimeError):store.inventory()
            (store.root / name).unlink()
            (store.root / 'unrelated.txt').write_text('keep')
            with store.transaction():
                with self.assertRaises(RuntimeError):store.reserve(10, 'snapshot')
            self.assertTrue((store.root / 'unrelated.txt').exists())
        finally:
            store.close()

    def test_storage_refuses_directory_symlink(self):
        parent = self.private_log_parent()
        actual = self.root / 'actual'
        actual.mkdir(mode=0o700)
        (parent / 'tyrell-zero-development').symlink_to(actual, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            api.Storage(parent / 'tyrell-zero-development', uid=os.getuid(), boundary=self.root)

    def test_retention_is_bounded_and_orders_by_timestamp(self):
        store = self.store()
        try:
            with store.transaction():
                for index in range(22):
                    # Reverse boot IDs ensure filename lexical order is not chronology.
                    name = self.name(index, boot=('%032x' % (30 - index)))
                    with store.atomic_file(name) as stream:stream.write(b'{}\n')
                store.reserve(1, 'snapshot')
                rows = store.inventory()
            self.assertLessEqual(len(rows), api.MAX_SNAPSHOTS - 1)
            self.assertTrue(all(int(name.split('-')[2][13:15]) >= 7 for name, _ in rows))
        finally:
            store.close()

    def test_bundle_has_only_own_snapshots_and_bound_hashes(self):
        store = self.store()
        try:
            with store.transaction():
                for index in range(3):
                    with store.atomic_file(self.name(index)) as stream:
                        stream.write(json.dumps({'schema': 1, 'kind': 'tyrell-zero-development-snapshot', 'n': index}).encode())
            self.put('/outside-password-file', 'never-archive')
            name = api.make_bundle(store, BOOT)
            self.assertEqual((store.root / name).stat().st_mode & 0o777, 0o600)
            with tarfile.open(store.root / name) as archive:
                members = archive.getmembers()
                self.assertEqual(len(members), 4)
                self.assertTrue(all(member.isfile() and member.uid == 0 and member.mode == 0o600 for member in members))
                manifest = json.load(archive.extractfile('manifest.json'))
                for row in manifest['members']:
                    data = archive.extractfile(row['name']).read()
                    self.assertEqual(row['sha256'], hashlib.sha256(data).hexdigest())
            self.assertLessEqual((store.root / name).stat().st_size, api.BUNDLE_BYTES)
        finally:
            store.close()

    def test_atomic_publication_and_interrupted_output_cleanup(self):
        store = self.store()
        try:
            name = self.name(1)
            with store.transaction():
                with store.atomic_file(name) as stream:
                    stream.write(b'complete JSON bytes')
                    self.assertFalse((store.root / name).exists())
                self.assertEqual((store.root / name).read_bytes(), b'complete JSON bytes')
                with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                    with store.atomic_file(self.name(2)) as stream:
                        stream.write(b'partial')
                        raise RuntimeError('interrupted')
                self.assertFalse((store.root / self.name(2)).exists())
            abandoned = store.root / ('.partial-' + 'f' * 32)
            abandoned.write_bytes(b'killed before publication')
            abandoned.chmod(0o600)
            with store.transaction():
                self.assertFalse(abandoned.exists())
                self.assertEqual([row[0] for row in store.inventory()], [name])
        finally:
            store.close()

    def test_concurrent_publishers_require_bounded_exclusive_lock(self):
        first = self.store()
        second = self.store()
        try:
            began = time.monotonic()
            with first.transaction():
                with self.assertRaisesRegex(RuntimeError, 'busy'):
                    with second.transaction(seconds=0.04):
                        self.fail('concurrent publisher acquired lock')
            self.assertLess(time.monotonic() - began, 0.5)
            with second.transaction():
                with second.atomic_file(self.name(3)) as stream:stream.write(b'{}')
                self.assertEqual(len(second.inventory()), 1)
        finally:
            first.close(); second.close()

    def test_bundle_rejects_non_snapshot_json(self):
        store = self.store()
        try:
            with store.transaction():
                with store.atomic_file(self.name(1)) as stream:stream.write(b'{"unrelated":true}')
            with self.assertRaisesRegex(RuntimeError, 'invalid retained'):
                api.make_bundle(store, BOOT)
            self.assertFalse(any(name.startswith('support-') for name in os.listdir(store.root)))
        finally:
            store.close()

    def test_fixed_queries_have_no_unsupported_legend_or_mutations(self):
        calls = []
        def runner(argv, **limits):
            calls.append(argv)
            return {'status': 'collected', 'exit_code': 0, 'bytes': 0, 'text': ''}
        with patch.object(api, 'read_file', return_value={'status': 'missing'}), \
             patch.object(api, 'display_owners', return_value={'status': 'ok', 'processes': []}), \
             patch.object(api, 'clock', return_value=46):
            api.snapshot(runner=runner)
        self.assertEqual(len(calls), 5)
        self.assertFalse(any('--no-legend' in row for row in calls))
        self.assertTrue(all('stop' not in row and 'start' not in row and 'restart' not in row for row in calls))
        self.assertEqual(calls[0][4], 'show')

    def test_wrong_suffix_is_not_an_accepted_log_name(self):
        self.assertFalse(api.valid_name(self.name(1).replace('.json', '.tar.gz')))
        self.assertFalse(api.valid_name(self.name(1, 'support').replace('.tar.gz', '.json')))


if __name__ == '__main__':
    unittest.main()
