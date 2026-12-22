import hashlib
import io
import contextlib
import json
from pathlib import Path
import runpy
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
TESTS = runpy.run_path(str(ROOT / 'builder/zero-tooling-tests.py'))
PREPARE = runpy.run_path(str(ROOT / 'builder/zero-tooling-prepare.py'))
INPUTS = runpy.run_path(str(ROOT / 'image/zero_inputs.py'))
SMOKE = runpy.run_path(str(ROOT / 'builder/zero-pipeline-smoke.py'))


class ToolingSourceBoundaryTests(unittest.TestCase):
    def select(self, root, names):
        with patch('subprocess.check_output', return_value=b'\0'.join(name.encode() for name in names)):
            return TESTS['source_files'](root)

    def test_git_visible_private_files_are_rejected_before_transfer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('.env', 'device-results/private.txt', '.aws/credentials', 'build/private.txt'):
                path = root / name;path.parent.mkdir(parents=True, exist_ok=True);path.write_text('private')
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.select(root, [name])

    def test_source_identity_includes_bytes_but_skips_example_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'sample.py').write_bytes(b'actual source')
            (root / '.env.example').write_text('example only')
            self.assertEqual(self.select(root, ['sample.py', '.env.example', 'deleted.py']),
                             {'sample.py':hashlib.sha256(b'actual source').hexdigest()})

    def test_broken_source_symlink_cannot_disappear_from_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'sample.py').symlink_to('missing')
            with self.assertRaisesRegex(ValueError, 'Nonregular'):
                self.select(root, ['sample.py'])


class ToolingReportBoundaryTests(unittest.TestCase):
    def archive(self, directory, names, kind=tarfile.REGTYPE):
        path = directory / 'reports.tar'
        with tarfile.open(path, 'w') as archive:
            for name in names:
                info = tarfile.TarInfo(name);info.type = kind
                if kind == tarfile.REGTYPE:
                    info.size = 2;archive.addfile(info, io.BytesIO(b'{}'))
                else:
                    info.linkname = '/tmp/outside';archive.addfile(info)
        return path

    def test_export_never_extracts_outside_results_or_replaces_evidence(self):
        for name in ('../outside', '/outside', 'source/script.py', 'results/../outside', 'results/./record.json'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory);archive = self.archive(root, [name])
                with self.assertRaises(ValueError):TESTS['extract_reports'](archive, root)
                self.assertFalse((root / 'outside').exists())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'results').mkdir();record = root / 'results/record.json'
            record.write_text('retained')
            with self.assertRaises(ValueError):
                TESTS['extract_reports'](self.archive(root, ['results/record.json']), root)
            self.assertEqual(record.read_text(), 'retained')

    def test_duplicate_and_symlink_reports_are_rejected(self):
        for names, kind in ((['results/a', 'results/a'], tarfile.REGTYPE),
                            (['results/a'], tarfile.SYMTYPE)):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with self.assertRaises(ValueError):
                    TESTS['extract_reports'](self.archive(root, names, kind), root)

    def test_fresh_reports_are_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            TESTS['extract_reports'](self.archive(root, ['results/report.json']), root)
            self.assertEqual((root / 'results/report.json').read_bytes(), b'{}')


class CandidateTaskBoundaryTests(unittest.TestCase):
    def context(self, root):
        refs = {}
        for name in INPUTS['LOCKS'].values():
            path = root / 'candidate' / name;path.parent.mkdir(exist_ok=True)
            path.write_bytes(('{"subject":' + json.dumps(name) + '}\n').encode())
            refs[name] = dict(path=str(path.relative_to(root)), bytes=path.stat().st_size,
                              sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        path = root / 'candidate/context.json'
        path.write_text(json.dumps(dict(schema=1, kind='tyrell-zero-candidate-input-context',
            profile='tyrell-zero', purpose='pre-image-native-cohort-qualification', inputs=refs)))
        return INPUTS['load_inputs'](root, path)

    def test_candidate_subjects_do_not_replace_canonical_source_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve();context = self.context(root)
            original = root / 'locks/tyrell-zero-native-compat.json'
            original.parent.mkdir();original.write_bytes(b'canonical history\n')
            result = TESTS['candidate_task_files'](context)
            self.assertEqual(len(result), 6)
            self.assertEqual(result['task/candidate-locks/tyrell-zero-native-compat.json'],
                             context.read_bytes('native_compat'))
            self.assertNotIn('source/locks/tyrell-zero-native-compat.json', result)
            self.assertEqual(original.read_bytes(), b'canonical history\n')

    def test_changed_candidate_subject_is_rejected_before_test_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve();context = self.context(root)
            context.path('native_compat').write_bytes(b'changed\n')
            with self.assertRaisesRegex(ValueError, 'differ from descriptor'):
                TESTS['candidate_task_files'](context)


class CandidateSmokeFixtureTests(unittest.TestCase):
    def test_candidate_failure_fixture_passes_capture_verifier_but_retains_rejection_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory).resolve();smoke=SMOKE['Smoke'].__new__(SMOKE['Smoke'])
            smoke.source=ROOT;smoke.wrapper=(ROOT/'image/run-zero-job.py').read_bytes()
            smoke.pipeline=(ROOT/'image/zero_pipeline.py').read_bytes()
            smoke.tools=runpy.run_path(str(ROOT/'image/zero_pipeline.py'));smoke.jobs=[];smoke.checks=[]
            with patch.dict(SMOKE['Smoke'].fixture.__globals__,{'BASE':base,'trusted_directory':lambda path:None}):
                job=smoke.fixture('candidate-fixture-verification',candidate=True)
            metadata=smoke.tools['verify_bundle'](Path(job['root'])/'image-input.tar')
            self.assertTrue(metadata['pre_image_candidate'])
            self.assertIn('candidate-input-context.json',metadata['files'])
            self.assertIn('image/zero_inputs.py',metadata['files'])
            self.assertFalse((Path(job['root'])/'attempts/0001/output').exists())


class PreparedStageTests(unittest.TestCase):
    def test_stage_order_and_mutation_checks_use_actual_prepared_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);stage = root / 'stage2/99-tyrell';stage.mkdir(parents=True)
            install = stage / '00-run.sh'
            install.write_text('activate-image.py prepare\napt-get install -y --no-install-recommends\n'
                               'zero_activation.py --prepare-runtime\nzero_activation.py --root\n')
            (root / 'stage2/prerun.sh').write_text('${TYRELL_APT_BASE:?Frozen APT server missing}\nTYRELL_FROZEN_APT\n')
            digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
            prepared = {'stages':['stage0','stage1','stage2'], 'profile_id':'tyrell-zero',
                        'prepared_files_sha256':{'stage2/99-tyrell/00-run.sh':digest(install)}}
            PREPARE['check_prepared']({'digest':digest}, root, prepared)
            install.write_text('changed after preparation')
            with self.assertRaisesRegex(ValueError, 'Prepared file changed'):
                PREPARE['check_prepared']({'digest':digest}, root, prepared)


class GuestReportOrderingTests(unittest.TestCase):
    def test_success_envelope_is_written_after_actual_steps_and_has_summary_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'task').mkdir();(root / 'source').mkdir()
            manifest = {'files':{}, 'files_sha256':{}, 'suites':list(TESTS['SUITES']),
                        'bsp_only':False, 'bsp_retained_root':'/retained',
                        'source_commit':'test-fixture', 'source_dirty':True, 'launcher_sha256':'a' * 64}
            (root / 'task/source-manifest.json').write_text(json.dumps(manifest))
            (root / 'source.tar.gz').write_bytes(b'fixture archive')
            status = root / 'dpkg-status';status.write_text('unchanged fixture')
            real_open = Path.open

            def open_path(path, *args, **kwargs):
                return real_open(status if str(path) == '/var/lib/dpkg/status' else path, *args, **kwargs)

            commands = []
            def run_step(command, **kwargs):
                commands.append(command)
                if command[1].endswith('/task/suite-runner.py'):
                    Path(command[-1]).write_text(json.dumps({'suite':command[-2], 'tests':1,
                         'failures':0, 'errors':0, 'skipped':0, 'exit_code':0}))
                return SimpleNamespace(returncode=0)

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch('pathlib.Path.open', open_path))
                stack.enter_context(patch('os.geteuid', return_value=0))
                stack.enter_context(patch('platform.system', return_value='Linux'))
                stack.enter_context(patch('platform.machine', return_value='aarch64'))
                stack.enter_context(patch('platform.platform', return_value='Linux-test-aarch64'))
                stack.enter_context(patch('subprocess.check_output', return_value='arm64\n'))
                stack.enter_context(patch('subprocess.run', side_effect=run_step))
                stack.enter_context(patch('sys.argv', ['guest-runner.py', str(root)]))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                with self.assertRaises(SystemExit) as stopped:
                    exec(compile(TESTS['GUEST_RUNNER'], '<guest-runner>', 'exec'), {})
            self.assertEqual(stopped.exception.code, 0)
            self.assertEqual(len(commands), 8)
            summary = root / 'results/run-summary.json'
            self.assertTrue(json.loads(summary.read_text())['qualification_ready'])
            host = json.loads((root / 'results/host-tests.json').read_text())
            self.assertEqual(host['total_tests'], 6)
            self.assertEqual(host['guest_run_summary_sha256'], hashlib.sha256(summary.read_bytes()).hexdigest())


if __name__ == '__main__':unittest.main()
