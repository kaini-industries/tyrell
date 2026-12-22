import copy
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
GUEST = runpy.run_path(str(ROOT/'scripts/diagnostics/derive-image-guest.py'))
HOST = runpy.run_path(str(ROOT/'scripts/diagnostics/derive-image.py'))


def manifest():
    return {'kind': 'Tyrell Debian image', 'compressed_payload_sha256': 'a'*64,
            'sha256': {'tyrell-zero-trixie-arm64-lite.img.xz': 'b'*64, 'image-input.tar': 'd'*64},
            'provenance': {'job_id': '20261201T123456123456Z-12345678', 'attempt_id': 1,
                           'bundle_sha256': 'd'*64, 'input_archive': 'image-input.tar',
                           'guest_manifest_sha256': 'e'*64},
            'inputs': {'job_id': '20261201T123456123456Z-12345678', 'source_commit': 'c'*40,
                       'profile_id': 'tyrell-zero', 'build_mode': 'zero-native'},
            'verification': {'status': 'passed', 'scope': 'offline-read-only-image',
                'profile_id': 'tyrell-zero', 'failed_checks': 0,
                'checks': [{'name': 'fixture-independent-verification', 'passed': True}],
                'image': {'bytes': 4*1024**3, 'sha256_before': 'a'*64, 'sha256_after': 'a'*64}}}


def encoded(v): return json.dumps(v, sort_keys=True).encode()


class DerivationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name).resolve()

    def tearDown(self): self.temp.cleanup()

    def test_verified_manifest_binds_actual_job_input_and_payload_identities(self):
        body = encoded(manifest()); result = GUEST['base_identity'](body)
        self.assertEqual(result['manifest_sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual(result['raw_sha256'], 'a'*64)
        self.assertEqual(result['compressed_sha256'], 'b'*64)
        self.assertEqual(result['job_id'], manifest()['inputs']['job_id'])
        changed = manifest(); changed['inputs']['capture_sha256'] = 'd'*64
        self.assertNotEqual(result['inputs_sha256'], GUEST['base_identity'](encoded(changed))['inputs_sha256'])

    def test_failed_root_only_candidate_wrong_payload_and_missing_source_are_rejected(self):
        mutations = [lambda m: m['verification'].update(status='failed'),
            lambda m: m['verification'].update(scope='offline-assembled-root'),
            lambda m: m['inputs'].update(pre_image_candidate=True),
            lambda m: m['verification']['image'].update(sha256_before='d'*64),
            lambda m: m.update(compressed_payload_sha256='e'*64),
            lambda m: m['verification']['checks'][0].update(passed=False),
            lambda m: m['inputs'].update(job_id='../../outside'),
            lambda m: m['inputs'].pop('source_commit'),
            lambda m: m.pop('provenance'),
            lambda m: m['provenance'].update(attempt_id=True),
            lambda m: m['verification']['image'].update(bytes=True)]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                value = manifest(); mutation(value)
                with self.assertRaises(RuntimeError): GUEST['base_identity'](encoded(value))

    def test_duplicate_keys_and_nonfinite_values_are_not_silent_inputs(self):
        for body in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[]'):
            with self.subTest(body=body), self.assertRaises((RuntimeError, ValueError)):
                GUEST['strict_json'](body)

    def table(self):
        return {'label': 'dos', 'sectorsize': 512, 'partitions': [
            {'start': 16384, 'size': 1048576, 'type': 'c'},
            {'start': 1064960, 'size': 7323648, 'type': '83'}]}

    def test_geometry_preserves_all_nonroot_bytes_and_accepts_trailing_padding(self):
        result = GUEST['geometry'](self.table(), 4*1024**3)
        self.assertEqual(result['boot_bytes'], 512*1024**2)
        self.assertEqual(result['root_end'], 4*1024**3)
        self.assertEqual(GUEST['geometry'](self.table(), 5*1024**3), result)

    def test_geometry_refuses_overlap_out_of_bounds_types_and_bool_aliases(self):
        mutations = [lambda t: t.update(label='gpt'), lambda t: t.update(sectorsize=4096),
            lambda t: t['partitions'].append(t['partitions'][0]),
            lambda t: t['partitions'][1].update(start=1),
            lambda t: t['partitions'][1].update(size=99999999),
            lambda t: t['partitions'][0].update(start=True),
            lambda t: t['partitions'][0].update(size=-1),
            lambda t: t['partitions'][1].update(type='7')]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                value = self.table(); mutation(value)
                with self.assertRaises(RuntimeError): GUEST['geometry'](value, 4*1024**3)

    def payloads(self):
        values = {name: b'reviewed-source\n' for name in GUEST['SOURCES']}
        values['base-manifest.json'] = encoded(manifest())
        inputs = {'schema': 1, 'kind': 'tyrell-diagnostic-derivation-inputs',
            'diagnostic_id': 'native032-development-01',
            'base': GUEST['base_identity'](values['base-manifest.json']),
            'files': {n: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for n,v in values.items()},
            'links': GUEST['LINKS'], 'limits': GUEST['LIMITS']}
        values['inputs.json'] = encoded(inputs)
        return values

    def archive(self, values, extra=None):
        path = self.folder/'input.tar'
        with tarfile.open(path, 'w:') as target:
            for name,body in values.items():
                item = tarfile.TarInfo(name); item.size = len(body); target.addfile(item, io.BytesIO(body))
            if extra: target.addfile(extra)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_frozen_archive_owns_closed_source_allowlist_and_hashes(self):
        path, checksum = self.archive(self.payloads())
        body, inputs, payloads = GUEST['read_archive'](path, checksum)
        self.assertEqual(hashlib.sha256(body).hexdigest(), checksum)
        self.assertEqual(set(payloads), GUEST['SOURCES']|{'base-manifest.json','inputs.json'})
        self.assertEqual(inputs['limits']['boot_snapshot_boottime_seconds'], [45,105])

    def test_source_mutation_after_freeze_is_rejected(self):
        values = self.payloads(); values['scripts/diagnostics/README.md'] += b'changed'
        path, checksum = self.archive(values)
        with self.assertRaises(RuntimeError): GUEST['read_archive'](path, checksum)

    def test_archive_hash_mismatch_symlink_or_traversal_is_rejected(self):
        values = self.payloads(); path, checksum = self.archive(values)
        with self.assertRaises(RuntimeError): GUEST['read_archive'](path, 'f'*64)
        alias = self.folder/'link.tar'; alias.symlink_to(path)
        with self.assertRaises(RuntimeError): GUEST['read_archive'](alias, checksum)
        path.unlink(); item = tarfile.TarInfo('../outside'); item.type = tarfile.SYMTYPE; item.linkname='/etc/passwd'
        path, checksum = self.archive(values, item)
        with self.assertRaises(RuntimeError): GUEST['read_archive'](path, checksum)

    def test_frozen_limits_and_identity_cannot_widen_collection(self):
        for mutation in [lambda i: i['limits'].update(total_output_bytes=1024**3),
                         lambda i: i.update(diagnostic_id='../unsafe'),
                         lambda i: i.update(schema=True)]:
            values = self.payloads(); inputs = json.loads(values['inputs.json']); mutation(inputs)
            values['inputs.json'] = encoded(inputs)
            path, checksum = self.archive(values)
            with self.assertRaises(RuntimeError): GUEST['read_archive'](path, checksum)
            path.unlink()

    def delta(self):
        before = {'/old': {'type':'regular','mode':0o644,'uid':1000,'gid':1000,
                  'sha256':'a'*64,'nlink':2,'inode':123,'xattrs':{'security.test':'b'*64},
                  'atime_ns':1,'mtime_ns':2,'ctime_ns':3}}
        files = {'/new': (b'data', 0o644)}
        after = copy.deepcopy(before)
        after['/new'] = {'type':'regular','mode':0o644,'uid':0,'gid':0,'nlink':1,
                         'sha256':hashlib.sha256(b'data').hexdigest()}
        return before, after, files

    def test_delta_rejects_any_existing_byte_metadata_xattr_or_hardlink_change(self):
        before, after, files = self.delta(); GUEST['validate_delta'](before,after,files,{},[])
        for key,value in [('sha256','c'*64),('mode',0o600),('uid',0),('nlink',1),('inode',124),('xattrs',{}),
                          ('atime_ns',2),('mtime_ns',3),('ctime_ns',4)]:
            with self.subTest(key=key):
                changed = copy.deepcopy(after); changed['/old'][key] = value
                with self.assertRaises(RuntimeError): GUEST['validate_delta'](before,changed,files,{},[])

    def test_delta_rejects_extra_file_removed_file_bad_new_owner_or_hardlink(self):
        before, after, files = self.delta()
        for mutation in [lambda a: a.update({'/extra': {}}),lambda a: a.pop('/old'),
                         lambda a: a['/new'].update(uid=1000),lambda a: a['/new'].update(nlink=2)]:
            changed = copy.deepcopy(after); mutation(changed)
            with self.assertRaises(RuntimeError): GUEST['validate_delta'](before,changed,files,{},[])

    def test_report_extraction_rejects_links_escape_and_duplicate_outputs(self):
        for name,kind in [('results/../../outside.json',tarfile.REGTYPE),
                          ('results/linked.json',tarfile.SYMTYPE),('/results/absolute.json',tarfile.REGTYPE)]:
            path = self.folder/'report.tar.gz'
            with tarfile.open(path, 'w:gz') as target:
                item = tarfile.TarInfo(name); item.type=kind
                if kind == tarfile.SYMTYPE: item.linkname='/etc/passwd'
                target.addfile(item)
            with self.assertRaises(RuntimeError): HOST['extract_reports'](path,self.folder)
            path.unlink()

    def test_export_provenance_rejects_rewritten_host_manifest_or_different_attempt(self):
        value = manifest(); guest = copy.deepcopy(value); guest.pop('provenance'); guest['sha256'].pop('image-input.tar')
        guest_bytes = encoded(guest)
        value['provenance']['guest_manifest_sha256'] = hashlib.sha256(guest_bytes).hexdigest()
        (self.folder/'guest-image-manifest.json').write_bytes(guest_bytes)
        identity = {key:value['provenance'][key] for key in ('job_id','attempt_id','bundle_sha256')}
        (self.folder/'attempt.json').write_bytes(encoded(identity))
        value['unexpected_augmentation'] = True
        base = GUEST['base_identity'](encoded(value))
        with self.assertRaisesRegex(RuntimeError, 'guest augmentation'):
            HOST['verify_base_export'](self.folder,value,base,GUEST['strict_json'])
        value.pop('unexpected_augmentation'); identity['attempt_id'] = 2
        (self.folder/'attempt.json').write_bytes(encoded(identity))
        base = GUEST['base_identity'](encoded(value))
        with self.assertRaisesRegex(RuntimeError, 'attempt differs'):
            HOST['verify_base_export'](self.folder,value,base,GUEST['strict_json'])

    def test_loop_validation_refuses_other_backing_identity_or_wrong_access_mode(self):
        image = self.folder/'diagnostic.img'
        row = {'name':'/dev/loop1','back-file':str(image),'ro':False}
        GUEST['validate_loop_info']([row],'/dev/loop1',image,False)
        for changed,loop,readonly in [({**row,'back-file':str(self.folder/'another.img')},'/dev/loop1',False),
                ({**row,'name':'/dev/loop2'},'/dev/loop1',False),
                ({**row,'ro':True},'/dev/loop1',False),
                (row,'/dev/disk6',False)]:
            with self.subTest(loop=loop,changed=changed),self.assertRaises(RuntimeError):
                GUEST['validate_loop_info']([changed],loop,image,readonly)

    def test_inventory_records_nondirectory_timestamps_before_reading_payload(self):
        image = self.folder/'file'
        image.write_bytes(b'fixture-content')
        os.utime(image,ns=(1_700_000_000_000_000_000,1_700_000_001_000_000_000))
        info = image.lstat()
        # This fixture targets timestamp capture; xattr syscalls are Linux-only
        # in some host Python builds and are covered by separate delta checks.
        with patch.object(GUEST['os'],'listxattr',return_value=[],create=True):
            row = GUEST['inventory'](self.folder)['/file']
        # The fixture mount need not suppress atime: assert what was captured
        # before this single scan, not the filesystem's behavior after a read.
        self.assertEqual((row['atime_ns'],row['mtime_ns'],row['ctime_ns']),
                         (info.st_atime_ns,info.st_mtime_ns,info.st_ctime_ns))
        self.assertEqual(row['sha256'],hashlib.sha256(b'fixture-content').hexdigest())

    def recovery_fixture(self, *, stubborn=False, mismatch=False, unavailable=False):
        image = self.folder/'diagnostic.img'; image.write_bytes(b'owned-image')
        info = image.stat(); identity = (info.st_dev,info.st_ino)
        row = {'name':'/dev/loop1','back-file':str(image),'ro':False,
               'back-ino':info.st_ino,'back-maj':str(os.major(info.st_dev)),
               'back-min':str(os.minor(info.st_dev))}
        unrelated = {**row,'name':'/dev/loop9','back-file':str(self.folder/'unrelated.img')}
        devices = {'/dev/loop9':unrelated}; detached=[]
        def allocated_then_failed():
            devices['/dev/loop1'] = row
            raise TimeoutError('allocation completed before stdout/assignment')
        def command(_label,argv,**_kwargs):
            argv = list(map(str,argv))
            if '--associated' in argv:
                if unavailable: raise RuntimeError('association query unavailable')
                values = [v.copy() for v in devices.values() if v['back-file']==str(image)]
                if mismatch and values: values[0]['back-ino'] += 1
                return json.dumps({'loopdevices':values})
            if '--detach' in argv:
                name = argv[-1]; self.assertEqual(name,'/dev/loop1'); detached.append(name)
                if not stubborn: devices.pop(name)
                return ''
            return json.dumps({'loopdevices':[devices[argv[-1]]]})
        return image,info,identity,devices,detached,allocated_then_failed,command

    def test_cleanup_recovers_loop_allocated_before_failed_assignment_only_for_owned_image(self):
        image,info,identity,devices,detached,attach,command = self.recovery_fixture()
        loop = None; cleanup_errors=[]
        try: loop = attach()
        except TimeoutError:
            helper = GUEST['recover_owned_loops']
            with patch.dict(helper.__globals__,{'regular':lambda _path:info}),patch.object(GUEST['time'],'sleep'):
                try: helper(image,identity,command)
                except Exception as error: cleanup_errors.append(str(error))
        self.assertIsNone(loop)
        self.assertEqual(cleanup_errors,[])
        self.assertEqual(detached,['/dev/loop1'])
        self.assertEqual(set(devices),{'/dev/loop9'})

    def test_cleanup_refuses_unverifiable_backing_and_reports_bounded_remaining_associations(self):
        for options in ({'mismatch':True},{'unavailable':True},{'stubborn':True}):
            with self.subTest(options=options):
                image,info,identity,devices,detached,attach,command = self.recovery_fixture(**options)
                try: attach()
                except TimeoutError: pass
                helper = GUEST['recover_owned_loops']; errors=[]
                with patch.dict(helper.__globals__,{'regular':lambda _path:info}),patch.object(GUEST['time'],'sleep'):
                    try: helper(image,identity,command)
                    except Exception as error: errors.append(str(error))
                self.assertEqual(len(errors),1)
                self.assertIn('/dev/loop9',devices)
                if options.get('stubborn'): self.assertEqual(len(detached),3)
                else: self.assertEqual(detached,[])
                image.unlink()


if __name__ == '__main__': unittest.main()
