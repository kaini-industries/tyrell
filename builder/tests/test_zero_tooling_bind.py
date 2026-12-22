"""Tooling refreshes preserve selected inputs and require real report graphs."""
import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
api = runpy.run_path(str(ROOT / 'builder/zero-tooling-bind.py'))


class ToolingBinderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else (json.dumps(value, indent=2) + '\n').encode())
        return path

    def read(self, name):
        return json.loads((self.root / name).read_text())

    def ref(self, path):
        return api['reference'](self.root, path)

    def fixture(self):
        profile = dict(contracts={key: dict(path='image/contracts/' + key + '.json') for key in ('hardware', 'power')},
                       vendor_inputs={'baseline': dict(path='image/vendor.json')},
                       lock_paths={'seed_apt': 'locks/tyrell-zero-seed-apt.json'},
                       pins={'kernel_release': '1-test', 'bsp_archive_sha256': hashlib.sha256(b'fixture BSP archive').hexdigest()})
        required = {'image/zero_pipeline.py', 'image/zero_resume.py', 'image/run-zero-job.py', 'image/prepare-zero.py',
                    'image/prepare-vendor.py', 'builder/build-zero-image.sh', 'image/zero_activation.py', 'image/verify-zero.py',
                    'image/zero-lock.py', 'image/apt-lock.py', 'image/build-image.py', 'image/profiles.py',
                    'image/zero_inputs.py',
                    'builder/zero-bsp-check.py', 'builder/zero-pipeline-smoke.py', 'builder/zero-lock.py',
                    'builder/zero-tooling-prepare.py', 'builder/zero-tooling-tests.py', 'builder/zero-tooling-bind.py',
                    'image/profiles/tyrell-zero.json', 'locks/tyrell-zero-seed-apt.json', 'image/vendor.json',
                    'image/contracts/hardware.json', 'image/contracts/power.json',
                    'packages/tyrell-zero-session/src/state.py', 'packages/tyrell-zero-store/activate-image.py',
                    'packages/tyrell-zero-store/guard.py'}
        for name in required:
            self.put(name, (name + '\n').encode())
        self.put('builder/zero-tooling-tests.py', (ROOT / 'builder/zero-tooling-tests.py').read_bytes())
        native = self.put('artifacts/native.json', dict(status='passed'))
        apps = {'packages': [{'Package': 'fixture', 'Version': '1'}],
                'qualification': dict(input_path='artifacts/native.json', sha256=api['sha'](native), bytes=native.stat().st_size)}
        self.put('locks/tyrell-zero-apps.json', apps)
        self.put('locks/tyrell-zero-apt.json', {'installed': {'os': '1'}})
        compat = dict(installed_packages={'os': '1', 'fixture': '1'}, protected_files={
            '/usr/lib/modules/1-test/extra/test.ko': 'b' * 64,
            '/boot/firmware/overlays/test.dtbo': 'c' * 64})
        self.put('locks/tyrell-zero-native-compat.json', compat)
        self.put('locks/tyrell-zero-session-source.json', dict(complete=True,
                 runtime_closure_sha256=api['sha'](self.root / 'locks/tyrell-zero-native-compat.json'),
                 native_qualification_sha256=api['sha'](native)))
        lock_hashes = {name: api['sha'](self.root / 'locks' / name) for name in api['LOCKS']}
        metadata = dict(job_id='old-activation', profile_sha256=api['sha'](self.root / 'image/profiles/tyrell-zero.json'),
                        locks_sha256={name: lock_hashes[name] for name in api['LOCKS'][1:]})
        old_metadata = self.put('artifacts/old-activation/image-metadata.json', metadata)
        previous = dict(status='passed', scope='pre-image-pipeline', locks_sha256=lock_hashes,
                        files_sha256={name: api['sha'](self.root / name) for name in required if name.startswith(api['PACKAGE_PREFIXES'])
                                      or name in {'image/apt-lock.py', 'image/prepare-vendor.py', 'image/zero_activation.py'}},
                        runtime_metadata=self.ref(old_metadata))
        old_proof = self.put('research/old-proof.json', previous)
        self.put(api['BUILD'], dict(schema_version=1, packages={'fixture': '1'},
                                   pipeline_qualification={key: value for key, value in self.ref(old_proof).items() if key != 'bytes'}))
        runtime_path = self.put('artifacts/fresh-verification/image-verification.json', dict(
            status='passed', scope='offline-assembled-root', checks=[dict(name='one', passed=True)],
            passed_checks=1, failed_checks=0, packages=compat['installed_packages'],
            physical_boot_qualified=False, hardware_qualified=False, battery_qualified=False))
        metadata_path = self.put('artifacts/fresh-verification/image-metadata.json', metadata)
        archive_path = runtime_path.parent / 'input.tar'
        runtime_names = {'image/zero_activation.py', 'image/verify-zero.py', 'image/profiles/tyrell-zero.json',
                         'packages/tyrell-zero-session/src/state.py', 'packages/tyrell-zero-store/activate-image.py',
                         'packages/tyrell-zero-store/guard.py', 'image/contracts/hardware.json', 'image/contracts/power.json',
                         *(str(Path('locks') / name) for name in api['LOCKS'][1:])}
        with tarfile.open(archive_path, 'w') as archive:
            for name in sorted(runtime_names):
                archive.add(self.root / name, arcname=name)
            archive.add(metadata_path, arcname='image-metadata.json')
            archive.add(native, arcname='pre-image-qualification.json')
        files = {name: api['sha'](self.root / name) for name in required}
        suites = []
        for index, suite in enumerate(sorted(api['SUITES'])):
            log = self.put('artifacts/tests/results/' + str(index) + '.log', b'fixture executed\n')
            suites.append(dict(suite=suite, tests=1, exit_code=0, failures=0, errors=0, skipped=0,
                               log=dict(filename=log.name, sha256=api['sha'](log))))
        host_path = self.put('artifacts/tests/results/host-tests.json', dict(schema=1, status='passed', scope='pre-image-host-suites',
                            platform='Linux-fixture-aarch64', total_skipped=0, total_tests=6, files_sha256=files, suites=suites,
                            live_builder_dpkg_unchanged=True, live_builder_dpkg_before='d' * 64, live_builder_dpkg_after='d' * 64))
        capture = self.root / 'artifacts/prepare/capture'
        vendor = capture / 'input/vendor/pi-gen'
        vendor.mkdir(parents=True)
        generated = self.put(str((vendor / 'config').relative_to(self.root)), b'prepared source\n')
        install = self.put(str((vendor / 'stage2/99-tyrell/00-run.sh').relative_to(self.root)),
                           b'activate-image.py prepare\napt-get install -y --no-install-recommends\nzero_activation.py --prepare-runtime\nzero_activation.py --root\n')
        prerun = self.put(str((vendor / 'stage2/prerun.sh').relative_to(self.root)),
                          b'${TYRELL_APT_BASE:?Frozen APT server missing}\nTYRELL_FROZEN_APT\n')
        prepared_files = {str(path.relative_to(vendor)): api['sha'](path) for path in (generated, install, prerun)}
        prepared = self.put(str((vendor / 'tyrell-prepared.json').relative_to(self.root)),
                            dict(profile_id='tyrell-zero', stages=['stage0', 'stage1', 'stage2'], prepared_files_sha256=prepared_files))
        bundle = self.put(str((capture / 'image-input.tar').relative_to(self.root)), b'verified fixture bundle\n')
        prep_log = self.put(str((capture / 'prepare.log').relative_to(self.root)), b'prepared\n')
        prep = dict(schema=1, status='passed', scope='captured-vendor-preparation', stage2_export=True,
                    offline_apt=True, image_build_performed=False, physical_hardware_qualified=False, device_access=False,
                    custom_install_order=['store-diversion', 'custom-debs', 'runtime-detach', 'activation'],
                    files_sha256={'image/prepare-zero.py': files['image/prepare-zero.py']},
                    profile_sha256=metadata['profile_sha256'], capture_sha256='e' * 64, bundle_sha256=api['sha'](bundle),
                    locks_sha256={name: api['sha'](self.root / 'locks' / name) for name in (*api['LOCKS'][1:], 'tyrell-zero-seed-apt.json')},
                    command=['python3', str(capture / 'input/image/prepare-zero.py'), str(vendor), str(capture / 'input/assets'),
                             str(capture / 'input/image-metadata.json')],
                    log_sha256=api['sha'](prep_log), prepared_source_sha256=api['sha'](prepared),
                    prepared_files_sha256=prepared_files,
                    launcher=dict(path='builder/zero-tooling-prepare.py', sha256=files['builder/zero-tooling-prepare.py']))
        prep.update(retained_locks_unchanged=True, retained_locks_sha256={str(Path('locks') / name): api['sha'](self.root / 'locks' / name)
                    for name in (*api['LOCKS'], 'tyrell-zero-seed-apt.json', Path(api['BUILD']).name)})
        prep_path = self.put(str((capture / 'runner-prepare.json').relative_to(self.root)), prep)
        smoke = dict(status='passed', scope='actual-zero-wrapper-failure-fixtures-only',
                     full_image_build=False, runtime_image_qualification=False, service_activation=False,
                     device_access=False, physical_hardware_qualified=False, checks=[dict(name='failure', passed=True)], jobs=['job'],
                     runner_sha256=files['image/run-zero-job.py'], pipeline_sha256=files['image/zero_pipeline.py'],
                     smoke_helper_sha256=files['builder/zero-pipeline-smoke.py'])
        smoke_path = self.put('artifacts/tests/results/smoke-report.json', smoke)
        bsp = dict(status='passed', scope='two-fixed-path-bsp-builds-in-private-disposable-overlay-roots',
                   full_image_build=False, service_activation=False, device_access=False, physical_hardware_qualified=False,
                   retained_bsp_payload_unchanged=True, retained_package_database_unchanged=True,
                   retained_sampled_headers_unchanged=True, live_builder_dpkg_unchanged=True,
                   native_compat_sha256=lock_hashes['tyrell-zero-native-compat.json'], source_archive_sha256=profile['pins']['bsp_archive_sha256'],
                   helper_sha256=files['builder/zero-bsp-check.py'], module_count=1, overlay_count=1,
                   worker=dict(status='passed', two_rebuilds_identical=True, runs=[dict(status='passed', build_returncode=0,
                               outputs=compat['protected_files']) for _ in range(2)]))
        bsp_path = self.put('artifacts/tests/results/bsp-replay.json', bsp)
        summary = dict(schema=1, status='passed', scope='baseline-tooling-refresh-execution',
                       guest_root='/var/tmp/tyrell-zero-tooling-tests-20261201T000000Z-a1234567', qualification_ready=True,
                       smoke_exit_code=0, bsp_exit_code=0, live_builder_dpkg_unchanged=True,
                       live_builder_dpkg_before='d' * 64, live_builder_dpkg_after='d' * 64,
                       full_image_build=False, physical_hardware_qualified=False)
        for label, key in [('runner-failure', 'runner_failure_log'), ('bsp-replay', 'bsp_replay_log')]:
            log = self.put('artifacts/tests/results/' + label + '.log', b'actual fixture log\n')
            summary[key] = dict(filename=log.name, sha256=api['sha'](log))
        summary_path = self.put('artifacts/tests/results/run-summary.json', summary)
        manifest = dict(schema=1, bsp_only=False, bsp_retained_root='/var/tmp/retained-root',
                        files=files, files_sha256=files, suites=sorted(api['SUITES']), launcher_sha256=files['builder/zero-tooling-tests.py'])
        manifest_path = self.put('artifacts/tests/source-manifest.json', manifest)
        source_archive = self.root / 'artifacts/tests/source.tar.gz'
        launcher_api = runpy.run_path(str(ROOT / 'builder/zero-tooling-tests.py'))
        with tarfile.open(source_archive, 'w:gz') as archive:
            for name in sorted(files):
                archive.add(self.root / name, arcname='source/' + name)
            archive.add(manifest_path, arcname='task/source-manifest.json')
            for name, data in [('task/suite-runner.py', launcher_api['SUITE_RUNNER'].encode()),
                               ('task/guest-runner.py', launcher_api['GUEST_RUNNER'].encode()), ('task/bsp.tar.gz', b'fixture BSP archive')]:
                item = tarfile.TarInfo(name); item.size = len(data); archive.addfile(item, io.BytesIO(data))
        host = api['read'](host_path)
        host.update(launcher_sha256=files['builder/zero-tooling-tests.py'], source_manifest_sha256=api['sha'](manifest_path),
                    source_archive_sha256=api['sha'](source_archive), guest_run_summary_sha256=api['sha'](summary_path))
        self.put(str(host_path.relative_to(self.root)), host)
        self.profile = profile; self.compat = compat; self.previous = previous
        self.captured = dict(capture_sha256='e' * 64, profile_sha256=metadata['profile_sha256'],
                             files={name: dict(sha256=identity) for name, identity in prep['files_sha256'].items()})
        return SimpleNamespace(output=self.root / 'research/new-proof.json', build_lock_proposal=self.root / 'artifacts/build-proposal.json',
                               runtime_report=runtime_path, runtime_metadata=metadata_path, runtime_input_archive=archive_path,
                               host_report=host_path, prepare_report=prep_path, smoke_report=smoke_path, bsp_report=bsp_path)

    def fake_run_path(self, path):
        if path.endswith('/image/profiles.py'):
            return dict(load_profile=lambda root: self.profile, inspect_profile=lambda root: dict(build_ready=True))
        if path.endswith('/image/zero_pipeline.py'):
            return dict(verify_bundle=lambda path: self.captured)
        if path.endswith('/image/zero-lock.py'):
            return dict(validate_inputs=lambda root: None)
        raise AssertionError(path)

    def bind(self, args):
        with patch.object(api['runpy'], 'run_path', side_effect=self.fake_run_path):
            return api['bind'](args, self.root)

    def test_binding_preserves_locks_and_records_retained_activation_honestly(self):
        args = self.fixture()
        before = {name: (self.root / 'locks' / name).read_bytes() for name in (*api['LOCKS'], Path(api['BUILD']).name)}
        result = self.bind(args)
        self.assertEqual(result['status'], 'bound-not-selected')
        proof = api['read'](args.output)
        self.assertFalse(proof['fresh_runtime_activation'])
        self.assertFalse(proof['fresh_native_build'])
        self.assertEqual(proof['retained_activation_job_id'], 'old-activation')
        self.assertEqual(proof['host_test_count'], 6)
        self.assertEqual(before, {name: (self.root / 'locks' / name).read_bytes() for name in before})
        proposal = api['read'](args.build_lock_proposal)
        self.assertEqual(proposal['pipeline_qualification']['sha256'], api['sha'](args.output))

    def test_missing_report_cannot_create_success_outputs(self):
        args = self.fixture(); args.smoke_report.unlink()
        with self.assertRaisesRegex(ValueError, 'regular input'):
            self.bind(args)
        self.assertFalse(args.output.exists()); self.assertFalse(args.build_lock_proposal.exists())

    def test_refresh_refuses_changed_source_lock_even_if_valid_json(self):
        args = self.fixture(); self.put('locks/tyrell-zero-session-source.json', dict(complete=True))
        with self.assertRaisesRegex(ValueError, 'cannot change selected'):
            self.bind(args)

    def test_host_rejects_skips_wrong_arch_or_changed_log(self):
        args = self.fixture(); original = api['read'](args.host_report)
        for update, message in [({'total_skipped': 1}, 'no skips'), ({'platform': 'Darwin-arm64'}, 'Linux ARM64'),
                                ({'total_tests': 5}, 'totals disagree')]:
            self.put(str(args.host_report.relative_to(self.root)), dict(original, **update))
            with self.assertRaisesRegex(ValueError, message):
                api['host_report'](self.root, args.host_report)
        self.put(str(args.host_report.relative_to(self.root)), original)
        (args.host_report.parent / original['suites'][0]['log']['filename']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'log changed'):
            api['host_report'](self.root, args.host_report)

    def test_runtime_recheck_preserves_old_job_and_rejects_relabelled_metadata(self):
        args = self.fixture()
        report, metadata, count = api['runtime_report'](self.root, args.runtime_report, args.runtime_metadata,
            args.runtime_input_archive, self.previous, self.profile, self.compat)
        self.assertEqual(metadata['job_id'], 'old-activation'); self.assertEqual(count, 1)
        metadata['job_id'] = args.runtime_report.parent.name
        self.put(str(args.runtime_metadata.relative_to(self.root)), metadata)
        with self.assertRaisesRegex(ValueError, 'metadata changed'):
            api['runtime_report'](self.root, args.runtime_report, args.runtime_metadata,
                args.runtime_input_archive, self.previous, self.profile, self.compat)

    def test_runtime_archive_rejects_changed_verifier_and_unsafe_member(self):
        args = self.fixture(); (self.root / 'image/verify-zero.py').write_bytes(b'new verifier')
        with self.assertRaisesRegex(ValueError, 'different input'):
            api['runtime_report'](self.root, args.runtime_report, args.runtime_metadata,
                args.runtime_input_archive, self.previous, self.profile, self.compat)
        with tarfile.open(args.runtime_input_archive, 'w') as archive:
            item = tarfile.TarInfo('../escape'); item.size = 1; archive.addfile(item, io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            api['runtime_report'](self.root, args.runtime_report, args.runtime_metadata,
                args.runtime_input_archive, self.previous, self.profile, self.compat)

    def test_binding_refuses_single_bsp_replay(self):
        args = self.fixture(); bsp = api['read'](args.bsp_report); bsp['worker']['runs'].pop()
        self.put(str(args.bsp_report.relative_to(self.root)), bsp)
        with self.assertRaisesRegex(ValueError, 'two identical'):
            self.bind(args)

    def test_tooling_refresh_refuses_native_package_or_source_producer_changes(self):
        args = self.fixture()
        files = api['read'](args.host_report)['files_sha256']
        for name in ('packages/tyrell-zero-store/guard.py', 'image/apt-lock.py', 'image/zero_activation.py'):
            changed = dict(files); changed[name] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'cannot change retained'):
                api['unchanged_native_sources'](changed, self.previous)

    def test_jointly_omitted_new_implementation_file_cannot_be_qualified(self):
        args = self.fixture(); self.put('image/new-helper.py', b'new implementation\n')
        with self.assertRaisesRegex(ValueError, 'current selected sources'):
            self.bind(args)

    def test_prepare_report_cannot_hide_stale_captured_implementation_with_subset(self):
        args = self.fixture()
        self.captured['files']['image/zero_pipeline.py'] = dict(sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'Prepared source differs'):
            self.bind(args)

    def test_prepare_report_requires_complete_generated_recipe_inventory(self):
        args = self.fixture(); prep = api['read'](args.prepare_report)
        prep['prepared_files_sha256'].pop('stage2/prerun.sh')
        self.put(str(args.prepare_report.relative_to(self.root)), prep)
        with self.assertRaisesRegex(ValueError, 'differs from recipe report'):
            self.bind(args)

    def test_execution_envelope_cannot_hide_a_missing_bsp_run(self):
        args = self.fixture()
        summary_path = args.host_report.parent / 'run-summary.json'; summary = api['read'](summary_path)
        summary['bsp_exit_code'] = None; summary['qualification_ready'] = False
        self.put(str(summary_path.relative_to(self.root)), summary)
        host = api['read'](args.host_report); host['guest_run_summary_sha256'] = api['sha'](summary_path)
        self.put(str(args.host_report.relative_to(self.root)), host)
        with self.assertRaisesRegex(ValueError, 'Incomplete or changed guest'):
            self.bind(args)

    def test_execution_archive_hash_is_not_sufficient_for_wrong_task_bytes(self):
        args = self.fixture(); source_archive = args.host_report.parent.parent / 'source.tar.gz'
        entries = []
        with tarfile.open(source_archive) as archive:
            for member in archive:
                entries.append((member.name, archive.extractfile(member).read()))
        with tarfile.open(source_archive, 'w:gz') as archive:
            for name, data in entries:
                if name == 'task/guest-runner.py': data = b'changed task\n'
                member = tarfile.TarInfo(name); member.size = len(data); archive.addfile(member, io.BytesIO(data))
        host = api['read'](args.host_report); host['source_archive_sha256'] = api['sha'](source_archive)
        self.put(str(args.host_report.relative_to(self.root)), host)
        with self.assertRaisesRegex(ValueError, 'Executed archive bytes differ'):
            self.bind(args)

    def test_existing_output_and_symlinked_outputs_are_refused(self):
        args = self.fixture(); args.output.write_bytes(b'historical proof')
        with self.assertRaisesRegex(ValueError, 'new canonical'):
            self.bind(args)
        self.assertEqual(args.output.read_bytes(), b'historical proof')
        args.output.unlink(); args.output.symlink_to(self.root / 'research/old-proof.json')
        with self.assertRaisesRegex(ValueError, 'new canonical'):
            self.bind(args)

    def selection(self, args):
        return SimpleNamespace(build_lock_proposal=args.build_lock_proposal,
            expected_build_lock_sha256=api['sha'](self.root / api['BUILD']),
            previous_build_lock_output=self.root / 'artifacts/preserved-build-lock.json')

    def test_selection_is_explicit_and_preserves_exact_old_lock(self):
        args = self.fixture(); self.bind(args); original = (self.root / api['BUILD']).read_bytes()
        selection = self.selection(args)
        with patch.object(api['runpy'], 'run_path', side_effect=self.fake_run_path):
            result = api['select'](selection, self.root)
        self.assertEqual(result['status'], 'selected')
        self.assertEqual(selection.previous_build_lock_output.read_bytes(), original)
        self.assertEqual((self.root / api['BUILD']).read_bytes(), args.build_lock_proposal.read_bytes())

    def test_selection_requires_expected_lock_identity(self):
        args = self.fixture(); self.bind(args); selection = self.selection(args)
        selection.expected_build_lock_sha256 = '0' * 64
        with self.assertRaisesRegex(ValueError, 'changed before selection'):
            api['select'](selection, self.root)
        self.assertFalse(selection.previous_build_lock_output.exists())

    def test_selection_revalidates_report_semantics_after_self_consistent_edit(self):
        args = self.fixture(); self.bind(args); selection = self.selection(args)
        proof = api['read'](args.output); host = api['read'](args.host_report)
        host['total_skipped'] = 1; self.put(str(args.host_report.relative_to(self.root)), host)
        proof['host_tests'] = self.ref(args.host_report); self.put(str(args.output.relative_to(self.root)), proof)
        proposal = api['read'](args.build_lock_proposal)
        proposal['pipeline_qualification']['sha256'] = api['sha'](args.output)
        self.put(str(args.build_lock_proposal.relative_to(self.root)), proposal)
        with patch.object(api['runpy'], 'run_path', side_effect=self.fake_run_path):
            with self.assertRaisesRegex(ValueError, 'no skips'):
                api['select'](selection, self.root)
        self.assertFalse(selection.previous_build_lock_output.exists())

    def test_failed_authoritative_selection_restores_exact_lock(self):
        args = self.fixture(); self.bind(args); selection = self.selection(args)
        original = (self.root / api['BUILD']).read_bytes()
        def failing(path):
            result = self.fake_run_path(path)
            if path.endswith('/image/profiles.py'):
                result['inspect_profile'] = lambda root: dict(build_ready=False, blockers=['fixture rejection'])
            return result
        with patch.object(api['runpy'], 'run_path', side_effect=failing):
            with self.assertRaisesRegex(ValueError, 'Authoritative'):
                api['select'](selection, self.root)
        self.assertEqual((self.root / api['BUILD']).read_bytes(), original)
        self.assertEqual(selection.previous_build_lock_output.read_bytes(), original)

    def test_failed_compare_and_swap_preserves_concurrent_build_lock(self):
        args = self.fixture(); self.bind(args); selection = self.selection(args)
        globals_ = api['select'].__globals__; original_sha = globals_['sha']; changed = False
        external = b'{"concurrent":"writer"}\n'
        def racing_sha(path):
            nonlocal changed
            if Path(path) == self.root / api['BUILD'] and selection.previous_build_lock_output.exists() and not changed:
                changed = True; (self.root / api['BUILD']).write_bytes(external)
            return original_sha(path)
        with patch.object(api['runpy'], 'run_path', side_effect=self.fake_run_path), patch.dict(globals_, sha=racing_sha):
            with self.assertRaisesRegex(ValueError, 'changed during selection'):
                api['select'](selection, self.root)
        self.assertTrue(changed)
        self.assertEqual((self.root / api['BUILD']).read_bytes(), external)

    def test_failed_validation_preserves_a_later_concurrent_build_lock(self):
        args = self.fixture(); self.bind(args); selection = self.selection(args)
        external = b'{"concurrent":"writer"}\n'
        def racing(path):
            result = self.fake_run_path(path)
            if path.endswith('/image/profiles.py'):
                def inspect(root):
                    (root / api['BUILD']).write_bytes(external)
                    return dict(build_ready=False)
                result['inspect_profile'] = inspect
            return result
        with patch.object(api['runpy'], 'run_path', side_effect=racing):
            with self.assertRaisesRegex(ValueError, 'Concurrent build-lock change preserved'):
                api['select'](selection, self.root)
        self.assertEqual((self.root / api['BUILD']).read_bytes(), external)

    def test_strict_json_rejects_duplicates_and_nonfinite(self):
        for text in (b'{"status":"failed","status":"passed"}', b'{"value":NaN}'):
            path = self.put('fixture.json', text)
            with self.assertRaises(ValueError):
                api['read'](path)


if __name__ == '__main__':
    unittest.main()
