#!/usr/bin/env python3
"""Stage, qualify and select a fresh native cohort without rewriting history.

Candidate and finalize only create new subject directories. Binding creates a
proof/proposal; selection separately revalidates their evidence, backs up all
five canonical locks, and publishes BUILD last under the shared builder lock.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import tarfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
ACT = runpy.run_path(str(ROOT / 'builder/zero-activation-bind.py'))
C = ACT['COMMON']
INPUTS = runpy.run_path(str(ROOT / 'image/zero_inputs.py'))
require, regular, sha, read = (C[name] for name in ('require', 'regular', 'sha', 'read'))
ref, bound, repo_path = (C[name] for name in ('reference', 'bound_reference', 'repository_path'))
write_new, fresh_output = (C[name] for name in ('write_new', 'fresh_output'))
LOCKS = INPUTS['LOCKS']
SUBJECTS = tuple(LOCKS.values())
REFRESH = 'native-cohort-refresh'
TESTS = ACT['TESTS']


def lock_hashes(root):
    return {name: sha(root / 'locks' / name) for name in SUBJECTS}


def expected_locks(root, expected):
    require(isinstance(expected, dict) and set(expected) == set(SUBJECTS)
            and all(C['SHA'].fullmatch(value) for value in expected.values()), 'Expected identities for all five locks required')
    require(lock_hashes(root) == expected, 'Selected native cohort changed')


def selected_baseline(root):
    """Anchor the starting cohort to its already selected historical proof."""
    build=read(root/C['BUILD']);previous_path=bound(root,build['pipeline_qualification']);previous=read(previous_path)
    C['passed'](previous,'pre-image-pipeline')
    require(previous.get('schema') == 1 and previous.get('profile') == 'tyrell-zero'
            and previous.get('tests') == TESTS and previous.get('hardware_qualified') is False,
            'Selected baseline pipeline proof schema/scope differs')
    require(previous.get('locks_sha256') == {name:sha(root/'locks'/name) for name in C['LOCKS']},
            'Selected proof does not bind the current baseline source/runtime locks')
    apps=read(root/'locks/tyrell-zero-apps.json');source=read(root/'locks/tyrell-zero-session-source.json')
    require(build.get('packages') == {row['Package']:row['Version'] for row in apps['packages']}
            and source.get('complete') is True
            and source.get('runtime_closure_sha256') == sha(root/'locks/tyrell-zero-native-compat.json')
            and source.get('native_qualification_sha256') == apps['qualification']['sha256'],
            'Selected baseline package/source identities differ')
    return build,previous_path,previous,apps


def new_directory(root, path):
    path = fresh_output(root, path)
    path.mkdir(mode=0o700)
    return path


def stage_context(root, directory, documents):
    require(set(documents) == set(SUBJECTS), 'Complete five-lock candidate required')
    inputs = {}
    for name, data in documents.items():
        path = directory / name
        with path.open('xb') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        inputs[name] = ref(root, path)
    descriptor = directory / 'candidate-input-context.json'
    write_new(descriptor, dict(schema=1, kind='tyrell-zero-candidate-input-context', profile='tyrell-zero',
        purpose='pre-image-native-cohort-qualification', inputs=inputs))
    return INPUTS['load_inputs'](root, descriptor)


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def current_package_files(root, package):
    directory = root / 'packages' / package
    result = {}
    for path in sorted(directory.rglob('*')):
        relative = path.relative_to(directory)
        if any(part in {'__pycache__', '.git', 'build', 'dist'} for part in relative.parts):continue
        require(not path.is_symlink() and not path.name.startswith('.env'), 'Unsafe current native package source')
        if path.is_file() and path.suffix not in {'.pyc', '.pyo', '.deb'}:
            result[str(relative)] = sha(path)
    require(result, 'Current native package sources missing')
    return result


def archive_members(path, expected):
    """Authenticate each executed source member, never extract it while binding."""
    seen = set()
    with tarfile.open(regular(path)) as archive:
        for member in archive:
            require(member.isfile() and member.name in expected and member.name not in seen,
                    'Unexpected or duplicate native execution archive member')
            seen.add(member.name)
            require(hashlib.file_digest(archive.extractfile(member), 'sha256').hexdigest() == expected[member.name],
                    'Native execution archive member changed: ' + member.name)
    require(seen == set(expected), 'Native execution archive is incomplete')


def native_execution(root, integration, apps, previous_apps, *, wizard_artifacts):
    """Bind actual native producer archives and receipts to current package code."""
    require(integration.parent == root / 'artifacts/tyrell-zero-native' and ACT['STAMP'].fullmatch(integration.name),
            'Fresh maintained native integration directory required')
    previous_native = ACT['retained_evidence'](root, previous_apps['qualification'])
    require(integration != previous_native.parent, 'Retained integration cannot claim a fresh native build')
    names = ('manifest.json', 'source-manifest.json', 'pre-image-qualification.json', 'session-build-manifest.json',
             'store-build-manifest.json', 'store-lifecycle.json', 'session-tests.txt', 'store-tests.txt')
    paths = {name: regular(integration / name) for name in names}
    manifest, source, qualification = (read(paths[name]) for name in names[:3])
    require(manifest.get('schema') == 1 and manifest.get('milestone') == 'native-wizard-store-integration'
            and manifest.get('status') == 'passed' and manifest.get('architecture') == 'arm64', 'Fresh integration did not pass')
    C['false_flags'](manifest, 'service_activation_performed', 'device_access', 'image_build', 'hardware_qualified', 'zero_apt_closure_qualified')
    require(source.get('schema') == 1 and source.get('device_access') is False and source.get('network_disabled') is True
            and isinstance(source.get('source_files'), dict), 'Native integration source inventory missing')
    identities = source['source_files']
    identity = hashlib.sha256(json.dumps(identities, sort_keys=True).encode()).hexdigest()
    require(source.get('source_sha256') == manifest.get('source_sha256') == qualification.get('source_sha256') == identity,
            'Native integration source identities disagree')
    old = {item['Package']: item for item in previous_apps['packages']}
    selected = {item['Package']: item for item in apps['packages']}
    require(set(old) == set(selected) == {'tyrell-status', 'tyrell-zero-power-policy', 'tyrell-zero-session', 'tyrell-zero-store'},
            'Native cohort requires the four baseline custom packages')
    for name in ('tyrell-status', 'tyrell-zero-power-policy', 'tyrell-zero-store'):
        require(all(selected[name].get(key) == old[name].get(key) for key in ('Version', 'Architecture', 'sha256', 'bytes')),
                'Unchanged baseline custom payload drifted; version/investigate separately: ' + name)
    require(selected['tyrell-zero-session']['Version'] != old['tyrell-zero-session']['Version'],
            'Changed native session bytes require a new package version')
    for name in ('tyrell-zero-session', 'tyrell-zero-store'):
        row = selected[name];package = ACT['retained_evidence'](root, row)
        build = read(paths['session-build-manifest.json' if name.endswith('session') else 'store-build-manifest.json'])
        current = current_package_files(root, name)
        require(build.get('package') == name and build.get('version') == row['Version']
                and build.get('architecture') == 'arm64' and build.get('deb_sha256') == row['sha256']
                and build.get('sources') == current and build.get('service_activation_performed') is False,
                'Native package was not built from current complete sources: ' + name)
        require({key.removeprefix('packages/' + name + '/'): value for key, value in identities.items()
                 if key.startswith('packages/' + name + '/')} == current,
                'Executed integration omits current package inputs: ' + name)
        require(manifest.get('packages', {}).get(package.name) == row['sha256'], 'Integration package digest differs')
    expected_names={'builder/zero-integration-guest.py','builder/build-zero-native.sh','builder/zero-store-lifecycle.py',C['BUILD'],
        'wizard/LaunchWizard','wizard/manifest.json','apps/status.deb','apps/video-old.deb','apps/video-new.deb',
        'vendor/applaunch.deb','vendor/M5CardputerZero-APPLaunch','vendor/M5CardputerZero-AppStore'}
    expected_names.update('packages/'+package+'/'+name for package in ('tyrell-zero-session','tyrell-zero-store')
                          for name in current_package_files(root,package))
    require(set(identities) == expected_names, 'Native integration execution input inventory differs')
    for name in ('builder/zero-integration-guest.py', 'builder/build-zero-native.sh', 'builder/zero-store-lifecycle.py'):
        require(identities.get(name) == sha(root / name), 'Native integration producer changed: ' + name)
    require(identities.get(C['BUILD']) == sha(root / C['BUILD']), 'Native build invocation BUILD provenance differs')
    pinned = read(root / 'locks/tyrell-zero-session-source.json')
    require(identities.get('vendor/applaunch.deb') == pinned['launcher']['original_deb_sha256']
            and identities.get('vendor/M5CardputerZero-APPLaunch') == pinned['launcher']['original_main_sha256'],
            'Native integration changed frozen vendor launcher bytes')
    require(identities.get('apps/status.deb') == selected['tyrell-status']['sha256']
            and identities.get('apps/video-old.deb') == sha(root/'dist/tyrell-video/0.1.6/tyrell-video_0.1.6-1_arm64.deb')
            and identities.get('apps/video-new.deb') == sha(root/'dist/tyrell-video/0.1.7/tyrell-video_0.1.7-1_arm64.deb'),
            'Native Store lifecycle app fixture bytes changed')
    require(qualification.get('scope') == 'pre-image-integration' and qualification.get('status') == 'passed'
            and qualification.get('suites') == {'session':'passed','wizard':'passed','store':'passed'}
            and qualification.get('physical_hardware_qualified') is False,
            'Native integration qualification incomplete')
    old_qualification=read(previous_native)
    require(identities['vendor/M5CardputerZero-AppStore'] == old_qualification['assets']['store_original']['sha256']
            == qualification['assets']['store_original']['sha256']
            and qualification['assets']['launcher']['sha256'] == pinned['launcher']['original_main_sha256']
            and qualification['assets']['wizard']['sha256'] == manifest.get('wizard_sha256'),
            'Native integration changed frozen original assets or Wizard identity')
    lifecycle = read(paths['store-lifecycle.json'])
    C['passed'](lifecycle, 'isolated-real-dpkg-native-store-lifecycle')
    C['false_flags'](lifecycle, 'physical_hardware_qualified', 'device_access', 'external_network', 'full_zero_apt_closure_qualified')
    require(lifecycle.get('host_dpkg_unchanged') is True and lifecycle.get('host_dpkg_before') == lifecycle.get('host_dpkg_after')
            and len(lifecycle.get('checks', [])) >= 9
            and all(row.get('status') == 'passed' for row in lifecycle['checks'])
            and qualification.get('store_lifecycle_sha256') == sha(paths['store-lifecycle.json']),
            'Actual native Store lifecycle did not pass unchanged')
    job = root / 'build/zero-native/jobs' / integration.name
    require(read(job / 'source-manifest.json') == source, 'Exported integration source inventory differs from invocation')
    result = read(job / 'result.json')
    require(result.get('status') == 'passed' and result.get('source_sha256') == identity
            and result.get('artifacts') == str(integration), 'Native integration host execution did not complete')
    archive = regular(job / 'input.tar')
    archive_members(archive, {**identities, 'source-manifest.json': sha(job / 'source-manifest.json')})
    with tarfile.open(archive) as captured:
        member=captured.getmember('wizard/manifest.json')
        require(member.isfile() and 0 < member.size <= 16*1024*1024, 'Bounded embedded Wizard receipt required')
        wizard_raw = captured.extractfile(member).read(16*1024*1024+1)
        require(len(wizard_raw) == member.size, 'Embedded Wizard receipt size differs')
    wizard = C['read_bytes'](wizard_raw)
    api = runpy.run_path(str(root / 'builder/zero-integration.py'))
    expected_wizard = {name: sha(path) for name, path in sorted(api['wizard_inputs']().items())}
    require(wizard.get('schema') == 1 and wizard.get('milestone') == 'native-wizard-build'
            and wizard.get('status') == 'passed' and wizard.get('architecture') == 'arm64'
            and wizard.get('network_disabled') is True and wizard.get('device_access') is False
            and wizard.get('hardware_qualified') is False and wizard.get('source_files') == expected_wizard
            and wizard.get('source_sha256') == hashlib.sha256(json.dumps(expected_wizard, sort_keys=True).encode()).hexdigest()
            and wizard.get('wizard_sha256') == identities.get('wizard/LaunchWizard') == manifest.get('wizard_sha256')
            and hashlib.sha256(wizard_raw).hexdigest() == identities.get('wizard/manifest.json')
            and wizard.get('patch_identity') == read(root / 'packages/tyrell-zero-session/wizard/patches/identity.json'),
            'Fresh native Wizard build differs from current locked source/patch')
    wizard_artifacts=Path(wizard_artifacts).absolute()
    require(wizard_artifacts.parent == root/'artifacts/tyrell-zero-native'
            and ACT['STAMP'].fullmatch(wizard_artifacts.name) and wizard_artifacts != integration,
            'Fresh maintained Wizard artifact directory required')
    wizard_receipt=regular(wizard_artifacts/'manifest.json')
    wizard_binary=regular(wizard_artifacts/'LaunchWizard')
    require(wizard_receipt.read_bytes() == wizard_raw and sha(wizard_binary) == wizard['wizard_sha256'],
            'Integration did not consume the selected fresh Wizard artifacts')
    wizard_job=root/'build/zero-native/jobs'/wizard_artifacts.name
    wizard_source=read(wizard_job/'source-manifest.json')
    require(wizard_source.get('schema') == 1 and wizard_source.get('source_files') == expected_wizard
            and wizard_source.get('source_sha256') == wizard['source_sha256']
            and wizard_source.get('device_access') is False and wizard_source.get('network_disabled') is True,
            'Fresh Wizard invocation source inventory differs')
    wizard_result=read(wizard_job/'result.json')
    require(wizard_result.get('status') == 'passed' and wizard_result.get('artifacts') == str(wizard_artifacts)
            and wizard_result.get('source_sha256') == wizard['source_sha256'], 'Fresh Wizard host execution did not complete')
    wizard_archive=regular(wizard_job/'input.tar')
    archive_members(wizard_archive,{**expected_wizard,'source-manifest.json':sha(wizard_job/'source-manifest.json')})
    wizard_log=regular(wizard_job/'build.log');require(wizard_log.stat().st_size > 0,'Fresh Wizard execution log missing')
    log = regular(job / 'build.log');require(log.stat().st_size > 0, 'Native execution log missing')
    return dict(integration_directory=str(integration.relative_to(root)),
        reports={name:ref(root,path) for name,path in paths.items()},
        input_archive=ref(root,archive), execution_result=ref(root,job/'result.json'), build_log=ref(root,log),
        wizard_receipt_sha256=hashlib.sha256(wizard_raw).hexdigest(), source_sha256=identity,
        wizard_execution=dict(directory=str(wizard_artifacts.relative_to(root)),receipt=ref(root,wizard_receipt),
            binary=ref(root,wizard_binary),source_manifest=ref(root,wizard_job/'source-manifest.json'),
            input_archive=ref(root,wizard_archive),execution_result=ref(root,wizard_job/'result.json'),
            build_log=ref(root,wizard_log)))


def initial_source(old, apps, compat_sha, patch):
    result = copy.deepcopy(old)
    history = result.setdefault('history', [])
    history.append(dict(kind='preserved-before-native-cohort-refresh', state=old.get('state'),
        qualified_date_local=old.get('qualified_date_local'),qualified_date_utc=old.get('qualified_date_utc'),
        native_qualification=old.get('native_qualification'), native_qualification_sha256=old.get('native_qualification_sha256'),
        runtime_closure_sha256=old.get('runtime_closure_sha256'), runtime_qualification=old.get('runtime_qualification')))
    result.update(complete=False, state='candidate-native-cohort-runtime-pending',
        scope='Fresh native source/package integration candidate; detached runtime and image selection pending.',
        wizard_patch_set=[patch], native_qualification=apps['qualification'],
        native_qualification_sha256=apps['qualification']['sha256'], runtime_closure_sha256=compat_sha,
        wizard_assets_status='Fresh offline ARM64 native Wizard/package integration passed; candidate detached runtime pending.',
        store_guard_status='Fresh native Store diversion/lifecycle passed with unchanged Store bytes; candidate detached runtime pending.',
        full_image_built=False, hardware_qualified=False, battery_qualified=False)
    result.pop('runtime_qualification', None)
    result.pop('qualified_date_local', None);result.pop('qualified_date_utc', None)
    return result


def candidate_build(old, apps):
    result = copy.deepcopy(old)
    result.update(packages={item['Package']:item['Version'] for item in apps['packages']},
        milestone='candidate-native-cohort', qualification='Pre-image native cohort candidate; pipeline qualification pending.',
        full_image_built=False, hardware_qualified=False, battery_qualified=False)
    result.pop('pipeline_qualification', None)
    return result


def candidate(args, root=ROOT):
    root = Path(root).resolve();before = lock_hashes(root)
    build,previous_path,previous,old_apps=selected_baseline(root)
    profile = runpy.run_path(str(root / 'image/profiles.py'))['load_profile'](root=root)
    require('bsp_variant' not in profile, 'Native cohort refresh requires unchanged baseline BSP')
    capture = Path(args.capture_artifacts).absolute()
    apps = read(capture / 'locks/tyrell-zero-apps.json')
    compat = read(capture / 'locks/tyrell-zero-native-compat.json')
    fixed_inputs(root,profile,previous)
    native = ACT['retained_evidence'](root, apps['qualification']).parent
    require(native == Path(args.integration_artifacts).resolve(), 'Candidate integration and capture disagree')
    native_graph = native_execution(root, native, apps, old_apps, wizard_artifacts=args.wizard_artifacts)
    captured = ACT['capture_reports'](root, capture, profile, read(root/'locks/tyrell-zero-apt.json'), apps, compat,
                                     ref(root, root/C['BUILD']))
    directory = new_directory(root, args.output_directory)
    source = initial_source(read(root/'locks/tyrell-zero-session-source.json'), apps,
                            sha(capture/'locks/tyrell-zero-native-compat.json'),
                            read(root/'packages/tyrell-zero-session/wizard/patches/identity.json'))
    documents = {name:(root/'locks'/name).read_bytes() for name in SUBJECTS}
    documents.update({'tyrell-zero-build-inputs.json':encoded(candidate_build(build,apps)),
        'tyrell-zero-session-source.json':encoded(source),
        'tyrell-zero-apps.json':regular(capture/'locks/tyrell-zero-apps.json').read_bytes(),
        'tyrell-zero-native-compat.json':regular(capture/'locks/tyrell-zero-native-compat.json').read_bytes()})
    context = stage_context(root, directory, documents)
    expected_locks(root, before)
    write_new(directory/'expected-locks.json',before)
    write_new(directory/'candidate-manifest.json', dict(schema=1, kind='native-cohort-candidate', status='staged-not-selected',
        previous_locks_sha256=before, context=ref(root,context.descriptor_path), runtime_capture=captured,
        expected_locks=ref(root,directory/'expected-locks.json'),
        native_execution=native_graph, device_access=False, hardware_qualified=False, image_built=False))
    return dict(status='candidate-not-selected', candidate_context=str(context.descriptor_path), directory=str(directory),
                expected_locks=str(directory/'expected-locks.json'))


def runtime_hashes(context):
    return {LOCKS[role]:context.sha256(role) for role in ('apt','apps','native_compat')}


def final_source(initial, report_path, metadata_path, compat, hashes):
    report, metadata = read(report_path), read(metadata_path)
    C['passed'](report, 'offline-assembled-root');count = C['checks'](report, 'Fresh native runtime')
    C['false_flags'](report,'physical_boot_qualified','hardware_qualified','battery_qualified')
    require(report.get('passed_checks') == count and report.get('failed_checks') == 0
            and report.get('packages') == compat['installed_packages'], 'Fresh runtime verification incomplete')
    require(report_path.name == 'image-verification.json' and metadata_path.name == 'image-metadata.json'
            and report_path.parent == metadata_path.parent and ACT['STAMP'].fullmatch(report_path.parent.name)
            and metadata.get('job_id') == report_path.parent.name and metadata.get('pre_image_candidate') is True
            and metadata.get('locks_sha256') == hashes, 'Fresh runtime metadata differs from candidate subjects')
    result = copy.deepcopy(initial)
    result.update(complete=True, state='native-source-and-offline-runtime-qualified',
        scope='Fresh native package/source and detached runtime qualification; no exported image or physical acceptance.',
        qualified_date_utc=datetime.strptime(metadata['job_id'][:8],'%Y%m%d').date().isoformat(),
        wizard_assets_status='Fresh offline ARM64 native Wizard/package integration and detached runtime qualification passed.',
        store_guard_status='Fresh native Store diversion/lifecycle and detached runtime qualification passed with unchanged Store bytes.',
        runtime_qualification=dict(scope='offline-assembled-root', report=dict(input_path=str(report_path),
            sha256=sha(report_path),bytes=report_path.stat().st_size), metadata=dict(input_path=str(metadata_path),
            sha256=sha(metadata_path),bytes=metadata_path.stat().st_size), checks_passed=count,
            fresh_source_stage_replay=False,
            source_stage_policy='Fresh native artifacts installed into a copy of the retained frozen stage2 source; no new pi-gen stage run.',
            image_file_built=False, physical_boot_qualified=False, hardware_qualified=False, battery_qualified=False))
    return result


def finalize(args, root=ROOT):
    root = Path(root).resolve();initial = INPUTS['load_inputs'](root,args.candidate_context)
    manifest = read(initial.descriptor_path.parent/'candidate-manifest.json')
    require(manifest.get('kind') == 'native-cohort-candidate' and manifest.get('context') == ref(root,initial.descriptor_path),
            'Initial candidate manifest differs')
    require(read(bound(root,manifest['expected_locks'])) == manifest['previous_locks_sha256'],
            'Initial expected-lock receipt differs')
    expected_locks(root,manifest['previous_locks_sha256'])
    witness_path=regular(args.qualification_execution);witness=read(witness_path)
    require(witness.get('status') == 'passed' and witness.get('action') == 'qualify-root'
            and witness.get('prepare_runtime_completed') is True and witness.get('activation_completed') is True
            and witness.get('activation_receipt_existed_before') is False and witness.get('verifier_exit_code') == 0
            and witness.get('candidate_inputs_unchanged') is True
            and witness.get('candidate_input_context') == dict(descriptor=initial.descriptor_reference,inputs=initial.references()),
            'Actual fresh candidate activation did not complete')
    report_path,metadata_path=regular(args.runtime_report),regular(args.runtime_metadata)
    require(report_path.parent == metadata_path.parent == witness_path.parent
            and witness.get('metadata_sha256') == sha(metadata_path), 'Runtime finalization reports differ')
    source=final_source(initial.read_json('source'),report_path,metadata_path,initial.read_json('native_compat'),runtime_hashes(initial))
    for field in ('report','metadata'):
        source['runtime_qualification'][field]['input_path']=str(Path(source['runtime_qualification'][field]['input_path']).relative_to(root))
    directory=new_directory(root,args.output_directory)
    documents={name:initial.read_bytes(role) for role,name in LOCKS.items()}
    documents['tyrell-zero-session-source.json']=encoded(source)
    final=stage_context(root,directory,documents)
    initial.verify();expected_locks(root,manifest['previous_locks_sha256'])
    write_new(directory/'finalization-manifest.json',dict(schema=1,kind='native-cohort-finalization',status='finalized-not-selected',
        initial_context=ref(root,initial.descriptor_path),initial_manifest=ref(root,initial.descriptor_path.parent/'candidate-manifest.json'),
        context=ref(root,final.descriptor_path),runtime_report=ref(root,report_path),runtime_metadata=ref(root,metadata_path),
        qualification_execution=ref(root,witness_path),device_access=False,hardware_qualified=False,image_built=False))
    return dict(status='finalized-not-selected',candidate_context=str(final.descriptor_path),directory=str(directory))


def context_chain(root, context, report_path, metadata_path, witness_path):
    finalization_path=context.descriptor_path.parent/'finalization-manifest.json'
    finalization=read(finalization_path)
    require(finalization.get('schema') == 1 and finalization.get('kind') == 'native-cohort-finalization'
            and finalization.get('context') == ref(root,context.descriptor_path), 'Final candidate identity differs')
    initial_path=bound(root,finalization['initial_context'])
    initial=INPUTS['load_inputs'](root,initial_path)
    candidate_path=bound(root,finalization['initial_manifest']);candidate_manifest=read(candidate_path)
    require(candidate_path == initial_path.parent/'candidate-manifest.json'
            and candidate_manifest.get('schema') == 1 and candidate_manifest.get('kind') == 'native-cohort-candidate'
            and candidate_manifest.get('context') == ref(root,initial_path), 'Initial candidate identity differs')
    require(read(bound(root,candidate_manifest['expected_locks'])) == candidate_manifest['previous_locks_sha256'],
            'Initial expected-lock receipt differs')
    expected_locks(root,candidate_manifest['previous_locks_sha256'])
    require(all(initial.read_bytes(role) == context.read_bytes(role) for role in ('build','apt','apps','native_compat')),
            'Finalization changed candidate build/runtime subjects')
    apps=context.read_json('apps')
    expected_initial=initial_source(read(root/'locks/tyrell-zero-session-source.json'),apps,context.sha256('native_compat'),
        read(root/'packages/tyrell-zero-session/wizard/patches/identity.json'))
    require(initial.read_json('source') == expected_initial
            and context.read_json('build') == candidate_build(read(root/C['BUILD']),apps),
            'Initial candidate changes unrelated source/build policy')
    require(context.sha256('apt') == sha(root/'locks/tyrell-zero-apt.json'), 'Native refresh must retain exact selected OS APT bytes')
    source=final_source(expected_initial,report_path,metadata_path,context.read_json('native_compat'),runtime_hashes(context))
    for key in ('report','metadata'):
        source['runtime_qualification'][key]['input_path']=str(Path(source['runtime_qualification'][key]['input_path']).relative_to(root))
    require(context.read_json('source') == source, 'Final source is not the exact actual-runtime transition')
    for key,path in (('runtime_report',report_path),('runtime_metadata',metadata_path),('qualification_execution',witness_path)):
        require(finalization.get(key) == ref(root,path), 'Finalization belongs to different runtime evidence')
    witness=read(witness_path)
    require(witness.get('candidate_input_context') == dict(descriptor=initial.descriptor_reference,inputs=initial.references()),
            'Actual qualifier invocation belongs to a different initial candidate')
    return initial,candidate_manifest,ref(root,finalization_path)


def fixed_inputs(root, profile, previous):
    fixed={'image/apt-lock.py','image/prepare-vendor.py','image/profiles/tyrell-zero.json',profile['lock_paths']['seed_apt']}
    fixed.update(item['path'] for item in profile['vendor_inputs'].values())
    fixed.update(item['path'] for item in profile['contracts'].values())
    require(all(previous.get('files_sha256',{}).get(name) == sha(root/name) for name in fixed),
            'Native refresh changed frozen OS/vendor/BSP/profile inputs')


def assess(args, root):
    context=INPUTS['load_inputs'](root,args.candidate_context)
    require(context.candidate, 'Explicit native candidate context required')
    profile=runpy.run_path(str(root/'image/profiles.py'))['load_profile'](root=root)
    require('bsp_variant' not in profile, 'Native cohort refresh requires unchanged baseline BSP')
    runpy.run_path(str(root/'image/zero-lock.py'))['validate_inputs'](root,candidate_context=context)
    paths={name:regular(getattr(args,name)) for name in ('runtime_report','runtime_metadata','runtime_input_archive',
        'qualification_execution','activation_receipt','host_report','prepare_report','smoke_report','bsp_report')}
    initial,staged,finalization=context_chain(root,context,paths['runtime_report'],paths['runtime_metadata'],paths['qualification_execution'])
    build,previous_path,previous,old_apps=selected_baseline(root)
    fixed_inputs(root,profile,previous)
    apps,apt,compat=(context.read_json(role) for role in ('apps','apt','native_compat'))
    native=ACT['retained_evidence'](root,apps['qualification']).parent
    wizard=repo_path(root,staged['native_execution']['wizard_execution']['directory'])
    native_graph=native_execution(root,native,apps,old_apps,wizard_artifacts=wizard)
    require(staged.get('native_execution') == native_graph, 'Staged native execution evidence changed')
    capture_directory=repo_path(root,staged['runtime_capture']['path'])
    capture=ACT['capture_reports'](root,capture_directory,profile,apt,apps,compat,ref(root,root/C['BUILD']))
    require(capture == staged.get('runtime_capture'), 'Staged runtime capture evidence changed')
    host=C['host_report'](root,paths['host_report']);files=host['files_sha256']
    require((C['required_files'](profile)|{'builder/zero-native-cohort.py','builder/zero-activation-bind.py',
        'image/contracts/tyrell-zero-splash.json'}).issubset(files), 'Native proof omits current qualification implementation')
    require(C['BUILD'] not in files and 'locks/tyrell-zero-session-source.json' not in files, 'Native proof introduces pointer hash cycle')
    envelope=C['execution_envelope'](root,paths['host_report'],host,profile,paths['smoke_report'],paths['bsp_report'],candidate_context=context)
    pipeline=runpy.run_path(str(root/'image/zero_pipeline.py'))
    prep=C['prepare_report'](root,paths['prepare_report'],profile,files,pipeline,candidate_context=context)
    metadata,count,verification=ACT['fresh_runtime'](root,paths['runtime_report'],paths['runtime_metadata'],paths['runtime_input_archive'],
        paths['qualification_execution'],paths['activation_receipt'],capture,profile,apps,compat,prep,candidate_context=context)
    assertions,modules,overlays=C['native_reports'](root,paths['smoke_report'],paths['bsp_report'],profile,compat,candidate_context=context)
    context.verify();initial.verify();expected_locks(root,staged['previous_locks_sha256'])
    return dict(previous_locks_sha256=staged['previous_locks_sha256'],previous_qualification=ref(root,previous_path),
        candidate_context=ref(root,context.descriptor_path),finalization_manifest=finalization,
        files_sha256=files,locks_sha256={LOCKS[role]:context.sha256(role) for role in ('source','apt','apps','native_compat')},
        runtime_verification=ref(root,paths['runtime_report']),runtime_metadata=ref(root,paths['runtime_metadata']),
        runtime_input_archive=ref(root,paths['runtime_input_archive']),qualification_execution=ref(root,paths['qualification_execution']),
        activation_receipt=ref(root,paths['activation_receipt']),runtime_capture=capture,native_execution=native_graph,
        qualifier_input_verification=verification,host_tests=ref(root,paths['host_report']),host_execution=envelope,
        runner_prepare=ref(root,paths['prepare_report']),runner_failure_fixture=ref(root,paths['smoke_report']),
        bsp_replay=ref(root,paths['bsp_report']),native_qualification=ref(root,ACT['retained_evidence'](root,apps['qualification'])),
        fresh_activation_job_id=metadata['job_id'],runtime_check_count=count,host_test_count=host['total_tests'],host_skipped_count=0,
        native_runner_assertion_count=assertions,bsp_modules_per_replay=modules,bsp_overlays_per_replay=overlays,
        selected_seed_lock_sha256=sha(root/profile['lock_paths']['seed_apt']))


def build_proposal(build, apps, proof_reference):
    result=copy.deepcopy(build)
    result.update(packages={item['Package']:item['Version'] for item in apps['packages']},milestone=REFRESH,
        qualification='Fresh native package/source, detached activation, independent runtime verification, current Linux suites/preparation/runner fixtures and two unchanged baseline BSP replays passed. Exported image and physical acceptance remain separate.',
        pipeline_qualification={key:proof_reference[key] for key in ('path','sha256')},
        full_image_built=False,hardware_qualified=False,battery_qualified=False)
    return result


def bind(args, root=ROOT):
    root=Path(root).resolve();output=fresh_output(root,args.output);proposal_path=fresh_output(root,args.build_lock_proposal)
    facts=assess(args,root)
    proof=dict(schema=1,profile='tyrell-zero',scope='pre-image-pipeline',status='passed',refresh_kind=REFRESH,
        created_utc=datetime.now(timezone.utc).isoformat(),
        tests=TESTS,fresh_native_build=True,fresh_runtime_activation=True,fresh_source_stage_replay=False,
        full_image_built=False,exported_image_qualified=False,hardware_qualified=False,battery_qualified=False,
        device_access=False,sd_card_access=False,**facts)
    identity=dict(path=str(output.relative_to(root)),sha256=hashlib.sha256(encoded(proof)).hexdigest())
    context=INPUTS['load_inputs'](root,args.candidate_context)
    proposal=build_proposal(read(root/C['BUILD']),context.read_json('apps'),identity)
    write_new(output,proof);write_new(proposal_path,proposal)
    return dict(status='bound-not-selected',proof=str(output),build_lock_proposal=str(proposal_path),
                expected_locks_sha256=facts['previous_locks_sha256'],hardware_qualified=False)


def evidence_arguments(root, proof):
    names=dict(runtime_report='runtime_verification',runtime_metadata='runtime_metadata',runtime_input_archive='runtime_input_archive',
        qualification_execution='qualification_execution',activation_receipt='activation_receipt',host_report='host_tests',
        prepare_report='runner_prepare',smoke_report='runner_failure_fixture',bsp_report='bsp_replay',candidate_context='candidate_context')
    return SimpleNamespace(**{name:bound(root,proof[key]) for name,key in names.items()})


def select(args, root=ROOT):
    root=Path(root).resolve()
    with C['selection_transaction'](root):return select_locked(args,root)


def select_locked(args, root):
    expected=read(args.expected_locks);expected_locks(root,expected)
    proposal_path=regular(args.build_lock_proposal);proposal_bytes=proposal_path.read_bytes();proposal=C['read_bytes'](proposal_bytes)
    proof_path=bound(root,proposal['pipeline_qualification']);proof=read(proof_path)
    C['passed'](proof,'pre-image-pipeline')
    require(proof.get('schema') == 1 and proof.get('profile') == 'tyrell-zero' and proof.get('refresh_kind') == REFRESH
            and proof.get('tests') == TESTS and proof.get('fresh_native_build') is True
            and proof.get('fresh_runtime_activation') is True and proof.get('previous_locks_sha256') == expected,
            'Incomplete native cohort selection proof')
    C['false_flags'](proof,'fresh_source_stage_replay','full_image_built','exported_image_qualified','hardware_qualified',
        'battery_qualified','device_access','sd_card_access')
    evidence=evidence_arguments(root,proof);facts=assess(evidence,root)
    require(all(proof.get(key) == value for key,value in facts.items()), 'Native proof differs from actual current evidence')
    context=INPUTS['load_inputs'](root,evidence.candidate_context)
    previous={name:(root/'locks'/name).read_bytes() for name in SUBJECTS}
    require({name:hashlib.sha256(data).hexdigest() for name,data in previous.items()} == expected,
            'Retained selection snapshot differs from expected old lock bytes')
    require(proposal == build_proposal(C['read_bytes'](previous[LOCKS['build']]),context.read_json('apps'),ref(root,proof_path)),
            'Native proposal changes unrelated BUILD policy')
    proposed={name:context.read_bytes(role) for role,name in LOCKS.items()}
    proposed[LOCKS['build']]=proposal_bytes
    require(proposed[LOCKS['apt']] == previous[LOCKS['apt']], 'Native selection cannot replace OS APT bytes')
    backup=new_directory(root,args.previous_locks_output)
    for name,data in previous.items():
        with (backup/name).open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
    require({name:sha(backup/name) for name in SUBJECTS} == expected, 'Retained lock backup bytes differ')
    write_new(backup/'selection-inputs.json',dict(schema=1,previous_locks_sha256=expected,
        proposals_sha256={name:hashlib.sha256(data).hexdigest() for name,data in proposed.items()},proof=ref(root,proof_path)))
    expected_locks(root,expected);written=[]
    try:
        for name in (LOCKS['apps'],LOCKS['native_compat'],LOCKS['source'],LOCKS['build']):
            current={key:hashlib.sha256(proposed[key]).hexdigest() if key in written else value for key,value in expected.items()}
            expected_locks(root,current)
            C['atomic_bytes'](root/'locks'/name,proposed[name],expected_sha256=expected[name]);written.append(name)
        inspected=runpy.run_path(str(root/'image/profiles.py'))['inspect_profile'](root=root)
        require(inspected.get('build_ready') is True, 'Authoritative native profile gate failed: '+json.dumps(inspected.get('blockers')))
    except BaseException as error:
        preserved=[]
        for name in reversed(written):
            target=root/'locks'/name
            try:
                info=target.lstat()
                if (target != target.resolve() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or target.read_bytes() != proposed[name]):
                    preserved.append(name);continue
                C['atomic_bytes'](target,previous[name],expected_sha256=hashlib.sha256(proposed[name]).hexdigest())
            except (OSError,ValueError):
                # Another writer or I/O failure must not prevent rollback of
                # independent locks that still contain this transaction's bytes.
                preserved.append(name)
        if preserved:error.add_note('Preserved changed/unavailable locks during rollback: '+', '.join(preserved))
        raise
    return dict(status='selected',proof=str(proof_path),previous_locks=str(backup),profile_build_ready=True,
                full_image_built=False,hardware_qualified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    commands=parser.add_subparsers(dest='action',required=True)
    staging=commands.add_parser('candidate',allow_abbrev=False)
    for name in ('capture-artifacts','integration-artifacts','wizard-artifacts','output-directory'):
        staging.add_argument('--'+name,type=Path,required=True)
    final=commands.add_parser('finalize',allow_abbrev=False)
    for name in ('candidate-context','runtime-report','runtime-metadata','qualification-execution','output-directory'):
        final.add_argument('--'+name,type=Path,required=True)
    binding=commands.add_parser('bind',allow_abbrev=False)
    for name in ('candidate-context','runtime-report','runtime-metadata','runtime-input-archive','qualification-execution',
                 'activation-receipt','host-report','prepare-report','smoke-report','bsp-report','output','build-lock-proposal'):
        binding.add_argument('--'+name,type=Path,required=True)
    selection=commands.add_parser('select',allow_abbrev=False)
    for name in ('build-lock-proposal','expected-locks','previous-locks-output'):selection.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();print(json.dumps(globals()[args.action](args),sort_keys=True))


if __name__ == '__main__':main()
