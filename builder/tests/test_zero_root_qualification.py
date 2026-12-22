"""Qualifier input and execution-witness boundaries without a VM or root image."""
from contextlib import nullcontext, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('test_zero_root_qualifier', REPO / 'builder/zero-lock.py')
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)
INPUTS = runpy.run_path(str(REPO / 'image/zero_inputs.py'))


class QualificationWitnessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.profile = json.loads((REPO / 'image/profiles/tyrell-zero.json').read_text())
        self.root_patch = patch.object(Q, 'ROOT', self.root)
        self.root_patch.start();self.addCleanup(self.root_patch.stop)
        for name in Q.qualification_files(self.profile):
            self.put(name, '{}\n')
        self.put('image/profiles/tyrell-zero.json', json.dumps(self.profile))
        self.put('locks/tyrell-zero-apps.json', json.dumps({'qualification': {'input_path': 'native/qualification.json'}}))
        self.put('native/qualification.json', '{}\n')
        self.vendor = self.root / 'vendor'
        for name in ('debian.sources', 'raspi.sources'):
            self.put('vendor/stage0/00-configure-apt/files/' + name, 'Suites: RELEASE\n')
        self.capture = '20261201T000000000000Z-abc12345'
        (self.root / 'artifacts/tyrell-zero-locks' / self.capture).mkdir(parents=True)
        self.calls = []
        self.failure = None
        self.preexisting = False
        self.tamper_inputs = None
        self.initial_state = 'Running'
        self.api = {'shared_lock': nullcontext, 'instance_state': lambda: (self.initial_state, 4294967296),
                    'up': lambda: self.calls.append('up'), 'assert_guest_idle': lambda: None,
                    'lima': lambda *args, **kwargs: self.calls.append(('lima', args)), 'guest': self.guest}
        self.runpy_patch = patch.object(Q.runpy, 'run_path', side_effect=self.api_for)
        self.runpy_patch.start();self.addCleanup(self.runpy_patch.stop)
        self.git_patch = patch.object(Q.subprocess, 'check_output', return_value=self.profile['pins']['pi_gen_commit'] + '\n')
        self.git_patch.start();self.addCleanup(self.git_patch.stop)
        self.export_patch = patch.object(Q, 'export', side_effect=self.export)
        self.export_patch.start();self.addCleanup(self.export_patch.stop)
        self.receipt_patch = patch.object(Q, 'export_activation_receipt', return_value={
            'path': 'activation-receipt.json', 'sha256': 'a' * 64, 'bytes': 10})
        self.receipt_patch.start();self.addCleanup(self.receipt_patch.stop)

    def put(self, name, text):
        path = self.root / name;path.parent.mkdir(parents=True, exist_ok=True);path.write_text(text)
        return path

    def api_for(self, path):
        if path == str(self.root / 'scripts/builder'):return self.api
        if path == str(self.root / 'image/zero-lock.py'):return {'validate_inputs': lambda root: None}
        raise AssertionError('Unexpected helper loading: ' + path)

    def guest(self, *args, **kwargs):
        self.calls.append(args)
        if args[:5] == ('sudo', '-n', 'python3', '-I', '-c') and args[5] == Q.GUEST_QUALIFIER_INPUTS:
            job, phase, raw = args[6:];selected = json.loads(raw)
            def sealed(item):return dict(sha256=item['sha256'], bytes=item['bytes'], uid=0, gid=0, mode=0o444, nlink=1)
            value = dict(schema=1, kind='zero-root-qualification-input-verification', guest_job=job, phase=phase,
                         archive=sealed(selected['archive']), members={name:sealed(item) for name,item in selected['members'].items()},
                         platform=dict(system='Linux', machine='aarch64'))
            if self.tamper_inputs == phase:next(iter(value['members'].values()))['sha256'] = '0' * 64
            return SimpleNamespace(stdout=json.dumps(value))
        if args[:5] == ('sudo', '-n', 'python3', '-I', '-c') and args[5].startswith('import json,os,pathlib'):
            return SimpleNamespace(stdout=json.dumps(self.preexisting) + '\n')
        phase = None
        if any(str(arg).endswith('/image/zero_activation.py') for arg in args):
            phase = 'prepare' if '--prepare-runtime' in args else 'activate'
        elif any(str(arg).endswith('/image/verify-zero.py') for arg in args):phase = 'verify'
        if phase is not None and phase == self.failure:raise subprocess.CalledProcessError(19, list(args))
        return SimpleNamespace(stdout='')

    def export(self, api, guest_job, output, names):
        (output / 'image-verification.json').write_text(json.dumps({'status': 'failed' if self.failure else 'passed'}))

    def run_qualifier(self, action='qualify-root'):
        metadata = self.root / 'old-metadata.json'
        if action == 'verify-root':
            value = Q.canonical_metadata();value['job_id'] = 'preserved-old-activation-job'
            metadata.write_text(json.dumps(value))
        args = SimpleNamespace(action=action, guest_root='/var/tmp/tyrell-zero-lock-' + self.capture + '/rootfs',
                               vendor_source=self.vendor, metadata=metadata)
        with redirect_stdout(io.StringIO()):Q.qualify_root(args)

    def witness(self):
        paths = list((self.root / 'artifacts/tyrell-zero-root-qualification').glob('*/qualification-execution.json'))
        self.assertEqual(len(paths), 1)
        return json.loads(paths[0].read_text()), paths[0].parent

    def test_fresh_completion_records_actual_calls_and_exact_input_archive(self):
        self.run_qualifier()
        value, output = self.witness()
        self.assertEqual(value['status'], 'passed')
        self.assertEqual(value['action'], 'qualify-root')
        self.assertIs(value['activation_receipt_existed_before'], False)
        self.assertTrue(value['prepare_runtime_completed']);self.assertTrue(value['activation_completed'])
        self.assertEqual(value['verifier_exit_code'], 0)
        self.assertEqual(value['capture_artifacts'], 'artifacts/tyrell-zero-locks/' + self.capture)
        self.assertEqual(value['input_archive_sha256'], Q.sha(output / 'input.tar'))
        self.assertEqual(value['metadata_sha256'], Q.sha(output / 'image-metadata.json'))
        self.assertTrue(value['qualifier_inputs_verified_before_actions']);self.assertTrue(value['qualifier_inputs_unchanged_after_actions'])
        self.assertEqual(value['qualifier_inputs_before']['path'], 'qualifier-inputs-before.json')
        self.assertEqual(value['qualifier_inputs_after']['path'], 'qualifier-inputs-after.json')
        self.assertFalse(any(call[:2] == ('tar', '-xf') for call in self.calls if isinstance(call, tuple)))
        import tarfile
        with tarfile.open(output / 'input.tar') as archive:
            self.assertEqual(set(archive.getnames()), set(Q.qualification_files(self.profile)) | {
                'image-metadata.json', 'pre-image-qualification.json', 'debian.sources', 'raspi.sources'})

    def test_prepare_failure_does_not_claim_activation(self):
        self.failure = 'prepare';self.preexisting = True
        with self.assertRaises(subprocess.CalledProcessError):self.run_qualifier()
        value, _ = self.witness()
        self.assertEqual(value['status'], 'failed')
        self.assertIs(value['activation_receipt_existed_before'], True)
        self.assertFalse(value['prepare_runtime_completed']);self.assertFalse(value['activation_completed'])
        self.assertIsNone(value['verifier_exit_code'])

    def test_activation_failure_records_only_completed_runtime_preparation(self):
        self.failure = 'activate'
        with self.assertRaises(subprocess.CalledProcessError):self.run_qualifier()
        value, _ = self.witness()
        self.assertTrue(value['prepare_runtime_completed']);self.assertFalse(value['activation_completed'])
        self.assertEqual(value['status'], 'failed');self.assertIsNone(value['verifier_exit_code'])

    def test_verifier_failure_is_retained_with_real_exit(self):
        self.failure = 'verify'
        with self.assertRaises(subprocess.CalledProcessError):self.run_qualifier()
        value, _ = self.witness()
        self.assertTrue(value['prepare_runtime_completed']);self.assertTrue(value['activation_completed'])
        self.assertEqual(value['status'], 'failed');self.assertEqual(value['verifier_exit_code'], 19)

    def test_verify_only_keeps_old_metadata_and_never_claims_fresh_activation(self):
        self.preexisting = True;self.initial_state = 'Stopped'
        self.run_qualifier('verify-root')
        value, output = self.witness()
        self.assertEqual(value['status'], 'passed');self.assertEqual(value['action'], 'verify-root')
        self.assertFalse(value['prepare_runtime_completed']);self.assertFalse(value['activation_completed'])
        self.assertEqual(json.loads((output / 'image-metadata.json').read_text())['job_id'], 'preserved-old-activation-job')
        self.assertIn(('lima', ('stop', 'tyrell-build')), self.calls)

    def test_qualification_file_list_has_unique_closed_splash_input(self):
        names = Q.qualification_files(self.profile)
        self.assertEqual(len(names), len(set(names)))
        self.assertIn('image/contracts/tyrell-zero-splash.json', names)
        self.assertTrue(all(not name.startswith('/') and '..' not in Path(name).parts and '.env' not in name for name in names))

    def test_before_action_member_mismatch_prevents_any_activation(self):
        self.tamper_inputs = 'before-actions'
        with self.assertRaisesRegex(ValueError, 'archive/member bytes differ'):self.run_qualifier()
        value, _ = self.witness();self.assertEqual(value['status'], 'failed')
        self.assertFalse(value['qualifier_inputs_verified_before_actions']);self.assertFalse(value['activation_completed'])

    def test_after_action_member_mismatch_preserves_actual_activation_but_fails_qualification(self):
        self.tamper_inputs = 'after-actions'
        with self.assertRaisesRegex(ValueError, 'archive/member bytes differ'):self.run_qualifier()
        value, _ = self.witness();self.assertEqual(value['status'], 'failed')
        self.assertTrue(value['qualifier_inputs_verified_before_actions']);self.assertTrue(value['activation_completed'])
        self.assertFalse(value['qualifier_inputs_unchanged_after_actions'])


class CandidateQualificationTests(unittest.TestCase):
    setUp, put, export, witness = (getattr(QualificationWitnessTests, name)
                                  for name in ('setUp', 'put', 'export', 'witness'))

    def api_for(self, path):
        if path == str(self.root / 'image/zero_inputs.py'):return INPUTS
        if path == str(self.root / 'image/zero-lock.py'):
            return {'validate_inputs': lambda root, **kwargs: self.calls.append(('validate', kwargs))}
        return QualificationWitnessTests.api_for(self, path)

    def guest(self, *args, **kwargs):
        value = QualificationWitnessTests.guest(self, *args, **kwargs)
        if (getattr(self, 'mutate_after_activation', False)
                and any(str(arg).endswith('/image/zero_activation.py') for arg in args)
                and '--prepare-runtime' not in args):
            self.context.path('apt').write_text('{"changed":true}\n')
        return value

    def candidate(self):
        refs = {}
        for role, name in INPUTS['LOCKS'].items():
            source = self.root / 'locks' / name
            data = source.read_bytes() if source.exists() else b'{}\n'
            if role == 'apt':data = b'{"candidate": "apt"}\n'
            path = self.put('candidate/' + name, data.decode())
            refs[name] = dict(path=str(path.relative_to(self.root)), sha256=Q.sha(path), bytes=path.stat().st_size)
        path = self.put('candidate/context.json', json.dumps(dict(schema=1,
            kind='tyrell-zero-candidate-input-context', profile='tyrell-zero',
            purpose='pre-image-native-cohort-qualification', inputs=refs)))
        self.context = INPUTS['load_inputs'](self.root, path)
        return path

    def run_candidate(self):
        path = self.candidate()
        args = SimpleNamespace(action='qualify-root', guest_root='/var/tmp/tyrell-zero-lock-' + self.capture + '/rootfs',
                               vendor_source=self.vendor, candidate_context=path)
        with redirect_stdout(io.StringIO()):Q.qualify_root(args)

    def test_candidate_qualifier_uses_bound_runtime_members_and_separate_invocation_history(self):
        original = (self.root / 'locks/tyrell-zero-apt.json').read_bytes()
        self.run_candidate()
        value, output = self.witness()
        self.assertEqual(value['status'], 'passed');self.assertTrue(value['candidate_inputs_unchanged'])
        self.assertEqual(value['candidate_input_context'], dict(descriptor=self.context.descriptor_reference,
                                                               inputs=self.context.references()))
        metadata = json.loads((output / 'image-metadata.json').read_text())
        self.assertTrue(metadata['pre_image_candidate'])
        self.assertNotIn('input_context', metadata)
        self.assertNotIn('tyrell-zero-session-source.json', metadata['locks_sha256'])
        self.assertNotIn('tyrell-zero-build-inputs.json', metadata['locks_sha256'])
        with tarfile.open(output / 'input.tar') as archive:
            self.assertEqual(archive.extractfile('locks/tyrell-zero-apt.json').read(), self.context.read_bytes('apt'))
        self.assertEqual((self.root / 'locks/tyrell-zero-apt.json').read_bytes(), original)
        self.assertTrue(any(call[0] == 'validate' and 'candidate_context' in call[1]
                            for call in self.calls if isinstance(call, tuple)))

    def test_candidate_change_after_real_action_cannot_claim_completed_candidate_inputs(self):
        self.mutate_after_activation = True
        with self.assertRaisesRegex(ValueError, 'differ from descriptor'):self.run_candidate()
        value, _ = self.witness()
        self.assertEqual(value['status'], 'failed');self.assertTrue(value['activation_completed'])
        self.assertFalse(value['candidate_inputs_unchanged'])


class ReceiptExportTests(unittest.TestCase):
    def test_bounded_receipt_export_preserves_exact_bytes_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            data = b'{ "schema": 1 }\n'
            api = {'guest': lambda *args, **kwargs: SimpleNamespace(stdout=data)}
            value = Q.export_activation_receipt(api, '/var/tmp/fixture/rootfs', root)
            self.assertEqual((root / value['path']).read_bytes(), data)
            self.assertEqual(value['sha256'], Q.sha(root / value['path']))
            with self.assertRaises(FileExistsError):Q.export_activation_receipt(api, '/var/tmp/fixture/rootfs', root)
        with tempfile.TemporaryDirectory() as name:
            api = {'guest': lambda *args, **kwargs: SimpleNamespace(stdout=b'x' * (16 * 1024**2 + 1))}
            with self.assertRaisesRegex(ValueError, 'exceeds limit'):
                Q.export_activation_receipt(api, '/var/tmp/fixture/rootfs', Path(name))


class QualifierSealingTests(unittest.TestCase):
    """Exercise the real archive handoff over temporary, unprivileged files."""
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve();self.job = self.base / 'job';self.job.mkdir(mode=0o700)
        self.archive = self.job / 'input.tar'
        self.pack([('image/code.py', b'print("authenticated fixture")\n'), ('image-metadata.json', b'{}\n')])
        self.selected = Q.qualification_archive_manifest(self.archive)

    def pack(self, rows):
        with tarfile.open(self.archive, 'w') as archive:
            for name, data in rows:
                member = tarfile.TarInfo(name);member.size = len(data);archive.addfile(member, io.BytesIO(data))

    def execute(self, phase='before-actions'):
        actual_fstat = os.fstat;actual_match = re.fullmatch
        def root_stat(fd):
            info = actual_fstat(fd)
            fields = {name:getattr(info, name) for name in dir(info) if name.startswith('st_')}
            fields.update(st_uid=0, st_gid=0);return SimpleNamespace(**fields)
        def fixture_match(pattern, value, *args):
            if pattern == r'/var/tmp/tyrell-zero-root-qualification-[0-9TZ]+-[a-f0-9]{8}':return value == str(self.job)
            return actual_match(pattern, value, *args)
        with patch.object(os, 'geteuid', return_value=0), patch.object(os, 'fchown'), \
             patch.object(os, 'fstat', side_effect=root_stat), patch.object(re, 'fullmatch', side_effect=fixture_match), \
             patch.object(os, 'uname', return_value=SimpleNamespace(machine='aarch64', sysname='Linux')), \
             patch.object(sys, 'platform', 'linux'), \
             patch.object(sys, 'argv', ['bootstrap', str(self.job), phase, json.dumps(self.selected)]), \
             redirect_stdout(io.StringIO()) as output:
            exec(compile(Q.GUEST_QUALIFIER_INPUTS, '<qualifier guest verifier>', 'exec'), {})
        return json.loads(output.getvalue())

    def test_fresh_private_job_archive_and_exact_members_ignore_preexisting_writable_fd(self):
        inode = self.job.stat().st_ino
        fd = os.open(self.archive, os.O_RDWR);self.addCleanup(os.close, fd)
        first = self.execute();self.assertNotEqual(self.job.stat().st_ino, inode)
        os.write(fd, b'UNBOUND PREEXISTING FD')
        self.assertEqual(Q.sha(self.archive), self.selected['archive']['sha256'])
        self.assertEqual(set(first['members']), set(self.selected['members']))
        self.assertEqual((self.job / 'image/code.py').read_bytes(), b'print("authenticated fixture")\n')
        second = self.execute('after-actions')
        self.assertEqual(first['archive'], second['archive']);self.assertEqual(first['members'], second['members'])

    def test_unbound_upload_module_is_rejected(self):
        (self.job / 'json.py').write_bytes(b'unbound module')
        with self.assertRaisesRegex(RuntimeError, 'unexpected qualifier upload'):self.execute()
        self.assertFalse((self.job / 'image').exists())

    def test_changed_uploaded_archive_is_rejected_before_extraction(self):
        self.pack([('image/code.py', b'changed fixture\n')])
        with self.assertRaisesRegex(RuntimeError, 'checksum differs'):self.execute()
        self.assertFalse((self.job / 'image').exists())

    def test_changed_extracted_member_is_rejected_after_actions(self):
        self.execute();member = self.job / 'image/code.py';member.chmod(0o644)
        member.write_bytes(b'x' * self.selected['members']['image/code.py']['bytes']);member.chmod(0o444)
        with self.assertRaisesRegex(RuntimeError, 'checksum differs'):self.execute('after-actions')

    def test_host_archive_selection_rejects_duplicates_links_and_unsafe_paths(self):
        for kind in ('duplicate', 'link', 'escape'):
            with self.subTest(kind=kind):
                with tarfile.open(self.archive, 'w') as archive:
                    member = tarfile.TarInfo('../escape' if kind == 'escape' else 'image/code.py')
                    if kind == 'link':member.type = tarfile.SYMTYPE;member.linkname = '/etc/passwd'
                    archive.addfile(member)
                    if kind == 'duplicate':archive.addfile(member)
                with self.assertRaisesRegex(ValueError, 'Unexpected qualifier archive'):Q.qualification_archive_manifest(self.archive)

    def test_guest_rejects_authenticated_archive_with_extra_duplicate_link_or_escape_member(self):
        for kind in ('extra', 'duplicate', 'link', 'escape'):
            with self.subTest(kind=kind):
                with tarfile.open(self.archive, 'w') as archive:
                    for name, data in [('image/code.py', b'print("authenticated fixture")\n'), ('image-metadata.json', b'{}\n')]:
                        member = tarfile.TarInfo(name);member.size = len(data);archive.addfile(member, io.BytesIO(data))
                    member = tarfile.TarInfo({'extra':'json.py', 'duplicate':'image/code.py',
                                             'link':'image/code.py', 'escape':'../escape'}[kind])
                    if kind == 'link':member.type = tarfile.SYMTYPE;member.linkname = '/etc/passwd'
                    archive.addfile(member)
                # Even an authenticated raw archive cannot execute a member
                # outside the independently selected exact regular inventory.
                self.selected['archive'] = dict(sha256=Q.sha(self.archive), bytes=self.archive.stat().st_size)
                with self.assertRaisesRegex(RuntimeError, 'unexpected qualifier archive member'):self.execute()
                self.assertFalse((self.job / 'image').exists())


if __name__ == '__main__':unittest.main()
