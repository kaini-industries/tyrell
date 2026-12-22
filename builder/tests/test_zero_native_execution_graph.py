"""Native producer graph checks using disposable files and actual archive schemas.

Fixture payloads are deliberately not packages, binaries or build evidence.
Only the read-only Wizard input provider is replaced; production inventory,
receipt, job, source and archive validation run normally.
"""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('native_graph_tested', ROOT / 'builder/zero-native-cohort.py')
N = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(N)


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class NativeExecutionGraphTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        base = self.root / 'artifacts/tyrell-zero-native'
        self.old = base / '20261125T090000000000Z-c3333333'
        self.wizard = base / '20261201T110000000000Z-a1111111'
        self.integration = base / '20261201T120000000000Z-b2222222'
        self.wizard_job = self.root / 'build/zero-native/jobs' / self.wizard.name
        self.integration_job = self.root / 'build/zero-native/jobs' / self.integration.name
        self.package_sources = {
            'tyrell-zero-session': {'CMakeLists.txt': b'fixture session build\n',
                'build-package.py': b'fixture session producer\n', 'src/state.py': b'fixture state\n',
                'src/recovery.cpp': b'fixture recovery\n', 'wizard/native_config.py': b'fixture native configuration\n',
                'wizard/patches/identity.json': encoded({'schema': 1, 'fixture': 'pinned patch'})},
            'tyrell-zero-store': {'CMakeLists.txt': b'fixture store build\n', 'guard.py': b'fixture store guard\n'},
        }
        for package, sources in self.package_sources.items():
            for name, data in sources.items():self.put('packages/' + package + '/' + name, data)
        self.put('builder/zero-native-guest.py', b'fixture Wizard producer\n')
        self.wizard_inputs = {
            'builder/zero-native-guest.py': self.root / 'builder/zero-native-guest.py',
            'packages/tyrell-zero-session/wizard/native_config.py':
                self.root / 'packages/tyrell-zero-session/wizard/native_config.py',
        }
        self.wizard_files = {name: path.read_bytes() for name, path in self.wizard_inputs.items()}
        wizard_hashes = {name: digest(data) for name, data in self.wizard_files.items()}
        wizard_identity = digest(json.dumps(wizard_hashes, sort_keys=True).encode())
        wizard_binary = b'fixture Wizard output; not an executable or acceptance claim'
        wizard_receipt = dict(schema=1, milestone='native-wizard-build', status='passed', architecture='arm64',
            network_disabled=True, device_access=False, hardware_qualified=False, source_files=wizard_hashes,
            source_sha256=wizard_identity, wizard_sha256=digest(wizard_binary),
            patch_identity=json.loads(self.package_sources['tyrell-zero-session']['wizard/patches/identity.json']))
        self.put(self.wizard / 'LaunchWizard', wizard_binary)
        self.put(self.wizard / 'manifest.json', encoded(wizard_receipt))
        wizard_source = dict(schema=1, source_files=wizard_hashes, source_sha256=wizard_identity,
                             device_access=False, network_disabled=True)
        self.job(self.wizard_job, self.wizard, wizard_source, self.wizard_files)

        self.vendor = {'vendor/applaunch.deb': b'fixed vendor DEB',
            'vendor/M5CardputerZero-APPLaunch': b'fixed vendor launcher',
            'vendor/M5CardputerZero-AppStore': b'fixed vendor Store'}
        self.put('locks/tyrell-zero-session-source.json', encoded({'launcher': {
            'original_deb_sha256': digest(self.vendor['vendor/applaunch.deb']),
            'original_main_sha256': digest(self.vendor['vendor/M5CardputerZero-APPLaunch'])}}))
        self.put(N.C['BUILD'], encoded({'schema_version': 1, 'packages': {'tyrell-zero-session': '0.3.1-1'}}))
        versions = {'tyrell-status': '0.1.0-1', 'tyrell-zero-power-policy': '0.1.1-1',
                    'tyrell-zero-session': '0.3.1-1', 'tyrell-zero-store': '0.1.1-1'}
        rows = []
        for package, version in versions.items():
            path = self.put(self.old / (package + '_' + version + '_arm64.deb'), ('fixed ' + package).encode())
            rows.append(dict(Package=package, Version=version, Architecture='arm64', **self.evidence(path)))
        assets = {'launcher': {'path': '/usr/share/APPLaunch/bin/M5CardputerZero-APPLaunch',
                              'sha256': digest(self.vendor['vendor/M5CardputerZero-APPLaunch'])},
                  'wizard': {'path': '/usr/libexec/tyrell-zero/LaunchWizard', 'sha256': digest(wizard_binary)},
                  'store_original': {'path': '/usr/share/APPLaunch/bin/M5CardputerZero-AppStore.vendor',
                                     'sha256': digest(self.vendor['vendor/M5CardputerZero-AppStore'])}}
        self.old_apps = {'packages': rows, 'qualification': self.evidence(self.put(
            self.old / 'pre-image-qualification.json', encoded({'assets': assets})))}
        self.apps = copy.deepcopy(self.old_apps)
        for row in self.apps['packages']:
            if row['Package'] not in ('tyrell-zero-session', 'tyrell-zero-store'):continue
            version = '0.3.2-1' if row['Package'] == 'tyrell-zero-session' else row['Version']
            data = b'new session payload' if row['Package'] == 'tyrell-zero-session' else ('fixed ' + row['Package']).encode()
            path = self.put(self.integration / (row['Package'] + '_' + version + '_arm64.deb'), data)
            row.update(self.evidence(path), Version=version)
            build = dict(package=row['Package'], version=version, architecture='arm64', deb_sha256=row['sha256'],
                         service_activation_performed=False,
                         sources={name: digest(data) for name, data in self.package_sources[row['Package']].items()})
            self.put(self.integration / ('session-build-manifest.json' if row['Package'].endswith('session')
                                        else 'store-build-manifest.json'), encoded(build))
        selected = {row['Package']: row for row in self.apps['packages']}
        native_files = dict(self.vendor)
        for name in ('builder/zero-integration-guest.py', 'builder/build-zero-native.sh', 'builder/zero-store-lifecycle.py'):
            native_files[name] = ('fixture producer ' + name).encode()
            self.put(name, native_files[name])
        native_files[N.C['BUILD']] = (self.root / N.C['BUILD']).read_bytes()
        native_files.update({'wizard/LaunchWizard': wizard_binary, 'wizard/manifest.json': encoded(wizard_receipt),
                             'apps/status.deb': (self.root / selected['tyrell-status']['input_path']).read_bytes()})
        for version, key in (('0.1.6', 'apps/video-old.deb'), ('0.1.7', 'apps/video-new.deb')):
            path = self.put('dist/tyrell-video/' + version + '/tyrell-video_' + version + '-1_arm64.deb', version.encode())
            native_files[key] = path.read_bytes()
        for package, sources in self.package_sources.items():
            native_files.update({'packages/' + package + '/' + name: data for name, data in sources.items()})
        native_hashes = {name: digest(data) for name, data in native_files.items()}
        native_identity = digest(json.dumps(native_hashes, sort_keys=True).encode())
        native_source = dict(schema=1, source_files=native_hashes, source_sha256=native_identity,
                             device_access=False, network_disabled=True)
        self.native_files = native_files
        self.job(self.integration_job, self.integration, native_source, native_files)
        self.put(self.integration / 'source-manifest.json', encoded(native_source))
        lifecycle = dict(scope='isolated-real-dpkg-native-store-lifecycle', status='passed',
            physical_hardware_qualified=False, device_access=False, external_network=False,
            full_zero_apt_closure_qualified=False, host_dpkg_unchanged=True,
            host_dpkg_before='d' * 64, host_dpkg_after='d' * 64,
            checks=[{'id': str(n), 'status': 'passed'} for n in range(9)])
        lifecycle_path = self.put(self.integration / 'store-lifecycle.json', encoded(lifecycle))
        qualification = dict(scope='pre-image-integration', status='passed', source_sha256=native_identity,
            suites={'session': 'passed', 'wizard': 'passed', 'store': 'passed'}, physical_hardware_qualified=False,
            assets=assets, runtime_files={'/usr/lib/tyrell-zero/session/state.py': digest(b'fixture state\n')},
            store_lifecycle_sha256=digest(lifecycle_path.read_bytes()))
        self.apps['qualification'] = self.evidence(self.put(self.integration / 'pre-image-qualification.json', encoded(qualification)))
        native_manifest = dict(schema=1, milestone='native-wizard-store-integration', status='passed', architecture='arm64',
            source_sha256=native_identity, wizard_sha256=digest(wizard_binary),
            packages={row['filename']: row['sha256'] for row in self.apps['packages']
                      if row['Package'] in ('tyrell-zero-session', 'tyrell-zero-store')},
            service_activation_performed=False, device_access=False, image_build=False, hardware_qualified=False,
            zero_apt_closure_qualified=False)
        self.put(self.integration / 'manifest.json', encoded(native_manifest))
        self.put(self.integration / 'session-tests.txt', b'fixture test log\n')
        self.put(self.integration / 'store-tests.txt', b'fixture test log\n')

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def evidence(self, path):
        return dict(input_path=str(path.relative_to(self.root)), filename=path.name,
                    bytes=path.stat().st_size, sha256=digest(path.read_bytes()))

    def archive(self, path, files):
        with tarfile.open(path, 'w') as archive:
            for name, data in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))

    def job(self, directory, artifacts, source, files):
        self.put(directory / 'source-manifest.json', encoded(source))
        self.put(directory / 'result.json', encoded(dict(status='passed', artifacts=str(artifacts),
                                                        source_sha256=source['source_sha256'])))
        self.put(directory / 'build.log', b'fixture completed job log; not build qualification\n')
        self.archive(directory / 'input.tar', {**files, 'source-manifest.json': encoded(source)})

    def validate(self, apps=None):
        def provider(path):
            self.assertEqual(Path(path), self.root / 'builder/zero-integration.py')
            return {'wizard_inputs': lambda: self.wizard_inputs}
        with patch.object(N.runpy, 'run_path', side_effect=provider):
            return N.native_execution(self.root, self.integration, self.apps if apps is None else apps, self.old_apps,
                                      wizard_artifacts=self.wizard)

    def test_complete_source_archives_and_both_host_jobs_are_bound(self):
        result = self.validate()
        self.assertEqual(result['input_archive'], N.ref(self.root, self.integration_job / 'input.tar'))
        self.assertEqual(result['wizard_execution']['input_archive'], N.ref(self.root, self.wizard_job / 'input.tar'))
        self.assertEqual(result['wizard_execution']['execution_result'], N.ref(self.root, self.wizard_job / 'result.json'))

    def test_wizard_receipt_without_actual_job_or_archive_is_rejected(self):
        for name in ('result.json', 'input.tar'):
            with self.subTest(name=name):
                path = self.wizard_job / name
                data = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ValueError, 'Canonical regular input required'):
                    self.validate()
                path.write_bytes(data)

    def test_failed_actual_wizard_job_cannot_be_replaced_by_passed_receipt(self):
        path = self.wizard_job / 'result.json'
        value = json.loads(path.read_bytes())
        value['status'] = 'failed'
        path.write_bytes(encoded(value))
        with self.assertRaisesRegex(ValueError, 'Wizard host execution did not complete'):
            self.validate()

    def test_changed_current_native_producer_or_package_source_is_rejected(self):
        for name, error in (('builder/zero-store-lifecycle.py', 'producer changed'),
                            ('packages/tyrell-zero-session/src/recovery.cpp', 'current complete sources'),
                            ('builder/zero-native-guest.py', 'current locked source/patch')):
            with self.subTest(name=name):
                path = self.root / name
                data = path.read_bytes()
                path.write_bytes(b'changed producer or source')
                with self.assertRaisesRegex(ValueError, error):self.validate()
                path.write_bytes(data)

    def test_fixed_status_power_and_store_payloads_cannot_drift(self):
        for package in ('tyrell-status', 'tyrell-zero-power-policy', 'tyrell-zero-store'):
            with self.subTest(package=package):
                changed = copy.deepcopy(self.apps)
                next(row for row in changed['packages'] if row['Package'] == package)['sha256'] = 'f' * 64
                with self.assertRaisesRegex(ValueError, 'Unchanged baseline custom payload drifted'):
                    self.validate(changed)

    def test_new_session_bytes_cannot_keep_the_old_session_version(self):
        changed = copy.deepcopy(self.apps)
        next(row for row in changed['packages'] if row['Package'] == 'tyrell-zero-session')['Version'] = '0.3.1-1'
        with self.assertRaisesRegex(ValueError, 'new package version'):self.validate(changed)

    def test_executed_native_archive_cannot_change_omit_or_add_an_input(self):
        path = self.integration_job / 'input.tar'
        original = path.read_bytes()
        source_manifest = (self.integration_job / 'source-manifest.json').read_bytes()
        for mutation, error in (('change', 'archive member changed'), ('omit', 'archive is incomplete'),
                                ('extra', 'Unexpected or duplicate')):
            with self.subTest(mutation=mutation):
                files = {**self.native_files, 'source-manifest.json': source_manifest}
                if mutation == 'change':files['builder/zero-integration-guest.py'] = b'other executed producer'
                elif mutation == 'omit':del files['builder/zero-integration-guest.py']
                else:files['unexpected-module.py'] = b'not an authorized producer'
                self.archive(path, files)
                with self.assertRaisesRegex(ValueError, error):self.validate()
                path.write_bytes(original)


if __name__ == '__main__':unittest.main()
