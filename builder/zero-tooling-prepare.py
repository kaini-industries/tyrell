#!/usr/bin/env python3
"""Rehearse current captured Zero vendor preparation with frozen native inputs.

The qualification bypass permits preparing inputs while the implementation
proof is stale. All real profile/native input checks remain enforced. This
creates new capture evidence, never selects a proof or edits input locks, and
does not start a VM, build an image or access a device.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
PREFIXES = ('image/', 'builder/', 'packages/tyrell-zero-session/',
            'packages/tyrell-zero-store/', 'packages/tyrell-zero-power-policy/')


def check_prepared(api, vendor, prepared):
    """Check stage placement and installation order in the actual capture."""
    if prepared.get('stages') != ['stage0','stage1','stage2'] or prepared.get('profile_id') != 'tyrell-zero':
        raise ValueError('Prepared source does not identify the Zero stage0-2 recipe')
    for name, identity in prepared['prepared_files_sha256'].items():
        if api['digest'](vendor / name) != identity:raise ValueError('Prepared file changed: ' + name)
    install = (vendor / 'stage2/99-tyrell/00-run.sh').read_text()
    markers = ['activate-image.py prepare', 'apt-get install -y --no-install-recommends',
               'zero_activation.py --prepare-runtime', 'zero_activation.py --root']
    positions = [install.index(marker) for marker in markers]
    if positions != sorted(positions):raise ValueError('Custom installation order differs')
    if (vendor / 'stage2/SKIP_IMAGES').exists():raise ValueError('stage2 export remains disabled')
    if (vendor / 'stage4/99-tyrell').exists():raise ValueError('Desktop Tyrell stage survived Zero preparation')
    stage2 = (vendor / 'stage2/prerun.sh').read_text()
    if '${TYRELL_APT_BASE:?Frozen APT server missing}' not in stage2 or 'TYRELL_FROZEN_APT' not in stage2:
        raise ValueError('Prepared stage2 does not use the frozen repository')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--storage', type=Path, required=True, help='Zero cache with downloads/ and commit-keyed sources/')
    parser.add_argument('--apt-repository', type=Path, required=True, help='Existing qualified three-stage Zero repository')
    parser.add_argument('--output-parent', type=Path, required=True, help='Fresh captures go below this canonical path; allow space for a full input bundle')
    parser.add_argument('--candidate-context', type=Path, help='Bound candidate locks for pre-image qualification only')
    args = parser.parse_args()
    api = runpy.run_path(str(ROOT / 'image/zero_pipeline.py'))
    profile_api = runpy.run_path(str(ROOT / 'image/profiles.py'))
    profile_path = Path('image/profiles/tyrell-zero.json')
    profile = profile_api['load_profile'](profile_path)
    inputs = (runpy.run_path(str(ROOT / 'image/zero_inputs.py'))['load_inputs'](ROOT, args.candidate_context)
              if args.candidate_context else None)
    if 'bsp_variant' in profile:raise ValueError('Tooling refresh accepts the unchanged baseline BSP only')
    retained_locks = {name: api['digest'](ROOT / name) for name in profile['lock_paths'].values()}
    parent = args.output_parent.absolute()
    parent.mkdir(parents=True, exist_ok=True)
    if parent != parent.resolve():raise ValueError('Canonical output parent required')
    identifier = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ-') + uuid.uuid4().hex[:8]
    directory = parent / identifier;directory.mkdir(mode=0o700)
    # qualification=True permits exercising preparation before the NEW pipeline
    # proof is published, but validate_inputs still requires real native locks.
    kwargs = dict(qualification=True)
    if inputs: kwargs['candidate_context'] = inputs
    bundle = api['prepare_inputs'](args.storage, directory, profile_path, args.apt_repository, **kwargs)
    metadata = api['verify_bundle'](bundle)
    captured = directory / 'input';captured.mkdir(mode=0o700)
    with tarfile.open(bundle) as archive:archive.extractall(captured, filter='data')
    vendor = captured / 'vendor/pi-gen'
    command = [sys.executable, str(captured / 'image/prepare-zero.py'), str(vendor),
               str(captured / 'assets'), str(captured / 'image-metadata.json')]
    with (directory / 'prepare.log').open('w') as log:
        subprocess.run(command, cwd=captured, check=True, stdout=log, stderr=subprocess.STDOUT)
    prepared = api['read_json']((vendor / 'tyrell-prepared.json').read_text())
    check_prepared(api, vendor, prepared)
    if any(api['digest'](ROOT / name) != identity for name, identity in retained_locks.items()):
        raise ValueError('Canonical baseline lock changed during preparation')
    if inputs: inputs.verify()
    files = {name: identity['sha256'] for name, identity in metadata['files'].items()
             if name.startswith(PREFIXES) or name in {'scripts/builder', profile['lock_paths']['seed_apt']}}
    report = dict(schema=1,status='passed',scope='captured-vendor-preparation',files_sha256=files,
                  capture_sha256=metadata['capture_sha256'],bundle_sha256=api['digest'](bundle),
                  profile_sha256=metadata['profile_sha256'],locks_sha256=metadata['locks_sha256'],
                  prepared_source_sha256=api['digest'](vendor / 'tyrell-prepared.json'),
                  prepared_files_sha256=prepared['prepared_files_sha256'],
                  launcher={'path':'builder/zero-tooling-prepare.py','sha256':api['digest'](Path(__file__))},
                  retained_locks_sha256=retained_locks,retained_locks_unchanged=True,
                  command=command,log_sha256=api['digest'](directory / 'prepare.log'),
                  stage2_export=True,image_build_performed=False,offline_apt=True,
                  custom_install_order=['store-diversion','custom-debs','runtime-detach','activation'],
                  physical_hardware_qualified=False,device_access=False)
    if inputs:
        report.update(pre_image_candidate=True, candidate_input_context=dict(
            descriptor=inputs.descriptor_reference, inputs=inputs.references()), candidate_inputs_unchanged=True)
    api['write_json'](directory / 'runner-prepare.json', report)
    print(json.dumps(dict(directory=str(directory),report=str(directory / 'runner-prepare.json'),
                         bundle=str(bundle),scope=report['scope'],image_build_performed=False), sort_keys=True))


if __name__ == '__main__':main()
