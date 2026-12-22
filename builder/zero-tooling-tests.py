#!/usr/bin/env python3
"""Exercise current Zero tooling in an already-running Linux ARM64 builder.

This snapshots source, runs the six baseline Python suites and actual runner
failure/interruption fixtures, and optionally runs the two disposable BSP
replays. It does not start the VM, install packages, build an image, qualify
hardware or select a qualification proof. Existing reports are preserved.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import runpy
import subprocess
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
SUITES = ('image/tests', 'builder/tests', 'packages/tyrell-zero-session/tests',
          'packages/tyrell-zero-session/wizard/tests', 'packages/tyrell-zero-store/tests',
          'packages/tyrell-zero-power-policy/tests')
PREFIXES = ('image/', 'builder/', 'packages/tyrell-zero-session/',
            'packages/tyrell-zero-store/', 'packages/tyrell-zero-power-policy/')

SUITE_RUNNER = r'''import json,pathlib,sys,time,unittest
source,start,output=sys.argv[1:]
sys.path.insert(0,str(pathlib.Path(source)/start))
begin=time.monotonic()
suite=unittest.TestLoader().discover(str(pathlib.Path(source)/start))
result=unittest.TextTestRunner(verbosity=2).run(suite)
exit_code=0 if result.wasSuccessful() and result.testsRun>0 and not result.skipped else 1
record=dict(suite=start,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
            skipped=len(result.skipped),skip_reasons=[str(reason) for _,reason in result.skipped],
            duration_seconds=round(time.monotonic()-begin,3),exit_code=exit_code)
pathlib.Path(output).write_text(json.dumps(record,indent=2,sort_keys=True)+'\n')
sys.exit(exit_code)
'''

GUEST_RUNNER = r'''import hashlib,json,os,pathlib,platform,subprocess,sys,time
base=pathlib.Path(sys.argv[1]);source=base/'source';output=base/'results';output.mkdir(mode=0o700)
def require(value,message):
 if not value:raise RuntimeError(message)
require(os.geteuid()==0 and platform.system()=='Linux' and platform.machine() in ('aarch64','arm64'),'root Linux ARM64 builder required')
require(subprocess.check_output(['dpkg','--print-architecture'],text=True).strip()=='arm64','native arm64 packages required')
def sha(path):
 with pathlib.Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
manifest=json.loads((base/'task/source-manifest.json').read_text())
expected_suites=['image/tests','builder/tests','packages/tyrell-zero-session/tests',
 'packages/tyrell-zero-session/wizard/tests','packages/tyrell-zero-store/tests','packages/tyrell-zero-power-policy/tests']
require(manifest['suites']==expected_suites,'baseline tooling requires the exact six Linux suites')
for name,identity in manifest['files'].items():
 path=source/name;info=path.lstat()
 require(path.is_file() and not path.is_symlink() and info.st_uid==0 and not info.st_mode&0o022,'unsafe staged source: '+name)
 require(sha(path)==identity,'source changed before tests: '+name)
candidate=manifest.get('candidate_input_context')
if candidate is not None:
 require(isinstance(candidate,dict) and set(candidate)=={'descriptor','inputs'},'invalid candidate test context')
 expected={'tyrell-zero-build-inputs.json','tyrell-zero-session-source.json','tyrell-zero-apt.json','tyrell-zero-apps.json','tyrell-zero-native-compat.json'}
 require(set(candidate['inputs'])==expected,'incomplete candidate test subject set')
 for name,item in {'candidate-input-context.json':candidate['descriptor'],**{'candidate-locks/'+name:item for name,item in candidate['inputs'].items()}}.items():
  path=base/'task'/name;info=path.lstat()
  require(path.is_file() and not path.is_symlink() and info.st_uid==0 and not info.st_mode&0o022,'unsafe candidate test subject')
  require(info.st_size==item['bytes'] and sha(path)==item['sha256'],'candidate test subject bytes changed')
before=sha('/var/lib/dpkg/status');suites=[];smoke_rc=None;bsp_rc=None
env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',LC_ALL='C.UTF-8')
if not manifest['bsp_only']:
 for start in manifest['suites']:
  label=start.replace('/','-');log=output/(label+'.log');report=output/(label+'.json')
  command=[sys.executable,str(base/'task/suite-runner.py'),str(source),start,str(report)]
  with log.open('w') as stream:execution=subprocess.run(command,cwd=source,env=env,stdout=stream,stderr=subprocess.STDOUT)
  record=json.loads(report.read_text()) if report.is_file() else dict(suite=start,tests=0,failures=0,errors=1,skipped=0,exit_code=execution.returncode)
  record['exit_code']=execution.returncode;record['log']={'filename':log.name,'sha256':sha(log)}
  suites.append(record)
 with (output/'runner-failure.log').open('w') as stream:
  smoke_rc=subprocess.run([sys.executable,str(source/'builder/zero-pipeline-smoke.py'),
    '--source-root',str(source),'--output',str(output/'smoke-report.json')],cwd=source,env=env,
    stdout=stream,stderr=subprocess.STDOUT).returncode
if manifest.get('bsp_retained_root'):
 with (output/'bsp-replay.log').open('w') as stream:
  bsp_rc=subprocess.run([sys.executable,str(source/'builder/zero-bsp-check.py'),
    '--retained-root',manifest['bsp_retained_root'],'--archive',str(base/'task/bsp.tar.gz'),
    '--native-compat',str(base/'task/candidate-locks/tyrell-zero-native-compat.json' if candidate is not None else source/'locks/tyrell-zero-native-compat.json'),
    '--output',str(output/'bsp-replay.json')],cwd=source,env=env,
    stdout=stream,stderr=subprocess.STDOUT).returncode
after=sha('/var/lib/dpkg/status')
suites_complete=(len(suites)==len(expected_suites) and [row['suite'] for row in suites]==expected_suites
 and all(row['exit_code']==0 and row['tests']>0 and row['failures']==0 and row['errors']==0 and row['skipped']==0 for row in suites))
status='passed' if before==after and (manifest['bsp_only'] or suites_complete) and smoke_rc in (None,0) and bsp_rc in (None,0) else 'failed'
summary=dict(schema=1,scope='baseline-tooling-refresh-execution',status=status,guest_root=str(base),
             smoke_exit_code=smoke_rc,bsp_exit_code=bsp_rc,
             qualification_ready=before==after and suites_complete and smoke_rc==0 and bsp_rc==0,
             live_builder_dpkg_before=before,live_builder_dpkg_after=after,
             live_builder_dpkg_unchanged=before==after,full_image_build=False,physical_hardware_qualified=False)
for label in ('runner-failure','bsp-replay'):
 path=output/(label+'.log')
 if path.is_file():summary[label.replace('-','_')+'_log']={'filename':path.name,'sha256':sha(path)}
(output/'run-summary.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n')
if not manifest['bsp_only']:
 host=dict(schema=1,scope='pre-image-host-suites',status='passed' if before==after and suites_complete else 'failed',
   files_sha256=manifest['files_sha256'],suites=suites,total_tests=sum(row['tests'] for row in suites),
   total_skipped=sum(row['skipped'] for row in suites),source_commit=manifest['source_commit'],
   source_dirty=manifest['source_dirty'],platform=platform.platform(),python=sys.version,
   live_builder_dpkg_before=before,live_builder_dpkg_after=after,live_builder_dpkg_unchanged=before==after,
   launcher_sha256=manifest['launcher_sha256'],
   source_manifest_sha256=sha(base/'task/source-manifest.json'),
   source_archive_sha256=sha(base/'source.tar.gz'),
   guest_run_summary_sha256=sha(output/'run-summary.json'),
   full_image_build=False,physical_hardware_qualified=False)
 (output/'host-tests.json').write_text(json.dumps(host,sort_keys=True,indent=2)+'\n')
print(json.dumps(summary,sort_keys=True));sys.exit(0 if status=='passed' else 1)
'''

INSTALLER = r'''import hashlib,os,pathlib,re,shutil,stat,sys,tarfile
transfer,destination,expected=sys.argv[1:];root=pathlib.Path(destination)
def require(value,message):
 if not value:raise RuntimeError(message)
require(re.fullmatch(r'/var/tmp/tyrell-zero-tooling-tests-[0-9TZ-]+[a-f0-9]{8}',destination),'invalid fresh guest namespace')
require(not os.path.lexists(root),'preserving existing guest job');os.umask(0o077);root.mkdir(mode=0o700)
archive=root/'source.tar.gz'
fd=os.open(transfer,os.O_RDONLY|os.O_NOFOLLOW)
with os.fdopen(fd,'rb') as src,archive.open('xb') as out:shutil.copyfileobj(src,out)
with archive.open('rb') as stream:require(hashlib.file_digest(stream,'sha256').hexdigest()==expected,'transferred source archive changed')
with tarfile.open(archive) as package:
 names=set()
 for member in package.getmembers():
  path=pathlib.PurePosixPath(member.name)
  require(member.isfile() and not member.islnk() and not path.is_absolute() and '..' not in path.parts,'unsafe source archive member')
  require(str(path)==member.name and member.name not in names,'duplicate or noncanonical source member');names.add(member.name)
 package.extractall(root,filter='data')
os.unlink(transfer)
'''


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream, 'sha256').hexdigest()


def add_bytes(archive, name, data, mode=0o644):
    member = tarfile.TarInfo(name);member.size = len(data);member.mode = mode
    member.uid = member.gid = 0;member.mtime = 1794528000
    archive.addfile(member, io.BytesIO(data))


def source_files(root=ROOT):
    """Select Git-visible source; private and ignored build data never travel."""
    raw = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', '-z'])
    names = sorted(set(os.fsdecode(name) for name in raw.split(b'\0') if name))
    files = {}
    for name in names:
        if name == '.env.example':continue
        relative = PurePosixPath(name);path = root / name
        if relative.is_absolute() or '..' in relative.parts or any(part.startswith('.env') for part in relative.parts):
            raise ValueError('Unsafe source path: ' + name)
        if path.is_symlink():raise ValueError('Nonregular source input: ' + name)
        if not path.exists():continue
        if not path.is_file():raise ValueError('Nonregular source input: ' + name)
        if relative.parts[0] in {'build', 'artifacts', 'device-results', '.git', '.agents', '.codex', '.aws'}:
            raise ValueError('Unexpected private/artifact path in source selection: ' + name)
        files[name] = sha(path)
    return files


def candidate_task_files(inputs):
    """Keep candidate subjects separate from the canonical source snapshot."""
    inputs.verify()
    result = {'task/candidate-input-context.json': inputs.descriptor_path.read_bytes()}
    for name, item in inputs.references().items():
        path = inputs.root / item['path']
        data = path.read_bytes()
        if len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']:
            raise ValueError('Candidate test subject changed during staging')
        result['task/candidate-locks/' + name] = data
    inputs.verify()
    return result


def extract_reports(archive_path, output):
    """Accept only a bounded, fresh results tree from the root-owned job."""
    with tarfile.open(archive_path) as package:
        names = set();total = 0
        for member in package.getmembers():
            path = PurePosixPath(member.name)
            name = str(path)
            if (path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'results'
                    or member.name.rstrip('/') != name
                    or name in names or not (member.isfile() or member.isdir())):
                raise ValueError('Unsafe exported report archive')
            names.add(name);total += member.size
            if total > 256 * 1024 * 1024 or len(names) > 10000:
                raise ValueError('Exported reports exceed budget')
            if os.path.lexists(output / path):raise ValueError('Preserving existing exported report')
        package.extractall(output, filter='data')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--stage-only', action='store_true')
    parser.add_argument('--bsp-retained-root')
    parser.add_argument('--bsp-archive', type=Path)
    parser.add_argument('--bsp-only', action='store_true')
    parser.add_argument('--candidate-context', type=Path, help='Bound candidate subjects; source snapshot stays canonical')
    args = parser.parse_args()
    if bool(args.bsp_retained_root) != bool(args.bsp_archive) or args.bsp_only and not args.bsp_archive:
        parser.error('BSP replay requires both --bsp-retained-root and --bsp-archive')
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8]
    output = (args.output or ROOT / 'artifacts/tyrell-zero-tooling-tests' / stamp).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output != output.resolve() or os.path.lexists(output):raise ValueError('Select a new canonical output directory')
    output.mkdir(mode=0o700)
    files = source_files()
    profile_api = runpy.run_path(str(ROOT / 'image/profiles.py'))
    profile = profile_api['load_profile']()
    inputs = (runpy.run_path(str(ROOT / 'image/zero_inputs.py'))['load_inputs'](ROOT, args.candidate_context)
              if args.candidate_context else None)
    candidate_files = candidate_task_files(inputs) if inputs else {}
    if 'bsp_variant' in profile:raise ValueError('Tooling refresh accepts the unchanged baseline BSP only')
    seed = profile['lock_paths']['seed_apt']
    bindings = {name: identity for name, identity in files.items()
                if name.startswith(PREFIXES) or name in {'scripts/builder', seed}}
    if seed not in bindings or 'image/prepare-vendor.py' not in bindings:
        raise ValueError('Required baseline tooling source missing')
    manifest = dict(schema=1,files=files,files_sha256=bindings,suites=SUITES,
                    source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
                    source_dirty=bool(subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain'],text=True)),
                    bsp_retained_root=args.bsp_retained_root,bsp_only=args.bsp_only,
                    launcher_sha256=sha(__file__))
    if inputs:
        manifest['candidate_input_context'] = dict(descriptor=inputs.descriptor_reference, inputs=inputs.references())
    (output / 'source-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    archive = output / 'source.tar.gz'
    with tarfile.open(archive, 'w:gz') as package:
        for name, identity in files.items():
            data = (ROOT / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != identity:raise ValueError('Source changed during staging: ' + name)
            add_bytes(package, 'source/' + name, data, 0o755 if (ROOT / name).stat().st_mode & 0o111 else 0o644)
        add_bytes(package, 'task/source-manifest.json', (output / 'source-manifest.json').read_bytes())
        add_bytes(package, 'task/suite-runner.py', SUITE_RUNNER.encode())
        add_bytes(package, 'task/guest-runner.py', GUEST_RUNNER.encode())
        for name, data in candidate_files.items(): add_bytes(package, name, data)
        if args.bsp_archive:
            if args.bsp_archive.is_symlink() or not args.bsp_archive.is_file():raise ValueError('Regular BSP archive required')
            if sha(args.bsp_archive) != profile['pins']['bsp_archive_sha256']:
                raise ValueError('BSP archive differs from selected baseline pin')
            add_bytes(package, 'task/bsp.tar.gz', args.bsp_archive.read_bytes())
    if inputs: inputs.verify()
    if args.stage_only:
        print(json.dumps(dict(scope='staged-source-only', archive=str(archive),sha256=sha(archive),files=len(files))))
        return
    api = runpy.run_path(str(ROOT / 'scripts/builder'))
    guest_root = '/var/tmp/tyrell-zero-tooling-tests-' + stamp
    transfer = '/var/tmp/tyrell-zero-tooling-transfer-' + stamp + '.tar.gz'
    exported = '/var/tmp/tyrell-zero-tooling-results-' + stamp + '.tar.gz'
    with api['shared_lock']():
        if api['instance_state']()[0] != 'Running':raise RuntimeError('Existing builder must already be running')
        api['assert_guest_idle']()
        api['lima']('copy','--backend=scp',str(archive),api['INSTANCE'] + ':' + transfer)
        api['guest']('sudo','-n','python3','-c',INSTALLER,transfer,guest_root,sha(archive))
        with (output / 'guest-execution.log').open('w') as log:
            try:
                api['guest']('sudo','-n','python3',guest_root+'/task/guest-runner.py',guest_root,
                             stdout=log,stderr=subprocess.STDOUT)
                exit_code = 0
            except subprocess.CalledProcessError as error:exit_code = error.returncode
        api['guest']('sudo','-n','tar','-C',guest_root,'-czf',exported,'results')
        api['guest']('sudo','-n','chmod','0644',exported)
        api['lima']('copy','--backend=scp',api['INSTANCE'] + ':' + exported,str(output / 'results.tar.gz'))
    extract_reports(output / 'results.tar.gz', output)
    result = dict(output=str(output),guest_root=guest_root,exit_code=exit_code,source_archive_sha256=sha(archive))
    (output / 'execution.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, sort_keys=True))
    if exit_code:raise SystemExit(exit_code)


if __name__ == '__main__':main()
