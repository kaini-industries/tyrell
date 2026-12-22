"""Native-cohort source transitions and guarded multi-lock publication."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import runpy
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('zero_native_cohort_tested',ROOT/'builder/zero-native-cohort.py')
N=importlib.util.module_from_spec(spec);spec.loader.exec_module(N)
def fixture_methods():
    case=runpy.run_path(str(ROOT/'builder/tests/test_zero_activation_bind.py'))['ActivationBinderTests']
    names=('setUp','put','read','ref','archive','receipt','witness','refresh_host','capture_witness',
           'refresh_capture_record','fixture','fake_run_path')
    return SimpleNamespace(**{name:getattr(case,name) for name in names})


FIXTURE=fixture_methods()


class Files(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name).resolve()

    def put(self,name,value):
        path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(value if isinstance(value,bytes) else N.encoded(value))
        return path


class CandidateTransitionTests(Files):
    def test_source_transition_preserves_pins_and_retains_old_qualification_as_history(self):
        old=dict(complete=True,state='old',launcher={'commit':'fixed'},sdk={'commit':'sdk-fixed'},history=[{'kind':'older'}],
            wizard_patch_set=[{'old':True}],native_qualification={'input_path':'old'},native_qualification_sha256='a'*64,
            runtime_closure_sha256='b'*64,runtime_qualification={'old_runtime':True})
        original=copy.deepcopy(old);apps={'qualification':{'sha256':'c'*64,'input_path':'new-native'}}
        current=N.initial_source(old,apps,'d'*64,{'new_patch':True})
        self.assertEqual(old,original);self.assertEqual(current['launcher'],old['launcher'])
        self.assertEqual(current['sdk'],old['sdk']);self.assertFalse(current['complete'])
        self.assertEqual(current['history'][-1]['runtime_qualification'],old['runtime_qualification'])
        self.assertNotIn('runtime_qualification',current)
        self.assertEqual(current['wizard_patch_set'],[{'new_patch':True}])
        self.assertEqual(current['native_qualification_sha256'],'c'*64)

    def test_candidate_build_drops_stale_selection_pointer_and_changes_only_candidate_fields(self):
        old=dict(schema_version=1,source_date_epoch=123,packages={'session':'old'},pins={'same':True},
                 pipeline_qualification={'path':'old','sha256':'a'*64})
        current=N.candidate_build(old,{'packages':[{'Package':'session','Version':'new'}]})
        self.assertNotIn('pipeline_qualification',current);self.assertIn('pipeline_qualification',old)
        self.assertEqual(current['source_date_epoch'],123);self.assertEqual(current['pins'],old['pins'])
        self.assertEqual(current['packages'],{'session':'new'});self.assertFalse(current['full_image_built'])

    def test_staging_never_replaces_canonical_files_and_rejects_reuse(self):
        documents={name:N.encoded({'role':role}) for role,name in N.LOCKS.items()}
        for name in documents:self.put('locks/'+name,b'preserved\n')
        directory=self.root/'candidate';directory.mkdir()
        context=N.stage_context(self.root,directory,documents)
        self.assertEqual(context.references().keys(),documents.keys())
        self.assertTrue(all((self.root/'locks'/name).read_bytes()==b'preserved\n' for name in documents))
        with self.assertRaises(FileExistsError):N.stage_context(self.root,directory,documents)

    def test_final_source_requires_passing_fresh_metadata_with_only_runtime_subjects(self):
        runtime=self.root/'artifacts/tyrell-zero-root-qualification/20261201T000000000000Z-a1234567'
        report=self.put(str(runtime.relative_to(self.root)/'image-verification.json'),dict(status='passed',scope='offline-assembled-root',
            checks=[{'passed':True}],passed_checks=1,failed_checks=0,packages={'session':'new'},
            physical_boot_qualified=False,hardware_qualified=False,battery_qualified=False))
        hashes={N.LOCKS[role]:'a'*64 for role in ('apt','apps','native_compat')}
        metadata=self.put(str(runtime.relative_to(self.root)/'image-metadata.json'),dict(job_id=runtime.name,
            pre_image_candidate=True,locks_sha256=hashes))
        result=N.final_source({'complete':False},report,metadata,{'installed_packages':{'session':'new'}},hashes)
        self.assertTrue(result['complete']);self.assertEqual(result['runtime_qualification']['checks_passed'],1)
        self.assertNotIn('qualification_execution',result['runtime_qualification'])
        for change in ({'job_id':'retained-old'},{'pre_image_candidate':False},
                       {'locks_sha256':dict(hashes,**{'tyrell-zero-session-source.json':'b'*64})}):
            value=json.loads(metadata.read_text());value.update(change);metadata.write_bytes(N.encoded(value))
            with self.assertRaisesRegex(ValueError,'metadata differs'):
                N.final_source({'complete':False},report,metadata,{'installed_packages':{'session':'new'}},hashes)
            metadata.write_bytes(N.encoded(dict(job_id=runtime.name,pre_image_candidate=True,locks_sha256=hashes)))


class BaselineAnchorTests(Files):
    def fixture(self):
        self.put('locks/tyrell-zero-apt.json',{'os':'fixed'})
        compat=self.put('locks/tyrell-zero-native-compat.json',{'runtime':'fixed'})
        self.put('locks/tyrell-zero-apps.json',{'packages':[{'Package':'session','Version':'old'}],
            'qualification':{'sha256':'a'*64}})
        self.put('locks/tyrell-zero-session-source.json',{'complete':True,'runtime_closure_sha256':N.sha(compat),
            'native_qualification_sha256':'a'*64,'launcher':{'commit':'fixed'}})
        proof=self.put('research/selected.json',{'schema':1,'profile':'tyrell-zero','tests':N.TESTS,'hardware_qualified':False,
            'scope':'pre-image-pipeline','status':'passed',
            'locks_sha256':{name:N.sha(self.root/'locks'/name) for name in N.C['LOCKS']}})
        self.put(N.C['BUILD'],{'schema_version':1,'packages':{'session':'old'},
            'pipeline_qualification':N.ref(self.root,proof)})

    def test_existing_selected_cohort_is_the_only_refresh_baseline(self):
        self.fixture();build,proof,record,apps=N.selected_baseline(self.root)
        self.assertEqual(build['packages'],{'session':'old'});self.assertEqual(apps['qualification']['sha256'],'a'*64)
        self.assertEqual(proof.name,'selected.json')

    def test_unrelated_canonical_source_or_runtime_edit_cannot_become_a_new_baseline_snapshot(self):
        for role in ('source','apt','apps','native_compat'):
            with self.subTest(role=role):
                self.setUp();self.fixture();path=self.root/'locks'/N.LOCKS[role]
                value=json.loads(path.read_text());value['unrelated_changed_policy']=True;path.write_bytes(N.encoded(value))
                with self.assertRaisesRegex(ValueError,'Selected proof does not bind'):N.selected_baseline(self.root)

    def test_build_versions_must_match_the_selected_native_payloads(self):
        self.fixture();path=self.root/N.C['BUILD'];value=json.loads(path.read_text());value['packages']['session']='unselected'
        path.write_bytes(N.encoded(value))
        with self.assertRaisesRegex(ValueError,'package/source identities'):N.selected_baseline(self.root)


class ContextChainTests(Files):
    def fixture(self):
        old_apps={'packages':[{'Package':'session','Version':'old'}],'qualification':{'input_path':'old-native','sha256':'a'*64}}
        old_source={'complete':True,'state':'old-qualified','launcher':{'commit':'frozen-vendor'},'sdk':{'commit':'frozen-sdk'},
            'native_qualification':old_apps['qualification'],'native_qualification_sha256':'a'*64,
            'runtime_qualification':{'historical':True},'qualified_date_local':'2026-11-24','history':[]}
        old_build={'schema_version':1,'packages':{'session':'old'},'source_date_epoch':123,
                   'pipeline_qualification':{'path':'old-proof','sha256':'b'*64}}
        old={'source':old_source,'build':old_build,'apt':{'os':'same'},'apps':old_apps,'native_compat':{'installed_packages':{'session':'old'}}}
        for role,value in old.items():self.put('locks/'+N.LOCKS[role],value)
        previous=N.lock_hashes(self.root)
        patch={'patch_identity':'current'};self.put('packages/tyrell-zero-session/wizard/patches/identity.json',patch)
        apps={'packages':[{'Package':'session','Version':'new'}],'qualification':{'input_path':'new-native','sha256':'c'*64}}
        compat={'installed_packages':{'session':'new'}}
        first=self.root/'artifacts/initial';first.mkdir(parents=True)
        docs={name:(self.root/'locks'/name).read_bytes() for name in N.SUBJECTS}
        docs[N.LOCKS['build']]=N.encoded(N.candidate_build(old_build,apps))
        docs[N.LOCKS['apps']]=N.encoded(apps);docs[N.LOCKS['native_compat']]=N.encoded(compat)
        initial=N.initial_source(old_source,apps,hashlib.sha256(docs[N.LOCKS['native_compat']]).hexdigest(),patch)
        docs[N.LOCKS['source']]=N.encoded(initial)
        self.initial=N.stage_context(self.root,first,docs)
        expected_receipt=self.put(str((first/'expected-locks.json').relative_to(self.root)),previous)
        self.candidate_manifest=self.put(str((first/'candidate-manifest.json').relative_to(self.root)),dict(schema=1,
            kind='native-cohort-candidate',context=N.ref(self.root,self.initial.descriptor_path),previous_locks_sha256=previous,
            expected_locks=N.ref(self.root,expected_receipt)))
        runtime=self.root/'artifacts/tyrell-zero-root-qualification/20261201T010203123456Z-a1234567'
        self.report=self.put(str((runtime/'image-verification.json').relative_to(self.root)),dict(schema=1,
            scope='offline-assembled-root',status='passed',checks=[{'passed':True}],passed_checks=1,failed_checks=0,
            packages=compat['installed_packages'],physical_boot_qualified=False,hardware_qualified=False,battery_qualified=False))
        self.metadata=self.put(str((runtime/'image-metadata.json').relative_to(self.root)),dict(schema=1,
            job_id=runtime.name,pre_image_candidate=True,locks_sha256=N.runtime_hashes(self.initial)))
        self.witness_path=self.put(str((runtime/'qualification-execution.json').relative_to(self.root)),dict(
            candidate_input_context=dict(descriptor=self.initial.descriptor_reference,inputs=self.initial.references())))
        source=N.final_source(initial,self.report,self.metadata,compat,N.runtime_hashes(self.initial))
        for field in ('report','metadata'):
            source['runtime_qualification'][field]['input_path']=str(Path(source['runtime_qualification'][field]['input_path']).relative_to(self.root))
        final=self.root/'artifacts/final';final.mkdir()
        docs={name:self.initial.read_bytes(role) for role,name in N.LOCKS.items()};docs[N.LOCKS['source']]=N.encoded(source)
        self.context=N.stage_context(self.root,final,docs)
        self.finalization=self.put(str((final/'finalization-manifest.json').relative_to(self.root)),dict(schema=1,
            kind='native-cohort-finalization',initial_context=N.ref(self.root,self.initial.descriptor_path),
            initial_manifest=N.ref(self.root,self.candidate_manifest),context=N.ref(self.root,self.context.descriptor_path),
            runtime_report=N.ref(self.root,self.report),runtime_metadata=N.ref(self.root,self.metadata),
            qualification_execution=N.ref(self.root,self.witness_path)))

    def chain(self):
        return N.context_chain(self.root,self.context,self.report,self.metadata,self.witness_path)

    def change_final(self,role,value):
        path=self.context.path(role);path.write_bytes(N.encoded(value))
        descriptor=json.loads(self.context.descriptor_path.read_text())
        descriptor['inputs'][N.LOCKS[role]]=N.ref(self.root,path)
        self.context.descriptor_path.write_bytes(N.encoded(descriptor))
        self.context=N.INPUTS['load_inputs'](self.root,self.context.descriptor_path)
        document=json.loads(self.finalization.read_text());document['context']=N.ref(self.root,self.context.descriptor_path)
        self.finalization.write_bytes(N.encoded(document))

    def test_two_phase_source_transition_preserves_actual_initial_invocation_without_a_hash_cycle(self):
        self.fixture();initial,manifest,finalization=self.chain()
        self.assertFalse(initial.read_json('source')['complete']);self.assertTrue(self.context.read_json('source')['complete'])
        self.assertNotEqual(initial.sha256('source'),self.context.sha256('source'))
        self.assertEqual(N.runtime_hashes(initial),N.runtime_hashes(self.context))
        self.assertEqual(json.loads(self.metadata.read_text())['locks_sha256'],N.runtime_hashes(initial))
        self.assertNotIn('input_context',json.loads(self.metadata.read_text()))
        self.assertEqual(self.context.read_json('source')['qualified_date_utc'],'2026-12-01')
        self.assertNotIn('qualified_date_local',self.context.read_json('source'))

    def test_coherently_rehashed_unrelated_final_source_change_is_rejected(self):
        self.fixture();source=self.context.read_json('source');source['launcher']['commit']='unrelated-source'
        self.change_final('source',source)
        with self.assertRaisesRegex(ValueError,'exact actual-runtime transition'):self.chain()

    def test_finalization_cannot_change_runtime_or_build_subjects(self):
        for role in ('apt','apps','native_compat','build'):
            with self.subTest(role=role):
                self.setUp();self.fixture();value=self.context.read_json(role);value['unrelated']=True
                self.change_final(role,value)
                with self.assertRaisesRegex(ValueError,'changed candidate build/runtime'):self.chain()

    def test_final_source_descriptor_cannot_be_substituted_for_the_actual_initial_qualifier_invocation(self):
        self.fixture();witness=json.loads(self.witness_path.read_text())
        witness['candidate_input_context']=dict(descriptor=self.context.descriptor_reference,inputs=self.context.references())
        self.witness_path.write_bytes(N.encoded(witness))
        finalization=json.loads(self.finalization.read_text());finalization['qualification_execution']=N.ref(self.root,self.witness_path)
        self.finalization.write_bytes(N.encoded(finalization))
        with self.assertRaisesRegex(ValueError,'different initial candidate'):self.chain()


class SelectionTransactionTests(Files):
    """Evidence assessment is isolated; these tests exercise real file commits."""
    def fixture(self):
        old_proof=self.put('research/old.json',{'scope':'old'})
        old_apps={'packages':[{'Package':'session','Version':'old'}]}
        old_build={'schema_version':1,'source_date_epoch':123,'packages':{'session':'old'},'pins':{'unchanged':True},
            'pipeline_qualification':{k:v for k,v in N.ref(self.root,old_proof).items() if k!='bytes'}}
        old={'build':old_build,'source':{'source':'old'},'apt':{'os':'unchanged'},'apps':old_apps,'native_compat':{'native':'old'}}
        for role,value in old.items():self.put('locks/'+N.LOCKS[role],value)
        self.original={name:(self.root/'locks'/name).read_bytes() for name in N.SUBJECTS}
        self.expected=N.lock_hashes(self.root)
        apps={'packages':[{'Package':'session','Version':'new'}]}
        current={'build':N.candidate_build(old_build,apps),'source':{'source':'new'},'apt':old['apt'],
                 'apps':apps,'native_compat':{'native':'new'}}
        directory=self.root/'artifacts/candidate';directory.mkdir(parents=True)
        self.context=N.stage_context(self.root,directory,{N.LOCKS[k]:N.encoded(v) for k,v in current.items()})
        self.facts={'previous_locks_sha256':self.expected,'candidate_context':N.ref(self.root,self.context.descriptor_path),
                    'evidence_fresh':True}
        proof=dict(schema=1,profile='tyrell-zero',scope='pre-image-pipeline',status='passed',refresh_kind=N.REFRESH,
            tests=N.TESTS,fresh_native_build=True,fresh_runtime_activation=True,fresh_source_stage_replay=False,
            full_image_built=False,exported_image_qualified=False,hardware_qualified=False,battery_qualified=False,
            device_access=False,sd_card_access=False,**self.facts)
        for key in ('runtime_verification','runtime_metadata','runtime_input_archive','qualification_execution',
                    'activation_receipt','host_tests','runner_prepare','runner_failure_fixture','bsp_replay'):
            proof[key]=N.ref(self.root,self.put('evidence/'+key+'.json',{'evidence':key}))
        self.proof=self.put('research/new.json',proof)
        proposal=N.build_proposal(old_build,apps,N.ref(self.root,self.proof))
        self.proposal=self.put('artifacts/build-proposal.json',proposal)
        self.expected_path=self.put('artifacts/expected.json',self.expected)
        self.args=SimpleNamespace(build_lock_proposal=self.proposal,expected_locks=self.expected_path,
                                  previous_locks_output=self.root/'artifacts/previous')
        return self.args

    def selected(self,gate=None,assess=None):
        def profile(path):
            self.assertEqual(path,str(self.root/'image/profiles.py'))
            return {'inspect_profile':gate or (lambda root: {'build_ready':True})}
        with patch.object(N,'assess',side_effect=assess or (lambda *args:self.facts)), \
             patch.object(N.runpy,'run_path',side_effect=profile):
            return N.select(self.args,self.root)

    def test_success_backs_up_all_five_and_publishes_build_last_without_replacing_apt(self):
        self.fixture();order=[];atomic=N.C['atomic_bytes'];apt=self.root/'locks'/N.LOCKS['apt'];inode=apt.stat().st_ino
        def record(path,data,**kwargs):order.append(path.name);return atomic(path,data,**kwargs)
        with patch.dict(N.C,{'atomic_bytes':record}):result=self.selected()
        self.assertEqual(result['status'],'selected')
        self.assertEqual(order,[N.LOCKS[k] for k in ('apps','native_compat','source','build')])
        self.assertEqual(apt.stat().st_ino,inode)
        for name,data in self.original.items():self.assertEqual((self.args.previous_locks_output/name).read_bytes(),data)
        for role in ('source','apt','apps','native_compat'):
            self.assertEqual((self.root/'locks'/N.LOCKS[role]).read_bytes(),self.context.read_bytes(role))
        self.assertEqual((self.root/N.C['BUILD']).read_bytes(),self.proposal.read_bytes())

    def test_expected_lock_check_includes_every_subject_before_any_publication(self):
        for role in N.LOCKS:
            with self.subTest(role=role):
                self.setUp();self.fixture();target=self.root/'locks'/N.LOCKS[role];target.write_bytes(b'other writer\n')
                with self.assertRaisesRegex(ValueError,'cohort changed'):self.selected()
                self.assertEqual(target.read_bytes(),b'other writer\n');self.assertFalse(self.args.previous_locks_output.exists())

    def test_incomplete_expected_map_and_wrong_native_mode_are_rejected(self):
        self.fixture();self.expected_path.write_bytes(N.encoded({N.LOCKS['build']:self.expected[N.LOCKS['build']]}))
        with self.assertRaisesRegex(ValueError,'all five'):self.selected()
        self.expected_path.write_bytes(N.encoded(self.expected));proof=json.loads(self.proof.read_text());proof['fresh_native_build']=False
        self.proof.write_bytes(N.encoded(proof));proposal=json.loads(self.proposal.read_text());proposal['pipeline_qualification']['sha256']=N.sha(self.proof)
        self.proposal.write_bytes(N.encoded(proposal))
        with self.assertRaisesRegex(ValueError,'Incomplete native'):self.selected()

    def test_failed_gate_restores_exact_owned_locks(self):
        self.fixture()
        with self.assertRaisesRegex(ValueError,'Authoritative'):
            self.selected(gate=lambda root:{'build_ready':False,'blockers':['fixture failure']})
        self.assertEqual(N.lock_hashes(self.root),self.expected)

    def test_held_backup_bytes_must_match_the_expected_old_cohort(self):
        self.fixture();target=self.root/'locks'/N.LOCKS['apps'];original=Path.read_bytes
        def transient(path):
            return b'{"transient_unapproved_snapshot":true}\n' if path==target else original(path)
        with patch.object(Path,'read_bytes',transient),self.assertRaisesRegex(ValueError,'Retained selection snapshot'):
            self.selected()
        self.assertFalse(self.args.previous_locks_output.exists());self.assertEqual(N.lock_hashes(self.root),self.expected)

    def test_mid_commit_external_change_is_preserved_and_other_owned_bytes_rolled_back(self):
        self.fixture();atomic=N.C['atomic_bytes'];source=self.root/'locks'/N.LOCKS['source']
        def modify(path,data,**kwargs):
            result=atomic(path,data,**kwargs)
            if path.name==N.LOCKS['apps']:source.write_bytes(b'external source\n')
            return result
        with patch.dict(N.C,{'atomic_bytes':modify}),self.assertRaisesRegex(ValueError,'cohort changed'):self.selected()
        self.assertEqual(source.read_bytes(),b'external source\n')
        for role in ('build','apps','native_compat','apt'):
            self.assertEqual((self.root/'locks'/N.LOCKS[role]).read_bytes(),self.original[N.LOCKS[role]])

    def test_gate_failure_cannot_overwrite_an_external_post_commit_change(self):
        self.fixture();target=self.root/'locks'/N.LOCKS['apps']
        def fail(root):target.write_bytes(b'external selected apps\n');return {'build_ready':False}
        with self.assertRaisesRegex(ValueError,'Authoritative'):self.selected(gate=fail)
        self.assertEqual(target.read_bytes(),b'external selected apps\n')
        for role in ('build','source','native_compat','apt'):
            self.assertEqual((self.root/'locks'/N.LOCKS[role]).read_bytes(),self.original[N.LOCKS[role]])

    def test_missing_or_nonregular_external_target_does_not_abort_other_owned_rollbacks(self):
        for role,mode in (('build','missing'),('source','missing'),('build','symlink'),('source','directory')):
            with self.subTest(role=role,mode=mode):
                self.setUp();self.fixture();target=self.root/'locks'/N.LOCKS[role]
                outside=self.put('external.txt',b'keep external state\n')
                def fail(root):
                    target.unlink()
                    if mode=='symlink':target.symlink_to(outside)
                    elif mode=='directory':target.mkdir()
                    return {'build_ready':False}
                with self.assertRaisesRegex(ValueError,'Authoritative'):self.selected(gate=fail)
                self.assertFalse(target.is_file() and not target.is_symlink())
                self.assertEqual(outside.read_bytes(),b'keep external state\n')
                for other in N.LOCKS:
                    if other!=role:self.assertEqual((self.root/'locks'/N.LOCKS[other]).read_bytes(),self.original[N.LOCKS[other]])

    def test_semantic_reassessment_rejects_coherently_rehashed_changed_proof(self):
        self.fixture();proof=json.loads(self.proof.read_text());proof['evidence_fresh']=False;self.proof.write_bytes(N.encoded(proof))
        proposal=json.loads(self.proposal.read_text());proposal['pipeline_qualification']['sha256']=N.sha(self.proof)
        self.proposal.write_bytes(N.encoded(proposal))
        with self.assertRaisesRegex(ValueError,'actual current evidence'):self.selected()
        self.assertEqual(N.lock_hashes(self.root),self.expected)

    def test_proposal_cannot_change_unrelated_build_policy(self):
        self.fixture();proposal=json.loads(self.proposal.read_text());proposal['source_date_epoch']=999
        self.proposal.write_bytes(N.encoded(proposal))
        with self.assertRaisesRegex(ValueError,'unrelated BUILD'):self.selected()
        self.assertFalse(self.args.previous_locks_output.exists())


class CandidateReportBranchesTests(unittest.TestCase):
    """Candidate reports exercise the real archive, receipt and helper checks."""
    setUp,put,read,ref,archive,receipt,witness,refresh_host,capture_witness,refresh_capture_record = (
        getattr(FIXTURE,name) for name in ('setUp','put','read','ref','archive','receipt','witness',
            'refresh_host','capture_witness','refresh_capture_record'))

    def fake_run_path(self,path):
        if path.endswith('/image/zero_inputs.py'):return N.INPUTS
        if path.endswith('/builder/zero-lock.py'):
            return dict(qualification_files=lambda profile:self.qnames,canonical_metadata=lambda context=None:self.canonical)
        return FIXTURE.fake_run_path(self,path)

    def fixture(self):
        args=FIXTURE.fixture(self)
        directory=self.root/'candidate';directory.mkdir()
        self.context=N.stage_context(self.root,directory,{name:(self.root/'locks'/name).read_bytes() for name in N.SUBJECTS})
        self.metadata['pre_image_candidate']=True;self.canonical['pre_image_candidate']=True
        self.put(str(args.runtime_metadata.relative_to(self.root)),self.metadata)
        self.archive(args);self.receipt(args)
        self.witness(args,candidate_input_context=dict(descriptor=self.context.descriptor_reference,inputs=self.context.references()),
                     candidate_inputs_unchanged=True)
        prep=self.read(str(args.prepare_report.relative_to(self.root)))
        prep.update(pre_image_candidate=True,candidate_inputs_unchanged=True,candidate_input_context=dict(
            descriptor=self.context.descriptor_reference,inputs=self.context.references()))
        self.put(str(args.prepare_report.relative_to(self.root)),prep)
        self.captured.update(pre_image_candidate=True,input_context=self.context.descriptor_reference)
        self.refresh_execution_archive(args)
        return args

    def refresh_execution_archive(self,args,changed_task=None):
        self.refresh_host(args)
        parent=args.host_report.parent.parent
        manifest=self.read(str((parent/'source-manifest.json').relative_to(self.root)))
        manifest['candidate_input_context']=dict(descriptor=self.context.descriptor_reference,inputs=self.context.references())
        self.put(str((parent/'source-manifest.json').relative_to(self.root)),manifest)
        launcher=runpy.run_path(str(ROOT/'builder/zero-tooling-tests.py'))
        tasks={'task/suite-runner.py':launcher['SUITE_RUNNER'].encode(),'task/guest-runner.py':launcher['GUEST_RUNNER'].encode(),
               'task/bsp.tar.gz':b'fixture BSP archive','task/candidate-input-context.json':self.context.descriptor_path.read_bytes()}
        tasks.update({'task/candidate-locks/'+name:(self.root/item['path']).read_bytes()
                      for name,item in self.context.references().items()})
        if changed_task is not None:tasks[changed_task]=b'changed executed candidate subject\n'
        with tarfile.open(parent/'source.tar.gz','w:gz') as archive:
            for name in sorted(manifest['files']):archive.add(self.root/name,arcname='source/'+name)
            archive.add(parent/'source-manifest.json',arcname='task/source-manifest.json')
            for name,data in tasks.items():
                info=tarfile.TarInfo(name);info.size=len(data);archive.addfile(info,io.BytesIO(data))
        host=self.read(str(args.host_report.relative_to(self.root)))
        host.update(source_manifest_sha256=N.sha(parent/'source-manifest.json'),source_archive_sha256=N.sha(parent/'source.tar.gz'))
        self.put(str(args.host_report.relative_to(self.root)),host)

    def check_runtime(self,args,context=True):
        prep=self.read(str(args.prepare_report.relative_to(self.root)))
        with patch.object(N.ACT['runpy'],'run_path',side_effect=self.fake_run_path):
            return N.ACT['fresh_runtime'](self.root,args.runtime_report,args.runtime_metadata,args.runtime_input_archive,
                args.qualification_execution,args.activation_receipt,{'path':str(self.capture.relative_to(self.root)),
                'guest_root':'/var/tmp/tyrell-zero-lock-'+self.capture.name+'/rootfs'},self.profile,self.apps,self.compat,prep,
                **({'candidate_context':self.context} if context else {}))

    def envelope(self,args,context=True):
        host=self.read(str(args.host_report.relative_to(self.root)))
        return N.C['execution_envelope'](self.root,args.host_report,host,self.profile,args.smoke_report,args.bsp_report,
            **({'candidate_context':self.context} if context else {}))

    def test_candidate_runtime_binds_sealed_actual_members_and_preserves_source_build_as_history(self):
        args=self.fixture();metadata,count,verification=self.check_runtime(args)
        self.assertEqual(count,1);self.assertTrue(metadata['pre_image_candidate'])
        self.assertEqual(set(verification),{'qualifier_inputs_before','qualifier_inputs_after'})

    def test_retained_activation_mode_cannot_accept_the_candidate_witness(self):
        args=self.fixture()
        with self.assertRaisesRegex(ValueError,'Retained activation mode'):self.check_runtime(args,False)

    def test_candidate_runtime_rejects_changed_or_incomplete_context_history(self):
        args=self.fixture();self.witness(args,candidate_input_context=dict(descriptor=self.context.descriptor_reference,
            inputs=self.context.references()),candidate_inputs_unchanged=False)
        with self.assertRaisesRegex(ValueError,'did not remain unchanged'):self.check_runtime(args)

    def test_candidate_test_archive_is_bound_to_all_selected_subject_bytes(self):
        args=self.fixture();record=self.envelope(args)
        self.assertIn('source_archive',record)
        self.refresh_execution_archive(args,'task/candidate-locks/tyrell-zero-native-compat.json')
        with self.assertRaisesRegex(ValueError,'Executed archive bytes differ'):self.envelope(args)

    def test_retained_tooling_mode_cannot_accept_candidate_tasks(self):
        args=self.fixture()
        with self.assertRaisesRegex(ValueError,'Retained tooling mode'):self.envelope(args,False)

    def test_candidate_prepare_requires_selected_subject_and_descriptor_bindings(self):
        args=self.fixture();files=self.read(str(args.host_report.relative_to(self.root)))['files_sha256']
        pipeline={'verify_bundle':lambda bundle:self.captured}
        record=N.C['prepare_report'](self.root,args.prepare_report,self.profile,files,pipeline,candidate_context=self.context)
        self.assertTrue(record['candidate_inputs_unchanged'])
        self.captured['input_context']=dict(self.context.descriptor_reference,sha256='f'*64)
        with self.assertRaisesRegex(ValueError,'Prepared candidate context'):
            N.C['prepare_report'](self.root,args.prepare_report,self.profile,files,pipeline,candidate_context=self.context)

    def test_candidate_bsp_uses_the_candidate_compatibility_identity(self):
        args=self.fixture();path=self.context.path('native_compat')
        changed=self.read(str(path.relative_to(self.root)));changed['new_native_package_only']=True
        path.write_bytes(N.encoded(changed));descriptor=self.read(str(self.context.descriptor_path.relative_to(self.root)))
        descriptor['inputs'][N.LOCKS['native_compat']]=N.ref(self.root,path)
        self.context.descriptor_path.write_bytes(N.encoded(descriptor))
        self.context=N.INPUTS['load_inputs'](self.root,self.context.descriptor_path)
        bsp=self.read(str(args.bsp_report.relative_to(self.root)));bsp['native_compat_sha256']=self.context.sha256('native_compat')
        self.put(str(args.bsp_report.relative_to(self.root)),bsp)
        values=N.C['native_reports'](self.root,args.smoke_report,args.bsp_report,self.profile,changed,candidate_context=self.context)
        self.assertEqual(values,(1,1,1))
        with self.assertRaisesRegex(ValueError,'BSP replay input identity'):
            N.C['native_reports'](self.root,args.smoke_report,args.bsp_report,self.profile,changed)


if __name__ == '__main__':unittest.main()
