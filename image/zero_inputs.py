"""Explicit, hash-bound subjects for pre-image native-cohort qualification.

Repository source and evidence paths remain rooted in the real checkout. Only
the five named lock subjects may be selected from a candidate descriptor. This
module never writes a lock or authorizes an image build.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat

ROOT = Path(__file__).resolve().parents[1]
LOCKS = {
    'build': 'tyrell-zero-build-inputs.json',
    'source': 'tyrell-zero-session-source.json',
    'apt': 'tyrell-zero-apt.json',
    'apps': 'tyrell-zero-apps.json',
    'native_compat': 'tyrell-zero-native-compat.json',
}
MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_DESCRIPTOR_BYTES = 65536
SHA = re.compile(r'[a-f0-9]{64}\Z')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def relative(value):
    _require(isinstance(value, str) and value and '\\' not in value and '\0' not in value,
             'Invalid candidate input path')
    path = PurePosixPath(value)
    _require(not path.is_absolute() and '..' not in path.parts and str(path) == value
             and path.parts and not any(p.startswith('.env') for p in path.parts),
             'Unsafe candidate input path')
    return path


def _read(root, name, limit, expected=None):
    parts = relative(name).parts
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        source = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(source, 'rb') as stream:
        before = os.fstat(stream.fileno())
        _require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
                 'Candidate input must be a single-link regular file')
        _require(0 < before.st_size <= limit, 'Candidate input exceeds supported size')
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    _require(len(data) <= limit and len(data) == before.st_size
             and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
             == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
             'Candidate input changed while reading')
    reference = {'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    if expected is not None:
        _require(reference == expected, 'Candidate input bytes differ from descriptor: ' + name)
    return data, reference


def _json(data):
    def pairs(rows):
        value = {}
        for key, item in rows:
            _require(key not in value, 'Duplicate candidate JSON field: ' + key)
            value[key] = item
        return value
    try:
        value = json.loads(data, object_pairs_hook=pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid JSON constant')))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('Invalid candidate JSON input') from error
    _require(isinstance(value, dict), 'Candidate JSON input must be an object')
    return value


class InputContext:
    def __init__(self, root, descriptor_path=None):
        self.root = Path(root).resolve()
        self.descriptor_path = None
        self.descriptor_reference = None
        self._references = None
        if descriptor_path is None:
            return
        descriptor_path = Path(descriptor_path)
        if descriptor_path.is_absolute():
            try:
                descriptor_path = descriptor_path.relative_to(self.root)
            except ValueError as error:
                raise ValueError('Candidate descriptor escapes repository root') from error
        name = str(descriptor_path)
        data, reference = _read(self.root, name, MAX_DESCRIPTOR_BYTES)
        inputs = validate_descriptor(_json(data))
        for item in inputs.values():
            _read(self.root, item['path'], MAX_INPUT_BYTES, item)
        self.descriptor_path = self.root / name
        self.descriptor_reference = reference
        self._references = {name: dict(item) for name, item in inputs.items()}

    @property
    def candidate(self):
        return self.descriptor_path is not None

    def _role(self, role):
        _require(role in LOCKS, 'Unsupported Zero lock subject')
        return LOCKS[role]

    def path(self, role):
        name = self._role(role)
        return self.root / (self._references[name]['path'] if self.candidate else 'locks/' + name)

    def read_bytes(self, role):
        logical_name = self._role(role)
        reference = self._references[logical_name] if self.candidate else None
        name = reference['path'] if reference is not None else 'locks/' + logical_name
        return _read(self.root, name, MAX_INPUT_BYTES, reference)[0]

    def read_json(self, role):
        return _json(self.read_bytes(role))

    def sha256(self, role):
        return hashlib.sha256(self.read_bytes(role)).hexdigest()

    def references(self):
        return {name: {'path': str(self.path(role).relative_to(self.root)),
                       'sha256': self.sha256(role), 'bytes': len(self.read_bytes(role))}
                for role, name in LOCKS.items()}

    def verify(self):
        """Recheck descriptor and all subjects before publishing captured inputs."""
        if self.candidate:
            _read(self.root, self.descriptor_reference['path'], MAX_DESCRIPTOR_BYTES,
                  self.descriptor_reference)
        return self.references()


def validate_descriptor(document):
    """Validate the closed descriptor schema, independently of its host paths."""
    _require(isinstance(document, dict)
             and set(document) == {'schema', 'kind', 'profile', 'purpose', 'inputs'}
             and type(document['schema']) is int and document['schema'] == 1
             and document['kind'] == 'tyrell-zero-candidate-input-context'
             and document['profile'] == 'tyrell-zero'
             and document['purpose'] == 'pre-image-native-cohort-qualification',
             'Unsupported candidate input context')
    inputs = document['inputs']
    _require(isinstance(inputs, dict) and set(inputs) == set(LOCKS.values()),
             'Candidate context must name exactly the five lock subjects')
    for logical_name, item in inputs.items():
        _require(isinstance(item, dict) and set(item) == {'path', 'sha256', 'bytes'},
                 'Unsupported candidate lock reference')
        path = relative(item['path'])
        _require(path.name == logical_name and isinstance(item['sha256'], str) and SHA.fullmatch(item['sha256'])
                 and type(item['bytes']) is int and 0 < item['bytes'] <= MAX_INPUT_BYTES,
                 'Invalid candidate lock identity')
    return inputs


def load_inputs(root=ROOT, candidate_context=None):
    # runpy loads separate class identities in callers. Reconstruct cross-loaded
    # contexts from their descriptor path, never trust their lock maps/methods.
    if candidate_context is not None and not isinstance(candidate_context, (str, Path)):
        _require(hasattr(candidate_context, 'root') and hasattr(candidate_context, 'descriptor_path'),
                 'Unsupported candidate context argument')
        _require(Path(candidate_context.root).resolve() == Path(root).resolve(),
                 'Candidate context belongs to a different repository')
        candidate_context = candidate_context.descriptor_path
    return InputContext(root, candidate_context)
