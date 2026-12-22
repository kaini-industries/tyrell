"""Candidate subjects cannot redirect source roots or self-select an image."""
import copy
import hashlib
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
api = runpy.run_path(str(ROOT / 'image/zero_inputs.py'))


class InputContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.document = {'schema': 1, 'kind': 'tyrell-zero-candidate-input-context',
                         'profile': 'tyrell-zero', 'purpose': 'pre-image-native-cohort-qualification',
                         'inputs': {}}
        for role, name in api['LOCKS'].items():
            data = (json.dumps({'role': role}) + '\n').encode()
            relative = 'artifacts/candidate/' + name
            self.put(relative, data)
            self.put('locks/' + name, (json.dumps({'canonical': role}) + '\n').encode())
            self.document['inputs'][name] = dict(path=relative, bytes=len(data),
                                                 sha256=hashlib.sha256(data).hexdigest())
        self.descriptor = self.root / 'artifacts/candidate/context.json'
        self.publish()

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def publish(self):
        self.descriptor.write_text(json.dumps(self.document) + '\n')

    def load(self):
        return api['load_inputs'](self.root, self.descriptor)

    def test_default_and_candidate_are_distinct_read_only_subjects(self):
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        canonical = api['load_inputs'](self.root)
        candidate = self.load()
        self.assertFalse(canonical.candidate)
        self.assertTrue(candidate.candidate)
        for role, name in api['LOCKS'].items():
            self.assertEqual(canonical.path(role), self.root / 'locks' / name)
            self.assertEqual(canonical.read_json(role), {'canonical': role})
            self.assertEqual(candidate.read_json(role), {'role': role})
        self.assertEqual(candidate.references(), self.document['inputs'])
        candidate.verify()
        self.assertEqual(before, {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_canonical_missing_subjects_remain_inspectable_but_not_readable(self):
        (self.root / 'locks' / api['LOCKS']['build']).unlink()
        context = api['load_inputs'](self.root)
        self.assertFalse(context.path('build').exists())
        with self.assertRaises(FileNotFoundError):
            context.read_json('build')

    def test_exact_five_subjects_and_closed_schema_are_required(self):
        original = copy.deepcopy(self.document)
        for change in [lambda d: d['inputs'].pop(api['LOCKS']['source']),
                       lambda d: d['inputs'].update({'tyrell-zero-greetd.json': {}}),
                       lambda d: d.update(allow_image_build=True),
                       lambda d: d.update(schema=True),
                       lambda d: d.update(purpose='image-build')]:
            self.document = copy.deepcopy(original)
            change(self.document)
            self.publish()
            with self.assertRaises(ValueError):
                self.load()

    def test_reference_keys_hash_size_and_logical_filename_are_bound(self):
        original = copy.deepcopy(self.document)
        for change in [lambda r: r.update(bytes=True), lambda r: r.update(bytes=r['bytes'] + 1),
                       lambda r: r.update(sha256=int('1' * 64)),
                       lambda r: r.update(sha256='0' * 64), lambda r: r.update(extra=True),
                       lambda r: r.update(path='artifacts/candidate/tyrell-zero-apt.json')]:
            self.document = copy.deepcopy(original)
            change(self.document['inputs'][api['LOCKS']['build']])
            self.publish()
            with self.assertRaises(ValueError):
                self.load()

    def test_ref_paths_cannot_escape_normalize_or_read_credentials(self):
        original = copy.deepcopy(self.document)
        for name in ['../tyrell-zero-build-inputs.json', '/tmp/tyrell-zero-build-inputs.json',
                     'artifacts//tyrell-zero-build-inputs.json',
                     'artifacts/./tyrell-zero-build-inputs.json',
                     '.env/tyrell-zero-build-inputs.json', 'artifacts\\tyrell-zero-build-inputs.json']:
            self.document = copy.deepcopy(original)
            self.document['inputs'][api['LOCKS']['build']]['path'] = name
            self.publish()
            with self.assertRaises(ValueError):
                self.load()

    def test_symlink_and_hardlink_subjects_and_descriptor_are_rejected(self):
        path = self.root / self.document['inputs'][api['LOCKS']['build']]['path']
        data = path.read_bytes()
        outside = self.put('other.json', data)
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            self.load()
        path.unlink()
        os.link(outside, path)
        with self.assertRaises(ValueError):
            self.load()
        path.unlink()
        path.write_bytes(data)
        descriptor_data = self.descriptor.read_bytes()
        self.descriptor.unlink()
        self.descriptor.symlink_to(self.put('descriptor.json', descriptor_data))
        with self.assertRaises((OSError, ValueError)):
            self.load()

    def test_symlinked_parent_and_outside_descriptor_are_rejected(self):
        directory = self.root / 'artifacts/candidate'
        moved = self.root / 'moved'
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            self.load()
        with self.assertRaisesRegex(ValueError, 'escapes'):
            api['load_inputs'](self.root, self.root.parent / 'other.json')

    def test_duplicate_json_and_nonfinite_values_are_not_inputs(self):
        original = self.descriptor.read_bytes()
        self.descriptor.write_bytes(original.replace(b'"schema": 1', b'"schema": 1, "schema": 1'))
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.load()
        self.descriptor.write_bytes(original)
        context = self.load()
        target = context.path('build')
        target.write_text('{"value": 1, "value": 2}')
        data = target.read_bytes()
        self.document['inputs'][target.name].update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.publish()
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.load().read_json('build')
        target.write_text('{"value": NaN}')
        data = target.read_bytes()
        self.document['inputs'][target.name].update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.publish()
        with self.assertRaisesRegex(ValueError, 'constant'):
            self.load().read_json('build')

    def test_input_and_descriptor_size_are_bounded_before_decode(self):
        with self.descriptor.open('wb') as stream:
            stream.truncate(api['MAX_DESCRIPTOR_BYTES'] + 1)
        with self.assertRaisesRegex(ValueError, 'size'):
            self.load()
        self.publish()
        target = self.root / self.document['inputs'][api['LOCKS']['build']]['path']
        with target.open('wb') as stream:
            stream.truncate(api['MAX_INPUT_BYTES'] + 1)
        with self.assertRaisesRegex(ValueError, 'size'):
            self.load()

    def test_changed_subject_and_descriptor_are_detected_after_load(self):
        context = self.load()
        target = context.path('apps')
        data = target.read_bytes()
        target.write_bytes(data + b' ')
        with self.assertRaisesRegex(ValueError, 'differ'):
            context.read_json('apps')
        target.write_bytes(data)
        self.descriptor.write_bytes(self.descriptor.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'differ'):
            context.verify()

    def test_loaded_context_is_revalidated_across_runpy_and_rejects_other_root(self):
        context = self.load()
        other_api = runpy.run_path(str(ROOT / 'image/zero_inputs.py'))
        reloaded = other_api['load_inputs'](self.root, context)
        self.assertEqual(reloaded.references(), context.references())
        with self.assertRaisesRegex(ValueError, 'different repository'):
            other_api['load_inputs'](self.root / 'other', context)
        context.path('source').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            other_api['load_inputs'](self.root, context)
