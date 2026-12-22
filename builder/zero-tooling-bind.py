#!/usr/bin/env python3
"""Bind actual baseline tooling checks; select a reviewed build lock separately.

This refresh reuses the selected native packages, runtime and source locks. It
does not claim a fresh activation, native package build, image or hardware boot.
"""
import argparse
import ast
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
_BUILDER_LOCK = runpy.run_path(str(ROOT / 'image/build_lock.py'))['builder_lock']
BUILD = 'locks/tyrell-zero-build-inputs.json'
LOCKS = ('tyrell-zero-session-source.json', 'tyrell-zero-apt.json',
         'tyrell-zero-apps.json', 'tyrell-zero-native-compat.json')
SUITES = {'image/tests', 'builder/tests', 'packages/tyrell-zero-session/tests',
          'packages/tyrell-zero-session/wizard/tests', 'packages/tyrell-zero-store/tests',
          'packages/tyrell-zero-power-policy/tests'}
SHA = re.compile(r'[0-9a-f]{64}\Z')
REFRESH = 'baseline-tooling-refresh'
PACKAGE_PREFIXES = ('packages/tyrell-zero-session/', 'packages/tyrell-zero-store/',
                    'packages/tyrell-zero-power-policy/')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    path = Path(path)
    require(path.is_absolute() and path == path.resolve() and path.is_file()
            and not path.is_symlink(), 'Canonical regular input required: ' + str(path))
    return path


def sha(path):
    with regular(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pairs(rows):
    value = {}
    for key, item in rows:
        require(key not in value, 'Duplicate JSON key: ' + key)
        value[key] = item
    return value


def read(path):
    path = regular(path)
    require(path.stat().st_size <= 128 * 1024**2, 'Oversized JSON input')
    return read_bytes(path.read_bytes())


def read_bytes(data):
    require(len(data) <= 128 * 1024**2, 'Oversized JSON input')
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Nonfinite JSON: ' + value)))


def repository_path(root, value):
    require(isinstance(value, str), 'Repository path must be text')
    name = PurePosixPath(value)
    require(not name.is_absolute() and str(name) == value and '..' not in name.parts
            and value not in ('', '.'), 'Unsafe repository path: ' + value)
    path = Path(root) / value
    require(path == path.resolve() and path.is_relative_to(root), 'Redirected repository path: ' + value)
    return path


def reference(root, path):
    path = regular(path)
    require(path.is_relative_to(root), 'Report must be retained inside the checkout: ' + str(path))
    return dict(path=str(path.relative_to(root)), sha256=sha(path), bytes=path.stat().st_size)


def bound_reference(root, item):
    require(isinstance(item, dict) and SHA.fullmatch(item.get('sha256', '')), 'Incomplete report reference')
    path = regular(repository_path(root, item['path']))
    require(sha(path) == item['sha256'] and ('bytes' not in item or path.stat().st_size == item['bytes']),
            'Referenced report changed: ' + item['path'])
    return path


def fresh_output(root, path):
    path = Path(path).absolute()
    require(path == path.resolve() and path.is_relative_to(root)
            and not os.path.lexists(path), 'Select a new canonical repository output: ' + str(path))
    require(path.parent.is_dir(), 'Output parent must already exist: ' + str(path.parent))
    return path


def write_new(path, value):
    data = (json.dumps(value, indent=2) + '\n').encode()
    with Path(path).open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def selection_transaction(root):
    """Serialize cooperating maintained selectors and shared builder writers.

    Arbitrary external filesystem writers do not honor this advisory lock.
    Immediate identity checks also guard commit/rollback, but POSIX rename is
    not a universal compare-and-swap against such writers.
    """
    return _BUILDER_LOCK(Path(root))


def atomic_bytes(path, data, *, expected_sha256=None):
    require(Path(path) == Path(path).resolve() and not Path(path).is_symlink(), 'Refusing redirected output')
    fd, temporary = tempfile.mkstemp(prefix='.' + Path(path).name + '-', dir=Path(path).parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        if expected_sha256 is not None:
            require(SHA.fullmatch(expected_sha256) and sha(path) == expected_sha256,
                    'Selected build lock changed during selection; replacement refused')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def passed(report, scope):
    require(isinstance(report, dict) and report.get('status') == 'passed' and report.get('scope') == scope,
            'Missing passed report for ' + scope)


def false_flags(report, *names):
    require(all(report.get(name) is False for name in names), 'Qualification boundary changed: ' + ','.join(names))


def checks(report, label):
    rows = report.get('checks')
    require(isinstance(rows, list) and rows and all(isinstance(row, dict) and row.get('passed') is True for row in rows),
            label + ' has missing or failed checks')
    return len(rows)


def verify_files(root, files):
    require(isinstance(files, dict) and files, 'Missing implementation identities')
    for name, identity in files.items():
        require(isinstance(identity, str) and SHA.fullmatch(identity)
                and sha(repository_path(root, name)) == identity, 'Qualified source changed: ' + str(name))


def unchanged_native_sources(files, previous):
    selected = {name: identity for name, identity in files.items() if name.startswith(PACKAGE_PREFIXES)}
    retained = {name: identity for name, identity in previous.get('files_sha256', {}).items() if name.startswith(PACKAGE_PREFIXES)}
    require(selected and selected == retained, 'Tooling refresh cannot change retained native package sources')
    require(all(files.get(name) == previous.get('files_sha256', {}).get(name) for name in (
        'image/apt-lock.py', 'image/prepare-vendor.py', 'image/zero_activation.py')),
        'Tooling refresh cannot change retained source-stage producer or activation helpers')


def current_bindings(root, profile):
    raw = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', '-z'])
    names = sorted(set(os.fsdecode(name) for name in raw.split(b'\0') if name))
    files = {}
    for name in names:
        if not (name.startswith(('image/', 'builder/', *PACKAGE_PREFIXES))
                or name in {'scripts/builder', profile['lock_paths']['seed_apt']}):
            continue
        require(not any(part.startswith('.env') for part in PurePosixPath(name).parts), 'Unsafe implementation source path')
        path = repository_path(root, name)
        if not path.exists():
            continue  # Match the launcher's treatment of tracked deletions.
        files[name] = sha(path)
    return files


def required_files(profile):
    required = {'image/zero_pipeline.py', 'image/zero_resume.py', 'image/run-zero-job.py', 'image/prepare-zero.py',
                'image/prepare-vendor.py', 'builder/build-zero-image.sh', 'image/zero_activation.py', 'image/verify-zero.py',
                'image/zero-lock.py', 'image/apt-lock.py', 'image/build-image.py', 'image/profiles.py',
                'image/zero_inputs.py',
                'builder/zero-bsp-check.py', 'builder/zero-pipeline-smoke.py', 'builder/zero-lock.py',
                'builder/zero-tooling-prepare.py', 'builder/zero-tooling-tests.py', 'builder/zero-tooling-bind.py',
                'image/profiles/tyrell-zero.json', profile['lock_paths']['seed_apt']}
    required.update(item['path'] for item in profile['vendor_inputs'].values())
    required.update(item['path'] for item in profile['contracts'].values())
    return required


def host_report(root, path):
    host = read(path)
    passed(host, 'pre-image-host-suites')
    require(host.get('schema') == 1 and host.get('total_skipped') == 0, 'Linux host suites must have no skips')
    require(isinstance(host.get('platform'), str) and host['platform'].startswith('Linux-')
            and any(arch in host['platform'] for arch in ('aarch64', 'arm64')), 'Linux ARM64 host suites required')
    require(host.get('live_builder_dpkg_unchanged') is True
            and SHA.fullmatch(host.get('live_builder_dpkg_before', ''))
            and host.get('live_builder_dpkg_before') == host.get('live_builder_dpkg_after'),
            'Host suites changed the live builder package database')
    suites = host.get('suites', [])
    require(isinstance(suites, list) and len(suites) == len(SUITES)
            and {row.get('suite') for row in suites} == SUITES, 'Required Linux host suites are incomplete')
    for row in suites:
        require(type(row.get('tests')) is int and row['tests'] > 0
                and all(type(row.get(name)) is int and row[name] == 0 for name in ('exit_code', 'failures', 'errors', 'skipped')),
                'Host suite failed or skipped: ' + str(row.get('suite')))
        log = row.get('log', {})
        name = log.get('filename')
        require(isinstance(name, str) and Path(name).name == name and name not in ('', '.', '..')
                and SHA.fullmatch(log.get('sha256', '')), 'Incomplete suite log identity')
        require(sha(path.parent / name) == log['sha256'], 'Host suite log changed: ' + name)
    require(host.get('total_tests') == sum(row['tests'] for row in suites), 'Host test totals disagree')
    verify_files(root, host.get('files_sha256'))
    return host


def execution_envelope(root, path, host, profile, smoke_path, bsp_path, *, candidate_context=None):
    """Link exported reports to the executed source/task archive and logs."""
    parent = path.parent.parent
    manifest_path = regular(parent / 'source-manifest.json')
    archive_path = regular(parent / 'source.tar.gz')
    summary_path = regular(path.parent / 'run-summary.json')
    require(host.get('source_manifest_sha256') == sha(manifest_path)
            and host.get('source_archive_sha256') == sha(archive_path)
            and host.get('guest_run_summary_sha256') == sha(summary_path), 'Host execution envelope changed')
    manifest = read(manifest_path); summary = read(summary_path)
    identities = manifest.get('files')
    require(isinstance(identities, dict) and identities, 'Executed source inventory is missing')
    selected = {name: identity for name, identity in identities.items()
                if name.startswith(('image/', 'builder/', *PACKAGE_PREFIXES))
                or name in {'scripts/builder', profile['lock_paths']['seed_apt']}}
    require(host['files_sha256'] == selected == current_bindings(root, profile),
            'Executed implementation binding omits or differs from current selected sources')
    require(manifest.get('schema') == 1 and manifest.get('bsp_only') is False
            and isinstance(manifest.get('bsp_retained_root'), str) and manifest['bsp_retained_root']
            and len(manifest.get('suites', [])) == len(SUITES) and set(manifest['suites']) == SUITES
            and manifest.get('files_sha256') == host['files_sha256'], 'Executed source manifest differs from host tests')
    launcher = root / 'builder/zero-tooling-tests.py'
    require(host.get('launcher_sha256') == sha(launcher) == manifest.get('launcher_sha256')
            == host['files_sha256'].get('builder/zero-tooling-tests.py'), 'Test launcher binding changed')
    passed(summary, 'baseline-tooling-refresh-execution')
    require(summary.get('schema') == 1 and summary.get('qualification_ready') is True
            and type(summary.get('smoke_exit_code')) is int and summary['smoke_exit_code'] == 0
            and type(summary.get('bsp_exit_code')) is int and summary['bsp_exit_code'] == 0
            and re.fullmatch(r'/var/tmp/tyrell-zero-tooling-tests-[0-9TZ-]+[a-f0-9]{8}', summary.get('guest_root', ''))
            and summary.get('live_builder_dpkg_unchanged') is True
            and summary.get('live_builder_dpkg_before') == host['live_builder_dpkg_before']
            and summary.get('live_builder_dpkg_after') == host['live_builder_dpkg_after'], 'Incomplete or changed guest execution summary')
    false_flags(summary, 'full_image_build', 'physical_hardware_qualified')
    require(smoke_path == path.parent / 'smoke-report.json' and bsp_path == path.parent / 'bsp-replay.json',
            'Native reports must belong to the same host execution')
    for key, filename in [('runner_failure_log', 'runner-failure.log'), ('bsp_replay_log', 'bsp-replay.log')]:
        require(isinstance(summary.get(key), dict) and summary[key].get('filename') == filename
                and summary[key].get('sha256') == sha(path.parent / filename), 'Guest execution log changed: ' + filename)
    # Parse constants without executing the launcher as part of evidence binding.
    tasks = {}
    for node in ast.parse(regular(launcher).read_text()).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in {'SUITE_RUNNER', 'GUEST_RUNNER'}:
                require(name not in tasks, 'Duplicate launcher task constant')
                value = ast.literal_eval(node.value)
                require(isinstance(value, str), 'Invalid launcher task constant')
                tasks[name] = value.encode()
    require(set(tasks) == {'SUITE_RUNNER', 'GUEST_RUNNER'}, 'Launcher task constants are missing')
    expected = {'source/' + name: identity for name, identity in identities.items()}
    require(all(repository_path(root, name) for name in identities), 'Unsafe executed source name')
    expected.update({'task/source-manifest.json': sha(manifest_path),
                     'task/suite-runner.py': hashlib.sha256(tasks['SUITE_RUNNER']).hexdigest(),
                     'task/guest-runner.py': hashlib.sha256(tasks['GUEST_RUNNER']).hexdigest(),
                     'task/bsp.tar.gz': profile['pins']['bsp_archive_sha256']})
    if candidate_context is not None:
        candidate_context.verify()
        candidate = dict(descriptor=candidate_context.descriptor_reference, inputs=candidate_context.references())
        require(manifest.get('candidate_input_context') == candidate,
                'Executed candidate subject set differs from selected candidate context')
        expected['task/candidate-input-context.json'] = candidate['descriptor']['sha256']
        expected.update({'task/candidate-locks/' + name: item['sha256']
                         for name, item in candidate['inputs'].items()})
    else:
        require(manifest.get('candidate_input_context') is None, 'Retained tooling mode cannot accept candidate subjects')
    names = set()
    with tarfile.open(archive_path) as archive:
        for member in archive:
            require(member.isfile() and member.name in expected and member.name not in names,
                    'Unexpected or duplicate execution archive member: ' + member.name)
            names.add(member.name)
            require(hashlib.file_digest(archive.extractfile(member), 'sha256').hexdigest() == expected[member.name],
                    'Executed archive bytes differ: ' + member.name)
    require(names == set(expected), 'Executed source archive is incomplete')
    return dict(source_manifest=reference(root, manifest_path), source_archive=reference(root, archive_path),
                run_summary=reference(root, summary_path))


def runtime_report(root, path, metadata_path, archive_path, previous, profile, compat):
    report = read(path)
    passed(report, 'offline-assembled-root')
    false_flags(report, 'physical_boot_qualified', 'hardware_qualified', 'battery_qualified')
    count = checks(report, 'Independent retained runtime verification')
    require(report.get('passed_checks') == count and report.get('failed_checks') == 0, 'Runtime check counts disagree')
    require(report.get('packages') == compat['installed_packages'], 'Runtime package inventory changed')
    metadata = read(metadata_path)
    require(metadata.get('profile_sha256') == sha(root / 'image/profiles/tyrell-zero.json')
            and metadata.get('locks_sha256') == {name: sha(root / 'locks' / name) for name in LOCKS[1:]},
            'Retained activation metadata differs from current selected profile/runtime locks')
    require(path.parent == metadata_path.parent == archive_path.parent, 'Runtime report inputs must share the fresh report directory')
    old_metadata_path = bound_reference(root, previous['runtime_metadata'])
    require(metadata == read(old_metadata_path), 'Retained activation metadata changed')
    require(isinstance(metadata.get('job_id'), str) and metadata['job_id'], 'Retained activation job identity is missing')
    # A verify-only run deliberately preserves the activated root's job ID.
    # The fresh output directory must not be mistaken for a fresh activation.
    require(path.parent.name != metadata['job_id'], 'A fresh retained-activation recheck directory is required')
    expected = {
        'image/zero_activation.py', 'image/verify-zero.py', 'image/profiles/tyrell-zero.json',
        'packages/tyrell-zero-session/src/state.py', 'packages/tyrell-zero-store/activate-image.py',
        'packages/tyrell-zero-store/guard.py', profile['contracts']['hardware']['path'],
        profile['contracts']['power']['path'], *(str(Path('locks') / name) for name in LOCKS[1:])}
    identities = {name: sha(root / name) for name in expected}
    apps = read(root / 'locks/tyrell-zero-apps.json')
    native = bound_reference(root, dict(path=apps['qualification']['input_path'],
                                        sha256=apps['qualification']['sha256'], bytes=apps['qualification']['bytes']))
    identities.update({'image-metadata.json': sha(metadata_path), 'pre-image-qualification.json': sha(native)})
    with tarfile.open(regular(archive_path)) as archive:
        names = set()
        for member in archive:
            name = PurePosixPath(member.name)
            require(member.isfile() and not name.is_absolute() and str(name) == member.name
                    and '..' not in name.parts and member.name not in names, 'Unsafe or duplicate runtime qualifier input')
            names.add(member.name)
            require(member.name in identities, 'Unexpected runtime qualifier input: ' + member.name)
            require(hashlib.file_digest(archive.extractfile(member), 'sha256').hexdigest() == identities[member.name],
                    'Runtime verifier executed different input: ' + member.name)
    require(names == set(identities), 'Runtime qualifier archive is incomplete')
    return report, metadata, count


def prepare_report(root, path, profile, files, pipeline, *, candidate_context=None):
    prep = read(path)
    passed(prep, 'captured-vendor-preparation')
    require(prep.get('schema') == 1 and prep.get('stage2_export') is True and prep.get('offline_apt') is True
            and prep.get('custom_install_order') == ['store-diversion', 'custom-debs', 'runtime-detach', 'activation'],
            'Captured preparation contract differs')
    false_flags(prep, 'image_build_performed', 'physical_hardware_qualified', 'device_access')
    require(prep.get('profile_sha256') == sha(root / 'image/profiles/tyrell-zero.json'), 'Prepared profile changed')
    command = prep.get('command')
    require(isinstance(command, list) and len(command) == 5, 'Prepared source command is incomplete')
    vendor = Path(command[2]); capture = vendor.parents[2]
    require(vendor.is_absolute() and vendor == vendor.resolve() and vendor.is_dir()
            and vendor == capture / 'input/vendor/pi-gen'
            and Path(command[1]) == capture / 'input/image/prepare-zero.py'
            and Path(command[3]) == capture / 'input/assets'
            and Path(command[4]) == capture / 'input/image-metadata.json', 'Recorded prepared source paths differ')
    require(sha(capture / 'runner-prepare.json') == sha(path), 'Copied preparation report differs')
    bundle = capture / 'image-input.tar'
    require(prep.get('bundle_sha256') == sha(bundle), 'Prepared capture archive changed')
    captured = pipeline['verify_bundle'](bundle)
    require(captured.get('capture_sha256') == prep.get('capture_sha256')
            and captured.get('profile_sha256') == prep['profile_sha256'], 'Prepared capture identity differs')
    captured_files = {name: identity['sha256'] for name, identity in captured['files'].items()
                      if name.startswith(('image/', 'builder/', *PACKAGE_PREFIXES))
                      or name in {'scripts/builder', profile['lock_paths']['seed_apt']}}
    require(prep.get('files_sha256') == captured_files and captured_files
            and all(files.get(name) == identity for name, identity in captured_files.items()),
            'Prepared source differs from tested source')
    roles = {'tyrell-zero-apt.json': 'apt', 'tyrell-zero-apps.json': 'apps',
             'tyrell-zero-native-compat.json': 'native_compat'}
    for name in (*LOCKS[1:], 'tyrell-zero-seed-apt.json'):
        identity = (candidate_context.sha256(roles[name]) if candidate_context is not None and name in roles
                    else sha(root / 'locks' / name))
        require(prep['locks_sha256'].get(name) == identity, 'Preparation uses different lock: ' + name)
    if candidate_context is not None:
        candidate_context.verify()
        require(prep.get('pre_image_candidate') is True and prep.get('candidate_inputs_unchanged') is True
                and prep.get('candidate_input_context') == dict(descriptor=candidate_context.descriptor_reference,
                                                               inputs=candidate_context.references())
                and captured.get('pre_image_candidate') is True
                and captured.get('input_context') == candidate_context.descriptor_reference,
                'Prepared candidate context is missing, changed or differs from capture')
    else:
        require(prep.get('pre_image_candidate') is not True and captured.get('pre_image_candidate') is not True,
                'Retained preparation mode cannot accept candidate subjects')
    require(prep.get('log_sha256') == sha(capture / 'prepare.log'), 'Preparation log changed')
    if (path.parent / 'prepare.log').exists():
        require(prep['log_sha256'] == sha(path.parent / 'prepare.log'), 'Copied preparation log changed')
    require(prep.get('prepared_source_sha256') == sha(vendor / 'tyrell-prepared.json'), 'Prepared recipe report changed')
    prepared = read(vendor / 'tyrell-prepared.json')
    require(prepared.get('profile_id') == 'tyrell-zero' and prepared.get('stages') == ['stage0', 'stage1', 'stage2']
            and prep.get('prepared_files_sha256') and prep['prepared_files_sha256'] == prepared.get('prepared_files_sha256'),
            'Prepared file inventory is missing or differs from recipe report')
    for name, identity in prep['prepared_files_sha256'].items():
        require(sha(repository_path(vendor, name)) == identity, 'Generated prepared source changed: ' + name)
    install = regular(vendor / 'stage2/99-tyrell/00-run.sh').read_text()
    positions = [install.index(marker) for marker in ('activate-image.py prepare', 'apt-get install -y --no-install-recommends',
                 'zero_activation.py --prepare-runtime', 'zero_activation.py --root')]
    require(positions == sorted(positions), 'Prepared custom installation order differs')
    stage2 = regular(vendor / 'stage2/prerun.sh').read_text()
    require('${TYRELL_APT_BASE:?Frozen APT server missing}' in stage2 and 'TYRELL_FROZEN_APT' in stage2
            and not os.path.lexists(vendor / 'stage2/SKIP_IMAGES')
            and not os.path.lexists(vendor / 'stage4/99-tyrell'), 'Prepared stage/export/repository policy differs')
    launcher = prep.get('launcher')
    require(isinstance(launcher, dict) and launcher.get('path') == 'builder/zero-tooling-prepare.py'
            and launcher.get('sha256') == files.get('builder/zero-tooling-prepare.py'), 'Preparation launcher binding differs')
    require(prep.get('retained_locks_unchanged') is True and prep.get('retained_locks_sha256') == {
        str(Path('locks') / name): sha(root / 'locks' / name) for name in (*LOCKS, 'tyrell-zero-seed-apt.json', Path(BUILD).name)},
        'Preparation changed selected lock bytes')
    return prep


def native_reports(root, smoke_path, bsp_path, profile, compat, *, candidate_context=None):
    smoke = read(smoke_path)
    passed(smoke, 'actual-zero-wrapper-failure-fixtures-only')
    false_flags(smoke, 'full_image_build', 'runtime_image_qualification', 'service_activation',
                'device_access', 'physical_hardware_qualified')
    count = checks(smoke, 'Actual wrapper failure/interruption fixtures')
    for field, name in [('runner_sha256', 'image/run-zero-job.py'), ('pipeline_sha256', 'image/zero_pipeline.py'),
                        ('smoke_helper_sha256', 'builder/zero-pipeline-smoke.py')]:
        require(smoke.get(field) == sha(root / name), 'Runner fixture belongs to changed source: ' + name)
    require(bool(smoke.get('jobs')), 'Runner fixture has no actual jobs')
    bsp = read(bsp_path)
    passed(bsp, 'two-fixed-path-bsp-builds-in-private-disposable-overlay-roots')
    false_flags(bsp, 'full_image_build', 'service_activation', 'device_access', 'physical_hardware_qualified')
    require(all(bsp.get(name) is True for name in ('retained_bsp_payload_unchanged', 'retained_package_database_unchanged',
                'retained_sampled_headers_unchanged', 'live_builder_dpkg_unchanged')), 'BSP replay changed retained/live state')
    compat_sha = (candidate_context.sha256('native_compat') if candidate_context is not None
                  else sha(root / 'locks/tyrell-zero-native-compat.json'))
    require(bsp.get('native_compat_sha256') == compat_sha
            and bsp.get('source_archive_sha256') == profile['pins']['bsp_archive_sha256']
            and bsp.get('helper_sha256') == sha(root / 'builder/zero-bsp-check.py'), 'BSP replay input identity differs')
    worker = bsp.get('worker', {}); runs = worker.get('runs', [])
    require(worker.get('status') == 'passed' and worker.get('two_rebuilds_identical') is True and len(runs) == 2,
            'BSP replay requires two identical successful builds')
    prefix = '/usr/lib/modules/' + profile['pins']['kernel_release'] + '/extra/'
    expected = {name: value for name, value in compat['protected_files'].items()
                if (name.startswith(prefix) and '.ko' in name)
                or (name.startswith('/boot/firmware/overlays/') and name.endswith('.dtbo'))}
    for run in runs:
        require(run.get('status') == 'passed' and run.get('build_returncode') == 0
                and run.get('outputs') == expected, 'BSP replay differs from retained frozen runtime')
    modules = sum(name.startswith(prefix) for name in expected); overlays = len(expected) - modules
    require(modules > 0 and overlays > 0 and bsp.get('module_count') == modules and bsp.get('overlay_count') == overlays,
            'BSP replay output counts disagree')
    return count, modules, overlays


def bind(args, root=ROOT):
    root = Path(root).resolve()
    output = fresh_output(root, args.output)
    proposal_path = fresh_output(root, args.build_lock_proposal)
    require(output != proposal_path, 'Proof and proposal outputs must differ')
    profiles = runpy.run_path(str(root / 'image/profiles.py'))
    pipeline = runpy.run_path(str(root / 'image/zero_pipeline.py'))
    runpy.run_path(str(root / 'image/zero-lock.py'))['validate_inputs'](root)
    profile = profiles['load_profile'](root=root)
    require('bsp_variant' not in profile, 'Tooling refresh only accepts the unchanged baseline BSP')
    build = read(root / BUILD)
    previous_path = bound_reference(root, build['pipeline_qualification']); previous = read(previous_path)
    passed(previous, 'pre-image-pipeline')
    lock_hashes = {name: sha(root / 'locks' / name) for name in LOCKS}
    require(previous.get('locks_sha256') == lock_hashes, 'Tooling refresh cannot change selected source/runtime locks')
    apps = read(root / 'locks/tyrell-zero-apps.json')
    compat = read(root / 'locks/tyrell-zero-native-compat.json')
    require(build.get('packages') == {item['Package']: item['Version'] for item in apps['packages']},
            'Tooling refresh cannot change selected package versions')
    host_path = regular(args.host_report); host = host_report(root, host_path); files = host['files_sha256']
    require(required_files(profile).issubset(files), 'Host implementation proof omits critical inputs')
    unchanged_native_sources(files, previous)
    require(BUILD not in files and 'locks/tyrell-zero-session-source.json' not in files,
            'Qualification pointers must not create proof hash cycles')
    paths = {key: regular(getattr(args, key)) for key in
             ('runtime_report', 'runtime_metadata', 'runtime_input_archive', 'prepare_report', 'smoke_report', 'bsp_report')}
    envelope = execution_envelope(root, host_path, host, profile, paths['smoke_report'], paths['bsp_report'])
    runtime, metadata, runtime_count = runtime_report(root, paths['runtime_report'], paths['runtime_metadata'],
                                                     paths['runtime_input_archive'], previous, profile, compat)
    prepare_report(root, paths['prepare_report'], profile, files, pipeline)
    smoke_count, modules, overlays = native_reports(root, paths['smoke_report'], paths['bsp_report'], profile, compat)
    # The previous native package proof remains the producer of these packages;
    # this invocation refreshes the independent verifier and pipeline tooling.
    source = read(root / 'locks/tyrell-zero-session-source.json')
    require(source.get('complete') is True and source.get('runtime_closure_sha256') == lock_hashes[LOCKS[3]]
            and source.get('native_qualification_sha256') == apps['qualification']['sha256'], 'Selected native/source qualification changed')
    proof = dict(schema=1, profile='tyrell-zero', scope='pre-image-pipeline', refresh_kind=REFRESH, status='passed',
                 qualified_date=datetime.now(timezone.utc).date().isoformat(),
                 tests=dict(host='passed', runner_prepare='passed', runtime_root='passed', runner_failure='passed', bsp_replay='passed'),
                 files_sha256=files, locks_sha256=lock_hashes,
                 runtime_verification=reference(root, paths['runtime_report']), runtime_metadata=reference(root, paths['runtime_metadata']),
                 runtime_input_archive=reference(root, paths['runtime_input_archive']),
                 host_tests=reference(root, host_path), runner_prepare=reference(root, paths['prepare_report']),
                 runner_failure_fixture=reference(root, paths['smoke_report']), bsp_replay=reference(root, paths['bsp_report']),
                 previous_qualification=reference(root, previous_path), previous_build_lock_sha256=sha(root / BUILD),
                 runtime_check_count=runtime_count, host_test_count=host['total_tests'], host_skipped_count=0,
                 native_runner_assertion_count=smoke_count, bsp_modules_per_replay=modules, bsp_overlays_per_replay=overlays,
                 selected_seed_lock_sha256=sha(root / profile['lock_paths']['seed_apt']),
                 host_execution=envelope,
                 retained_activation_job_id=metadata['job_id'], fresh_native_build=False, fresh_source_stage_replay=False,
                 fresh_runtime_activation=False, full_image_built=False, exported_image_qualified=False,
                 hardware_qualified=False, battery_qualified=False, device_access=False, sd_card_access=False,
                 limitations=['Rechecks the unchanged retained activated runtime with the current independent verifier.',
                              'Does not replace the historical native build, source-stage replay or runtime activation evidence.',
                              'Runner fixtures deliberately fail or are interrupted; no successful image build is claimed.',
                              'Physical boot, peripherals, expansion and battery acceptance remain separate.'])
    proposal = copy.deepcopy(build)
    proposal.update(milestone='baseline-tooling-refresh',
                    qualification='Current captured preparation, Linux ARM64 fixture suites, actual runner failures, two baseline BSP replays and independent retained-runtime recheck passed. Selected source, runtime and package locks remain unchanged. No fresh activation, native package build, image or physical acceptance is claimed.',
                    pipeline_qualification=dict(path=str(output.relative_to(root)), sha256=hashlib.sha256((json.dumps(proof, indent=2) + '\n').encode()).hexdigest()),
                    full_image_built=False, hardware_qualified=False, battery_qualified=False)
    # Both outputs are proposals. Canonical locks remain byte-identical here.
    write_new(output, proof)
    write_new(proposal_path, proposal)
    return dict(status='bound-not-selected', proof=str(output), build_lock_proposal=str(proposal_path),
                previous_build_lock_sha256=proof['previous_build_lock_sha256'], hardware_qualified=False)


def select(args, root=ROOT):
    with selection_transaction(root):
        return _select_locked(args, root)


def _select_locked(args, root):
    root = Path(root).resolve(); build_path = regular(root / BUILD)
    require(SHA.fullmatch(args.expected_build_lock_sha256 or ''), 'Expected selected build-lock hash is required')
    require(sha(build_path) == args.expected_build_lock_sha256, 'Selected build lock changed before selection')
    proposal_path = regular(args.build_lock_proposal)
    proposal_bytes = proposal_path.read_bytes(); proposal = read_bytes(proposal_bytes)
    proof_path = bound_reference(root, proposal['pipeline_qualification']); proof = read(proof_path)
    require(proof.get('refresh_kind') == REFRESH and proof.get('previous_build_lock_sha256') == sha(build_path),
            'Proposal does not refresh the selected build lock')
    passed(proof, 'pre-image-pipeline')
    require(proof.get('tests') == dict(host='passed', runner_prepare='passed', runtime_root='passed',
                                     runner_failure='passed', bsp_replay='passed'), 'Incomplete refresh tests')
    false_flags(proof, 'fresh_native_build', 'fresh_source_stage_replay', 'fresh_runtime_activation',
                'full_image_built', 'exported_image_qualified', 'hardware_qualified', 'battery_qualified',
                'device_access', 'sd_card_access')
    previous = read(build_path); expected = copy.deepcopy(previous)
    for name in ('milestone', 'qualification', 'pipeline_qualification', 'full_image_built', 'hardware_qualified', 'battery_qualified'):
        expected[name] = proposal.get(name)
    require(proposal == expected, 'Proposal changes unrelated build-lock fields')
    false_flags(proposal, 'full_image_built', 'hardware_qualified', 'battery_qualified')
    verify_files(root, proof.get('files_sha256'))
    require(proof.get('locks_sha256') == {name: sha(root / 'locks' / name) for name in LOCKS}, 'Selected source/runtime lock changed')
    for key in ('runtime_verification', 'runtime_metadata', 'runtime_input_archive', 'host_tests', 'runner_prepare',
                'runner_failure_fixture', 'bsp_replay', 'previous_qualification'):
        bound_reference(root, proof[key])
    require(previous.get('pipeline_qualification') == {
        'path': proof['previous_qualification']['path'], 'sha256': proof['previous_qualification']['sha256']},
        'Previous proof selection changed')
    # Recheck the full report semantics when selecting, even if a proposal and
    # all its hashes were edited together after binding.
    profiles = runpy.run_path(str(root / 'image/profiles.py'))
    profile = profiles['load_profile'](root=root)
    require('bsp_variant' not in profile, 'Tooling refresh only accepts the unchanged baseline BSP')
    pipeline = runpy.run_path(str(root / 'image/zero_pipeline.py'))
    host = host_report(root, bound_reference(root, proof['host_tests']))
    require(required_files(profile).issubset(host['files_sha256']), 'Host implementation proof omits critical inputs')
    unchanged_native_sources(host['files_sha256'], read(bound_reference(root, proof['previous_qualification'])))
    envelope = execution_envelope(root, bound_reference(root, proof['host_tests']), host, profile,
        bound_reference(root, proof['runner_failure_fixture']), bound_reference(root, proof['bsp_replay']))
    require(proof.get('host_execution') == envelope, 'Refresh execution envelope differs')
    compat = read(root / 'locks/tyrell-zero-native-compat.json')
    _, metadata, count = runtime_report(root, bound_reference(root, proof['runtime_verification']),
        bound_reference(root, proof['runtime_metadata']), bound_reference(root, proof['runtime_input_archive']),
        read(bound_reference(root, proof['previous_qualification'])), profile, compat)
    prepare_report(root, bound_reference(root, proof['runner_prepare']), profile, host['files_sha256'], pipeline)
    assertions, modules, overlays = native_reports(root, bound_reference(root, proof['runner_failure_fixture']),
        bound_reference(root, proof['bsp_replay']), profile, compat)
    require(proof.get('files_sha256') == host['files_sha256'] and proof.get('runtime_check_count') == count
            and proof.get('host_test_count') == host['total_tests'] and proof.get('host_skipped_count') == 0
            and proof.get('native_runner_assertion_count') == assertions and proof.get('bsp_modules_per_replay') == modules
            and proof.get('bsp_overlays_per_replay') == overlays and proof.get('retained_activation_job_id') == metadata['job_id'],
            'Refresh proof summary differs from actual reports')
    backup = fresh_output(root, args.previous_build_lock_output)
    original = build_path.read_bytes()
    with backup.open('xb') as stream:
        stream.write(original); stream.flush(); os.fsync(stream.fileno())
    require(sha(build_path) == args.expected_build_lock_sha256, 'Selected build lock changed during selection')
    replaced = False
    try:
        atomic_bytes(build_path, proposal_bytes, expected_sha256=args.expected_build_lock_sha256)
        replaced = True
        inspected = profiles['inspect_profile'](root=root)
        require(inspected.get('build_ready') is True,
                'Authoritative profile validation failed: ' + json.dumps(inspected.get('blockers')))
    except BaseException as error:
        if replaced:
            require(build_path.read_bytes() == proposal_bytes,
                    'Concurrent build-lock change preserved; rollback refused after: ' + str(error))
            atomic_bytes(build_path, original, expected_sha256=hashlib.sha256(proposal_bytes).hexdigest())
        raise
    return dict(status='selected', proof=str(proof_path), previous_build_lock=str(backup), profile_build_ready=True,
                hardware_qualified=False, full_image_built=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='action', required=True)
    binding = commands.add_parser('bind', allow_abbrev=False)
    for name in ('runtime-report', 'runtime-metadata', 'runtime-input-archive', 'host-report', 'prepare-report',
                 'smoke-report', 'bsp-report', 'output', 'build-lock-proposal'):
        binding.add_argument('--' + name, type=Path, required=True)
    selection = commands.add_parser('select', allow_abbrev=False)
    selection.add_argument('--build-lock-proposal', type=Path, required=True)
    selection.add_argument('--expected-build-lock-sha256', required=True)
    selection.add_argument('--previous-build-lock-output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps((bind if args.action == 'bind' else select)(args), sort_keys=True))


if __name__ == '__main__':
    main()
