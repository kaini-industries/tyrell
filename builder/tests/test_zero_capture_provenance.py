"""Capture provenance, failure retention and deliberate lock selection without a VM."""
from contextlib import contextmanager, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('capture_provenance_host', REPO / 'builder/zero-lock.py')
Q = importlib.util.module_from_spec(spec);spec.loader.exec_module(Q)


class CaptureProvenanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        root_patch = patch.object(Q, 'ROOT', self.root);root_patch.start();self.addCleanup(root_patch.stop)
        self.profile = json.loads((REPO / 'image/profiles/tyrell-zero.json').read_text())
        for name in (*Q.CAPTURE_PRODUCERS, *self.profile['lock_paths'].values(),
                     *(row['path'] for row in self.profile['contracts'].values()),
                     *(row['path'] for row in self.profile['vendor_inputs'].values()), 'locks/tyrell-zero-greetd.json'):
            self.put(name, '{}\n')
        self.seed = self.root / 'seed';self.put('seed/apt-lock.json', (self.root / self.profile['lock_paths']['seed_apt']).read_text())
        self.profile['pins']['seed_apt_lock_sha256'] = Q.sha(self.seed / 'apt-lock.json')
        self.put('image/profiles/tyrell-zero.json', json.dumps(self.profile))
        self.integration = self.root / 'native'
        self.status = self.put('dist/tyrell-status/0.1.0/status.deb', 'status fixture bytes')
        self.power = self.put('power/power.deb', 'power fixture bytes')
        self.greetd = self.put('greetd.deb', 'greetd fixture bytes')
        self.put('dist/tyrell-status/0.1.0/provenance.json', '{}\n');self.put('power/manifest.json', '{}\n')
        session = self.put('native/tyrell-zero-session_0.3.2-1_arm64.deb', 'session fixture bytes')
        store = self.put('native/tyrell-zero-store_0.1.1-1_arm64.deb', 'store fixture bytes')
        self.custom = [self.status, self.power, session, store]
        for name in ('source-manifest.json', 'pre-image-qualification.json', 'session-build-manifest.json',
                     'store-build-manifest.json', 'store-lifecycle.json', 'session-tests.txt', 'store-tests.txt'):
            self.put('native/' + name, '{}\n')
        self.put('native/manifest.json', json.dumps(dict(status='passed', packages={path.name: Q.sha(path) for path in self.custom[2:]})))
        self.args = SimpleNamespace(integration_artifacts=self.integration, status_deb=self.status, power_deb=self.power,
            greetd_deb=self.greetd, seed_repository=self.seed, repository_output=self.root / 'candidate',
            retained_root='/var/tmp/retained/stage2/rootfs', guest_seed_repository='/var/tmp/seed-repository', write_locks=False)
        self.held = False;self.released = False;self.failure = None;self.tamper_after = False;self.drift = False
        self.initial_state = 'Running';self.calls = []
        self.api = dict(shared_lock=self.lock, instance_state=lambda: (self.initial_state, 1), up=lambda: None,
                        assert_guest_idle=lambda: None, guest=self.guest, lima=self.lima)
        for target, value in [('verify_custom_inputs', lambda *args: self.custom), ('apps_lock', lambda *args: {'fixture': 'apps'}),
                              ('export', self.export)]:
            mock = patch.object(Q, target, side_effect=value);mock.start();self.addCleanup(mock.stop)
        mock = patch.object(Q.runpy, 'run_path', side_effect=self.load);mock.start();self.addCleanup(mock.stop)

    def put(self, name, data):
        path = self.root / name;path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data);return path

    @contextmanager
    def lock(self):
        self.assertFalse(self.held);self.held = True
        try:yield
        finally:
            self.assertTrue(list((self.root / 'artifacts/tyrell-zero-locks').glob('*/capture-execution.json')))
            self.held = False;self.released = True

    def load(self, name):
        if name == str(self.root / 'scripts/builder'):return self.api
        if name == str(self.root / 'image/profiles.py'):return {'load_profile': lambda **kwargs: self.profile}
        if name == str(self.root / 'image/zero-lock.py'):return {'capture': self.capture, 'validate_inputs': self.validate}
        raise AssertionError(name)

    def guest(self, *args, **kwargs):
        self.assertTrue(self.held);self.calls.append(args)
        if args[:5] == ('sudo', '-n', 'python3', '-I', '-c') and args[5] == Q.GUEST_CAPTURE_INPUTS:
            job, phase, encoded = args[6:]
            inputs = json.loads(encoded)
            rows = {name: dict(sha256=row['sha256'], bytes=row['bytes'], uid=0, gid=0, mode=0o444, nlink=1)
                    for name, row in inputs.items()}
            if self.tamper_after and phase == 'after-actions':next(iter(rows.values()))['mode'] = 0o644
            return SimpleNamespace(stdout=json.dumps(dict(schema=1, kind='zero-runtime-capture-input-verification',
                guest_job=job, phase=phase, inputs=rows, platform=dict(system='Linux', machine='aarch64'))))
        if args[:4] == ('sudo', '-n', 'unshare', '--mount'):
            self.assertEqual(args[8:10], ('python3', '-I'))
            if args[11] == self.failure:raise subprocess.CalledProcessError(17, args)
        if args[:5] == ('sudo', '-n', 'python3', '-I', '-c'):return SimpleNamespace(stdout='/var/tmp/authentication-fixture\n')
        return SimpleNamespace(stdout='')

    def lima(self, *args, **kwargs):
        self.assertTrue(self.held);self.calls.append(args)

    def export(self, api, job, output, names):
        self.assertTrue(self.held)
        for name in names:(output / name).write_text('' if name == 'dpkg-audit.txt' else '{}\n')

    def capture(self, *args):
        self.assertTrue(self.held)
        self.args.repository_output.mkdir();(self.args.repository_output / 'apt-lock.json').write_text('{"fixture":"apt"}\n')
        if self.drift:(self.root / 'builder/zero-lock-guest.py').write_text('changed producer\n')

    def validate(self, root):
        self.assertTrue(self.held);self.calls.append(('validate',))

    def run_capture(self):
        with redirect_stdout(io.StringIO()):Q.qualify(self.args)

    def witness(self):
        paths = list((self.root / 'artifacts/tyrell-zero-locks').glob('*/capture-execution.json'))
        self.assertEqual(len(paths), 1)
        return json.loads(paths[0].read_text()), paths[0].parent

    def test_success_binds_actual_producers_transfers_reports_and_historical_build(self):
        original = {name: (self.root / 'locks' / name).read_bytes() for name in Q.RUNTIME_LOCKS}
        self.run_capture();value, output = self.witness()
        self.assertEqual(value['status'], 'passed');self.assertTrue(value['inputs_unchanged']);self.assertTrue(self.released)
        self.assertEqual(value['inputs_start'], Q.capture_input_manifest(self.args));self.assertEqual(value['inputs_end'], value['inputs_start'])
        self.assertNotIn('locks/tyrell-zero-build-inputs.json', value['inputs_start'])
        self.assertEqual(value['build_lock_input_start'], value['build_lock_input_end'])
        self.assertTrue(set(Q.CAPTURE_PRODUCERS).issubset(value['inputs_start']))
        self.assertEqual(len(value['guest_inputs']), 11);self.assertEqual(value['actions_completed'], list(Q.CAPTURE_ACTIONS))
        self.assertTrue(value['guest_inputs_verified_before_actions']);self.assertTrue(value['guest_inputs_unchanged_after_actions'])
        self.assertEqual(set(value['generated_locks']), set(Q.RUNTIME_LOCKS))
        self.assertEqual(value['artifacts']['dpkg-audit.txt']['bytes'], 0)
        self.assertEqual(value['artifacts'], Q.capture_output_manifest(output))
        for name, data in original.items():self.assertEqual((self.root / 'locks' / name).read_bytes(), data)

    def test_after_action_transfer_change_fails_and_keeps_before_evidence(self):
        self.tamper_after = True
        with self.assertRaisesRegex(ValueError, 'transferred input differs'):self.run_capture()
        value, output = self.witness();self.assertEqual(value['status'], 'failed')
        self.assertTrue(value['guest_inputs_verified_before_actions']);self.assertFalse(value['guest_inputs_unchanged_after_actions'])
        self.assertTrue((output / 'guest-inputs-before.json').exists());self.assertFalse(self.args.repository_output.exists())

    def test_failed_action_records_only_completed_calls_and_restores_initially_stopped_builder(self):
        self.failure = 'install-custom';self.initial_state = 'Stopped'
        with self.assertRaises(subprocess.CalledProcessError):self.run_capture()
        value, _ = self.witness();self.assertEqual(value['actions_completed'], list(Q.CAPTURE_ACTIONS[:3]))
        self.assertEqual(value['status'], 'failed');self.assertFalse(value['guest_inputs_unchanged_after_actions'])
        self.assertIn(('stop', 'tyrell-build'), self.calls)

    def test_producer_drift_at_completion_fails_with_exact_start_end(self):
        self.drift = True
        with self.assertRaisesRegex(ValueError, 'inputs changed'):self.run_capture()
        value, _ = self.witness();self.assertEqual(value['status'], 'failed');self.assertFalse(value['inputs_unchanged'])
        self.assertNotEqual(value['inputs_start']['builder/zero-lock-guest.py'], value['inputs_end']['builder/zero-lock-guest.py'])

    def test_explicit_runtime_selection_is_preserved_but_never_fresh_qualification(self):
        self.args.write_locks = True;self.run_capture();value, _ = self.witness()
        self.assertEqual(value['status'], 'completed-with-explicit-lock-selection');self.assertTrue(value['write_locks_requested'])
        self.assertFalse(value['inputs_unchanged']);self.assertIn(('validate',), self.calls)
        for name, row in value['generated_locks'].items():self.assertEqual(Q.sha(self.root / 'locks' / name), row['sha256'])

    def test_explicit_selection_cannot_hide_producer_drift(self):
        original = (self.root / 'locks/tyrell-zero-apt.json').read_bytes();self.args.write_locks = True;self.drift = True
        with self.assertRaisesRegex(ValueError, 'before explicit'):self.run_capture()
        value, _ = self.witness();self.assertEqual(value['status'], 'failed')
        self.assertEqual((self.root / 'locks/tyrell-zero-apt.json').read_bytes(), original)

    def test_preflight_failure_keeps_failed_fresh_witness_without_guest_actions(self):
        (self.root / 'native/source-manifest.json').unlink()
        with self.assertRaises(FileNotFoundError):self.run_capture()
        value, _ = self.witness();self.assertEqual(value['status'], 'failed');self.assertFalse(value['guest_inputs_verified_before_actions'])
        self.assertEqual(self.calls, []);self.assertFalse(self.released)

    def test_inventory_rejects_symlink_credentials_and_oversized_inputs(self):
        original = self.root / 'builder/zero-lock-guest.py';original.unlink();original.symlink_to(self.root / 'builder/zero-lock.py')
        with self.assertRaisesRegex(ValueError, 'Canonical'):Q.capture_input_manifest(self.args)
        secret = self.put('.env.fixture', 'credential fixture')
        with self.assertRaisesRegex(ValueError, 'Canonical'):Q.capture_identity(secret)
        with patch.object(Q, 'CAPTURE_INPUT_LIMIT', 2):
            with self.assertRaisesRegex(ValueError, 'Bounded'):Q.capture_identity(self.status)

    def test_transfer_names_are_unique_and_match_manifest(self):
        self.assertEqual(len(Q.capture_transfer_files(self.args, self.profile)), 11)
        self.args.power_deb = self.status
        with self.assertRaisesRegex(ValueError, 'collide'):Q.capture_transfer_files(self.args, self.profile)


class GuestSealingTests(unittest.TestCase):
    """Run the actual bootstrap on temporary files, simulating only root/ARM64."""
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.job = Path(temporary.name).resolve();self.job.chmod(0o700)
        (self.job / 'custom-debs').mkdir(mode=0o700)
        self.source = self.job / 'zero-lock-guest.py';self.source.write_bytes(b'authenticated producer\n')
        package = self.job / 'custom-debs/package.deb';package.write_bytes(b'package fixture\n')
        self.expected = {str(path.relative_to(self.job)): dict(sha256=Q.sha(path), bytes=path.stat().st_size)
                         for path in (self.source, package)}

    def execute(self, phase='before-actions'):
        actual_fstat = os.fstat;actual_match = re.fullmatch
        def root_stat(fd):
            info = actual_fstat(fd)
            return SimpleNamespace(st_uid=0, st_gid=0, **{name:getattr(info, name) for name in
                ('st_mode', 'st_nlink', 'st_size', 'st_dev', 'st_ino')})
        def fixture_match(pattern, value, *args):
            if pattern == r'/var/tmp/tyrell-zero-lock-[0-9TZ]+-[a-f0-9]{8}':return value == str(self.job)
            return actual_match(pattern, value, *args)
        # Ownership calls are simulated; writes and atomic replacements use
        # real, unprivileged temporary file descriptors on the host.
        with patch.object(os, 'geteuid', return_value=0), patch.object(os, 'fchown'), \
             patch.object(os, 'fstat', side_effect=root_stat), patch.object(re, 'fullmatch', side_effect=fixture_match), \
             patch.object(os, 'uname', return_value=SimpleNamespace(machine='aarch64', sysname='Linux')), \
             patch.object(sys, 'platform', 'linux'), \
             patch.object(sys, 'argv', ['bootstrap', str(self.job), phase, json.dumps(self.expected)]), \
             redirect_stdout(io.StringIO()) as output:
            exec(compile(Q.GUEST_CAPTURE_INPUTS, '<capture guest verifier>', 'exec'), {})
        return json.loads(output.getvalue())

    def test_atomic_seal_breaks_preexisting_writable_file_descriptor_then_rechecks(self):
        fd = os.open(self.source, os.O_RDWR);self.addCleanup(os.close, fd)
        before_inode = self.source.stat().st_ino
        receipt = self.execute()
        self.assertNotEqual(before_inode, self.source.stat().st_ino)
        os.write(fd, b'UNBOUND PREEXISTING FD')
        self.assertEqual(Q.sha(self.source), self.expected['zero-lock-guest.py']['sha256'])
        self.assertEqual(receipt['inputs'], self.execute('after-actions')['inputs'])

    def test_unbound_python_module_or_custom_package_is_rejected_before_copy(self):
        for name in ('json.py', 'custom-debs/unbound.deb'):
            with self.subTest(name=name):
                extra = self.job / name;extra.write_bytes(b'unbound bytes')
                try:
                    with self.assertRaisesRegex(RuntimeError, 'unexpected .* input'):self.execute()
                finally:extra.unlink()

    def test_after_action_byte_drift_is_rejected(self):
        self.execute();self.source.chmod(0o644);self.source.write_bytes(b'changed producer bytes\n');self.source.chmod(0o444)
        with self.assertRaisesRegex(RuntimeError, 'size differs|checksum differs'):self.execute('after-actions')


if __name__ == '__main__':unittest.main()
