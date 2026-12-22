#!/usr/bin/env python3
"""Strict, inactive BSP candidate descriptors and offline capture/replay.

This boundary reads source and complete proposed output trees. It never applies
patches, builds, installs, loads drivers, or qualifies a variant for an image.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
KERNEL = '6.18.39+rpt-rpi-v8'
PACKAGE_VERSION = '1:6.18.39-1+rpt1'
BASE_COMMIT = 'a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4'
BASE_ARCHIVE_SHA256 = 'bb671341f2419b2cd20607fb7e00fde4a35a338a8de7036632430375a66514d0'
BASE_COMPAT = 'locks/tyrell-zero-native-compat.json'
BASE_COMPAT_SHA256 = 'a5cbced79ace5b35cbf38f80e8700d028b47cc08fcd8a190d2e3da9123e69257'
PROTECTED_ROOTS = ['/usr/lib/modules', '/usr/lib/firmware', '/boot/firmware/overlays']
BOOT_FILES = ['/boot/firmware/kernel8.img', '/boot/firmware/start.elf', '/boot/firmware/fixup.dat']
MODULE_ROOT = '/usr/lib/modules/' + KERNEL + '/extra/'
LOAD_MODULES = ['bq27xxx_battery', 'bq27xxx_battery_i2c', 'm5ioe1', 'tca8418_keypad_m5stack',
                'es8389_m5stack', 'pwm_bl_m5stack', 'st7789v_m5stack', 'cardputerzero-audio',
                'gpio-forwarder', 'powerfail_suo', 'panel-mipi-dbi-m', 'simple-amplifier']
GATES = ['source-driver-review', 'two-clean-bsp-rebuilds', 'frozen-runtime-compatibility',
         'offline-activation', 'independent-image-verification', 'physical-hardware-acceptance']
SHA = re.compile(r'[0-9a-f]{64}\Z')


class VariantError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise VariantError(message)


def keys(value, expected, label):
    require(isinstance(value, dict) and set(value) == set(expected), label + ' has missing or unsupported fields')


def equal(value, expected, label):
    require(json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True), 'Unsupported ' + label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(value):
    return digest(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def module_identity(name):
    """Kernel/modprobe identities treat hyphens and underscores alike."""
    return name.replace('-', '_')


def read_json(data):
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, 'Duplicate JSON field: ' + key)
            result[key] = value
        return result
    try:
        require(len(data) <= 16 * 1024 * 1024, 'Oversized BSP JSON input')
        value = json.loads(data, object_pairs_hook=pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(VariantError('Nonfinite BSP JSON')))
        require(isinstance(value, dict), 'BSP JSON object required')
        return value
    except (UnicodeError, json.JSONDecodeError) as error:
        raise VariantError('Invalid BSP JSON') from error


def relative(name):
    require(isinstance(name, str) and name and '\\' not in name and '\0' not in name,
            'Invalid BSP input path')
    path = PurePosixPath(name)
    require(not path.is_absolute() and '..' not in path.parts and str(path) == name
            and not any(part.startswith('.env') for part in path.parts), 'Unsafe BSP input path')
    return name


def regular(root, name):
    path = Path(root).resolve()
    for part in PurePosixPath(relative(name)).parts:
        path = path / part
        require(not path.is_symlink(), 'Symlinked BSP input: ' + name)
    require(path.is_file(), 'Missing regular BSP input: ' + name)
    return path


def reference(root, spec, *, prefix=None):
    keys(spec, {'path', 'sha256'}, 'BSP reference')
    name = relative(spec['path'])
    require(SHA.fullmatch(str(spec['sha256'])), 'Invalid BSP input SHA-256')
    if prefix:
        require(name.startswith(prefix), 'BSP input outside its explicit namespace')
    data = regular(root, name).read_bytes()
    require(digest(data) == spec['sha256'], 'Changed bound BSP input: ' + name)
    return data


def _manifest(value, roots):
    keys(value, {'schema', 'roots', 'files'}, 'Complete BSP output manifest')
    equal(value['schema'], 1, 'output manifest schema')
    equal(value['roots'], roots, 'complete BSP output roots')
    files = value['files']
    require(isinstance(files, dict) and bool(files), 'Empty BSP output manifest')
    for name, record in files.items():
        require(isinstance(name, str) and name.startswith('/') and str(PurePosixPath(name)) == name
                and '..' not in PurePosixPath(name).parts
                and any(name == root or name.startswith(root + '/') for root in roots), 'Unexpected BSP output path')
        require(isinstance(record, dict), 'Invalid BSP output identity')
        kind = record.get('type')
        keys(record, {'type', 'mode', 'uid', 'gid'} | ({'sha256'} if kind == 'file' else
             {'target'} if kind == 'symlink' else set()), 'BSP output identity')
        require(kind in {'file', 'directory', 'symlink'}, 'Unsupported BSP output type')
        require(type(record['mode']) is int and 0 <= record['mode'] <= 0o7777
                and (kind == 'symlink' or not record['mode'] & 0o6022), 'Unsafe BSP output mode')
        require(type(record['uid']) is int and record['uid'] == 0
                and type(record['gid']) is int and record['gid'] == 0, 'Root-owned BSP output required')
        if kind == 'file':
            require(SHA.fullmatch(str(record['sha256'])), 'Invalid BSP output SHA-256')
        if kind == 'symlink':
            require(isinstance(record['target'], str) and record['target'] and '\0' not in record['target'],
                    'Invalid BSP symlink target')
        # Every manifest path has its directory ancestry represented, making a
        # missing subtree visible rather than accepting selected files only.
        for parent in PurePosixPath(name).parents:
            if str(parent) in roots or any(str(parent).startswith(root + '/') for root in roots):
                require(files.get(str(parent), {}).get('type') == 'directory', 'Incomplete BSP output ancestry')
    require(all(root in files for root in roots), 'Missing complete BSP output root')
    return files


def _load_descriptor(root, spec):
    value = read_json(reference(root, spec, prefix='image/bsp/variants/'))
    keys(value, {'schema', 'kind', 'id', 'base', 'kernel', 'patches', 'materials',
                 'replacements', 'ownership', 'outputs', 'headers', 'qualification'}, 'BSP variant descriptor')
    equal(value['schema'], 1, 'BSP descriptor schema')
    equal(value['kind'], 'tyrell-zero-bsp-variant', 'BSP descriptor kind')
    require(isinstance(value['id'], str) and re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', value['id'])
            and len(value['id']) <= 64, 'Invalid explicit BSP variant ID')
    equal(spec['path'], 'image/bsp/variants/' + value['id'] + '.json', 'descriptor filename')
    equal(value['base'], {'commit': BASE_COMMIT, 'archive_sha256': BASE_ARCHIVE_SHA256,
                         'native_compat': {'path': BASE_COMPAT, 'sha256': BASE_COMPAT_SHA256}}, 'baseline BSP identity')
    equal(value['kernel'], {'release': KERNEL, 'image_version': PACKAGE_VERSION,
                           'headers_version': PACKAGE_VERSION, 'controller_firmware': 'unchanged'}, 'matching BSP kernel/headers')
    equal(value['qualification'], {'status': 'unqualified', 'build_enabled': False,
                                  'remaining_gates': GATES}, 'inactive variant qualification')
    baseline = read_json(reference(root, value['base']['native_compat']))
    require(baseline.get('schema') == 1 and baseline.get('profile') == 'tyrell-zero'
            and baseline.get('complete') is True, 'Complete baseline compatibility lock required')
    equal(baseline.get('protected_roots'), PROTECTED_ROOTS, 'baseline hardware roots')
    patches = value['patches']
    require(isinstance(patches, list) and bool(patches), 'A variant requires exact ordered patches')
    material_names = set()
    license_names = set()
    material_namespace = 'image/bsp/variants/' + value['id'] + '/'
    require(isinstance(value['materials'], list) and bool(value['materials']), 'BSP source/license materials required')
    for item in value['materials']:
        keys(item, {'role', 'input'}, 'BSP legal/source material')
        require(item['role'] in {'license', 'source-offer', 'review'}, 'Unsupported BSP material role')
        reference(root, item['input'], prefix=material_namespace)
        require(item['input']['path'] not in material_names, 'Duplicate BSP material')
        material_names.add(item['input']['path'])
        if item['role'] == 'license':
            license_names.add(item['input']['path'])
    require({item['role'] for item in value['materials']} == {'license', 'source-offer', 'review'},
            'License, source offer and driver review are all required')
    seen_paths, seen_hashes = set(), set()
    for item in patches:
        keys(item, {'input', 'upstream_commit', 'license'}, 'Ordered BSP patch')
        reference(root, item['input'], prefix='image/bsp/patches/')
        require(item['input']['path'].endswith('.patch') and re.fullmatch(r'[0-9a-f]{40}', str(item['upstream_commit'])),
                'Patch needs a full reviewed upstream identity')
        require(item['license'] in license_names, 'Patch license is not a bound license material')
        require(item['input']['path'] not in seen_paths and item['input']['sha256'] not in seen_hashes, 'Duplicate BSP patch')
        seen_paths.add(item['input']['path']); seen_hashes.add(item['input']['sha256'])
    replacements = value['replacements']
    require(isinstance(replacements, list) and bool(replacements) and len(replacements) <= 2, 'Explicit driver replacements required')
    expected_modules = LOAD_MODULES.copy()
    allowed_changes, roles = set(), set()
    for item in replacements:
        keys(item, {'role', 'previous', 'replacement', 'patch_sha256'}, 'BSP driver replacement')
        previous = {'powerfail': 'powerfail_suo', 'backlight': 'pwm_bl_m5stack'}.get(item['role'])
        require(previous is not None and item['role'] not in roles and item['previous'] == previous,
                'Unsupported or duplicate BSP replacement role')
        require(isinstance(item['replacement'], str) and re.fullmatch(r'[a-z][a-z0-9_]*', item['replacement'])
                and (module_identity(item['replacement']) == module_identity(previous)
                     or module_identity(item['replacement']) not in {module_identity(name) for name in LOAD_MODULES}),
                'Conflicting replacement module')
        require(item['patch_sha256'] in seen_hashes, 'Replacement is not bound to an ordered patch')
        roles.add(item['role'])
        expected_modules[expected_modules.index(previous)] = item['replacement']
        allowed_changes.update({MODULE_ROOT + previous + '.ko', MODULE_ROOT + item['replacement'] + '.ko'})
    require(len({module_identity(name) for name in expected_modules}) == len(expected_modules), 'Dual driver owners')
    equal(value['ownership'], {'load_modules': expected_modules,
          'powerfail_gpio_owner': expected_modules[LOAD_MODULES.index('powerfail_suo')],
          'backlight_owner': expected_modules[LOAD_MODULES.index('pwm_bl_m5stack')],
          'activation': 'blocked'}, 'single driver load/binding ownership')
    roots = PROTECTED_ROOTS + BOOT_FILES
    outputs = _manifest(read_json(reference(root, value['outputs'], prefix='image/bsp/variants/')), roots)
    retained = {name: record for name, record in baseline['protected_files'].items()
                if any(name == base or name.startswith(base + '/') for base in roots)}
    _manifest({'schema': 1, 'roots': roots, 'files': retained}, roots)
    changed = {name for name in outputs.keys() | retained.keys() if outputs.get(name) != retained.get(name)}
    require(changed and changed <= allowed_changes, 'Variant changes an undeclared or incomplete hardware tree')
    for item in replacements:
        require(changed & {MODULE_ROOT + item['previous'] + '.ko', MODULE_ROOT + item['replacement'] + '.ko'},
                'Declared driver replacement lacks changed output')
    for name in expected_modules:
        require(outputs.get(MODULE_ROOT + name + '.ko', {}).get('type') == 'file', 'Missing selected driver module')
    for item in replacements:
        if item['previous'] != item['replacement']:
            require(MODULE_ROOT + item['previous'] + '.ko' not in outputs, 'Dual powerfail/backlight driver owners')
    # The complete baseline also contains its original 2712 module tree. Its
    # exact bytes stay protected; only the selected v8 replacement may change.
    headers = _manifest(read_json(reference(root, value['headers'], prefix='image/bsp/variants/')), ['/headers'])
    require(all(headers.get('/headers/' + name, {}).get('type') == 'file'
                for name in ('Makefile', '.config', 'Module.symvers', 'include/generated/utsrelease.h')),
            'Incomplete matching kernel headers')
    return value


def load_descriptor(root, spec):
    try:
        return _load_descriptor(root, spec)
    except VariantError:
        raise
    except (OSError, KeyError, TypeError, AttributeError) as error:
        raise VariantError('Invalid BSP descriptor/input: ' + str(error)) from error


def input_references(value, spec):
    return [spec, value['base']['native_compat'], value['outputs'], value['headers'],
            *[item['input'] for item in value['patches']],
            *[item['input'] for item in value['materials']]]


def snapshot(root, roots, *, owner=0):
    """Inventory all entries without following links out of the supplied root."""
    root = Path(root)
    require(root.is_dir() and not root.is_symlink(), 'Regular BSP output root required')
    result = {}
    for name in roots:
        path = root
        for part in PurePosixPath(name).parts[1:]:
            path = path / part
            require(not path.is_symlink(), 'BSP snapshot root/parent cannot be symlinked')
        require(path.exists(), 'Missing complete BSP output tree: ' + name)
        pending = [(name, path)]
        while pending:
            logical, path = pending.pop()
            info = path.lstat()
            require(info.st_uid == owner and (stat.S_ISLNK(info.st_mode) or not stat.S_IMODE(info.st_mode) & 0o6022),
                    'Untrusted BSP output: ' + logical)
            row = {'mode': stat.S_IMODE(info.st_mode), 'uid': 0, 'gid': 0 if owner != 0 else info.st_gid}
            if stat.S_ISDIR(info.st_mode):
                row['type'] = 'directory'
                pending.extend((logical + '/' + entry.name, entry) for entry in sorted(path.iterdir(), reverse=True))
            elif stat.S_ISREG(info.st_mode):
                row.update(type='file', sha256=digest(path.read_bytes()))
            elif stat.S_ISLNK(info.st_mode):
                row.update(type='symlink', target=os.readlink(path))
            else:
                raise VariantError('Special files cannot be BSP outputs: ' + logical)
            result[logical] = row
    return result


def capture(root, spec, archive, candidate_root, headers_root, *, owner=0):
    value = load_descriptor(root, spec)
    archive = Path(archive)
    require(not archive.is_symlink() and archive.is_file(), 'Regular base BSP archive required')
    require(digest(archive.read_bytes()) == BASE_ARCHIVE_SHA256, 'Base BSP source archive changed')
    outputs = read_json(reference(root, value['outputs']))['files']
    actual = snapshot(candidate_root, PROTECTED_ROOTS + BOOT_FILES, owner=owner)
    require(actual == outputs, 'Complete BSP output tree differs from bound descriptor')
    headers = read_json(reference(root, value['headers']))['files']
    require(snapshot(headers_root, ['/headers'], owner=owner) == headers, 'Matching full kernel header tree differs')
    release = regular(headers_root, 'headers/include/generated/utsrelease.h').read_text()
    require(re.fullmatch(r'#define UTS_RELEASE "' + re.escape(KERNEL) + r'"\s*', release), 'Mixed kernel header ABI')
    for name, row in actual.items():
        if row['type'] == 'file' and name.startswith(MODULE_ROOT) and name.endswith('.ko'):
            data = regular(candidate_root, name.lstrip('/')).read_bytes()
            require(len(data) >= 64 and data[:6] == b'\x7fELF\x02\x01' and data[16:20] == b'\x01\x00\xb7\x00',
                    'Expected ARM64 relocatable module: ' + name)
            matches = re.findall(rb'(?:^|\x00)vermagic=([^\x00]+)\x00', data)
            require(len(matches) == 1 and matches[0].split(b' ')[0] == KERNEL.encode(),
                    'Module kernel-release field differs: ' + name)
    refs = input_references(value, spec)
    files = {item['path']: {'sha256': digest(reference(root, item)),
                           'bytes': regular(root, item['path']).stat().st_size} for item in refs}
    aggregate = {'descriptor': spec, 'ordered_patches': [item['input'] for item in value['patches']],
                 'files': files, 'base_source_sha256': BASE_ARCHIVE_SHA256,
                 'hardware_outputs_sha256': identity(actual), 'kernel_headers_sha256': identity(headers),
                 'kernel': value['kernel'], 'ownership': value['ownership']}
    return {'schema': 1, 'kind': 'tyrell-zero-bsp-input-capture', 'variant': value['id'],
            'scope': 'inactive-source-and-proposed-output-capture',
            'status': 'captured-unqualified', 'build_enabled': False, 'image_activation': False,
            'hardware_qualified': False, 'remaining_gates': GATES,
            'helper_sha256': digest(Path(__file__).read_bytes()), 'inputs': aggregate,
            'build_identity_sha256': identity(aggregate),
            'work_identity': 'bsp-variant-' + value['id'] + '-' + identity(aggregate)}


def replay(receipt, root, spec, archive, candidate_root, headers_root, *, owner=0):
    current = capture(root, spec, archive, candidate_root, headers_root, owner=owner)
    equal(receipt, current, 'BSP capture replay (stale, changed or self-qualified receipt)')
    return current


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=['inspect', 'capture', 'replay'])
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--descriptor', required=True)
    parser.add_argument('--descriptor-sha256', required=True)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--candidate-root', type=Path)
    parser.add_argument('--headers-root', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--receipt', type=Path)
    args = parser.parse_args(argv)
    spec = {'path': args.descriptor, 'sha256': args.descriptor_sha256}
    try:
        if args.action == 'inspect':
            value = load_descriptor(args.root, spec)
            print(json.dumps({'variant': value['id'], 'build_enabled': False, 'remaining_gates': GATES}, indent=2))
            return 0
        require(all((args.archive, args.candidate_root, args.headers_root)), 'Capture/replay requires archive and full output/header roots')
        if args.action == 'replay':
            require(args.receipt is not None and not args.receipt.is_symlink(), 'Regular BSP receipt required')
            result = replay(read_json(args.receipt.read_bytes()), args.root, spec, args.archive, args.candidate_root, args.headers_root)
        else:
            require(args.output is not None, 'Capture requires a new receipt output filename')
            result = capture(args.root, spec, args.archive, args.candidate_root, args.headers_root)
            with args.output.open('x') as stream:
                json.dump(result, stream, sort_keys=True, indent=2); stream.write('\n')
                stream.flush(); os.fsync(stream.fileno())
        print(json.dumps({'variant': result['variant'], 'status': result['status'],
                          'build_identity_sha256': result['build_identity_sha256']}, indent=2))
        return 0
    except (VariantError, OSError) as error:
        print('BSP variant rejected: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
