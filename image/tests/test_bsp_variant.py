"""Synthetic offline BSP inputs; never driver/build/hardware qualification."""
import copy
import hashlib
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
B = runpy.run_path(str(ROOT / 'image/bsp/variant.py'))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def module(release=B['KERNEL']):
    data = bytearray(64)
    data[:6] = b'\x7fELF\x02\x01'
    data[16:20] = b'\x01\x00\xb7\x00'
    return bytes(data) + b'\0vermagic=' + release.encode() + b' SMP\0'


class VariantFixture:
    def __init__(self, root):
        self.root = Path(root)
        self.candidate = self.root / 'candidate'
        self.headers = self.root / 'header-container'
        self.archive = self.root / 'base.tar.gz'
        self.archive.write_bytes(b'synthetic immutable base source, not an actual archive')
        self.put(self.candidate, '/usr/lib/modules/' + B['KERNEL'] + '/extra', directory=True)
        for name in B['LOAD_MODULES']:
            self.put(self.candidate, B['MODULE_ROOT'] + name + '.ko', module())
        self.put(self.candidate, '/usr/lib/modules/retained-other-abi/keep', b'unchanged secondary tree')
        self.put(self.candidate, '/usr/lib/firmware/controller.bin', b'unchanged controller')
        self.put(self.candidate, '/boot/firmware/overlays/native.dtbo', b'unchanged overlay')
        for name in B['BOOT_FILES']:
            self.put(self.candidate, name, b'unchanged boot ' + name.encode())
        self.baseline = {'schema': 1, 'profile': 'tyrell-zero', 'complete': True,
                         'protected_roots': B['PROTECTED_ROOTS'],
                         'protected_files': self.snapshot(self.candidate, B['PROTECTED_ROOTS'] + B['BOOT_FILES'])}
        self.baseline_ref = self.json(B['BASE_COMPAT'], self.baseline)
        (self.candidate / (B['MODULE_ROOT'] + 'powerfail_suo.ko').lstrip('/')).unlink()
        self.put(self.candidate, B['MODULE_ROOT'] + 'tyrell_poweroff.ko', module())
        for name in ['Makefile', '.config', 'Module.symvers']:
            self.put(self.headers, '/headers/' + name, ('frozen ' + name).encode())
        self.put(self.headers, '/headers/include/generated/utsrelease.h',
                 ('#define UTS_RELEASE "' + B['KERNEL'] + '"\n').encode())
        output_ref = self.json('image/bsp/variants/fixture/outputs.json', self.manifest(self.candidate, B['PROTECTED_ROOTS'] + B['BOOT_FILES']))
        header_ref = self.json('image/bsp/variants/fixture/headers.json', self.manifest(self.headers, ['/headers']))
        patches = [self.input('image/bsp/patches/' + name + '.patch', name.encode()) for name in ['first', 'second']]
        materials = [{'role': role, 'input': self.input('image/bsp/variants/fixture/' + role + '.md', ('fixture ' + role).encode())}
                     for role in ['license', 'source-offer', 'review']]
        load = B['LOAD_MODULES'].copy();load[load.index('powerfail_suo')] = 'tyrell_poweroff'
        self.value = {'schema': 1, 'kind': 'tyrell-zero-bsp-variant', 'id': 'fixture',
            'base': {'commit': B['BASE_COMMIT'], 'archive_sha256': sha(self.archive.read_bytes()), 'native_compat': self.baseline_ref},
            'kernel': {'release': B['KERNEL'], 'image_version': B['PACKAGE_VERSION'],
                       'headers_version': B['PACKAGE_VERSION'], 'controller_firmware': 'unchanged'},
            'patches': [{'input': item, 'upstream_commit': str(index) * 40,
                         'license': materials[0]['input']['path']} for index, item in enumerate(patches, 1)],
            'materials': materials,
            'replacements': [{'role': 'powerfail', 'previous': 'powerfail_suo', 'replacement': 'tyrell_poweroff',
                              'patch_sha256': patches[0]['sha256']}],
            'ownership': {'load_modules': load, 'powerfail_gpio_owner': 'tyrell_poweroff',
                          'backlight_owner': 'pwm_bl_m5stack', 'activation': 'blocked'},
            'outputs': output_ref, 'headers': header_ref,
            'qualification': {'status': 'unqualified', 'build_enabled': False, 'remaining_gates': B['GATES']}}
        self.bind()

    def put(self, root, name, data=b'', *, directory=False):
        path = root / name.lstrip('/')
        path.parent.mkdir(parents=True, exist_ok=True)
        if directory:
            path.mkdir(exist_ok=True)
        else:
            path.write_bytes(data)
        return path

    def input(self, name, data):
        self.put(self.root, name, data)
        return {'path': name, 'sha256': sha(data)}

    def json(self, name, value):
        return self.input(name, (json.dumps(value, sort_keys=True) + '\n').encode())

    def snapshot(self, root, roots):
        return B['snapshot'](root, roots, owner=os.getuid())

    def manifest(self, root, roots):
        return {'schema': 1, 'roots': roots, 'files': self.snapshot(root, roots)}

    def bind(self):
        self.spec = self.json('image/bsp/variants/fixture.json', self.value)

    def rebind_outputs(self):
        self.value['outputs'] = self.json(self.value['outputs']['path'], self.manifest(self.candidate, B['PROTECTED_ROOTS'] + B['BOOT_FILES']))
        self.bind()

    def capture(self):
        return B['capture'](self.root, self.spec, self.archive, self.candidate, self.headers, owner=os.getuid())

    def replay(self, receipt):
        return B['replay'](receipt, self.root, self.spec, self.archive, self.candidate, self.headers, owner=os.getuid())


class BspVariantTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.fixture = VariantFixture(temporary.name)
        self.constants = patch.dict(B['load_descriptor'].__globals__,
            BASE_ARCHIVE_SHA256=sha(self.fixture.archive.read_bytes()),
            BASE_COMPAT_SHA256=self.fixture.baseline_ref['sha256'])
        self.constants.start();self.addCleanup(self.constants.stop)

    def rejected(self, text):
        with self.assertRaisesRegex(ValueError, text):
            self.fixture.capture()

    def test_exact_capture_and_replay_are_deterministic_and_unqualified(self):
        receipt = self.fixture.capture()
        self.assertEqual(receipt, self.fixture.replay(receipt))
        self.assertEqual(receipt, self.fixture.capture())
        self.assertEqual(receipt['status'], 'captured-unqualified')
        self.assertFalse(receipt['build_enabled']);self.assertFalse(receipt['image_activation'])
        self.assertEqual(receipt['remaining_gates'], B['GATES'])
        self.assertIn('bsp-variant-fixture-', receipt['work_identity'])
        self.assertEqual([p['path'] for p in receipt['inputs']['ordered_patches']],
                         ['image/bsp/patches/first.patch', 'image/bsp/patches/second.patch'])

    def test_baseline_lock_is_an_exact_anchor(self):
        self.fixture.baseline['complete'] = False
        self.fixture.value['base']['native_compat'] = self.fixture.json(B['BASE_COMPAT'], self.fixture.baseline)
        self.fixture.bind();self.rejected('baseline BSP identity')

    def test_missing_changed_and_symlinked_patch_inputs_are_rejected(self):
        f = self.fixture;path = f.root / f.value['patches'][0]['input']['path']
        original = path.read_bytes()
        path.write_bytes(b'changed');self.rejected('Changed bound BSP input')
        path.unlink();self.rejected('Missing regular BSP input')
        destination = f.root / 'elsewhere';destination.write_bytes(original);path.symlink_to(destination)
        self.rejected('Symlinked BSP input')

    def test_unbound_patch_replacement_and_duplicate_patch_are_rejected(self):
        f = self.fixture
        f.value['replacements'][0]['patch_sha256'] = '0' * 64;f.bind();self.rejected('not bound')
        f.value['replacements'][0]['patch_sha256'] = f.value['patches'][0]['input']['sha256']
        f.value['patches'].append(f.value['patches'][0]);f.bind();self.rejected('Duplicate BSP patch')

    def test_missing_license_source_offer_or_review_cannot_be_self_waived(self):
        f = self.fixture
        for role in ['license', 'source-offer', 'review']:
            with self.subTest(role=role):
                old = f.value['materials'];f.value['materials'] = [row for row in old if row['role'] != role]
                f.bind();self.rejected('all required');f.value['materials'] = old

    def test_materials_are_confined_to_the_variant_inactive_namespace(self):
        f = self.fixture
        original = copy.deepcopy(f.value['materials'][0])
        for name in ['image/bsp/licenses/license.txt', 'image/bsp/licenses/license.md',
                     'image/bsp/variants/another/license.md']:
            with self.subTest(name=name):
                material = f.input(name, b'license fixture outside selected inactive namespace')
                f.value['materials'][0]['input'] = material
                for item in f.value['patches']:
                    item['license'] = material['path']
                f.bind();self.rejected('explicit namespace')
        f.value['materials'][0] = original

    def test_hyphen_underscore_module_aliases_cannot_create_duplicate_owners(self):
        f = self.fixture
        aliases = [name.replace('-', '_') for name in B['LOAD_MODULES'] if '-' in name]
        self.assertTrue(aliases)
        for name in aliases:
            with self.subTest(replacement=name):
                f.value['replacements'][0]['replacement'] = name
                f.bind();self.rejected('Conflicting replacement module')

    def test_mixed_kernel_or_header_version_is_rejected(self):
        f = self.fixture
        for name in ['release', 'headers_version', 'controller_firmware']:
            with self.subTest(name=name):
                old = f.value['kernel'][name];f.value['kernel'][name] = 'different'
                f.bind();self.rejected('matching BSP kernel/headers');f.value['kernel'][name] = old

    def test_rebound_mixed_module_abi_or_non_arm64_module_fails_capture(self):
        f = self.fixture;path = B['MODULE_ROOT'] + 'tyrell_poweroff.ko'
        f.put(f.candidate, path, module('6.19.0'));f.rebind_outputs();self.rejected('kernel-release field differs')
        data = bytearray(module());data[18] = 62
        f.put(f.candidate, path, data);f.rebind_outputs();self.rejected('ARM64 relocatable')

    def test_dual_powerfail_owner_in_payload_or_policy_is_rejected(self):
        f = self.fixture
        f.put(f.candidate, B['MODULE_ROOT'] + 'powerfail_suo.ko', module());f.rebind_outputs()
        self.rejected('Dual powerfail/backlight')
        (f.candidate / (B['MODULE_ROOT'] + 'powerfail_suo.ko').lstrip('/')).unlink();f.rebind_outputs()
        f.value['ownership']['load_modules'].append('powerfail_suo');f.bind();self.rejected('single driver')

    def test_missing_subtree_or_changed_firmware_cannot_be_rebound_as_complete(self):
        f = self.fixture
        file = f.candidate / 'usr/lib/modules/retained-other-abi/keep'
        file.unlink();f.rebind_outputs();self.rejected('incomplete hardware tree')
        file.write_bytes(b'unchanged secondary tree')
        f.put(f.candidate, '/usr/lib/firmware/controller.bin', b'changed firmware')
        f.rebind_outputs();self.rejected('incomplete hardware tree')

    def test_actual_partial_or_extra_hardware_tree_fails_even_when_descriptor_is_unchanged(self):
        f = self.fixture;path = f.candidate / 'boot/firmware/overlays/native.dtbo'
        data = path.read_bytes();path.unlink();self.rejected('Complete BSP output tree differs')
        path.write_bytes(data);f.put(f.candidate, '/usr/lib/firmware/unbound', b'extra')
        self.rejected('Complete BSP output tree differs')

    def test_manifest_directory_ancestry_is_required(self):
        f = self.fixture;spec = f.value['outputs'];value = json.loads((f.root / spec['path']).read_bytes())
        del value['files']['/usr/lib/modules/' + B['KERNEL']]
        f.value['outputs'] = f.json(spec['path'], value);f.bind();self.rejected('ancestry')

    def test_full_headers_and_release_are_checked(self):
        f = self.fixture
        f.put(f.headers, '/headers/.config', b'changed');self.rejected('full kernel header tree differs')
        f.put(f.headers, '/headers/.config', b'frozen .config')
        f.put(f.headers, '/headers/include/generated/utsrelease.h', b'#define UTS_RELEASE "6.19.0"\n')
        f.value['headers'] = f.json(f.value['headers']['path'], f.manifest(f.headers, ['/headers']))
        f.bind();self.rejected('Mixed kernel header ABI')

    def test_stale_reordered_and_self_qualified_receipts_are_rejected(self):
        f = self.fixture;receipt = f.capture()
        for field, value in [('status', 'passed'), ('build_enabled', True), ('helper_sha256', '0' * 64)]:
            modified = copy.deepcopy(receipt);modified[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'stale, changed or self-qualified'):
                f.replay(modified)
        f.value['patches'].reverse();f.bind()
        with self.assertRaisesRegex(ValueError, 'stale, changed or self-qualified'):
            f.replay(receipt)

    def test_descriptor_cannot_claim_qualification_or_enable_activation(self):
        f = self.fixture
        f.value['qualification']['build_enabled'] = True;f.bind();self.rejected('inactive variant qualification')
        f.value['qualification']['build_enabled'] = False
        f.value['ownership']['activation'] = 'enabled';f.bind();self.rejected('single driver')

    def test_duplicate_json_unknown_fields_and_unsafe_paths_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            B['read_json'](b'{"schema":1,"schema":1}')
        f = self.fixture;f.value['module_allowlist'] = [];f.bind();self.rejected('unsupported fields')
        for name in ['../escape', '/absolute', 'image/.env.secret', 'a\\b']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                B['relative'](name)


if __name__ == '__main__':
    unittest.main()
