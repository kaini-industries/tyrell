#!/usr/bin/env python3
"""Qualify fresh baseline image activation while retaining frozen native inputs.

This is separate from zero-tooling-bind's unchanged-activation recheck. Binding
creates proposals only; selection preserves the old build lock and revalidates
the complete evidence graph before the authoritative profile gate.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import tarfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
COMMON = runpy.run_path(str(ROOT / 'builder/zero-tooling-bind.py'))
BUILD, LOCKS = COMMON['BUILD'], COMMON['LOCKS']
REFRESH = 'baseline-activation-refresh'
SHA = COMMON['SHA']
require, regular, sha, read = (COMMON[name] for name in ('require', 'regular', 'sha', 'read'))
reference, bound_reference = (COMMON[name] for name in ('reference', 'bound_reference'))
repository_path, fresh_output = (COMMON[name] for name in ('repository_path', 'fresh_output'))
write_new, passed, false_flags = (COMMON[name] for name in ('write_new', 'passed', 'false_flags'))
TESTS = dict(host='passed', runner_prepare='passed', runtime_root='passed', runner_failure='passed', bsp_replay='passed')
STAMP = re.compile(r'[0-9]{8}T[0-9]{6,12}Z-[a-f0-9]{8}\Z')


def unchanged_inputs(root, files, previous, profile):
    """The new mode may change activation, never its native/OS producers."""
    selected = {name: identity for name, identity in files.items()
                if name.startswith(COMMON['PACKAGE_PREFIXES'])}
    retained = {name: identity for name, identity in previous.get('files_sha256', {}).items()
                if name.startswith(COMMON['PACKAGE_PREFIXES'])}
    require(selected and selected == retained, 'Activation refresh cannot change retained native package sources')
    fixed = {'image/apt-lock.py', 'image/prepare-vendor.py', 'image/profiles/tyrell-zero.json',
             profile['lock_paths']['seed_apt']}
    fixed.update(item['path'] for item in profile['vendor_inputs'].values())
    fixed.update(item['path'] for item in profile['contracts'].values())
    require(all(files.get(name) == previous.get('files_sha256', {}).get(name) == sha(root / name)
                for name in fixed), 'Activation refresh cannot change profile, vendor, seed or OS producers')


def retained_evidence(root, item):
    require(isinstance(item, dict) and isinstance(item.get('input_path'), str)
            and item.get('filename') == Path(item['input_path']).name
            and not any(part.startswith('.env') or part in {'.git', '.aws', '.agents', '.codex', 'device-results'}
                        for part in PurePosixPath(item['input_path']).parts), 'Unsafe capture evidence reference')
    return bound_reference(root, dict(path=item['input_path'], sha256=item.get('sha256'), bytes=item.get('bytes')))


def packages(value):
    require(isinstance(value, list) and value, 'Missing candidate package identities')
    rows = []
    for row in value:
        require(isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k]
                for k in ('Package', 'Version', 'Architecture', 'sha256'))
                and SHA.fullmatch(row['sha256']) and type(row.get('bytes')) is int and row['bytes'] > 0,
                'Invalid candidate package byte identity')
        rows.append((row['Package'], row['Version'], row['Architecture'], row['sha256'], row['bytes']))
    require(len({row[:3] for row in rows}) == len(rows), 'Duplicate candidate package identity')
    return sorted(rows)


def capture_execution(root, directory, profile, apps, fixed_paths, previous_build_input):
    """Bind the actual capture producer and the bytes used by privileged actions."""
    path = regular(directory / 'capture-execution.json')
    witness = read(path)
    job = '/var/tmp/tyrell-zero-lock-' + directory.name
    require(type(witness.get('schema')) is int and witness['schema'] == 1
            and witness.get('kind') == 'zero-runtime-capture-execution' and witness.get('status') == 'passed'
            and witness.get('guest_job') == job and witness.get('guest_root') == job + '/rootfs'
            and witness.get('write_locks_requested') is False and witness.get('inputs_unchanged') is True
            and witness.get('guest_inputs_verified_before_actions') is True
            and witness.get('guest_inputs_unchanged_after_actions') is True
            and witness.get('actions_completed') == ['authenticate-greetd', 'prepare', 'install', 'install-custom', 'snapshot-native']
            and not witness.get('error'), 'Capture execution witness did not complete unchanged frozen inputs')
    false_flags(witness, 'image_built', 'hardware_qualified', 'device_access')
    require(witness.get('build_lock_input_start') == previous_build_input == witness.get('build_lock_input_end'),
            'Capture prior build-lock invocation provenance differs')
    for key in ('host_seed_repository', 'repository_output'):
        value = witness.get(key)
        require(isinstance(value, str) and Path(value).is_absolute() and Path(value) == Path(value).resolve(),
                'Capture execution host path is not canonical: ' + key)
    require(witness['repository_output'] != witness['host_seed_repository'], 'Capture output cannot replace the seed repository')
    for key in ('retained_root', 'guest_seed_repository'):
        value = witness.get(key)
        require(isinstance(value, str) and value.startswith('/var/tmp/') and '..' not in PurePosixPath(value).parts
                and '\\' not in value and '\0' not in value, 'Capture execution guest source path differs: ' + key)
    transferred = witness.get('guest_inputs')
    require(isinstance(transferred, dict) and isinstance(transferred.get('greetd.deb'), dict), 'Transferred capture input inventory missing')
    greetd_key = transferred['greetd.deb'].get('input_path')
    require(isinstance(greetd_key, str), 'Transferred greetd input path missing')
    greetd = regular(repository_path(root, greetd_key))
    roles = {item['Package']: item for item in apps['packages']}
    require({'tyrell-status', 'tyrell-zero-power-policy', 'tyrell-zero-session', 'tyrell-zero-store'} == set(roles),
            'Capture requires the four retained custom package roles')
    native = retained_evidence(root, apps['qualification'])
    arguments = SimpleNamespace(integration_artifacts=native.parent,
        status_deb=regular(repository_path(root, roles['tyrell-status']['input_path'])),
        power_deb=regular(repository_path(root, roles['tyrell-zero-power-policy']['input_path'])),
        greetd_deb=greetd, seed_repository=Path(witness['host_seed_repository']))
    producer = runpy.run_path(str(root / 'builder/zero-lock.py'))
    expected_inputs = producer['capture_input_manifest'](arguments)
    require(isinstance(expected_inputs, dict) and expected_inputs
            and witness.get('inputs_start') == expected_inputs == witness.get('inputs_end'),
            'Capture producer/source input identities differ from current frozen inputs')
    required = {'builder/zero-lock.py', 'builder/zero-lock-guest.py', 'image/apt-lock.py', 'image/zero-lock.py',
                'scripts/builder', 'image/profiles.py', 'image/profiles/tyrell-zero.json',
                profile['lock_paths']['seed_apt'], 'locks/tyrell-zero-greetd.json',
                *(str(Path('locks') / name) for name in LOCKS),
                apps['qualification']['input_path'], *(item['input_path'] for item in apps['packages'])}
    require(BUILD not in expected_inputs and required.issubset(expected_inputs),
            'Capture producer manifest omits required source/native inputs or includes a build-pointer cycle')
    for key, row in expected_inputs.items():
        require(isinstance(row, dict) and row.get('path') == key and SHA.fullmatch(row.get('sha256', ''))
                and type(row.get('bytes')) is int and row['bytes'] >= 0, 'Invalid capture producer input identity')
        source = regular(Path(key) if Path(key).is_absolute() else repository_path(root, key))
        require(sha(source) == row['sha256'] and source.stat().st_size == row['bytes'], 'Capture producer input changed: ' + key)
    expected_transfers = {}
    for source, destination in producer['capture_transfer_files'](arguments, profile):
        source = regular(source)
        key = str(source.relative_to(root)) if source.is_relative_to(root) else str(source)
        require(isinstance(destination, str) and destination not in expected_transfers and key in expected_inputs,
                'Invalid or unbound privileged capture transfer')
        expected_transfers[destination] = dict(input_path=key, sha256=expected_inputs[key]['sha256'], bytes=expected_inputs[key]['bytes'])
    require(transferred == expected_transfers, 'Privileged capture transfers differ from selected producer inputs')
    receipts = {}
    for field, phase in [('guest_inputs_before', 'before-actions'), ('guest_inputs_after', 'after-actions')]:
        target = bound_reference(root, witness.get(field))
        require(target.parent == directory and target.name == ('guest-inputs-before.json' if phase == 'before-actions' else 'guest-inputs-after.json'),
                'Capture guest input verification belongs to another job')
        record = read(target)
        expected = {name: dict(sha256=row['sha256'], bytes=row['bytes'], uid=0, gid=0, mode=0o444, nlink=1)
                    for name, row in expected_transfers.items()}
        require(type(record.get('schema')) is int and record['schema'] == 1
                and record.get('kind') == 'zero-runtime-capture-input-verification' and record.get('guest_job') == job
                and record.get('phase') == phase
                and json.dumps(record.get('inputs'), sort_keys=True) == json.dumps(expected, sort_keys=True)
                and record.get('platform', {}).get('system') == 'Linux'
                and record.get('platform', {}).get('machine') in ('aarch64', 'arm64'),
                'Privileged capture input verification failed or changed')
        receipts[field] = reference(root, target)
    generated = witness.get('generated_locks', {})
    require(isinstance(generated, dict) and set(generated) == set(LOCKS[1:]), 'Capture generated lock inventory differs')
    for name, item in generated.items():
        require(bound_reference(root, item) == directory / 'locks' / name, 'Capture generated lock reference differs')
    artifacts = witness.get('artifacts', {})
    require(isinstance(artifacts, dict) and artifacts, 'Capture output artifact inventory missing')
    actual = {}
    for target in directory.rglob('*'):
        require(not target.is_symlink(), 'Capture output contains a symlink')
        if target.is_file() and target != path:
            actual[str(target.relative_to(directory))] = reference(root, target)
    require(artifacts == actual and set(fixed_paths).issubset(artifacts), 'Capture output witness is incomplete or changed')
    for name, item in artifacts.items():
        require(bound_reference(root, item) == directory / name, 'Capture output reference differs')
    return dict(witness=reference(root, path), previous_build_lock_input=previous_build_input, **receipts)


def capture_reports(root, directory, profile, apt, apps, compat, previous_build_input):
    directory = Path(directory)
    require(directory.is_absolute() and directory == directory.resolve() and directory.is_dir()
            and directory.parent == root / 'artifacts/tyrell-zero-locks'
            and STAMP.fullmatch(directory.name), 'Fresh canonical runtime capture directory required')
    names = ['installed-system.json', 'installed-with-apps.json', 'system-qualification.json',
             'greetd-authentication.json', 'transaction.json', 'custom-install.txt', 'custom-apt-check.txt',
             'live-builder-packages-before.txt', 'live-builder-packages-after.txt',
             'locks/tyrell-zero-apt.json', 'locks/tyrell-zero-apps.json', 'locks/tyrell-zero-native-compat.json']
    paths = {name: regular(directory / name) for name in names}
    installed = read(paths['installed-system.json'])
    require(installed == apt['installed'], 'Fresh capture system package inventory drifted')
    with_apps = read(paths['installed-with-apps.json'])
    require(isinstance(with_apps, list) and all(isinstance(row, list) and len(row) == 3
            and all(isinstance(value, str) and value for value in row) for row in with_apps)
            and len({row[0] for row in with_apps}) == len(with_apps), 'Invalid fresh custom package inventory')
    require({name: dict(Version=version, Architecture=arch) for name, version, arch in with_apps}
            == compat['installed_packages'], 'Fresh capture custom package inventory drifted')
    system = read(paths['system-qualification.json'])
    require(type(system.get('schema')) is int and system['schema'] == 1 and system.get('scope') == 'real-isolated-stage2-system-runtime'
            and system.get('apt_check') == 'passed' and system.get('dpkg_audit') == 'clean'
            and system.get('installed_count') == len(installed)
            and system.get('installed_sha256') == sha(paths['installed-system.json'])
            and system.get('seed_apt_lock_sha256') == sha(root / profile['lock_paths']['seed_apt']),
            'Fresh capture system qualification did not pass')
    false_flags(system, 'image_build', 'hardware_qualified')
    seed = read(root / profile['lock_paths']['seed_apt'])
    require(system.get('retained_stage2_installed_count') == len(seed['installed_stages']['stage2']),
            'Fresh capture belongs to another retained stage2 inventory')
    transaction = read(paths['transaction.json'])
    require(system.get('transaction') == transaction and transaction.get('retained_stage2_inventory_verified') is True
            and transaction.get('seed_lock_sha256') == system['seed_apt_lock_sha256'], 'Capture transaction identity differs')
    log_names = {'apt-update.txt', 'apt-simulation.txt', 'dpkg-install.txt', 'apt-check.txt', 'dpkg-audit.txt'}
    logs = system.get('logs_sha256', {})
    require(isinstance(logs, dict) and set(logs) == log_names, 'Fresh capture log inventory is incomplete')
    for name in sorted(log_names):
        paths[name] = regular(directory / name)
        require(logs[name] == sha(paths[name]), 'Fresh capture log changed: ' + name)
    require(not paths['dpkg-audit.txt'].read_text().strip(), 'Fresh capture dpkg audit is not clean')
    require(sha(paths['live-builder-packages-before.txt']) == sha(paths['live-builder-packages-after.txt']),
            'Fresh capture changed live builder packages')
    auth = read(paths['greetd-authentication.json'])
    require(system.get('greetd_authentication_sha256') == sha(paths['greetd-authentication.json'])
            and auth.get('package_sha256_verified') is True
            and auth.get('method') == apt['greetd_authentication']['method']
            and auth.get('package') == apt['greetd_authentication']['package'], 'Fresh greetd authentication differs')
    candidate = read(paths['locks/tyrell-zero-apt.json'])
    runpy.run_path(str(root / 'image/zero-lock.py'))['validate'](candidate)
    require(candidate.get('installed') == apt['installed'] and candidate.get('stages') == apt['stages']
            and packages(candidate.get('packages')) == packages(apt['packages'])
            and all(candidate.get(k) == apt.get(k) for k in ('schema', 'kind', 'profile', 'architecture', 'complete', 'seed_apt_lock_sha256', 'trust')),
            'Candidate APT package bytes/stages drifted')
    solver = candidate.get('solver_evidence', {})
    require(candidate.get('greetd_authentication') == auth and solver.get('receipt') == system
            and solver.get('receipt_sha256') == sha(paths['system-qualification.json'])
            and solver.get('apt_check') == 'passed' and solver.get('dpkg_audit') == 'clean', 'Candidate APT evidence differs')
    candidate_apps = read(paths['locks/tyrell-zero-apps.json'])
    require({k: v for k, v in candidate_apps.items() if k != 'evidence'}
            == {k: v for k, v in apps.items() if k != 'evidence'}, 'Candidate native package/qualification drifted')
    require(isinstance(candidate_apps.get('evidence'), list) and candidate_apps['evidence'], 'Candidate native evidence is missing')
    evidence = {}
    for item in candidate_apps['evidence']:
        target = retained_evidence(root, item)
        evidence[str(target.relative_to(root))] = reference(root, target)
    candidate_compat = read(paths['locks/tyrell-zero-native-compat.json'])
    require(candidate_compat.get('system_qualification_sha256') == sha(paths['system-qualification.json'])
            and {k: v for k, v in candidate_compat.items() if k != 'system_qualification_sha256'}
            == {k: v for k, v in compat.items() if k != 'system_qualification_sha256'}, 'Candidate compatibility maps drifted')
    execution = capture_execution(root, directory, profile, apps, paths, previous_build_input)
    return dict(path=str(directory.relative_to(root)), guest_root='/var/tmp/tyrell-zero-lock-' + directory.name + '/rootfs',
                reports={name: reference(root, path) for name, path in sorted(paths.items())},
                native_evidence=dict(sorted(evidence.items())), execution=execution)


def apt_templates(prep):
    vendor = Path(prep['command'][2])
    bundle = vendor.parents[2] / 'image-input.tar'
    expected = {}
    with tarfile.open(regular(bundle)) as archive:
        for name in ('debian.sources', 'raspi.sources'):
            members = [m for m in archive.getmembers() if m.name == 'vendor/pi-gen/stage0/00-configure-apt/files/' + name]
            require(len(members) == 1 and members[0].isfile() and members[0].size <= 1024 * 1024,
                    'Prepared pinned APT source template missing or unsafe')
            content = archive.extractfile(members[0]).read().decode('utf-8').replace('RELEASE', 'trixie').encode()
            expected[name] = (hashlib.sha256(content).hexdigest(), len(content))
    return expected


def receipt_policy(root, path, metadata_path, profile, apps, compat, *, candidate_context=None):
    activation = runpy.run_path(str(root / 'image/zero_activation.py'))
    policy, policy_sha, _ = activation['splash_policy']()
    receipt = read(path)
    metadata = read(metadata_path)
    require(type(receipt.get('schema')) is int and receipt['schema'] == 1 and receipt.get('profile_id') == 'tyrell-zero'
            and receipt.get('phase') == 'assembled-root' and receipt.get('complete') is True
            and receipt.get('physical_hardware_qualified') is False and receipt.get('stages') == ['stage0', 'stage1', 'stage2']
            and receipt.get('power_preset') == 'baseline' and receipt.get('profile_sha256') == metadata['profile_sha256']
            and receipt.get('locks_sha256') == metadata['locks_sha256']
            and receipt.get('native_compat_sha256') == (candidate_context.sha256('native_compat') if candidate_context is not None
                                                       else sha(root / 'locks/tyrell-zero-native-compat.json'))
            and receipt.get('source_qualification_sha256') == apps['qualification']['sha256']
            and receipt.get('splash_handoff_policy_sha256') == policy_sha,
            'Fresh activation receipt is old or belongs to different inputs/policy')
    files = receipt.get('files', {})
    require(isinstance(files, dict), 'Activation file closure missing')
    expected = {}
    for name, row in {**policy['files'], **policy['links']}.items():
        expected[name] = {k: v for k, v in row.items() if k != 'bytes'}
    for name, text in policy['consumer_dropins'].items():
        expected[name] = dict(type='file', mode=0o644, uid=0, gid=0, sha256=hashlib.sha256(text.encode()).hexdigest())
    installed_policy = (json.dumps(policy, sort_keys=True, indent=2) + '\n').encode()
    expected[activation['SPLASH_POLICY']] = dict(type='file', mode=0o644, uid=0, gid=0, sha256=hashlib.sha256(installed_policy).hexdigest())
    expected['/etc/tyrell-image.json'] = dict(type='file', mode=0o644, uid=0, gid=0, sha256=sha(metadata_path))
    require(all(files.get(name) == value for name, value in expected.items()), 'Activation receipt omits or changes current splash/metadata closure')
    return receipt


def qualifier_input_verification(root, witness, directory, archive_path, expected, guest_job):
    require(witness.get('qualifier_inputs_verified_before_actions') is True
            and witness.get('qualifier_inputs_unchanged_after_actions') is True,
            'Fresh qualifier did not verify sealed executed input bytes')
    archive = dict(sha256=sha(archive_path), bytes=archive_path.stat().st_size, uid=0, gid=0, mode=0o444, nlink=1)
    members = {name: dict(sha256=digest, bytes=size, uid=0, gid=0, mode=0o444, nlink=1)
               for name, (digest, size) in expected.items()}
    refs = {}
    for field, filename, phase in [('qualifier_inputs_before', 'qualifier-inputs-before.json', 'before-actions'),
                                    ('qualifier_inputs_after', 'qualifier-inputs-after.json', 'after-actions')]:
        target = regular(directory / filename)
        require(witness.get(field) == dict(path=filename, sha256=sha(target), bytes=target.stat().st_size),
                'Fresh qualifier sealed-input receipt identity differs')
        record = read(target)
        require(type(record.get('schema')) is int and record['schema'] == 1
                and record.get('kind') == 'zero-root-qualification-input-verification'
                and record.get('guest_job') == guest_job and record.get('phase') == phase
                and json.dumps(record.get('archive'), sort_keys=True) == json.dumps(archive, sort_keys=True)
                and json.dumps(record.get('members'), sort_keys=True) == json.dumps(members, sort_keys=True)
                and record.get('platform', {}).get('system') == 'Linux'
                and record.get('platform', {}).get('machine') in ('aarch64', 'arm64'),
                'Fresh qualifier executed input verification failed or changed')
        refs[field] = reference(root, target)
    return refs


def fresh_runtime(root, report_path, metadata_path, archive_path, witness_path, receipt_path, capture, profile, apps, compat, prep,
                  *, candidate_context=None):
    require(report_path.parent == metadata_path.parent == archive_path.parent == witness_path.parent == receipt_path.parent,
            'Fresh qualifier reports must share one directory')
    require(report_path.parent.parent == root / 'artifacts/tyrell-zero-root-qualification'
            and STAMP.fullmatch(report_path.parent.name), 'Fresh root qualifier directory required')
    metadata = read(metadata_path)
    roles = {'tyrell-zero-apt.json': 'apt', 'tyrell-zero-apps.json': 'apps',
             'tyrell-zero-native-compat.json': 'native_compat'}
    hashes = {name: candidate_context.sha256(roles[name]) if candidate_context is not None else sha(root / 'locks' / name)
              for name in LOCKS[1:]}
    require(metadata.get('job_id') == report_path.parent.name
            and metadata.get('profile_sha256') == sha(root / 'image/profiles/tyrell-zero.json')
            and metadata.get('locks_sha256') == hashes,
            'Fresh activation metadata cannot reuse a retained recheck identity')
    qualifier = runpy.run_path(str(root / 'builder/zero-lock.py'))
    canonical = (qualifier['canonical_metadata'](candidate_context) if candidate_context is not None
                 else qualifier['canonical_metadata']())
    require(all(metadata.get(key) == value for key, value in canonical.items()),
            'Fresh activation metadata differs from selected canonical inputs')
    report = read(report_path)
    passed(report, 'offline-assembled-root')
    false_flags(report, 'physical_boot_qualified', 'hardware_qualified', 'battery_qualified')
    count = COMMON['checks'](report, 'Independent fresh runtime verification')
    require(report.get('passed_checks') == count and report.get('failed_checks') == 0
            and report.get('packages') == compat['installed_packages'], 'Fresh runtime verifier package/check result differs')
    witness = read(witness_path)
    if candidate_context is not None:
        invocation = witness.get('candidate_input_context')
        require(isinstance(invocation, dict) and set(invocation) == {'descriptor', 'inputs'}
                and witness.get('candidate_inputs_unchanged') is True,
                'Fresh candidate qualifier context did not remain unchanged')
        descriptor = bound_reference(root, invocation['descriptor'])
        initial = runpy.run_path(str(root / 'image/zero_inputs.py'))['load_inputs'](root, descriptor)
        require(initial.references() == invocation['inputs']
                and all(initial.sha256(role) == candidate_context.sha256(role) for role in roles.values()),
                'Fresh qualifier candidate runtime subjects changed')
    else:
        require(metadata.get('pre_image_candidate') is not True and witness.get('candidate_input_context') is None,
                'Retained activation mode cannot accept candidate subjects')
    require(witness_path.name == 'qualification-execution.json' and type(witness.get('schema')) is int and witness['schema'] == 1
            and witness.get('kind') == 'zero-root-qualification-execution' and witness.get('action') == 'qualify-root'
            and witness.get('status') == 'passed' and witness.get('activation_receipt_existed_before') is False
            and witness.get('prepare_runtime_completed') is True and witness.get('activation_completed') is True
            and type(witness.get('verifier_exit_code')) is int and witness['verifier_exit_code'] == 0
            and witness.get('guest_root') == capture['guest_root'] and witness.get('capture_artifacts') == capture['path']
            and witness.get('guest_job') == '/var/tmp/tyrell-zero-root-qualification-' + metadata['job_id']
            and witness.get('input_archive_sha256') == sha(archive_path)
            and witness.get('metadata_sha256') == sha(metadata_path), 'Execution witness does not establish this fresh activation')
    require(receipt_path.name == 'activation-receipt.json' and witness.get('activation_receipt') == dict(
        path=receipt_path.name, sha256=sha(receipt_path), bytes=receipt_path.stat().st_size), 'Exported activation receipt identity differs')
    names = qualifier['qualification_files'](profile)
    require(isinstance(names, list) and names and len(names) == len(set(names)), 'Invalid qualifier repository input inventory')
    required = {'image/zero_activation.py', 'image/verify-zero.py', 'image/profiles/tyrell-zero.json',
                'image/contracts/tyrell-zero-splash.json', 'packages/tyrell-zero-session/src/state.py',
                'packages/tyrell-zero-store/activate-image.py', 'packages/tyrell-zero-store/guard.py',
                profile['contracts']['hardware']['path'], profile['contracts']['power']['path'],
                *(str(Path('locks') / name) for name in LOCKS[1:])}
    require(required.issubset(names), 'Fresh qualifier omits required activation inputs')
    selected = {name: (candidate_context.path(roles[Path(name).name])
                       if candidate_context is not None and name.startswith('locks/') and Path(name).name in roles
                       else repository_path(root, name)) for name in names}
    expected = {name: (sha(path), path.stat().st_size) for name, path in selected.items()}
    native = retained_evidence(root, apps['qualification'])
    expected.update({'image-metadata.json': (sha(metadata_path), metadata_path.stat().st_size),
                     'pre-image-qualification.json': (sha(native), native.stat().st_size), **apt_templates(prep)})
    found = set()
    with tarfile.open(regular(archive_path)) as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            require(member.isfile() and not name.is_absolute() and str(name) == member.name and '..' not in name.parts
                    and member.name in expected and member.name not in found, 'Unexpected, unsafe or duplicate qualifier archive member')
            found.add(member.name)
            digest, size = expected[member.name]
            require(member.size == size and hashlib.file_digest(archive.extractfile(member), 'sha256').hexdigest() == digest,
                    'Fresh qualifier executed different input: ' + member.name)
    require(found == set(expected), 'Fresh qualifier archive is incomplete')
    verification = qualifier_input_verification(root, witness, report_path.parent, archive_path, expected,
                                              '/var/tmp/tyrell-zero-root-qualification-' + metadata['job_id'])
    receipt_policy(root, receipt_path, metadata_path, profile, apps, compat, candidate_context=candidate_context)
    return metadata, count, verification


def assess(args, root, build, previous):
    profiles = runpy.run_path(str(root / 'image/profiles.py'))
    pipeline = runpy.run_path(str(root / 'image/zero_pipeline.py'))
    runpy.run_path(str(root / 'image/zero-lock.py'))['validate_inputs'](root)
    profile = profiles['load_profile'](root=root)
    require('bsp_variant' not in profile, 'Activation refresh only accepts the unchanged baseline BSP')
    lock_hashes = {name: sha(root / 'locks' / name) for name in LOCKS}
    require(previous.get('locks_sha256') == lock_hashes, 'Activation refresh cannot change selected source/runtime locks')
    apt, apps, compat = (read(root / 'locks' / name) for name in LOCKS[1:])
    for item in apps['packages']:
        target = retained_evidence(root, item)
        require(item.get('Architecture') == 'arm64', 'Selected native DEB architecture differs')
    require(build.get('packages') == {p['Package']: p['Version'] for p in apps['packages']}, 'Selected custom versions differ')
    paths = {name: regular(getattr(args, name)) for name in ('host_report', 'prepare_report', 'smoke_report', 'bsp_report',
             'runtime_report', 'runtime_metadata', 'runtime_input_archive', 'qualification_execution', 'activation_receipt')}
    host = COMMON['host_report'](root, paths['host_report'])
    files = host['files_sha256']
    require((COMMON['required_files'](profile) | {'builder/zero-activation-bind.py', 'image/contracts/tyrell-zero-splash.json'}).issubset(files),
            'Activation implementation proof omits critical inputs')
    unchanged_inputs(root, files, previous, profile)
    require(BUILD not in files and 'locks/tyrell-zero-session-source.json' not in files, 'Qualification pointer hash cycle')
    envelope = COMMON['execution_envelope'](root, paths['host_report'], host, profile, paths['smoke_report'], paths['bsp_report'])
    prep = COMMON['prepare_report'](root, paths['prepare_report'], profile, files, pipeline)
    prior_build_input = dict(path=BUILD, sha256=sha(root / BUILD), bytes=(root / BUILD).stat().st_size)
    capture = capture_reports(root, args.capture_artifacts, profile, apt, apps, compat, prior_build_input)
    metadata, count, verification = fresh_runtime(root, paths['runtime_report'], paths['runtime_metadata'], paths['runtime_input_archive'],
        paths['qualification_execution'], paths['activation_receipt'], capture, profile, apps, compat, prep)
    assertions, modules, overlays = COMMON['native_reports'](root, paths['smoke_report'], paths['bsp_report'], profile, compat)
    source = read(root / 'locks' / LOCKS[0])
    require(source.get('complete') is True and source.get('runtime_closure_sha256') == lock_hashes[LOCKS[3]]
            and source.get('native_qualification_sha256') == apps['qualification']['sha256'], 'Retained native/source qualification differs')
    return dict(files_sha256=files, locks_sha256=lock_hashes, runtime_verification=reference(root, paths['runtime_report']),
                runtime_metadata=reference(root, paths['runtime_metadata']), runtime_input_archive=reference(root, paths['runtime_input_archive']),
                qualification_execution=reference(root, paths['qualification_execution']), activation_receipt=reference(root, paths['activation_receipt']),
                runtime_capture=capture, qualifier_input_verification=verification,
                host_tests=reference(root, paths['host_report']), runner_prepare=reference(root, paths['prepare_report']),
                runner_failure_fixture=reference(root, paths['smoke_report']), bsp_replay=reference(root, paths['bsp_report']),
                native_qualification=reference(root, retained_evidence(root, apps['qualification'])), host_execution=envelope,
                fresh_activation_job_id=metadata['job_id'], runtime_check_count=count, host_test_count=host['total_tests'],
                host_skipped_count=0, native_runner_assertion_count=assertions, bsp_modules_per_replay=modules,
                bsp_overlays_per_replay=overlays, selected_seed_lock_sha256=sha(root / profile['lock_paths']['seed_apt']))


def bind(args, root=ROOT):
    root = Path(root).resolve()
    output, proposal_path = fresh_output(root, args.output), fresh_output(root, args.build_lock_proposal)
    require(output != proposal_path, 'Proof and proposal outputs must differ')
    build = read(root / BUILD)
    previous_path = bound_reference(root, build['pipeline_qualification'])
    previous = read(previous_path); passed(previous, 'pre-image-pipeline')
    facts = assess(args, root, build, previous)
    proof = dict(schema=1, profile='tyrell-zero', scope='pre-image-pipeline', refresh_kind=REFRESH, status='passed',
                 qualified_date=datetime.now(timezone.utc).date().isoformat(), tests=TESTS,
                 previous_qualification=reference(root, previous_path), previous_build_lock_sha256=sha(root / BUILD),
                 fresh_runtime_activation=True, fresh_native_build=False, fresh_source_stage_replay=False,
                 full_image_built=False, exported_image_qualified=False, hardware_qualified=False,
                 battery_qualified=False, device_access=False, sd_card_access=False,
                 limitations=['Fresh detached activation of the unchanged frozen native/OS/package cohort.',
                              'Historical native build and source-stage producer qualification remain unchanged.',
                              'A new exported image and observed physical acceptance remain separate.'], **facts)
    proposal = copy.deepcopy(build)
    proposal.update(milestone=REFRESH,
        qualification='Fresh detached baseline image activation and independent verification passed with unchanged frozen native/package/OS inputs; current Linux suites, preparation, runner fixtures and baseline BSP replays passed. No new native build, exported image or physical acceptance is claimed.',
        pipeline_qualification=dict(path=str(output.relative_to(root)), sha256=hashlib.sha256((json.dumps(proof, indent=2) + '\n').encode()).hexdigest()),
        full_image_built=False, hardware_qualified=False, battery_qualified=False)
    write_new(output, proof); write_new(proposal_path, proposal)
    return dict(status='bound-not-selected', proof=str(output), build_lock_proposal=str(proposal_path),
                previous_build_lock_sha256=proof['previous_build_lock_sha256'], hardware_qualified=False)


def select(args, root=ROOT):
    with COMMON['selection_transaction'](root):
        return _select_locked(args, root)


def _select_locked(args, root):
    root = Path(root).resolve(); build_path = regular(root / BUILD)
    require(SHA.fullmatch(args.expected_build_lock_sha256 or ''), 'Expected selected build-lock hash required')
    require(sha(build_path) == args.expected_build_lock_sha256, 'Selected build lock changed before selection')
    proposal_path = regular(args.build_lock_proposal)
    proposal_bytes = proposal_path.read_bytes(); proposal = COMMON['read_bytes'](proposal_bytes)
    proof_path = bound_reference(root, proposal['pipeline_qualification']); proof = read(proof_path)
    require(proof.get('refresh_kind') == REFRESH and proof.get('previous_build_lock_sha256') == sha(build_path), 'Proposal does not refresh selected build lock')
    passed(proof, 'pre-image-pipeline')
    require(type(proof.get('schema')) is int and proof['schema'] == 1
            and proof.get('profile') == 'tyrell-zero' and proof.get('tests') == TESTS
            and proof.get('fresh_runtime_activation') is True, 'Incomplete fresh activation proof')
    false_flags(proof, 'fresh_native_build', 'fresh_source_stage_replay', 'full_image_built', 'exported_image_qualified',
                'hardware_qualified', 'battery_qualified', 'device_access', 'sd_card_access')
    original = build_path.read_bytes(); previous_build = COMMON['read_bytes'](original)
    expected = copy.deepcopy(previous_build)
    for key in ('milestone', 'qualification', 'pipeline_qualification', 'full_image_built', 'hardware_qualified', 'battery_qualified'):
        expected[key] = proposal.get(key)
    require(proposal == expected and proposal.get('milestone') == REFRESH, 'Proposal changes unrelated build-lock fields')
    false_flags(proposal, 'full_image_built', 'hardware_qualified', 'battery_qualified')
    previous_path = bound_reference(root, proof['previous_qualification'])
    require(previous_build.get('pipeline_qualification') == {k: proof['previous_qualification'][k] for k in ('path', 'sha256')},
            'Previous proof selection changed')
    keys = dict(runtime_report='runtime_verification', runtime_metadata='runtime_metadata', runtime_input_archive='runtime_input_archive',
                qualification_execution='qualification_execution', activation_receipt='activation_receipt', host_report='host_tests',
                prepare_report='runner_prepare', smoke_report='runner_failure_fixture', bsp_report='bsp_replay')
    evidence = SimpleNamespace(**{name: bound_reference(root, proof[key]) for name, key in keys.items()},
                               capture_artifacts=repository_path(root, proof['runtime_capture']['path']))
    facts = assess(evidence, root, previous_build, read(previous_path))
    require(all(proof.get(key) == value for key, value in facts.items()), 'Refresh proof differs from actual evidence')
    backup = fresh_output(root, args.previous_build_lock_output)
    require(hashlib.sha256(original).hexdigest() == args.expected_build_lock_sha256
            and sha(build_path) == args.expected_build_lock_sha256, 'Selected build lock changed during selection')
    with backup.open('xb') as stream:
        stream.write(original); stream.flush(); os.fsync(stream.fileno())
    require(sha(build_path) == args.expected_build_lock_sha256, 'Selected build lock changed during selection')
    replaced = False
    try:
        COMMON['atomic_bytes'](build_path, proposal_bytes, expected_sha256=args.expected_build_lock_sha256); replaced = True
        inspected = runpy.run_path(str(root / 'image/profiles.py'))['inspect_profile'](root=root)
        require(inspected.get('build_ready') is True, 'Authoritative profile validation failed: ' + json.dumps(inspected.get('blockers')))
    except BaseException as error:
        if replaced:
            require(build_path.read_bytes() == proposal_bytes, 'Concurrent build-lock change preserved; rollback refused after: ' + str(error))
            COMMON['atomic_bytes'](build_path, original, expected_sha256=hashlib.sha256(proposal_bytes).hexdigest())
        raise
    return dict(status='selected', proof=str(proof_path), previous_build_lock=str(backup), profile_build_ready=True,
                hardware_qualified=False, full_image_built=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='action', required=True)
    binding = commands.add_parser('bind', allow_abbrev=False)
    for name in ('runtime-report', 'runtime-metadata', 'runtime-input-archive', 'qualification-execution',
                 'activation-receipt', 'capture-artifacts', 'host-report', 'prepare-report', 'smoke-report',
                 'bsp-report', 'output', 'build-lock-proposal'):
        binding.add_argument('--' + name, type=Path, required=True)
    selection = commands.add_parser('select', allow_abbrev=False)
    selection.add_argument('--build-lock-proposal', type=Path, required=True)
    selection.add_argument('--expected-build-lock-sha256', required=True)
    selection.add_argument('--previous-build-lock-output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps((bind if args.action == 'bind' else select)(args), sort_keys=True))


if __name__ == '__main__':
    main()
