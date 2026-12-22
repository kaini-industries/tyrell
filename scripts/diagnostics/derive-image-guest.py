#!/usr/bin/env python3
"""Derive an explicitly identified diagnostic clone; no physical media accepted.

Host-facing entry point: derive-image.py. All source/archive inputs are frozen
before execution. The privileged worker runs only in private Linux namespaces.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import time

JOB_ID = re.compile(r'[0-9]{8}T[0-9]{12}Z-[a-f0-9]{8}\Z')
DIGEST = re.compile(r'[a-f0-9]{64}\Z')
INSTALL = {
    'scripts/diagnostics/tyrell-zero-development-diagnostics': ('/usr/libexec/tyrell-zero-development-diagnostics', 0o755),
    'scripts/diagnostics/tyrell-zero-development-diagnostics.service': ('/usr/lib/systemd/system/tyrell-zero-development-diagnostics.service', 0o644),
    'scripts/diagnostics/README.md': ('/usr/share/doc/tyrell-zero-development-diagnostics/README.md', 0o644),
}
TOOLS = {'scripts/diagnostics/derive-image.py', 'scripts/diagnostics/derive-image-guest.py'}
SOURCES = set(INSTALL) | TOOLS
MARKER = '/etc/tyrell-diagnostic.json'
LINKS = {
    '/usr/bin/tyrell-diagnostics': '/usr/libexec/tyrell-zero-development-diagnostics',
    '/etc/systemd/system/multi-user.target.wants/tyrell-zero-development-diagnostics.service': '/usr/lib/systemd/system/tyrell-zero-development-diagnostics.service',
}
NEW_DIRS = {'/usr/share/doc/tyrell-zero-development-diagnostics'}
SPLASH_DROPIN = b'[Service]\nExecStartPre=/usr/bin/systemctl --system --no-ask-password stop fb_load.service\n'
SPLASH_DROPINS = ['/etc/systemd/system/tyrell-zero-wizard.service.d/10-splash-handoff.conf',
                  '/etc/systemd/system/tyrell-zero-session.service.d/10-splash-handoff.conf']
MAX_ARCHIVE = 64 * 1024**2
MAX_RAW = 64 * 1024**3
LOOP_COLUMNS = 'NAME,BACK-FILE,RO,BACK-INO,BACK-MAJ,BACK-MIN'
LIMITS = {'boot_snapshot_boottime_seconds': [45, 105], 'snapshot_runtime_seconds': 12,
          'snapshot_output_bytes': 2097152, 'service_runtime_max_seconds': 135,
          'retained_snapshots': 16, 'retained_bundles': 3, 'total_output_bytes': 67108864,
          'bundle_input_bytes': 8388608, 'bundle_output_bytes': 10485760,
          'directory_lock_wait_seconds': 3, 'logs_directory': '/var/log/tyrell-zero-development',
          'logs_directory_mode': 0o700}

def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), 'hash input is not a regular file')
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def span(stream, start, size):
    stream.seek(start)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        data = stream.read(min(4 * 1024 * 1024, remaining))
        require(data, 'short raw-image range')
        digest.update(data)
        remaining -= len(data)
    return digest.hexdigest()


def dump(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, sort_keys=True, separators=(',', ':'))
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def regular(path):
    require(path == path.resolve() and not path.is_symlink(), 'canonical regular input required')
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
            and not info.st_mode & 0o022, 'root-owned nonwritable regular input required')
    return info


def safe(root, name, *, absent=False):
    require(name.startswith('/') and '..' not in Path(name).parts, 'unsafe image path')
    path = root
    parts = Path(name).parts[1:]
    for index, part in enumerate(parts):
        path /= part
        if not os.path.lexists(path):
            require(absent and index == len(parts) - 1, 'missing image parent/input: ' + name)
            return path
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode) and info.st_uid == 0, 'unsafe image path ownership/type: ' + name)
        if index < len(parts) - 1:
            require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o022, 'unsafe image parent: ' + name)
    return path


def inventory(root):
    result = {}
    todo = [root]
    total = 0
    while todo:
        directory = todo.pop()
        for path in sorted(directory.iterdir()):
            info = path.lstat()
            name = '/' + str(path.relative_to(root))
            require(len(result) < 150000, 'root inventory exceeds entry budget')
            row = dict(mode=stat.S_IMODE(info.st_mode), uid=info.st_uid, gid=info.st_gid)
            attrs = {}
            for key in sorted(os.listxattr(path, follow_symlinks=False)):
                attrs[key] = hashlib.sha256(os.getxattr(path, key, follow_symlinks=False)).hexdigest()
            row['xattrs'] = attrs
            if not stat.S_ISDIR(info.st_mode):
                row.update(atime_ns=info.st_atime_ns, mtime_ns=info.st_mtime_ns,
                           ctime_ns=info.st_ctime_ns)
            if stat.S_ISDIR(info.st_mode):
                row['type'] = 'directory'
                todo.append(path)
            elif stat.S_ISREG(info.st_mode):
                total += info.st_size
                require(total <= 16 * 1024 ** 3, 'root regular-file scan exceeds byte budget')
                row.update(type='regular', bytes=info.st_size, nlink=info.st_nlink,
                           inode=info.st_ino, sha256=sha(path))
            elif stat.S_ISLNK(info.st_mode):
                row.update(type='symlink', target=os.readlink(path))
            elif stat.S_ISCHR(info.st_mode) or stat.S_ISBLK(info.st_mode):
                row.update(type='character' if stat.S_ISCHR(info.st_mode) else 'block', device=info.st_rdev)
            elif stat.S_ISFIFO(info.st_mode):
                row['type'] = 'fifo'
            elif stat.S_ISSOCK(info.st_mode):
                row['type'] = 'socket'
            else:
                raise RuntimeError('unsupported root entry: ' + name)
            result[name] = row
    return result


def strict_json(data):
    def pairs(rows):
        value = {}
        for name, item in rows:
            require(name not in value, 'duplicate JSON key')
            value[name] = item
        return value
    def invalid(_value):
        raise ValueError('nonfinite JSON value')
    value = json.loads(data, object_pairs_hook=pairs, parse_constant=invalid)
    require(isinstance(value, dict), 'JSON object required')
    return value


def base_identity(data):
    """Bind a real independently verified base, not a historical image label."""
    manifest = strict_json(data)
    report, inputs = manifest.get('verification', {}), manifest.get('inputs', {})
    image = report.get('image', {})
    require(report.get('status') == 'passed' and report.get('scope') == 'offline-read-only-image'
            and report.get('profile_id') == 'tyrell-zero' and report.get('failed_checks') == 0,
            'base must have passed independent file-image verification')
    checks = report.get('checks')
    require(isinstance(checks, list) and checks and all(r.get('passed') is True for r in checks),
            'base contains missing or failed verification checks')
    require(manifest.get('kind') == 'Tyrell Debian image' and inputs.get('profile_id') == 'tyrell-zero'
            and inputs.get('build_mode') == 'zero-native' and inputs.get('pre_image_candidate') is not True,
            'qualified normal Zero base required')
    require(JOB_ID.fullmatch(str(inputs.get('job_id', ''))) is not None,
            'base job identity is invalid')
    require(re.fullmatch(r'[a-f0-9]{40}', str(inputs.get('source_commit', ''))) is not None,
            'base source identity is absent')
    raw = image.get('sha256_after')
    require(DIGEST.fullmatch(str(raw)) is not None and image.get('sha256_before') == raw
            and manifest.get('compressed_payload_sha256') == raw,
            'verified raw/compressed payload identities differ')
    size = image.get('bytes')
    require(type(size) is int and 1024**3 <= size <= MAX_RAW and size % 512 == 0,
            'base raw image size is outside the supported budget')
    name = 'tyrell-zero-trixie-arm64-lite.img.xz'
    compressed = manifest.get('sha256', {}).get(name)
    require(DIGEST.fullmatch(str(compressed)) is not None, 'base compressed artifact identity absent')
    provenance = manifest.get('provenance', {})
    require(set(provenance) == {'job_id', 'attempt_id', 'bundle_sha256', 'input_archive', 'guest_manifest_sha256'}
            and provenance['job_id'] == inputs['job_id'] and type(provenance['attempt_id']) is int
            and provenance['attempt_id'] > 0 and provenance['input_archive'] == 'image-input.tar'
            and DIGEST.fullmatch(str(provenance['bundle_sha256'])) is not None
            and DIGEST.fullmatch(str(provenance['guest_manifest_sha256'])) is not None
            and manifest['sha256'].get('image-input.tar') == provenance['bundle_sha256'],
            'base must be a provenance-bound normal exported image')
    return {'job_id': inputs['job_id'], 'source_commit': inputs['source_commit'],
            'attempt_id': provenance['attempt_id'], 'input_archive_sha256': provenance['bundle_sha256'],
            'guest_manifest_sha256': provenance['guest_manifest_sha256'],
            'raw_sha256': raw, 'raw_bytes': size, 'compressed_filename': name,
            'compressed_sha256': compressed, 'compressed_payload_sha256': raw,
            'manifest_sha256': hashlib.sha256(data).hexdigest(),
            'inputs_sha256': hashlib.sha256(json.dumps(inputs, sort_keys=True,
                                                      separators=(',', ':')).encode()).hexdigest()}


def geometry(table, size):
    """Reject overlaps/overflow and retain hashes of every non-root byte."""
    require(isinstance(table, dict) and table.get('label') == 'dos'
            and table.get('sectorsize') == 512, 'two-partition DOS image required')
    parts = table.get('partitions', [])
    require(isinstance(parts, list) and len(parts) == 2, 'exactly two partitions required')
    boot, root = parts
    require(all(type(p.get(k)) is int and p[k] > 0 for p in parts for k in ('start', 'size')),
            'positive integer partition geometry required')
    require(str(boot.get('type', '')).lower() in {'b', 'c', '0b', '0c'}
            and str(root.get('type')) == '83' and boot['size'] * 512 == 512 * 1024**2
            and boot['start'] + boot['size'] <= root['start']
            and (root['start'] + root['size']) * 512 <= size,
            'invalid boot/root partition geometry')
    return {'boot_start': boot['start'] * 512, 'boot_bytes': boot['size'] * 512,
            'root_start': root['start'] * 512, 'root_end': (root['start'] + root['size']) * 512}


def read_archive(path, expected):
    """Read once through a held no-follow descriptor; never execute archive code."""
    require(DIGEST.fullmatch(expected) is not None, 'archive hash invalid')
    require(path == path.resolve() and not path.is_symlink(), 'canonical archive required')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_size <= MAX_ARCHIVE, 'bounded single-link archive required')
        data = f.read(MAX_ARCHIVE + 1)
    require(len(data) == info.st_size and hashlib.sha256(data).hexdigest() == expected,
            'frozen archive differs')
    payloads = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        for member in archive:
            require(member.name not in payloads and member.name in SOURCES | {'base-manifest.json', 'inputs.json'}
                    and member.isfile() and member.size <= 32 * 1024**2,
                    'unexpected, duplicate or nonregular archive member')
            payloads[member.name] = archive.extractfile(member).read()
    require(set(payloads) == SOURCES | {'base-manifest.json', 'inputs.json'}, 'incomplete frozen archive')
    inputs = strict_json(payloads['inputs.json'])
    require(set(inputs) == {'schema', 'kind', 'diagnostic_id', 'base', 'files', 'links', 'limits'}
            and type(inputs['schema']) is int and inputs['schema'] == 1
            and inputs['kind'] == 'tyrell-diagnostic-derivation-inputs',
            'invalid derivation input schema')
    require(isinstance(inputs['diagnostic_id'], str)
            and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', inputs['diagnostic_id']) is not None,
            'invalid diagnostic identity')
    require(inputs['base'] == base_identity(payloads['base-manifest.json'])
            and inputs['links'] == LINKS and inputs['limits'] == LIMITS,
            'frozen base, link or limit identity differs')
    require(set(inputs['files']) == SOURCES | {'base-manifest.json'}, 'source allowlist differs')
    for name, spec in inputs['files'].items():
        body = payloads[name]
        require(set(spec) == {'bytes', 'sha256'} and spec['bytes'] == len(body)
                and spec['sha256'] == hashlib.sha256(body).hexdigest(), 'captured source differs: ' + name)
        if name in SOURCES:
            require(len(body) <= 65536, 'source exceeds reviewed size bound')
    return data, inputs, payloads


def validate_delta(before, after, files, links, directories):
    require(set(after)-set(before) == set(files)|set(links)|set(directories)
            and set(before) <= set(after), 'entries changed outside the closed addition list')
    require(all(before[name] == after[name] for name in before), 'an existing root entry changed')
    for name, (data, mode) in files.items():
        row = after[name]
        require(row['type'] == 'regular' and row['mode'] == mode and row['uid'] == row['gid'] == 0
                and row['nlink'] == 1 and row['sha256'] == hashlib.sha256(data).hexdigest(),
                'added file metadata/content differs')
    for name, target in links.items():
        row = after[name]
        require(row['type'] == 'symlink' and row['target'] == target and row['mode'] == 0o777
                and row['uid'] == row['gid'] == 0, 'added symlink differs')
    require(set(directories) <= NEW_DIRS and all(after[name]['type'] == 'directory'
            and after[name]['mode'] == 0o755 and after[name]['uid'] == after[name]['gid'] == 0
            for name in directories), 'new directory metadata differs')


def validate_loop_info(values, loop, derived, read_only=None, identity=None):
    require(re.fullmatch(r'/dev/loop[0-9]+', loop) is not None and isinstance(values, list)
            and len(values) == 1 and values[0].get('name') == loop,
            'unexpected loop device identity')
    value = values[0]
    require(Path(value.get('back-file', value.get('back_file', ''))).resolve() == derived,
            'loop backing is not the owned diagnostic clone')
    if identity is not None:
        device, inode = identity
        require(type(value.get('back-ino')) is int and value['back-ino'] == inode
                and str(value.get('back-maj')) == str(os.major(device))
                and str(value.get('back-min')) == str(os.minor(device)),
                'loop backing device/inode differs from the owned clone')
    if read_only is not None:
        require(value.get('ro') in ((True, 1, '1') if read_only else (False, 0, '0')),
                'loop read-only state differs')


def recover_owned_loops(derived, identity, command):
    """Recover allocation even if losetup failed before returning its name."""
    info = regular(derived)
    current = (info.st_dev, info.st_ino)
    require(identity is None or current == identity, 'owned clone was replaced before cleanup')
    for attempt in range(3):
        document = strict_json(command('failure-associations-'+str(attempt),
            ['/usr/sbin/losetup', '--json', '--output', LOOP_COLUMNS, '--associated', derived], timeout=15))
        values = document.get('loopdevices')
        require(isinstance(values, list) and len(values) <= 4, 'unexpected owned-loop association inventory')
        if not values: return
        require(identity is not None, 'cannot identify allocated loop backing safely')
        names = [row.get('name') for row in values]
        require(len(set(names)) == len(names), 'duplicate loop association inventory')
        for index, value in enumerate(values):
            name = value.get('name')
            validate_loop_info([value], name, derived, identity=identity)
            selected = strict_json(command('failure-owned-backing-'+str(attempt)+'-'+str(index),
                ['/usr/sbin/losetup', '--json', '--output', LOOP_COLUMNS, name], timeout=15)).get('loopdevices')
            validate_loop_info(selected, name, derived, identity=identity)
            command('failure-owned-detach-'+str(attempt)+'-'+str(index),
                    ['/usr/sbin/losetup', '--detach', name], timeout=15)
        time.sleep(0.1)
    values = strict_json(command('failure-final-associations',
        ['/usr/sbin/losetup', '--json', '--output', LOOP_COLUMNS, '--associated', derived], timeout=15)).get('loopdevices')
    require(values == [], 'owned diagnostic loop remains attached after bounded recovery')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--input-archive', type=Path, required=True)
    parser.add_argument('--input-sha256', required=True)
    args = parser.parse_args(argv)
    require(sys.platform == 'linux' and os.geteuid() == 0
            and os.uname().machine in ('aarch64', 'arm64'), 'native ARM64 Linux root required')
    require(os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt')
            and os.readlink('/proc/self/ns/net') != os.readlink('/proc/1/ns/net'),
            'private mount AND network namespaces required')
    os.umask(0o077)
    job = args.job.absolute()
    require(job == job.resolve() and re.fullmatch(r'/var/tmp/tyrell-zero-diagnostic-[0-9TZ-]+[a-f0-9]{8}', str(job))
            and not os.path.lexists(job), 'fresh root-private diagnostic job required')
    frozen, inputs, payloads = read_archive(args.input_archive, args.input_sha256)
    base = inputs['base']; size = base['raw_bytes']
    image = Path('/var/tmp/tyrell-zero-image-jobs') / base['job_id'] / 'work/pi-gen/work/tyrell-zero-trixie-arm64/export-image/tyrell-zero-trixie-arm64-lite.img'
    current = Path('/var/tmp/tyrell-zero-image-jobs')
    for part in image.relative_to(current).parts[:-1]:
        current /= part
        info = current.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'unsafe base-image parent')
    base_info = regular(image)
    require(base_info.st_size == size, 'base raw size differs')
    source = os.fdopen(os.open(image, os.O_RDONLY | os.O_NOFOLLOW), 'rb')
    held = os.fstat(source.fileno())
    require((held.st_dev, held.st_ino, held.st_size) == (base_info.st_dev, base_info.st_ino, size)
            and stat.S_ISREG(held.st_mode), 'base changed while opening')
    require(span(source, 0, size) == base['raw_sha256'], 'base raw checksum differs')
    lock = os.open('/var/tmp/tyrell-locks/builder.lock', os.O_RDWR | os.O_NOFOLLOW)
    require(stat.S_ISREG(os.fstat(lock).st_mode), 'guest builder lock must be regular')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    job.mkdir(mode=0o700)
    (job / 'inputs.tar').write_bytes(frozen)
    results = job / 'results'; results.mkdir(mode=0o700)
    derived = job / 'diagnostic.img'; compressed = job / 'diagnostic.img.xz'
    mount = job / 'root'; mount.mkdir(mode=0o700)
    commands, cleanup = [], []
    loop = None
    owned_identity = None
    report = {'schema': 1, 'scope': 'additive-development-diagnostic-derivation', 'status': 'running',
              'base': base, 'diagnostic_id': inputs['diagnostic_id'], 'input_archive_sha256': args.input_sha256,
              'diagnostic_release_qualified': False, 'hardware_qualified': False, 'battery_qualified': False,
              'image_programs_executed': False, 'services_started': False, 'physical_media_access': False,
              'package_payload_changed': False, 'driver_payload_changed': False, 'firmware_changed': False,
              'commands': commands, 'created_utc': datetime.now(timezone.utc).isoformat()}

    def command(label, argv, *, pass_fds=(), required=True, extra_env=None, timeout=180):
        environment = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C.UTF-8')
        if extra_env:
            require(set(extra_env) == {'SYSTEMD_GENERATOR_PATH'}, 'unsupported inspection environment')
            environment.update(extra_env)
        execution = subprocess.run(list(map(str, argv)), check=False, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   env=environment, timeout=timeout, pass_fds=pass_fds)
        require(len(execution.stdout) <= 1024**2, 'command output exceeds budget')
        (results / (label + '.txt')).write_bytes(execution.stdout)
        commands.append(dict(label=label, argv=list(map(str, argv)), exit_code=execution.returncode,
                             log=label + '.txt', sha256=hashlib.sha256(execution.stdout).hexdigest()))
        require(not required or execution.returncode == 0, 'diagnostic command failed: ' + label)
        return execution.stdout.decode('utf-8')

    def attach(read_only, label):
        nonlocal loop
        argv = ['/usr/sbin/losetup', '--find', '--show', '--partscan']
        if read_only: argv.append('--read-only')
        loop = command(label + '-attach', [*argv, derived]).strip()
        require(re.fullmatch(r'/dev/loop[0-9]+', loop), 'unexpected loop device')
        value = json.loads(command(label + '-backing', ['/usr/sbin/losetup', '--json', '--output', LOOP_COLUMNS, loop]))['loopdevices']
        validate_loop_info(value, loop, derived, read_only, owned_identity)
        require(stat.S_ISBLK(Path(loop + 'p2').stat().st_mode), 'derived root partition missing')
        options = 'ro,noload,nodev,nosuid,noexec,noatime' if read_only else 'rw,nodev,nosuid,noexec,noatime'
        command(label + '-mount-root', ['/usr/bin/mount', '-t', 'ext4', '-o', options, loop + 'p2', mount])

    def detach(label):
        nonlocal loop
        if mount.is_mount(): command(label + '-unmount', ['/usr/bin/umount', mount])
        if loop:
            value = json.loads(command(label + '-owned-backing', ['/usr/sbin/losetup', '--json', '--output',
                                                                   LOOP_COLUMNS, loop]))['loopdevices']
            validate_loop_info(value, loop, derived, identity=owned_identity)
            command(label + '-detach', ['/usr/sbin/losetup', '--detach', loop]); loop = None
        require(not command(label + '-associated', ['/usr/sbin/losetup', '--noheadings', '--output', 'NAME', '--associated', derived]).strip(),
                'derived image loop remains attached')

    try:
        command('private-propagation', ['/usr/bin/mount', '--make-rprivate', '/'])
        command('clone-original', ['/usr/bin/cp', '--reflink=auto', '--sparse=always', '--no-clobber', '--',
                                   '/proc/self/fd/' + str(source.fileno()), derived], pass_fds=(source.fileno(),))
        copied = regular(derived)
        owned_identity = (copied.st_dev, copied.st_ino)
        require(copied.st_size == size and (copied.st_dev, copied.st_ino) != (base_info.st_dev, base_info.st_ino)
                and sha(derived) == base['raw_sha256'], 'diagnostic clone differs before changes')
        table = json.loads(command('partition-table', ['/usr/sbin/sfdisk', '--json', derived]))['partitiontable']
        g = geometry(table, size)
        boot_sha = span(source, g['boot_start'], g['boot_bytes'])
        mbr_sha = span(source, 0, 512)
        outside = [span(source, 0, g['root_start']), span(source, g['root_end'], size-g['root_end'])]
        attach(True, 'baseline-read-only')
        for name in SPLASH_DROPINS:
            require(safe(mount, name).read_bytes() == SPLASH_DROPIN, 'base splash handoff is not already fixed')
        metadata = safe(mount, '/etc/tyrell-image.json'); metadata_sha = sha(metadata)
        require(strict_json(metadata.read_bytes()) == strict_json(payloads['base-manifest.json'])['inputs'],
                'base image metadata differs from the verified manifest')
        require(not os.path.lexists(mount / MARKER.lstrip('/')), 'base is already a diagnostic derivation')
        before = inventory(mount); dump(results / 'root-before.json', before)
        package_sha = before['/var/lib/dpkg/status']['sha256']
        detach('baseline-read-only-cleanup')
        attach(False, 'write')
        require(inventory(mount) == before, 'write mount changed original root entries before additions')
        new_files = {destination: (payloads[name], mode) for name, (destination, mode) in INSTALL.items()}
        marker = {'schema': 1, 'kind': 'tyrell-development-diagnostic-image',
                  'diagnostic_id': inputs['diagnostic_id'], 'base': base,
                  'input_archive_sha256': args.input_sha256,
                  'source_identities': inputs['files'], 'declared_collection_limits': LIMITS,
                  'added_symlinks': LINKS, 'original_image_metadata_sha256': metadata_sha,
                  'diagnostic_release_qualified': False, 'hardware_qualified': False,
                  'battery_qualified': False, 'software_packages_changed': False,
                  'drivers_changed': False, 'controller_firmware_changed': False,
                  'new_root_app_grants': False}
        new_files[MARKER] = ((json.dumps(marker, sort_keys=True, separators=(',', ':'))+'\n').encode(), 0o644)
        created_dirs = []
        for name, (data, mode) in new_files.items():
            parent_name = str(Path(name).parent); parent = mount / parent_name.lstrip('/')
            if not os.path.lexists(parent):
                require(parent_name in NEW_DIRS, 'unexpected missing install directory')
                safe(mount, str(Path(parent_name).parent)); parent.mkdir(mode=0o755); parent.chmod(0o755)
                created_dirs.append(parent_name)
            else:
                require(stat.S_ISDIR(safe(mount, parent_name).lstat().st_mode), 'install parent must be a directory')
            path = safe(mount, name, absent=True)
            require(not os.path.lexists(path), 'diagnostic path already exists')
            with path.open('xb') as stream:
                os.chmod(path, mode); stream.write(data); stream.flush(); os.fsync(stream.fileno())
        for name, target in LINKS.items():
            path = safe(mount, name, absent=True)
            require(not os.path.lexists(path), 'diagnostic symlink already exists'); os.symlink(target, path)
        disabled = job / 'disabled-generators'; disabled.mkdir(mode=0o700)
        generator_env = {'SYSTEMD_GENERATOR_PATH': str(disabled)}
        analyzer = '/usr/bin/systemd-analyze'
        command('unit-generator-option-probe', [analyzer, '--generators=no', '--version'],
                required=False, extra_env=generator_env)
        supports_no_generators = commands[-1]['exit_code'] == 0
        try:
            command('unit-inspection-temporary-exec', ['/usr/bin/mount', '-o', 'remount,rw,nodev,nosuid,exec,noatime', mount])
            flags = set(command('unit-inspection-flags', ['/usr/bin/findmnt', '--noheadings', '--output', 'OPTIONS', '--mountpoint', mount]).strip().split(','))
            require({'rw', 'nodev', 'nosuid', 'noatime'} <= flags and 'noexec' not in flags, 'inspection mount flags differ')
            argv = [analyzer, '--root='+str(mount), '--man=no', '--recursive-errors=no']
            if supports_no_generators: argv.append('--generators=no')
            command('unit-syntax-validation', [*argv, 'verify', 'tyrell-zero-development-diagnostics.service'], extra_env=generator_env)
            report['unit_syntax_validation'] = {'status': 'passed', 'generators_enabled': False,
                                               'image_programs_executed': False}
        finally:
            command('unit-inspection-restore-noexec', ['/usr/bin/mount', '-o', 'remount,rw,nodev,nosuid,noexec,noatime', mount])
            flags = set(command('unit-inspection-restored-flags', ['/usr/bin/findmnt', '--noheadings', '--output', 'OPTIONS', '--mountpoint', mount]).strip().split(','))
            require({'rw', 'nodev', 'nosuid', 'noexec', 'noatime'} <= flags, 'noexec/noatime was not restored')
        after = inventory(mount); dump(results / 'root-after-write.json', after)
        validate_delta(before, after, new_files, LINKS, created_dirs)
        require(sha(metadata) == metadata_sha and sha(safe(mount, '/var/lib/dpkg/status')) == package_sha,
                'metadata/package database changed')
        detach('write-cleanup'); raw_sha = sha(derived)
        attach(True, 'read-only-validation')
        require(inventory(mount) == after, 'persisted root differs from exact allowed additions')
        detach('read-only-cleanup')
        require(sha(derived) == raw_sha, 'read-only validation changed the derived image')
        with derived.open('rb') as stream:
            require(span(stream, g['boot_start'], g['boot_bytes']) == boot_sha and span(stream, 0, 512) == mbr_sha,
                    'boot partition or MBR changed')
            require([span(stream, 0, g['root_start']), span(stream, g['root_end'], size-g['root_end'])] == outside,
                    'bytes outside the root partition changed')
        final_base_info = regular(image)
        require(span(source, 0, size) == base['raw_sha256']
                and (final_base_info.st_dev, final_base_info.st_ino, final_base_info.st_size)
                == (base_info.st_dev, base_info.st_ino, size),
                'base raw changed or was replaced')
        command('compress-diagnostic', ['/usr/bin/xz', '--threads=1', '--compress', '--keep', '--check=crc64', '-3', derived], timeout=600)
        compressed_sha = sha(compressed); payload_sha = hashlib.sha256(); payload_size = 0
        with lzma.open(compressed, 'rb') as stream:
            while block := stream.read(4*1024**2):
                payload_size += len(block); require(payload_size <= size, 'compressed payload exceeds raw size')
                payload_sha.update(block)
        require(payload_size == size and payload_sha.hexdigest() == raw_sha, 'compressed payload differs from verified diagnostic')
        delta = {'added_regular_files': {name: after[name] for name in new_files},
                 'added_symlinks': {name: after[name] for name in LINKS},
                 'added_directories': {name: after[name] for name in created_dirs},
                 'removed': [], 'changed_existing': [],
                 'comparison': 'All old entry types, non-directory timestamps, regular file bytes/inodes/hardlink counts, ownership, modes, symlink targets and xattrs. Directory times/nlink and filesystem journal/superblock metadata excluded.'}
        dump(results / 'exact-file-delta.json', delta)
        report.update(status='derived-diagnostic-not-release-qualified',
                      derived_image={'path': str(derived), 'bytes': size, 'sha256': raw_sha},
                      compressed_image={'path': str(compressed), 'bytes': compressed.stat().st_size,
                                        'sha256': compressed_sha, 'payload_sha256': raw_sha},
                      original_raw_unchanged=True, boot_partition_unchanged=True, mbr_unchanged=True,
                      outside_root_partition_unchanged=True, package_database_unchanged=True,
                      original_image_metadata_unchanged=True, read_only_validation_passed=True,
                      exact_new_regular_files=list(new_files), exact_new_symlinks=LINKS,
                      created_directories=created_dirs)
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__+': '+str(error)); raise
    finally:
        try:
            if mount.is_mount(): command('failure-cleanup-unmount', ['/usr/bin/umount', mount], timeout=15)
            # losetup can allocate a loop and fail before returning its name.
            # Always query this owned file, independently of the local variable.
            if os.path.lexists(derived): recover_owned_loops(derived, owned_identity, command)
            else: require(owned_identity is None and loop is None, 'owned clone disappeared before cleanup')
        except BaseException as error: cleanup.append(str(error))
        source.close(); os.close(lock)
        report['cleanup_errors'] = cleanup
        if cleanup: report['status'] = 'failed'
        report['completed_utc'] = datetime.now(timezone.utc).isoformat()
        dump(results / 'derivation-report.json', report)
    require(not cleanup, 'diagnostic cleanup failed')
    print(json.dumps({'status': report['status'], 'job': str(job)}, sort_keys=True))


if __name__ == '__main__':
    main()


