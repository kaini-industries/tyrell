"""Fresh activation proofs cannot inherit a retained root or changed payloads."""
import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
api = runpy.run_path(str(ROOT / 'builder/zero-activation-bind.py'))
C = api['COMMON']
fixture_api = runpy.run_path(str(ROOT / 'builder/tests/test_zero_tooling_bind.py'))
fixture_graph = fixture_api['ToolingBinderTests'].fixture


class ActivationBinderTests(unittest.TestCase):
    setUp, put, read, ref = (getattr(fixture_api['ToolingBinderTests'],name) for name in ('setUp','put','read','ref'))

    def fixture(self):
        args = fixture_graph(self)
        self.put('builder/zero-activation-bind.py', b'new activation binder\n')
        self.policy = dict(schema=1, id='splash', files={
            '/etc/systemd/system/fb_load.service': dict(type='file', mode=420, uid=0, gid=0, bytes=1, sha256='a'*64),
            '/usr/sbin/fb_load': dict(type='file', mode=493, uid=0, gid=0, bytes=2, sha256='b'*64)}, links={
            '/etc/systemd/system/sysinit.target.wants/fb_load.service': dict(type='symlink', mode=511, uid=0, gid=0, target='../fb_load.service')},
            consumer_dropins={'/etc/systemd/system/tyrell-zero-'+name+'.service.d/10-splash-handoff.conf':
                '[Service]\nExecStartPre=/usr/bin/systemctl --system --no-ask-password stop fb_load.service\n' for name in ('wizard','session')})
        self.put('image/contracts/tyrell-zero-splash.json', self.policy)
        native = self.root/'artifacts/native.json'
        native_ref = dict(input_path=str(native.relative_to(self.root)), filename=native.name,
                          sha256=C['sha'](native), bytes=native.stat().st_size)
        deb = self.put('artifacts/custom.deb', b'fixture native DEB bytes\n')
        apps = dict(schema=1,profile='tyrell-zero',complete=True,scope='retained-native',limitations=[],qualification=native_ref,
                    packages=[dict(Package='tyrell-status',Version='1',Architecture='arm64',input_path='artifacts/custom.deb',
                                   filename='custom.deb',sha256=C['sha'](deb),bytes=deb.stat().st_size,source_manifest_sha256='f'*64)],
                    evidence=[native_ref])
        for name in ('tyrell-zero-session','tyrell-zero-store','tyrell-zero-power-policy'):
            path=self.put('artifacts/'+name+'.deb',(name+' fixture DEB\n').encode())
            apps['packages'].append(dict(Package=name,Version='1',Architecture='arm64',input_path=str(path.relative_to(self.root)),
                filename=path.name,sha256=C['sha'](path),bytes=path.stat().st_size,source_manifest_sha256='f'*64))
        package = dict(Package='os',Version='1',Architecture='arm64',sha256='c'*64,bytes=10,file='pool/os.deb')
        auth = dict(method='fixture signed archive',package={'Package':'greetd','SHA256':'d'*64},package_sha256_verified=True)
        apt = dict(schema=1,kind='tyrell-zero-apt',profile='tyrell-zero',architecture='arm64',complete=True,
                   installed=[['os','1','arm64']],stages={'stage0':[['os','1','arm64']]},packages=[package],trust={'signed':True},
                   greetd_authentication=auth,seed_apt_lock_sha256=C['sha'](self.root/'locks/tyrell-zero-seed-apt.json'))
        self.put('locks/tyrell-zero-seed-apt.json', dict(installed_stages={'stage2':[['os','1','arm64']]}))
        apt['seed_apt_lock_sha256'] = C['sha'](self.root/'locks/tyrell-zero-seed-apt.json')
        self.put('locks/tyrell-zero-apps.json', apps);self.put('locks/tyrell-zero-apt.json',apt)
        compat = dict(self.compat, installed_packages={name:dict(Version='1',Architecture='arm64') for name in ['os',*[p['Package'] for p in apps['packages']]]},
                      system_qualification_sha256='f'*64)
        self.put('locks/tyrell-zero-native-compat.json',compat)
        self.put('locks/tyrell-zero-session-source.json',dict(complete=True,runtime_closure_sha256=C['sha'](self.root/'locks/tyrell-zero-native-compat.json'),
                 native_qualification_sha256=native_ref['sha256']))
        self.apt,self.apps,self.compat = apt,apps,compat
        self.capture = self.root/'artifacts/tyrell-zero-locks/20261201T020000000000Z-a1234567'
        def cap(name,value):return self.put(str((self.capture/name).relative_to(self.root)),value)
        installed = cap('installed-system.json',apt['installed'])
        cap('installed-with-apps.json',[[name,row['Version'],row['Architecture']] for name,row in sorted(compat['installed_packages'].items())])
        auth_path = cap('greetd-authentication.json',auth)
        transaction = dict(retained_stage2_inventory_verified=True,seed_lock_sha256=apt['seed_apt_lock_sha256'])
        cap('transaction.json',transaction)
        logs={}
        for name in ('apt-update.txt','apt-simulation.txt','dpkg-install.txt','apt-check.txt','dpkg-audit.txt'):
            path=cap(name,b'' if name=='dpkg-audit.txt' else b'actual command output\n');logs[name]=C['sha'](path)
        for name in ('custom-install.txt','custom-apt-check.txt','live-builder-packages-before.txt','live-builder-packages-after.txt'):
            cap(name,b'unchanged native state\n')
        system=dict(schema=1,scope='real-isolated-stage2-system-runtime',apt_check='passed',dpkg_audit='clean',
                    installed_count=1,installed_sha256=C['sha'](installed),seed_apt_lock_sha256=apt['seed_apt_lock_sha256'],
                    retained_stage2_installed_count=1,transaction=transaction,logs_sha256=logs,image_build=False,hardware_qualified=False,
                    greetd_authentication_sha256=C['sha'](auth_path))
        system_path=cap('system-qualification.json',system)
        candidate=copy.deepcopy(apt);candidate['solver_evidence']=dict(receipt=system,receipt_sha256=C['sha'](system_path),apt_check='passed',dpkg_audit='clean')
        cap('locks/tyrell-zero-apt.json',candidate)
        candidate_apps=copy.deepcopy(apps)
        candidate_apps['evidence'].append(dict(input_path=str(system_path.relative_to(self.root)),filename=system_path.name,
                                              sha256=C['sha'](system_path),bytes=system_path.stat().st_size))
        cap('locks/tyrell-zero-apps.json',candidate_apps)
        cap('locks/tyrell-zero-native-compat.json',dict(compat,system_qualification_sha256=C['sha'](system_path)))
        self.lock_hashes={name:C['sha'](self.root/'locks'/name) for name in C['LOCKS']}
        previous=self.read('research/old-proof.json');previous['locks_sha256']=self.lock_hashes
        previous['files_sha256'].update({name:C['sha'](self.root/name) for name in
            ('image/profiles/tyrell-zero.json','locks/tyrell-zero-seed-apt.json','image/vendor.json','image/contracts/hardware.json','image/contracts/power.json')})
        self.put('research/old-proof.json',previous)
        build=self.read(C['BUILD']);build['pipeline_qualification']={k:v for k,v in self.ref(self.root/'research/old-proof.json').items() if k!='bytes'}
        build['packages']={p['Package']:p['Version'] for p in apps['packages']}
        self.put(C['BUILD'],build)
        self.previous=previous
        self.runtime=self.root/'artifacts/tyrell-zero-root-qualification/20261201T020100000000Z-b1234567'
        metadata=dict(job_id=self.runtime.name,profile_sha256=C['sha'](self.root/'image/profiles/tyrell-zero.json'),
                      locks_sha256={name:self.lock_hashes[name] for name in C['LOCKS'][1:]})
        self.canonical={k:v for k,v in metadata.items() if k!='job_id'}
        self.metadata=metadata
        args.runtime_report=self.put(str((self.runtime/'image-verification.json').relative_to(self.root)),dict(
            status='passed',scope='offline-assembled-root',checks=[dict(name='fresh-policy',passed=True)],passed_checks=1,failed_checks=0,
            packages=compat['installed_packages'],physical_boot_qualified=False,hardware_qualified=False,battery_qualified=False))
        args.runtime_metadata=self.put(str((self.runtime/'image-metadata.json').relative_to(self.root)),metadata)
        args.runtime_input_archive=self.runtime/'input.tar'
        args.capture_artifacts=self.capture
        args.qualification_execution=self.runtime/'qualification-execution.json'
        args.activation_receipt=self.runtime/'activation-receipt.json'
        self.qnames=['image/zero_activation.py','image/verify-zero.py','image/profiles/tyrell-zero.json','image/contracts/tyrell-zero-splash.json',
                     'image/contracts/hardware.json','image/contracts/power.json','packages/tyrell-zero-session/src/state.py',
                     'packages/tyrell-zero-store/activate-image.py','packages/tyrell-zero-store/guard.py',
                     *(str(Path('locks')/name) for name in C['LOCKS'][1:])]
        prep=self.read(str(args.prepare_report.relative_to(self.root)))
        self.vendor=Path(prep['command'][2]);bundle=self.vendor.parents[2]/'image-input.tar'
        self.templates={name:('Types: deb\nSuites: RELEASE\nName: '+name+'\n').encode() for name in ('debian.sources','raspi.sources')}
        with tarfile.open(bundle,'w') as archive:
            for name,data in self.templates.items():
                item=tarfile.TarInfo('vendor/pi-gen/stage0/00-configure-apt/files/'+name);item.size=len(data);archive.addfile(item,io.BytesIO(data))
        prep.update(bundle_sha256=C['sha'](bundle),locks_sha256={name:C['sha'](self.root/'locks'/name) for name in (*C['LOCKS'][1:],'tyrell-zero-seed-apt.json')},
                    retained_locks_sha256={str(Path('locks')/name):C['sha'](self.root/'locks'/name) for name in (*C['LOCKS'],'tyrell-zero-seed-apt.json',Path(C['BUILD']).name)})
        self.put(str(args.prepare_report.relative_to(self.root)),prep)
        self.captured['profile_sha256']=metadata['profile_sha256']
        self.archive(args)
        self.receipt(args)
        self.witness(args)
        self.capture_witness(args)
        self.refresh_host(args)
        bsp=self.read(str(args.bsp_report.relative_to(self.root)));bsp['native_compat_sha256']=self.lock_hashes['tyrell-zero-native-compat.json']
        self.put(str(args.bsp_report.relative_to(self.root)),bsp)
        return args

    def capture_witness(self,args):
        self.put('builder/zero-lock-guest.py',b'fixture capture producer\n')
        self.put('scripts/builder',b'fixture isolated builder transport\n')
        self.greetd=self.put('artifacts/greetd.deb',b'fixture greetd\n')
        self.put('locks/tyrell-zero-greetd.json',dict(sha256=C['sha'](self.greetd),bytes=self.greetd.stat().st_size))
        seed=self.put('seed-repository/apt-lock.json',(self.root/'locks/tyrell-zero-seed-apt.json').read_bytes())
        keys={'builder/zero-lock.py','builder/zero-lock-guest.py','image/apt-lock.py','image/zero-lock.py','scripts/builder',
              'image/profiles.py','image/profiles/tyrell-zero.json','locks/tyrell-zero-greetd.json',self.profile['lock_paths']['seed_apt'],
              *(str(Path('locks')/name) for name in C['LOCKS']),self.apps['qualification']['input_path'],
              *(item['input_path'] for item in self.apps['packages']),str(self.greetd.relative_to(self.root)),str(seed)}
        self.capture_inputs={key:dict(path=key,sha256=C['sha'](Path(key) if Path(key).is_absolute() else self.root/key),
            bytes=(Path(key) if Path(key).is_absolute() else self.root/key).stat().st_size) for key in keys}
        self.transfers=[(self.root/'image/apt-lock.py','apt-lock.py'),(self.root/'builder/zero-lock-guest.py','zero-lock-guest.py'),
            (self.root/self.profile['lock_paths']['seed_apt'],'seed-lock.json'),(self.root/'locks/tyrell-zero-greetd.json','greetd-lock.json'),
            (self.root/'image/profiles/tyrell-zero.json','profile.json'),(self.greetd,'greetd.deb'),(self.root/self.apps['qualification']['input_path'],'pre-image-qualification.json'),
            *((self.root/p['input_path'],'custom-debs/'+p['filename']) for p in self.apps['packages'])]
        guest_inputs={dest:dict(input_path=str(source.relative_to(self.root)),sha256=C['sha'](source),bytes=source.stat().st_size) for source,dest in self.transfers}
        job='/var/tmp/tyrell-zero-lock-'+self.capture.name
        for name,phase in [('guest-inputs-before.json','before-actions'),('guest-inputs-after.json','after-actions')]:
            self.put(str((self.capture/name).relative_to(self.root)),dict(schema=1,kind='zero-runtime-capture-input-verification',guest_job=job,phase=phase,
                inputs={dest:dict(sha256=row['sha256'],bytes=row['bytes'],uid=0,gid=0,mode=292,nlink=1) for dest,row in guest_inputs.items()},
                platform=dict(system='Linux',machine='aarch64')))
        old=dict(path=C['BUILD'],sha256=C['sha'](self.root/C['BUILD']),bytes=(self.root/C['BUILD']).stat().st_size)
        self.capture_record=dict(schema=1,kind='zero-runtime-capture-execution',status='passed',guest_job=job,guest_root=job+'/rootfs',
            retained_root='/var/tmp/retained-source/stage2/rootfs',guest_seed_repository='/var/tmp/retained-source/input/apt-repository',
            host_seed_repository=str(seed.parent),repository_output=str(self.root/'candidate-repository'),write_locks_requested=False,
            inputs_start=self.capture_inputs,inputs_end=self.capture_inputs,inputs_unchanged=True,guest_inputs=guest_inputs,
            build_lock_input_start=old,build_lock_input_end=old,
            guest_inputs_before=self.ref(self.capture/'guest-inputs-before.json'),guest_inputs_after=self.ref(self.capture/'guest-inputs-after.json'),
            guest_inputs_verified_before_actions=True,guest_inputs_unchanged_after_actions=True,
            actions_completed=['authenticate-greetd','prepare','install','install-custom','snapshot-native'],
            generated_locks={name:self.ref(self.capture/'locks'/name) for name in C['LOCKS'][1:]},image_built=False,hardware_qualified=False,device_access=False)
        self.refresh_capture_record()

    def refresh_capture_record(self):
        self.capture_record['generated_locks']={name:self.ref(self.capture/'locks'/name) for name in C['LOCKS'][1:]}
        for field,name in [('guest_inputs_before','guest-inputs-before.json'),('guest_inputs_after','guest-inputs-after.json')]:
            self.capture_record[field]=self.ref(self.capture/name)
        self.capture_record['artifacts']={str(p.relative_to(self.capture)):self.ref(p) for p in self.capture.rglob('*')
            if p.is_file() and p.name!='capture-execution.json'}
        self.put(str((self.capture/'capture-execution.json').relative_to(self.root)),self.capture_record)

    def capture_check(self):
        with patch.object(api['runpy'],'run_path',side_effect=self.fake_run_path):
            return api['capture_reports'](self.root,self.capture,self.profile,self.apt,self.apps,self.compat,self.capture_record['build_lock_input_start'])

    def archive(self,args,extra=None):
        with tarfile.open(args.runtime_input_archive,'w') as archive:
            for name in self.qnames:archive.add(self.root/name,arcname=name)
            archive.add(args.runtime_metadata,arcname='image-metadata.json')
            archive.add(self.root/'artifacts/native.json',arcname='pre-image-qualification.json')
            for name,data in self.templates.items():
                data=data.replace(b'RELEASE',b'trixie');item=tarfile.TarInfo(name);item.size=len(data);archive.addfile(item,io.BytesIO(data))
            if extra:
                item=tarfile.TarInfo(extra);item.size=1;archive.addfile(item,io.BytesIO(b'x'))

    def receipt(self,args,**changes):
        policy_sha=C['sha'](self.root/'image/contracts/tyrell-zero-splash.json')
        files={name:{k:v for k,v in row.items() if k!='bytes'} for name,row in {**self.policy['files'],**self.policy['links']}.items()}
        for name,text in self.policy['consumer_dropins'].items():files[name]=dict(type='file',mode=420,uid=0,gid=0,sha256=hashlib.sha256(text.encode()).hexdigest())
        files['/usr/share/tyrell-zero/splash-handoff-policy.json']=dict(type='file',mode=420,uid=0,gid=0,
            sha256=hashlib.sha256((json.dumps(self.policy,sort_keys=True,indent=2)+'\n').encode()).hexdigest())
        files['/etc/tyrell-image.json']=dict(type='file',mode=420,uid=0,gid=0,sha256=C['sha'](args.runtime_metadata))
        value=dict(schema=1,profile_id='tyrell-zero',phase='assembled-root',complete=True,physical_hardware_qualified=False,
                   stages=['stage0','stage1','stage2'],power_preset='baseline',profile_sha256=self.metadata['profile_sha256'],
                   locks_sha256=self.metadata['locks_sha256'],native_compat_sha256=self.lock_hashes['tyrell-zero-native-compat.json'],
                   source_qualification_sha256=self.apps['qualification']['sha256'],splash_handoff_policy_sha256=policy_sha,files=files)
        value.update(changes);self.put(str(args.activation_receipt.relative_to(self.root)),value)

    def witness(self,args,**changes):
        value=dict(schema=1,kind='zero-root-qualification-execution',action='qualify-root',guest_root='/var/tmp/tyrell-zero-lock-'+self.capture.name+'/rootfs',
                   guest_job='/var/tmp/tyrell-zero-root-qualification-'+self.runtime.name,input_archive_sha256=C['sha'](args.runtime_input_archive),
                   metadata_sha256=C['sha'](args.runtime_metadata),activation_receipt_existed_before=False,prepare_runtime_completed=True,
                   activation_completed=True,verifier_exit_code=0,status='passed',capture_artifacts=str(self.capture.relative_to(self.root)),
                   activation_receipt=dict(path='activation-receipt.json',sha256=C['sha'](args.activation_receipt),bytes=args.activation_receipt.stat().st_size))
        members={}
        with tarfile.open(args.runtime_input_archive) as archive:
            for member in archive:
                if member.isfile():members[member.name]=dict(sha256=hashlib.sha256(archive.extractfile(member).read()).hexdigest(),
                    bytes=member.size,uid=0,gid=0,mode=292,nlink=1)
        for field,name,phase in [('qualifier_inputs_before','qualifier-inputs-before.json','before-actions'),
                                  ('qualifier_inputs_after','qualifier-inputs-after.json','after-actions')]:
            path=self.put(str((self.runtime/name).relative_to(self.root)),dict(schema=1,kind='zero-root-qualification-input-verification',
                guest_job='/var/tmp/tyrell-zero-root-qualification-'+self.runtime.name,phase=phase,
                archive=dict(sha256=C['sha'](args.runtime_input_archive),bytes=args.runtime_input_archive.stat().st_size,uid=0,gid=0,mode=292,nlink=1),
                members=members,platform=dict(system='Linux',machine='aarch64')))
            value[field]=dict(path=name,sha256=C['sha'](path),bytes=path.stat().st_size)
        value.update(qualifier_inputs_verified_before_actions=True,qualifier_inputs_unchanged_after_actions=True)
        value.update(changes);self.put(str(args.qualification_execution.relative_to(self.root)),value)

    def refresh_host(self,args):
        files=C['current_bindings'](self.root,self.profile)
        host=self.read(str(args.host_report.relative_to(self.root)));host['files_sha256']=files
        parent=args.host_report.parent.parent
        manifest=self.read(str((parent/'source-manifest.json').relative_to(self.root)));manifest.update(files=files,files_sha256=files)
        self.put(str((parent/'source-manifest.json').relative_to(self.root)),manifest)
        tasks=runpy.run_path(str(ROOT/'builder/zero-tooling-tests.py'))
        with tarfile.open(parent/'source.tar.gz','w:gz') as archive:
            for name in sorted(files):archive.add(self.root/name,arcname='source/'+name)
            archive.add(parent/'source-manifest.json',arcname='task/source-manifest.json')
            for name,data in [('task/suite-runner.py',tasks['SUITE_RUNNER'].encode()),('task/guest-runner.py',tasks['GUEST_RUNNER'].encode()),('task/bsp.tar.gz',b'fixture BSP archive')]:
                item=tarfile.TarInfo(name);item.size=len(data);archive.addfile(item,io.BytesIO(data))
        host.update(source_manifest_sha256=C['sha'](parent/'source-manifest.json'),source_archive_sha256=C['sha'](parent/'source.tar.gz'))
        self.put(str(args.host_report.relative_to(self.root)),host)

    def fake_run_path(self,path):
        if path.endswith('/image/profiles.py'):return dict(load_profile=lambda root:self.profile,inspect_profile=lambda root:dict(build_ready=True))
        if path.endswith('/image/zero_pipeline.py'):return dict(verify_bundle=lambda path:self.captured)
        if path.endswith('/image/zero-lock.py'):return dict(validate_inputs=lambda root:None,validate=lambda value:value)
        if path.endswith('/builder/zero-lock.py'):return dict(qualification_files=lambda profile:self.qnames,canonical_metadata=lambda:self.canonical,
            capture_input_manifest=lambda args:self.capture_inputs,capture_transfer_files=lambda args,profile:self.transfers)
        if path.endswith('/image/zero_activation.py'):return dict(splash_policy=lambda:(self.policy,C['sha'](self.root/'image/contracts/tyrell-zero-splash.json'),b''),SPLASH_POLICY='/usr/share/tyrell-zero/splash-handoff-policy.json')
        raise AssertionError(path)

    def bind(self,args):
        with patch.object(api['runpy'],'run_path',side_effect=self.fake_run_path):return api['bind'](args,self.root)

    def runtime_check(self,args):
        capture=dict(path=str(self.capture.relative_to(self.root)),guest_root='/var/tmp/tyrell-zero-lock-'+self.capture.name+'/rootfs')
        prep=self.read(str(args.prepare_report.relative_to(self.root)))
        with patch.object(api['runpy'],'run_path',side_effect=self.fake_run_path):
            return api['fresh_runtime'](self.root,args.runtime_report,args.runtime_metadata,args.runtime_input_archive,args.qualification_execution,
                args.activation_receipt,capture,self.profile,self.apps,self.compat,prep)

    def select(self,args,inspect=None):
        original=self.fake_run_path
        def loader(path):
            result=original(path)
            if path.endswith('/image/profiles.py') and inspect:result['inspect_profile']=inspect
            return result
        with patch.object(api['runpy'],'run_path',side_effect=loader):return api['select'](args,self.root)

    def selection(self,args):
        return SimpleNamespace(build_lock_proposal=args.build_lock_proposal,expected_build_lock_sha256=C['sha'](self.root/C['BUILD']),
                               previous_build_lock_output=self.root/'artifacts/previous-build.json')

    def test_valid_proof_is_fresh_activation_with_unchanged_locks(self):
        args=self.fixture();before={name:(self.root/'locks'/name).read_bytes() for name in (*C['LOCKS'],Path(C['BUILD']).name)}
        self.bind(args);proof=C['read'](args.output)
        self.assertTrue(proof['fresh_runtime_activation']);self.assertFalse(proof['fresh_native_build'])
        self.assertEqual(proof['fresh_activation_job_id'],self.runtime.name)
        self.assertEqual(before,{name:(self.root/'locks'/name).read_bytes() for name in before})
        self.assertEqual(self.select(self.selection(args))['status'],'selected')

    def test_recheck_and_incomplete_witnesses_are_rejected(self):
        args=self.fixture()
        for update in [dict(action='verify-root'),dict(activation_receipt_existed_before=True),dict(activation_completed=False),
                       dict(prepare_runtime_completed=False),dict(verifier_exit_code=False),dict(guest_root='/var/tmp/wrong/rootfs'),dict(capture_artifacts='artifacts/wrong')]:
            self.witness(args,**update)
            with self.assertRaisesRegex(ValueError,'does not establish'):self.runtime_check(args)

    def test_old_metadata_and_wrong_canonical_pins_are_rejected(self):
        args=self.fixture();metadata=dict(self.metadata,job_id='old-activation');self.put(str(args.runtime_metadata.relative_to(self.root)),metadata)
        self.witness(args)
        with self.assertRaisesRegex(ValueError,'retained recheck'):self.runtime_check(args)
        self.put(str(args.runtime_metadata.relative_to(self.root)),dict(self.metadata,profile_sha256='0'*64));self.witness(args)
        with self.assertRaisesRegex(ValueError,'retained recheck'):self.runtime_check(args)

    def test_archive_rejects_duplicate_unsafe_extra_and_missing_members(self):
        args=self.fixture()
        for extra in ['../escape','debian.sources','unexpected']:
            self.archive(args,extra);self.witness(args)
            with self.assertRaisesRegex(ValueError,'archive member'):self.runtime_check(args)
        with tarfile.open(args.runtime_input_archive,'w'):pass
        self.witness(args)
        with self.assertRaisesRegex(ValueError,'incomplete'):self.runtime_check(args)

    def test_archive_rejects_current_code_tampering(self):
        args=self.fixture();(self.root/'image/verify-zero.py').write_bytes(b'changed verifier')
        with self.assertRaisesRegex(ValueError,'different input'):self.runtime_check(args)

    def test_archive_rejects_links_even_when_other_references_are_rehashed(self):
        args=self.fixture()
        with tarfile.open(args.runtime_input_archive,'a') as archive:
            member=tarfile.TarInfo('linked-input');member.type=tarfile.SYMTYPE;member.linkname='/etc/shadow';archive.addfile(member)
        self.witness(args)
        with self.assertRaisesRegex(ValueError,'archive member'):self.runtime_check(args)

    def test_qualifier_cannot_jointly_omit_the_policy_file(self):
        args=self.fixture();self.qnames.remove('image/contracts/tyrell-zero-splash.json');self.archive(args);self.witness(args)
        with self.assertRaisesRegex(ValueError,'omits required activation'):self.runtime_check(args)

    def test_candidate_evidence_cannot_reference_private_files(self):
        args=self.fixture();path=self.capture/'locks/tyrell-zero-apps.json';value=C['read'](path)
        private=self.put('.env',b'PRIVATE_FIXTURE_SENTINEL')
        value['evidence'].append(dict(input_path='.env',filename='.env',sha256=C['sha'](private),bytes=private.stat().st_size))
        self.put(str(path.relative_to(self.root)),value)
        with self.assertRaisesRegex(ValueError,'Unsafe capture evidence'):self.bind(args)

    def test_old_receipt_and_missing_dropin_closure_are_rejected(self):
        args=self.fixture();self.receipt(args,splash_handoff_policy_sha256='0'*64);self.witness(args)
        with self.assertRaisesRegex(ValueError,'receipt is old'):self.runtime_check(args)
        self.receipt(args);receipt=C['read'](args.activation_receipt);receipt['files'].pop(next(iter(self.policy['consumer_dropins'])))
        self.put(str(args.activation_receipt.relative_to(self.root)),receipt);self.witness(args)
        with self.assertRaisesRegex(ValueError,'omits or changes'):self.runtime_check(args)

    def test_candidate_packages_and_compatibility_drift_are_rejected(self):
        args=self.fixture();name='locks/tyrell-zero-native-compat.json';path=self.capture/name;original=C['read'](path)
        changed=copy.deepcopy(original);changed['protected_files']['/unexpected']='0'*64;self.put(str(path.relative_to(self.root)),changed)
        with self.assertRaisesRegex(ValueError,'compatibility maps'):self.bind(args)
        self.put(str(path.relative_to(self.root)),original);path=self.capture/'locks/tyrell-zero-apt.json';value=C['read'](path);value['packages'][0]['sha256']='0'*64
        self.put(str(path.relative_to(self.root)),value)
        with self.assertRaisesRegex(ValueError,'APT package'):self.bind(args)

    def test_capture_log_and_wrong_capture_are_rejected(self):
        args=self.fixture();(self.capture/'apt-check.txt').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'log changed'):self.bind(args)
        args.capture_artifacts=self.root/'artifacts/elsewhere'
        with self.assertRaisesRegex(ValueError,'capture directory'):self.bind(args)

    def test_selected_native_deb_changes_are_rejected(self):
        args=self.fixture();(self.root/'artifacts/custom.deb').write_bytes(b'changed DEB')
        with self.assertRaisesRegex(ValueError,'Referenced report changed'):self.bind(args)

    def test_native_sources_seed_and_canonical_locks_cannot_change(self):
        args=self.fixture();files=C['read'](args.host_report)['files_sha256']
        for name in ['packages/tyrell-zero-session/src/state.py','image/prepare-vendor.py','image/vendor.json']:
            changed=dict(files);changed[name]='0'*64
            with self.assertRaisesRegex(ValueError,'cannot change'):api['unchanged_inputs'](self.root,changed,self.previous,self.profile)
        self.put('locks/tyrell-zero-session-source.json',dict(complete=True))
        with self.assertRaisesRegex(ValueError,'selected source/runtime'):self.bind(args)

    def test_existing_and_symlink_outputs_are_preserved(self):
        args=self.fixture();args.output.write_bytes(b'preserve')
        with self.assertRaisesRegex(ValueError,'new canonical'):self.bind(args)
        self.assertEqual(args.output.read_bytes(),b'preserve');args.output.unlink();args.output.symlink_to(self.root/'research/old-proof.json')
        with self.assertRaisesRegex(ValueError,'new canonical'):self.bind(args)

    def test_selection_revalidates_even_self_consistent_changed_proof(self):
        args=self.fixture();self.bind(args);proof=C['read'](args.output);proof['runtime_check_count']=99;self.put(str(args.output.relative_to(self.root)),proof)
        proposal=C['read'](args.build_lock_proposal);proposal['pipeline_qualification']['sha256']=C['sha'](args.output);self.put(str(args.build_lock_proposal.relative_to(self.root)),proposal)
        with self.assertRaisesRegex(ValueError,'differs from actual evidence'):self.select(self.selection(args))

    def test_selection_rolls_back_only_its_own_write(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);before=(self.root/C['BUILD']).read_bytes()
        with self.assertRaisesRegex(ValueError,'Authoritative'):self.select(selection,inspect=lambda root:dict(build_ready=False,blockers=['fixture']))
        self.assertEqual((self.root/C['BUILD']).read_bytes(),before)
        self.assertEqual(selection.previous_build_lock_output.read_bytes(),before)

    def test_failed_cas_preserves_concurrent_change(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);selection.expected_build_lock_sha256='0'*64
        before=(self.root/C['BUILD']).read_bytes()
        with self.assertRaisesRegex(ValueError,'before selection'):self.select(selection)
        self.assertEqual((self.root/C['BUILD']).read_bytes(),before);self.assertFalse(selection.previous_build_lock_output.exists())

    def test_cas_failure_during_semantic_validation_never_rolls_back_another_writer(self):
        args=self.fixture();self.bind(args);selection=self.selection(args)
        original=api['assess'];concurrent=b'{"concurrent":"selected elsewhere"}\n'
        def racing(*values):
            facts=original(*values);(self.root/C['BUILD']).write_bytes(concurrent);return facts
        with patch.dict(api['select'].__globals__,assess=racing):
            with self.assertRaisesRegex(ValueError,'changed during selection'):self.select(selection)
        self.assertEqual((self.root/C['BUILD']).read_bytes(),concurrent)
        self.assertFalse(selection.previous_build_lock_output.exists())

    def test_rollback_refuses_to_overwrite_a_later_concurrent_change(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);concurrent=b'{"concurrent":"after replacement"}\n'
        def inspect(root):
            (self.root/C['BUILD']).write_bytes(concurrent);return dict(build_ready=False,blockers=['fixture'])
        with self.assertRaisesRegex(ValueError,'Concurrent build-lock change preserved'):self.select(selection,inspect=inspect)
        self.assertEqual((self.root/C['BUILD']).read_bytes(),concurrent)

    def test_proposal_bytes_are_held_after_validation(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);expected=args.build_lock_proposal.read_bytes()
        atomic=C['atomic_bytes']
        def replace(path,data,**kwargs):
            args.build_lock_proposal.write_bytes(b'{"unreviewed":true}\n');return atomic(path,data,**kwargs)
        with patch.dict(C,atomic_bytes=replace):self.select(selection)
        self.assertEqual((self.root/C['BUILD']).read_bytes(),expected)

    def test_commit_check_refuses_an_external_change_inside_the_replace_helper(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);concurrent=b'{"concurrent":"before atomic replace"}\n'
        atomic=C['atomic_bytes']
        def racing(path,data,**kwargs):
            (self.root/C['BUILD']).write_bytes(concurrent);return atomic(path,data,**kwargs)
        with patch.dict(C,atomic_bytes=racing):
            with self.assertRaisesRegex(ValueError,'replacement refused'):self.select(selection)
        self.assertEqual((self.root/C['BUILD']).read_bytes(),concurrent)

    def test_both_maintained_selectors_share_a_real_cooperating_writer_lock(self):
        args=self.fixture();self.bind(args);selection=self.selection(args)
        code='import runpy,sys;from types import SimpleNamespace;from pathlib import Path;a=runpy.run_path(sys.argv[1]);a["select"](SimpleNamespace(),Path(sys.argv[2]))'
        with C['selection_transaction'](self.root):
            for name in ('zero-tooling-bind.py','zero-activation-bind.py'):
                result=subprocess.run([sys.executable,'-c',code,str(ROOT/'builder'/name),str(self.root)],
                                      stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Another operation owns the Tyrell builder',result.stderr)
        self.assertEqual(self.select(selection)['status'],'selected')

    def test_candidate_evidence_cannot_overwrite_fixed_capture_report_references(self):
        args=self.fixture();path=self.capture/'locks/tyrell-zero-apps.json';value=C['read'](path)
        unrelated=self.put('installed-system.json',b'not the capture inventory\n')
        value['evidence'].append(dict(input_path='installed-system.json',filename='installed-system.json',
                                      sha256=C['sha'](unrelated),bytes=unrelated.stat().st_size))
        self.put(str(path.relative_to(self.root)),value)
        self.refresh_capture_record()
        with patch.object(api['runpy'],'run_path',side_effect=self.fake_run_path):
            result=api['capture_reports'](self.root,self.capture,self.profile,self.apt,self.apps,self.compat,self.capture_record['build_lock_input_start'])
        self.assertEqual(result['reports']['installed-system.json']['path'],str((self.capture/'installed-system.json').relative_to(self.root)))
        self.assertEqual(result['native_evidence']['installed-system.json']['path'],'installed-system.json')

    def test_capture_witness_is_required_and_preserves_prior_build_as_history(self):
        args=self.fixture();self.bind(args);selection=self.selection(args);self.select(selection)
        self.assertNotEqual(C['sha'](self.root/C['BUILD']),self.capture_record['build_lock_input_start']['sha256'])
        self.assertNotIn(C['BUILD'],self.capture_inputs)
        self.assertEqual(self.capture_check()['execution']['previous_build_lock_input'],self.capture_record['build_lock_input_start'])
        (self.capture/'capture-execution.json').unlink()
        with self.assertRaisesRegex(ValueError,'regular input'):self.capture_check()

    def test_capture_witness_rejects_wrong_phase_job_and_incomplete_action_sequence(self):
        args=self.fixture();original=copy.deepcopy(self.capture_record)
        for update in [dict(status='failed'),dict(write_locks_requested=True),dict(guest_job='/var/tmp/wrong'),
                       dict(inputs_unchanged=False),dict(actions_completed=['prepare']),dict(guest_inputs_verified_before_actions=False)]:
            self.capture_record=dict(copy.deepcopy(original),**update);self.refresh_capture_record()
            with self.assertRaisesRegex(ValueError,'did not complete'):self.capture_check()

    def test_capture_witness_cannot_jointly_omit_a_required_producer(self):
        args=self.fixture();self.capture_inputs.pop('builder/zero-lock-guest.py');self.refresh_capture_record()
        with self.assertRaisesRegex(ValueError,'omits required'):self.capture_check()

    def test_capture_witness_rejects_current_producer_code_drift(self):
        args=self.fixture();(self.root/'builder/zero-lock-guest.py').write_bytes(b'new capture producer')
        with self.assertRaisesRegex(ValueError,'producer input changed'):self.capture_check()

    def test_capture_witness_rejects_omitted_transferred_deb(self):
        args=self.fixture();self.capture_record['guest_inputs'].pop('custom-debs/custom.deb');self.refresh_capture_record()
        with self.assertRaisesRegex(ValueError,'transfers differ'):self.capture_check()

    def test_capture_witness_rejects_changed_root_owned_guest_input_even_after_rehash(self):
        args=self.fixture();path=self.capture/'guest-inputs-after.json';value=C['read'](path)
        value['inputs']['apt-lock.py']['mode']=0o666;self.put(str(path.relative_to(self.root)),value);self.refresh_capture_record()
        with self.assertRaisesRegex(ValueError,'verification failed or changed'):self.capture_check()

    def test_capture_output_inventory_cannot_hide_a_report(self):
        args=self.fixture();self.capture_record['artifacts'].pop('custom-install.txt')
        self.put(str((self.capture/'capture-execution.json').relative_to(self.root)),self.capture_record)
        with self.assertRaisesRegex(ValueError,'incomplete or changed'):self.capture_check()

    def test_capture_prior_build_pointer_is_not_accepted_as_a_current_immutable_input(self):
        args=self.fixture();self.capture_inputs[C['BUILD']]=self.capture_record['build_lock_input_start'];self.refresh_capture_record()
        with self.assertRaisesRegex(ValueError,'build-pointer cycle'):self.capture_check()

    def test_fresh_qualifier_requires_actual_sealed_execution_receipts(self):
        args=self.fixture();self.witness(args,qualifier_inputs_verified_before_actions=False)
        with self.assertRaisesRegex(ValueError,'sealed executed input'):self.runtime_check(args)

    def test_fresh_qualifier_rejects_changed_executed_member_after_coherent_rehash(self):
        args=self.fixture();path=self.runtime/'qualifier-inputs-after.json';value=C['read'](path)
        value['members']['image/zero_activation.py']['sha256']='0'*64
        self.put(str(path.relative_to(self.root)),value)
        witness=C['read'](args.qualification_execution)
        witness['qualifier_inputs_after']=dict(path=path.name,sha256=C['sha'](path),bytes=path.stat().st_size)
        self.put(str(args.qualification_execution.relative_to(self.root)),witness)
        with self.assertRaisesRegex(ValueError,'executed input verification'):self.runtime_check(args)

    def test_fresh_qualifier_rejects_writable_or_boolean_owner_metadata(self):
        args=self.fixture();path=self.runtime/'qualifier-inputs-before.json';original=C['read'](path)
        for row in [dict(original['archive'],mode=0o644),dict(original['archive'],uid=False)]:
            self.put(str(path.relative_to(self.root)),dict(original,archive=row));witness=C['read'](args.qualification_execution)
            witness['qualifier_inputs_before']=dict(path=path.name,sha256=C['sha'](path),bytes=path.stat().st_size)
            self.put(str(args.qualification_execution.relative_to(self.root)),witness)
            with self.assertRaisesRegex(ValueError,'executed input verification'):self.runtime_check(args)


if __name__=='__main__':unittest.main()
