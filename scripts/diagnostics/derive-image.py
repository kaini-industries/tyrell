#!/usr/bin/env python3
"""Add bounded diagnostics to a newly verified Zero image; never access a card."""
import argparse
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok: raise RuntimeError(message)


def source_bytes(path, limit):
    require(path == path.resolve() and not path.is_symlink(), 'canonical regular source required: '+str(path))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
                'bounded single-link regular source required')
        data = stream.read(limit+1)
    require(len(data) == info.st_size, 'source changed while reading')
    return data


def digest(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'single-link regular artifact required')
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def dump(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2); stream.write('\n'); stream.flush(); os.fsync(stream.fileno())


def verify_base_export(directory, manifest, base, strict_json):
    guest_bytes = source_bytes(directory/'guest-image-manifest.json', 32*1024**2)
    require(hashlib.sha256(guest_bytes).hexdigest() == base['guest_manifest_sha256'],
            'base guest manifest differs from export provenance')
    expected = copy.deepcopy(strict_json(guest_bytes))
    expected['provenance'] = manifest['provenance']
    expected['sha256']['image-input.tar'] = base['input_archive_sha256']
    require(expected == manifest, 'base host manifest is not the verified guest augmentation')
    identity = {key: manifest['provenance'][key] for key in ('job_id', 'attempt_id', 'bundle_sha256')}
    require(strict_json(source_bytes(directory/'attempt.json', 65536)) == identity,
            'base attempt differs from export provenance')
    for name, checksum in [('image-input.tar', base['input_archive_sha256']),
                           (base['compressed_filename'], base['compressed_sha256'])]:
        path = directory/name
        require(path == path.resolve() and digest(path) == checksum, 'base export artifact changed: '+name)


@contextmanager
def builder_lock():
    path = ROOT / 'build/builder.lock'
    with path.open('a+') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try: yield
        finally: fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def extract_reports(archive, destination):
    total = 0
    names = set()
    with tarfile.open(archive, 'r:gz') as source:
        for member in source:
            if member.name in ('results', 'results/'):
                require(member.isdir(), 'results root is not a directory'); continue
            parts = Path(member.name).parts
            require(member.isfile() and len(parts) == 2 and parts[0] == 'results'
                    and re.fullmatch(r'[a-z0-9][a-z0-9-]*\.(json|txt)', parts[1]) is not None
                    and member.name not in names and len(names) < 128 and member.size <= 64*1024**2,
                    'unsafe diagnostic report archive member')
            names.add(member.name)
            total += member.size
            require(total <= 256*1024**2, 'report extraction exceeds budget')
            target = destination / member.name
            target.parent.mkdir(mode=0o700, exist_ok=True)
            with target.open('xb') as out:
                shutil.copyfileobj(source.extractfile(member), out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--base-manifest', required=True, type=Path)
    parser.add_argument('--diagnostic-id', required=True)
    parser.add_argument('--output-directory', required=True, type=Path)
    args = parser.parse_args(argv)
    os.umask(0o077)
    helper_path = HERE / 'derive-image-guest.py'
    helper_bytes = source_bytes(helper_path, 65536)
    worker = {'__name__': 'tyrell_diagnostic_derivation_worker', '__file__': str(helper_path)}
    exec(compile(helper_bytes, str(helper_path), 'exec'), worker)
    require(worker['re'].fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', args.diagnostic_id) is not None,
            'diagnostic ID must be 1-64 lowercase letters/digits/hyphens')
    manifest_path = args.base_manifest.absolute()
    manifest_bytes = source_bytes(manifest_path, 32*1024**2)
    base = worker['base_identity'](manifest_bytes)
    verify_base_export(manifest_path.parent, worker['strict_json'](manifest_bytes), base, worker['strict_json'])
    output = args.output_directory.absolute()
    require(output == output.resolve() and not os.path.lexists(output) and output.parent.is_dir(),
            'fresh canonical output directory with an existing parent required')
    require(shutil.disk_usage(output.parent).free >= 2*base['raw_bytes']+4*1024**3,
            'output storage reserve is insufficient')
    output.mkdir(mode=0o700)
    sources = {name: source_bytes(ROOT/name, 65536) for name in sorted(worker['SOURCES'])}
    require(sources['scripts/diagnostics/derive-image-guest.py'] == helper_bytes,
            'guest helper changed during capture')
    sources['base-manifest.json'] = manifest_bytes
    inputs = {'schema': 1, 'kind': 'tyrell-diagnostic-derivation-inputs',
              'diagnostic_id': args.diagnostic_id, 'base': base,
              'files': {name: {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
                        for name, data in sorted(sources.items())},
              'links': worker['LINKS'], 'limits': worker['LIMITS']}
    sources['inputs.json'] = (json.dumps(inputs, sort_keys=True, separators=(',', ':'))+'\n').encode()
    archive = output / 'diagnostic-inputs.tar'
    with tarfile.open(archive, 'x:') as target:
        for name, data in sorted(sources.items()):
            member = tarfile.TarInfo(name); member.size = len(data); member.mode = 0o644
            member.uid = member.gid = 0; member.mtime = 1794528000
            target.addfile(member, io.BytesIO(data))
    archive_sha = digest(archive)
    worker['read_archive'](archive, archive_sha)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-')+uuid.uuid4().hex[:8]
    job = '/var/tmp/tyrell-zero-diagnostic-'+stamp
    transfer = '/var/tmp/tyrell-diagnostic-transfer-'+stamp
    env = dict(os.environ, LIMA_HOME=str(ROOT/'build/lima'))
    result = {'schema': 1, 'kind': 'tyrell-zero-development-diagnostic-export', 'status': 'running',
              'job': job, 'base': base, 'diagnostic_id': args.diagnostic_id,
              'input_archive_sha256': archive_sha, 'source_identities': inputs['files'],
              'physical_media_access': False, 'hardware_qualified': False,
              'diagnostic_release_qualified': False, 'created_utc': datetime.now(timezone.utc).isoformat()}

    def lima(*args, **kwargs):
        return subprocess.run(['limactl', *map(str, args)], env=env, check=True, **kwargs)
    def guest(*args, **kwargs):
        return lima('shell', '--workdir=/tmp', 'tyrell-build', *args, **kwargs)
    def state():
        code = ('import hashlib,json,shutil;print(json.dumps(dict(free=shutil.disk_usage("/var/tmp").free,'
                'dpkg=hashlib.sha256(open("/var/lib/dpkg/status","rb").read()).hexdigest())))')
        return json.loads(guest('python3', '-c', code, stdout=subprocess.PIPE, text=True).stdout)

    try:
        with builder_lock():
            vm = json.loads(lima('list', '--json', 'tyrell-build', stdout=subprocess.PIPE, text=True).stdout)
            require(vm.get('status') == 'Running' and vm.get('arch') == 'aarch64',
                    'existing isolated ARM64 builder must be running')
            try:
                manager = guest('systemctl', 'show', 'tyrell-image-build.service', '-p', 'LoadState',
                                '-p', 'ActiveState', '-p', 'SubState', stdout=subprocess.PIPE, text=True).stdout
            except subprocess.CalledProcessError as error:
                # systemctl can return nonzero for an absent transient unit;
                # accept only an explicit idle/not-found state below.
                manager = error.stdout or ''
            props = dict(line.split('=', 1) for line in manager.splitlines() if '=' in line)
            require(props.get('LoadState') in {'loaded', 'not-found'}
                    and props.get('ActiveState') in {'inactive', 'failed', 'active'}
                    and not (props.get('ActiveState') in {'activating','active','deactivating','reloading'}
                             and props.get('SubState') != 'exited'), 'another image operation owns the builder')
            guest('flock', '-n', '/var/tmp/tyrell-locks/builder.lock', 'true')
            before = state(); result['guest_preflight'] = before
            require(before['free'] >= 2*base['raw_bytes']+4*1024**3, 'guest storage reserve is insufficient')
            transferred = False
            try:
                guest('mkdir', '-m', '700', transfer); transferred = True
                lima('copy', '--backend=scp', archive, 'tyrell-build:'+transfer+'/inputs.tar')
                with (output/'guest-execution.log').open('x') as log:
                    try:
                        guest('sudo', '-n', 'unshare', '--mount', '--net', '--fork', '--propagation', 'private',
                              '--', 'python3', '-c', helper_bytes.decode(), '--job', job,
                              '--input-archive', transfer+'/inputs.tar', '--input-sha256', archive_sha,
                              stdout=log, stderr=subprocess.STDOUT)
                        code = 0
                    except subprocess.CalledProcessError as error: code = error.returncode
                result['guest_exit_code'] = code
                reports = output/'derivation-results.tar.gz'
                with reports.open('xb') as stream:
                    guest('sudo', '-n', 'tar', '-C', job, '-czf', '-', 'results', stdout=stream)
                    stream.flush(); os.fsync(stream.fileno())
                require(reports.stat().st_size <= 128*1024**2, 'diagnostic report archive exceeds budget')
                extract_reports(reports, output)
                report = worker['strict_json']((output/'results/derivation-report.json').read_bytes())
                required = ('original_raw_unchanged','boot_partition_unchanged','mbr_unchanged',
                            'outside_root_partition_unchanged','package_database_unchanged',
                            'original_image_metadata_unchanged','read_only_validation_passed')
                require(code == 0 and report.get('status') == 'derived-diagnostic-not-release-qualified'
                        and report.get('cleanup_errors') == [] and all(report.get(n) is True for n in required)
                        and report.get('base') == base and report.get('input_archive_sha256') == archive_sha,
                        'diagnostic derivation/cleanup validation failed')
                require(set(report.get('exact_new_regular_files', [])) == {*[p for p,_ in worker['INSTALL'].values()], worker['MARKER']}
                        and report.get('exact_new_symlinks') == worker['LINKS'], 'derived file addition scope differs')
                exported = {}
                for key, suffix, expected_guest in [('derived_image','.img',job+'/diagnostic.img'),
                                                   ('compressed_image','.img.xz',job+'/diagnostic.img.xz')]:
                    spec = report[key]
                    require(spec['path'] == expected_guest and type(spec['bytes']) is int
                            and 0 < spec['bytes'] <= base['raw_bytes']+128*1024**2,
                            'derived artifact identity/size differs')
                    name = 'tyrell-zero-'+args.diagnostic_id+suffix
                    partial = output/(name+'.partial'); final = output/name
                    with partial.open('xb') as stream:
                        guest('sudo', '-n', 'cat', expected_guest, stdout=stream)
                        stream.flush(); os.fsync(stream.fileno())
                    require(partial.stat().st_size == spec['bytes'] and digest(partial) == spec['sha256'],
                            'host exported diagnostic bytes differ')
                    partial.rename(final)
                    exported[key] = {'file': name, 'bytes': spec['bytes'], 'sha256': spec['sha256']}
                raw = exported['derived_image']; packed = exported['compressed_image']
                payload_sha = hashlib.sha256(); payload_bytes = 0
                with lzma.open(output/packed['file'], 'rb') as stream:
                    while block := stream.read(4*1024**2):
                        payload_bytes += len(block); require(payload_bytes <= raw['bytes'], 'exported xz payload too large')
                        payload_sha.update(block)
                require(payload_bytes == raw['bytes'] and payload_sha.hexdigest() == raw['sha256'],
                        'host compressed diagnostic payload differs')
                result.update(status='exported-development-diagnostic', artifacts=exported,
                              compressed_payload_sha256=raw['sha256'], derivation_report_sha256=digest(output/'results/derivation-report.json'))
            finally:
                after = state(); result['guest_postflight'] = after
                result['live_builder_dpkg_unchanged'] = before['dpkg'] == after['dpkg']
                require(result['live_builder_dpkg_unchanged'], 'live builder package database changed')
                if transferred:
                    guest('rm', '-f', '--', transfer+'/inputs.tar'); guest('rmdir', '--', transfer)
    except BaseException as error:
        result.update(status='failed', error=type(error).__name__+': '+str(error)); raise
    finally:
        result['completed_utc'] = datetime.now(timezone.utc).isoformat()
        dump(output/'execution.json', result)
    manifest = {'schema': 1, 'kind': 'Tyrell Zero development diagnostic image',
                'classification': 'development-diagnostic', 'hardware_qualified': False,
                'release_qualified': False, 'base': base, 'diagnostic_id': args.diagnostic_id,
                'input_archive_sha256': archive_sha, 'source_identities': inputs['files'],
                'artifacts': result['artifacts'], 'compressed_payload_sha256': result['compressed_payload_sha256'],
                'derivation_report_sha256': result['derivation_report_sha256'],
                'execution_sha256': digest(output/'execution.json'),
                'collection_limits': worker['LIMITS'], 'physical_boot': 'not tested',
                'scope': 'Only closed additive diagnostic files; normal base qualification remains separate.'}
    dump(output/'diagnostic-manifest.json', manifest)
    files = {str(p.relative_to(output)): digest(p) for p in sorted(output.rglob('*')) if p.is_file()}
    with (output/'SHA256SUMS').open('x') as stream:
        stream.write(''.join(f'{checksum}  {name}\n' for name,checksum in sorted(files.items())))
    print(json.dumps({'status': result['status'], 'output_directory': str(output), 'artifacts': result['artifacts']}, indent=2))


if __name__ == '__main__':
    main()
