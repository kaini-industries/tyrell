#!/usr/bin/env python3
"""Reproduce Zero runtime locks with retained ARM64 inputs, never a device/image.

Build native integration first with builder/zero-integration.py. This command
copies the retained locked stage2 filesystem, resolves only cached packages,
checks the four exact custom packages, and exports auditable runtime maps. It
never installs into the live builder. Existing repositories/artifacts survive.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import shutil
import stat
import subprocess
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_PRODUCERS = (
    'builder/zero-lock.py', 'builder/zero-lock-guest.py', 'image/apt-lock.py', 'image/zero-lock.py',
    'image/profiles.py', 'image/zero_inputs.py', 'scripts/builder', 'image/build_lock.py', 'image/resources.py', 'builder/lima.yaml')
CAPTURE_INPUT_LIMIT = 256 * 1024 * 1024
CAPTURE_TOTAL_LIMIT = 2 * 1024 * 1024 * 1024
CAPTURE_ACTIONS = ('authenticate-greetd', 'prepare', 'install', 'install-custom', 'snapshot-native')
RUNTIME_LOCKS = ('tyrell-zero-apt.json', 'tyrell-zero-apps.json', 'tyrell-zero-native-compat.json')


GUEST_CAPTURE_INPUTS = r'''import hashlib,json,os,pathlib,re,stat,sys,uuid
job,phase,raw=sys.argv[1:]
def require(ok,message):
 if not ok:raise RuntimeError(message)
require(sys.platform=='linux' and os.geteuid()==0 and os.uname().machine in ('aarch64','arm64'),'native ARM64 guest root required')
require(phase in ('before-actions','after-actions'),'invalid verification phase')
require(len(raw.encode())<=128*1024,'input manifest exceeds budget')
expected=json.loads(raw);require(isinstance(expected,dict) and 1<=len(expected)<=32,'bounded input map required')
root=pathlib.Path(job)
require(root==root.resolve() and re.fullmatch(r'/var/tmp/tyrell-zero-lock-[0-9TZ]+-[a-f0-9]{8}',str(root)),'private capture job differs')
flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
directory=os.open(root,flags);custom=None
try:
 info=os.fstat(directory)
 require(stat.S_ISDIR(info.st_mode) and not info.st_mode&0o077,'capture directory is not private')
 if phase=='before-actions':os.fchown(directory,0,0);os.fchmod(directory,0o700)
 else:require(info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o700,'capture directory is not sealed')
 current=root.lstat();require((info.st_dev,info.st_ino)==(current.st_dev,current.st_ino),'capture directory changed')
 custom=os.open('custom-debs',flags,dir_fd=directory);info=os.fstat(custom)
 require(stat.S_ISDIR(info.st_mode),'custom package directory differs')
 if phase=='before-actions':os.fchown(custom,0,0);os.fchmod(custom,0o700)
 else:require(info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o700,'custom package directory is not sealed')
 if phase=='before-actions':
  top={name for name in expected if '/' not in name}|{'custom-debs'}
  packages={name.split('/',1)[1] for name in expected if name.startswith('custom-debs/')}
  require(set(os.listdir(directory))==top,'unexpected top-level capture input')
  require(set(os.listdir(custom))==packages,'unexpected custom package input')
 result={};total=0
 for name,item in sorted(expected.items()):
  path=pathlib.PurePosixPath(name)
  require(isinstance(name,str) and str(path)==name and not path.is_absolute() and '..' not in path.parts and '\\' not in name,'unsafe transferred input name')
  require(len(path.parts)==1 or len(path.parts)==2 and path.parts[0]=='custom-debs','unexpected transferred input path')
  require(isinstance(item,dict) and type(item.get('bytes')) is int and 0<item['bytes']<=256*1024*1024 and re.fullmatch('[0-9a-f]{64}',item.get('sha256','')),'invalid expected input identity')
  parent=custom if len(path.parts)==2 else directory
  source=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
  temporary=None;target=None
  try:
   actual=os.fstat(source)
   require(stat.S_ISREG(actual.st_mode) and actual.st_nlink==1 and actual.st_size==item['bytes'],'transferred input type/size differs: '+name)
   if phase=='before-actions':
    temporary='.capture-input-'+uuid.uuid4().hex
    target=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
    os.fchown(target,0,0)
   else:require(actual.st_uid==0 and actual.st_gid==0 and stat.S_IMODE(actual.st_mode)==0o444,'input is not sealed: '+name)
   digest=hashlib.sha256();remaining=item['bytes']
   while remaining:
    data=os.read(source,min(1024*1024,remaining));require(data,'short transferred input: '+name)
    digest.update(data);remaining-=len(data)
    if target is not None:
     pending=memoryview(data)
     while pending:
      wrote=os.write(target,pending);require(wrote>0,'short sealed input write');pending=pending[wrote:]
   require(not os.read(source,1) and digest.hexdigest()==item['sha256'],'transferred input checksum differs: '+name)
   total+=item['bytes'];require(total<=2*1024*1024*1024,'transferred input total exceeds budget')
   if target is not None:
    os.fchmod(target,0o444);os.fsync(target);os.close(target);target=None
    os.replace(temporary,path.name,src_dir_fd=parent,dst_dir_fd=parent);temporary=None;os.fsync(parent)
   sealed=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
   try:
    actual=os.fstat(sealed)
    require(stat.S_ISREG(actual.st_mode) and actual.st_nlink==1 and actual.st_uid==0 and actual.st_gid==0 and stat.S_IMODE(actual.st_mode)==0o444 and actual.st_size==item['bytes'],'sealed input metadata differs: '+name)
    with os.fdopen(os.dup(sealed),'rb') as stream:identity=hashlib.file_digest(stream,'sha256').hexdigest()
    require(identity==item['sha256'],'sealed input checksum differs: '+name)
    result[name]={'sha256':identity,'bytes':actual.st_size,'uid':actual.st_uid,'gid':actual.st_gid,'mode':stat.S_IMODE(actual.st_mode),'nlink':actual.st_nlink}
   finally:os.close(sealed)
  finally:
   os.close(source)
   if target is not None:os.close(target)
   if temporary is not None:os.unlink(temporary,dir_fd=parent)
 print(json.dumps({'schema':1,'kind':'zero-runtime-capture-input-verification','guest_job':job,'phase':phase,'inputs':result,'platform':{'system':os.uname().sysname,'machine':os.uname().machine}},sort_keys=True))
finally:
 if custom is not None:os.close(custom)
 os.close(directory)
'''


GUEST_QUALIFIER_INPUTS = r'''import hashlib,json,os,pathlib,re,stat,sys,tarfile,uuid
job,phase,raw=sys.argv[1:]
def require(ok,message):
 if not ok:raise RuntimeError(message)
require(sys.platform=='linux' and os.geteuid()==0 and os.uname().machine in ('aarch64','arm64'),'native ARM64 guest root required')
require(phase in ('before-actions','after-actions') and len(raw.encode())<=128*1024,'invalid bounded qualifier verification phase')
selected=json.loads(raw);archive_identity=selected['archive'];expected=selected['members']
require(isinstance(expected,dict) and 1<=len(expected)<=64,'bounded qualifier member map required')
for name,item in {'input.tar':archive_identity,**expected}.items():
 path=pathlib.PurePosixPath(name)
 require(path.parts and str(path)==name and not path.is_absolute() and '..' not in path.parts and '\\' not in name and not any(part.startswith('.env') for part in path.parts),'unsafe qualifier member name')
 require(isinstance(item,dict) and type(item.get('bytes')) is int and 0<=item['bytes']<=128*1024*1024 and re.fullmatch('[0-9a-f]{64}',item.get('sha256','')),'invalid qualifier byte identity')
require('input.tar' not in expected and archive_identity['bytes']>0 and sum(item['bytes'] for item in expected.values())<=128*1024*1024,'qualifier byte budget exceeded')
root=pathlib.Path(job)
require(root==root.resolve() and re.fullmatch(r'/var/tmp/tyrell-zero-root-qualification-[0-9TZ]+-[a-f0-9]{8}',str(root)),'private qualifier job differs')
flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
parent=os.open(root.parent,flags);directory=os.open(root.name,flags,dir_fd=parent);sealed=None

def held_file(directory,name,item,owned=True):
 fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
 try:
  info=os.fstat(fd)
  require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size==item['bytes'],'qualifier input type/size differs: '+name)
  if owned:require(info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o444,'qualifier input is not sealed: '+name)
  return fd
 except BaseException:os.close(fd);raise

def digest_file(fd,item,target=None):
 os.lseek(fd,0,os.SEEK_SET);digest=hashlib.sha256();remaining=item['bytes']
 while remaining:
  data=os.read(fd,min(1024*1024,remaining));require(data,'short qualifier input')
  digest.update(data);remaining-=len(data)
  if target is not None:
   pending=memoryview(data)
   while pending:
    wrote=os.write(target,pending);require(wrote>0,'short qualifier sealed write');pending=pending[wrote:]
 require(not os.read(fd,1) and digest.hexdigest()==item['sha256'],'qualifier input checksum differs')
 return digest.hexdigest()

def open_parent(directory,name,create=False):
 current=os.dup(directory)
 try:
  for part in pathlib.PurePosixPath(name).parts[:-1]:
   if create:
    try:os.mkdir(part,0o700,dir_fd=current)
    except FileExistsError:pass
   following=os.open(part,flags,dir_fd=current);os.close(current);current=following
   info=os.fstat(current)
   require(info.st_uid==0 and info.st_gid==0 and stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode)==0o700,'qualifier member parent is not private')
  return current
 except BaseException:os.close(current);raise

def verify_member(directory,name,item):
 owner=open_parent(directory,name)
 try:
  fd=held_file(owner,pathlib.PurePosixPath(name).name,item)
  try:
   identity=digest_file(fd,item);info=os.fstat(fd)
   return {'sha256':identity,'bytes':info.st_size,'uid':info.st_uid,'gid':info.st_gid,'mode':stat.S_IMODE(info.st_mode),'nlink':info.st_nlink}
  finally:os.close(fd)
 finally:os.close(owner)

try:
 info=os.fstat(directory)
 require(stat.S_ISDIR(info.st_mode) and not info.st_mode&0o077,'qualifier upload directory is not private')
 current=root.lstat();require((info.st_dev,info.st_ino)==(current.st_dev,current.st_ino),'qualifier job directory changed')
 if phase=='before-actions':
  os.fchown(directory,0,0);os.fchmod(directory,0o700)
  require(set(os.listdir(directory))=={'input.tar'},'unexpected qualifier upload input')
  uploaded=held_file(directory,'input.tar',archive_identity,owned=False)
  staging=root.name+'.sealed-'+uuid.uuid4().hex;incoming=root.name+'.upload-'+uuid.uuid4().hex
  os.mkdir(staging,0o700,dir_fd=parent);sealed=os.open(staging,flags,dir_fd=parent)
  os.fchown(sealed,0,0);os.fchmod(sealed,0o700)
  target=os.open('input.tar',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=sealed)
  try:
   os.fchown(target,0,0);digest_file(uploaded,archive_identity,target);os.fchmod(target,0o444);os.fsync(target)
  finally:os.close(target);os.close(uploaded)
  fd=held_file(sealed,'input.tar',archive_identity)
  try:
   with os.fdopen(os.dup(fd),'rb') as stream,tarfile.open(fileobj=stream,mode='r:') as archive:
    seen=set()
    for member in archive:
     require(len(seen)<64 and member.name in expected and member.name not in seen and member.type in (tarfile.REGTYPE,tarfile.AREGTYPE) and member.sparse is None,'unexpected qualifier archive member')
     item=expected[member.name];require(member.size==item['bytes'],'qualifier archive member size differs')
     owner=open_parent(sealed,member.name,create=True)
     try:
      target=os.open(pathlib.PurePosixPath(member.name).name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=owner)
      try:
       os.fchown(target,0,0);digest=hashlib.sha256();remaining=item['bytes']
       with archive.extractfile(member) as source:
        while remaining:
         data=source.read(min(1024*1024,remaining));require(data,'short qualifier archive member')
         digest.update(data);remaining-=len(data);pending=memoryview(data)
         while pending:
          wrote=os.write(target,pending);require(wrote>0,'short qualifier member write');pending=pending[wrote:]
        require(not source.read(1) and digest.hexdigest()==item['sha256'],'qualifier archive member checksum differs')
       os.fchmod(target,0o444);os.fsync(target)
      finally:os.close(target)
     finally:os.close(owner)
     seen.add(member.name)
    require(seen==set(expected),'qualifier archive member inventory differs')
  finally:os.close(fd)
  # The executed job and every input are fresh root-owned inodes. Existing
  # uploader directory/file descriptors continue to name only discarded bytes.
  os.fsync(sealed)
  os.rename(root.name,incoming,src_dir_fd=parent,dst_dir_fd=parent)
  os.rename(staging,root.name,src_dir_fd=parent,dst_dir_fd=parent);os.fsync(parent)
  os.unlink('input.tar',dir_fd=directory);os.close(directory);directory=sealed;sealed=None
  os.rmdir(incoming,dir_fd=parent)
 else:require(info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o700,'qualifier job is not sealed')
 current=root.lstat();info=os.fstat(directory)
 require((info.st_dev,info.st_ino)==(current.st_dev,current.st_ino),'sealed qualifier job directory changed')
 require(info.st_uid==0 and info.st_gid==0 and stat.S_IMODE(info.st_mode)==0o700,'sealed qualifier job is not root private')
 result={name:verify_member(directory,name,item) for name,item in sorted(expected.items())}
 archive_record=verify_member(directory,'input.tar',archive_identity)
 print(json.dumps({'schema':1,'kind':'zero-root-qualification-input-verification','guest_job':job,'phase':phase,'archive':archive_record,'members':result,'platform':{'system':os.uname().sysname,'machine':os.uname().machine}},sort_keys=True))
finally:
 if sealed is not None:os.close(sealed)
 os.close(directory);os.close(parent)
'''


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def record(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('Expected a regular captured input: ' + str(path))
    return dict(input_path=str(path.relative_to(ROOT)), filename=path.name,
                sha256=sha(path), bytes=path.stat().st_size)


def capture_identity(path):
    """Hash held, bounded regular bytes and keep a canonical source name."""
    path = Path(path).absolute()
    if path != path.resolve() or any(part.startswith('.env') for part in path.parts):
        raise ValueError('Canonical non-credential capture input required')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 <= before.st_size <= CAPTURE_INPUT_LIMIT:
            raise ValueError('Bounded regular capture input required: ' + str(path))
        digest = hashlib.sha256()
        remaining = before.st_size
        while remaining:
            data = stream.read(min(1024 * 1024, remaining))
            if not data:
                raise ValueError('Short capture input read: ' + str(path))
            digest.update(data); remaining -= len(data)
        if stream.read(1):
            raise ValueError('Capture input grew while hashing: ' + str(path))
        after = os.fstat(stream.fileno())
        current = path.lstat()
        if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                or (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino)):
            raise ValueError('Capture input changed while hashing: ' + str(path))
    try:
        name = str(path.relative_to(ROOT))
    except ValueError:
        name = str(path)
    return dict(path=name, sha256=digest.hexdigest(), bytes=before.st_size)


def capture_custom_files(args):
    integration = args.integration_artifacts.resolve()
    return [args.status_deb.resolve(), args.power_deb.resolve(),
            integration / 'tyrell-zero-session_0.3.2-1_arm64.deb',
            integration / 'tyrell-zero-store_0.1.1-1_arm64.deb']


def capture_input_manifest(args):
    """Pure host input inventory; it never connects, resolves packages or writes."""
    profile = json.loads((ROOT / 'image/profiles/tyrell-zero.json').read_text())
    integration = args.integration_artifacts.resolve()
    paths = [ROOT / name for name in CAPTURE_PRODUCERS]
    paths += [ROOT / 'image/profiles/tyrell-zero.json', ROOT / 'locks/tyrell-zero-greetd.json']
    # BUILD is a historical selection pointer. Its start/end identity is
    # recorded separately so selecting the resulting proof creates no cycle.
    paths += [ROOT / name for role, name in profile['lock_paths'].items() if role != 'build']
    paths += [ROOT / item['path'] for item in profile['contracts'].values()]
    paths += [ROOT / item['path'] for item in profile.get('vendor_inputs', {}).values()]
    paths += [args.seed_repository.resolve() / 'apt-lock.json', args.greetd_deb.resolve(),
              ROOT / 'dist/tyrell-status/0.1.0/provenance.json', args.power_deb.resolve().parent / 'manifest.json']
    paths += [integration / name for name in ('manifest.json', 'source-manifest.json', 'pre-image-qualification.json',
              'session-build-manifest.json', 'store-build-manifest.json', 'store-lifecycle.json',
              'session-tests.txt', 'store-tests.txt')]
    paths += capture_custom_files(args)
    result = {}
    for path in sorted(set(paths)):
        identity = capture_identity(path)
        if identity['path'] in result:
            raise ValueError('Duplicate capture input identity')
        result[identity['path']] = identity
    if sum(item['bytes'] for item in result.values()) > CAPTURE_TOTAL_LIMIT:
        raise ValueError('Capture input byte budget exceeded')
    return result


def capture_transfer_files(args, profile):
    integration = args.integration_artifacts.resolve()
    result = [(ROOT / 'image/apt-lock.py', 'apt-lock.py'),
              (ROOT / 'builder/zero-lock-guest.py', 'zero-lock-guest.py'),
              (ROOT / profile['lock_paths']['seed_apt'], 'seed-lock.json'),
              (ROOT / 'locks/tyrell-zero-greetd.json', 'greetd-lock.json'),
              (ROOT / 'image/profiles/tyrell-zero.json', 'profile.json'),
              (args.greetd_deb.resolve(), 'greetd.deb'),
              (integration / 'pre-image-qualification.json', 'pre-image-qualification.json')]
    for source in capture_custom_files(args):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]*', source.name):
            raise ValueError('Unsafe custom package transfer filename')
        result.append((source, 'custom-debs/' + source.name))
    if len({destination for _, destination in result}) != len(result):
        raise ValueError('Capture input transfer names collide')
    return result


def write_capture_record(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2, sort_keys=True); stream.write('\n')
        stream.flush(); os.fsync(stream.fileno())


def capture_guest_inputs(api, job, expected, output, phase):
    response = api['guest']('sudo', '-n', 'python3', '-I', '-c', GUEST_CAPTURE_INPUTS, job, phase,
                            json.dumps(expected, sort_keys=True), stdout=subprocess.PIPE, text=True)
    if len(response.stdout.encode()) > 128 * 1024:
        raise ValueError('Guest input verification exceeds output budget')
    value = json.loads(response.stdout)
    if (value.get('schema') != 1 or type(value.get('schema')) is not int
            or value.get('kind') != 'zero-runtime-capture-input-verification'
            or value.get('guest_job') != job or value.get('phase') != phase
            or value.get('platform', {}).get('system') != 'Linux'
            or value.get('platform', {}).get('machine') not in {'aarch64', 'arm64'}
            or not isinstance(value.get('inputs'), dict) or set(value['inputs']) != set(expected)):
        raise ValueError('Guest input verification identity differs')
    for name, item in expected.items():
        selected = dict(sha256=item['sha256'], bytes=item['bytes'], uid=0, gid=0, mode=0o444, nlink=1)
        if json.dumps(value['inputs'][name], sort_keys=True) != json.dumps(selected, sort_keys=True):
            raise ValueError('Guest transferred input differs: ' + name)
    path = output / ('guest-inputs-before.json' if phase == 'before-actions' else 'guest-inputs-after.json')
    write_capture_record(path, value)
    return value, capture_identity(path)


def export(api, guest_job, output, names):
    blob = api['guest']('sudo', '-n', 'tar', '-C', guest_job, '-cf', '-', *names,
                        stdout=subprocess.PIPE).stdout
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        for member in archive:
            if (Path(member.name).is_absolute() or '..' in Path(member.name).parts
                    or not member.isfile()):
                raise ValueError('Unexpected qualification export member')
        archive.extractall(output, filter='data')


def verify_custom_inputs(integration, status_deb, power_deb):
    """Authenticate all selected custom bytes before any privileged mutation."""
    native = json.loads((integration / 'manifest.json').read_text())
    if (native.get('milestone') != 'native-wizard-store-integration'
            or native.get('status') != 'passed' or native.get('architecture') != 'arm64'):
        raise ValueError('Passed native integration artifacts required')
    status = json.loads((ROOT / 'dist/tyrell-status/0.1.0/provenance.json').read_text())
    power = json.loads((power_deb.parent / 'manifest.json').read_text())
    selected = [(status_deb, 'tyrell-status', status['debian_version'], status['package_sha256']),
                (power_deb, 'tyrell-zero-power-policy', power['version'], power['package_sha256'])]
    for package, version in [('tyrell-zero-session', '0.3.2-1'), ('tyrell-zero-store', '0.1.1-1')]:
        path = integration / (package + '_' + version + '_arm64.deb')
        selected.append((path, package, version, native['packages'].get(path.name)))
    if power.get('package') != 'tyrell-zero-power-policy' or power.get('architecture') != 'arm64':
        raise ValueError('Power package build manifest identity differs')
    for path, package, version, expected in selected:
        record(path)
        if sha(path) != expected:
            raise ValueError('Custom package differs from retained provenance: ' + package)
        fields = subprocess.check_output(['dpkg-deb', '--field', str(path), 'Package', 'Version', 'Architecture'], text=True)
        actual = dict(line.split(': ', 1) for line in fields.splitlines())
        if actual != dict(Package=package, Version=version, Architecture='arm64'):
            raise ValueError('Custom package control identity differs: ' + package)
        control = subprocess.check_output(['dpkg-deb', '--ctrl-tarfile', str(path)])
        with tarfile.open(fileobj=io.BytesIO(control)) as archive:
            if any(Path(item.name).name in {'preinst', 'postinst', 'prerm', 'postrm', 'triggers', 'config'} for item in archive):
                raise ValueError('Unexpected executable maintainer hook: ' + package)
    return [path for path, _, _, _ in selected]


def apps_lock(integration, status_deb, power_deb, output):
    native_manifest = json.loads((integration / 'manifest.json').read_text())
    if (native_manifest.get('milestone') != 'native-wizard-store-integration'
            or native_manifest.get('status') != 'passed' or native_manifest.get('architecture') != 'arm64'):
        raise ValueError('Passed native integration artifacts required')
    session = integration / 'tyrell-zero-session_0.3.2-1_arm64.deb'
    store = integration / 'tyrell-zero-store_0.1.1-1_arm64.deb'
    for path in [session, store]:
        if native_manifest['packages'].get(path.name) != sha(path):
            raise ValueError('Native integration package identity changed')
    pairs = [(status_deb, ROOT / 'dist/tyrell-status/0.1.0/provenance.json'),
             (power_deb, power_deb.parent / 'manifest.json'),
             (session, integration / 'session-build-manifest.json'),
             (store, integration / 'store-build-manifest.json')]
    packages = []
    for path, manifest in pairs:
        fields = subprocess.check_output(['dpkg-deb', '--field', str(path), 'Package', 'Version', 'Architecture'], text=True)
        item = record(path); item.update(dict(line.split(': ', 1) for line in fields.splitlines()))
        item['source_manifest_sha256'] = sha(manifest); packages.append(item)
    for source, name in [(integration / 'manifest.json', 'native-build-manifest.json'),
                         (power_deb.parent / 'manifest.json', 'power-policy-build-manifest.json'),
                         (ROOT / 'dist/tyrell-status/0.1.0/provenance.json', 'status-provenance.json')]:
        shutil.copyfile(source, output / name)
    evidence = [integration / name for name in ['source-manifest.json', 'session-build-manifest.json',
                'store-build-manifest.json', 'store-lifecycle.json', 'session-tests.txt', 'store-tests.txt']]
    evidence += [output / name for name in ['native-build-manifest.json', 'power-policy-build-manifest.json',
                'status-provenance.json', 'system-qualification.json', 'greetd-authentication.json', 'native-ldd.txt',
                'custom-install.txt', 'custom-apt-check.txt', 'installed-system.json', 'installed-with-apps.json']]
    evidence += sorted((output / 'authentication').iterdir())
    return dict(schema=1, profile='tyrell-zero', complete=True,
                scope='exact-custom-package-and-source-qualification-inputs', packages=packages,
                qualification=record(integration / 'pre-image-qualification.json'),
                evidence=[record(path) for path in evidence],
                limitations=['No exported image, physical boot, hardware or battery qualification.'])


def capture_output_manifest(output):
    result = {}
    for path in sorted(output.rglob('*')):
        if path.is_symlink():
            raise ValueError('Capture output contains a symlink')
        if path.is_file() and path.name != 'capture-execution.json':
            result[str(path.relative_to(output))] = capture_identity(path)
    if len(result) > 512 or sum(item['bytes'] for item in result.values()) > CAPTURE_TOTAL_LIMIT:
        raise ValueError('Capture artifact budget exceeded')
    return result


def complete_capture_inputs(args, witness):
    """Check final invocation bytes while the shared builder lock is held."""
    end = capture_input_manifest(args)
    witness['inputs_end'] = end
    witness['build_lock_input_end'] = capture_identity(ROOT / 'locks/tyrell-zero-build-inputs.json')
    witness['inputs_unchanged'] = witness['inputs_start'] == end
    if witness['build_lock_input_start'] != witness['build_lock_input_end']:
        raise ValueError('Historical build lock changed during capture')
    if not args.write_locks:
        if not witness['inputs_unchanged']:
            raise ValueError('Invocation inputs changed during capture')
        return
    start = witness['inputs_start']
    permitted = {'locks/' + name for name in RUNTIME_LOCKS}
    changed = {key for key in set(start) | set(end) if start.get(key) != end.get(key)}
    if not changed.issubset(permitted):
        raise ValueError('Explicit lock selection changed another invocation input')
    for name in RUNTIME_LOCKS:
        final = end.get('locks/' + name, {})
        generated = witness['generated_locks'].get(name, {})
        if not generated or any(final.get(key) != generated.get(key) for key in ('sha256', 'bytes')):
            raise ValueError('Explicit runtime selection differs from generated locks: ' + name)


def qualify(args):
    if args.repository_output.exists() or args.repository_output.is_symlink():
        raise ValueError('Select a new repository output; preserving existing bytes')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + uuid.uuid4().hex[:8]
    output = ROOT / 'artifacts/tyrell-zero-locks' / stamp
    output.mkdir(parents=True)
    job = '/var/tmp/tyrell-zero-lock-' + stamp
    witness = dict(schema=1, kind='zero-runtime-capture-execution', status='failed',
        guest_job=job, guest_root=job + '/rootfs', retained_root=args.retained_root,
        guest_seed_repository=args.guest_seed_repository,
        host_seed_repository=str(args.seed_repository.resolve()), repository_output=str(args.repository_output.resolve()),
        write_locks_requested=bool(args.write_locks), inputs_start=None, inputs_end=None, inputs_unchanged=False,
        build_lock_input_start=None, build_lock_input_end=None, guest_inputs={},
        guest_inputs_before=None, guest_inputs_after=None, guest_inputs_verified_before_actions=False,
        guest_inputs_unchanged_after_actions=False, actions_completed=[], generated_locks={}, artifacts={},
        image_built=False, hardware_qualified=False, device_access=False)
    written = False
    try:
        witness['inputs_start'] = capture_input_manifest(args)
        witness['build_lock_input_start'] = capture_identity(ROOT / 'locks/tyrell-zero-build-inputs.json')
        api = runpy.run_path(str(ROOT / 'scripts/builder'))
        zero = runpy.run_path(str(ROOT / 'image/zero-lock.py'))
        integration = args.integration_artifacts.resolve()
        custom = verify_custom_inputs(integration, args.status_deb.resolve(), args.power_deb.resolve())
        profile = runpy.run_path(str(ROOT / 'image/profiles.py'))['load_profile'](root=ROOT)
        seed_lock = ROOT / profile['lock_paths']['seed_apt']
        if sha(seed_lock) != profile['pins']['seed_apt_lock_sha256']:
            raise ValueError('Selected seed lock differs from the reviewed Zero profile')
        if sha(args.seed_repository / 'apt-lock.json') != sha(seed_lock):
            raise ValueError('Selected seed repository differs from the reviewed Zero profile')
        manifest = json.loads((integration / 'manifest.json').read_text())
        if manifest.get('status') != 'passed' or any(manifest.get('packages', {}).get(p.name) != sha(p) for p in custom[2:]):
            raise ValueError('Exact passed native integration build required')
        files = capture_transfer_files(args, profile)
        for source, destination in files:
            identity = capture_identity(source)
            if witness['inputs_start'].get(identity['path']) != identity:
                raise ValueError('Unbound transferred capture input: ' + str(source))
            witness['guest_inputs'][destination] = dict(input_path=identity['path'], sha256=identity['sha256'], bytes=identity['bytes'])
        # Keep candidate generation, deliberate canonical selection and all final
        # drift checks under the same lock as the privileged capture actions.
        with api['shared_lock']():
            before = None
            failure = None
            try:
                if capture_input_manifest(args) != witness['inputs_start'] or capture_identity(ROOT / 'locks/tyrell-zero-build-inputs.json') != witness['build_lock_input_start']:
                    raise ValueError('Invocation inputs changed while waiting for the builder lock')
                before, _ = api['instance_state']()
                if before not in {'Running', 'Stopped'}:
                    raise ValueError('Existing retained ARM64 builder required')
                api['up'](); api['assert_guest_idle']()
                api['guest']('mkdir', '-m', '700', job)
                api['guest']('mkdir', '-m', '700', job + '/custom-debs')
                for source, name in files:
                    api['lima']('copy', '--backend=scp', str(source), 'tyrell-build:' + job + '/' + name)
                inputs_before, witness['guest_inputs_before'] = capture_guest_inputs(api, job, witness['guest_inputs'], output, 'before-actions')
                witness['guest_inputs_verified_before_actions'] = True
                def action(name, *extra):
                    api['guest']('sudo', '-n', 'unshare', '--mount', '--net', '--propagation', 'private', '--',
                                 'python3', '-I', job + '/zero-lock-guest.py', name, '--job', job, *extra)
                    witness['actions_completed'].append(name)
                action('authenticate-greetd')
                action('prepare', '--seed-repository', args.guest_seed_repository, '--retained-root', args.retained_root)
                action('install'); action('install-custom')
                action('snapshot-native', '--retained-root', args.retained_root)
                inputs_after, witness['guest_inputs_after'] = capture_guest_inputs(api, job, witness['guest_inputs'], output, 'after-actions')
                if inputs_before['inputs'] != inputs_after['inputs']:
                    raise ValueError('Guest capture inputs changed after actions')
                witness['guest_inputs_unchanged_after_actions'] = True
                names = ['system-qualification.json', 'greetd-authentication.json', 'installed-system.json',
                         'transaction.json', 'apt-update.txt', 'apt-simulation.txt', 'dpkg-install.txt', 'apt-check.txt',
                         'dpkg-audit.txt', 'native-compat.json', 'native-ldd.txt', 'installed-with-apps.json',
                         'custom-install.txt', 'custom-apt-check.txt', 'live-builder-packages-before.txt', 'live-builder-packages-after.txt']
                export(api, job, output, names)
                folder = api['guest']('sudo', '-n', 'python3', '-I', '-c',
                        'import pathlib;print(next(x for x in pathlib.Path(' + repr(job) + ').glob("authentication-*") if (x/"Packages.gz").exists()))',
                        stdout=subprocess.PIPE, text=True).stdout.strip()
                (output / 'authentication').mkdir()
                export(api, folder, output / 'authentication', ['InRelease', 'Release', 'Packages.gz', 'debian-archive-keyring.pgp', 'greetd-control.json'])
                zero['capture'](args.seed_repository, output / 'installed-system.json', output / 'greetd-authentication.json',
                               output / 'system-qualification.json', args.repository_output, [args.greetd_deb])
                generated = output / 'locks'; generated.mkdir()
                shutil.copyfile(args.repository_output / 'apt-lock.json', generated / 'tyrell-zero-apt.json')
                shutil.copyfile(output / 'native-compat.json', generated / 'tyrell-zero-native-compat.json')
                apps = apps_lock(integration, args.status_deb.resolve(), args.power_deb.resolve(), output)
                (generated / 'tyrell-zero-apps.json').write_text(json.dumps(apps, indent=2) + '\n')
                witness['generated_locks'] = {name: capture_identity(generated / name) for name in RUNTIME_LOCKS}
                if args.write_locks:
                    # Validate the pre-publication producer inputs too: copying
                    # candidates must never conceal an earlier source change.
                    if capture_input_manifest(args) != witness['inputs_start']:
                        raise ValueError('Invocation inputs changed before explicit lock selection')
                    for name in RUNTIME_LOCKS:
                        shutil.copyfile(generated / name, ROOT / 'locks' / name)
                    zero['validate_inputs'](ROOT)
            except BaseException as error:
                failure = error
            finally:
                try:
                    complete_capture_inputs(args, witness)
                except BaseException as error:
                    if failure is None: failure = error
                    else: witness['final_input_error'] = type(error).__name__ + ': ' + str(error)
                try:
                    if before == 'Stopped': api['lima']('stop', 'tyrell-build')
                except BaseException as error:
                    if failure is None: failure = error
                    else: witness['builder_restore_error'] = type(error).__name__ + ': ' + str(error)
                try:
                    witness['artifacts'] = capture_output_manifest(output)
                except BaseException as error:
                    if failure is None: failure = error
                    else: witness['artifact_inventory_error'] = type(error).__name__ + ': ' + str(error)
                if failure is None:
                    witness['status'] = 'completed-with-explicit-lock-selection' if args.write_locks else 'passed'
                else:
                    witness['error'] = type(failure).__name__ + ': ' + str(failure)
                witness['completed_utc'] = datetime.now(timezone.utc).isoformat()
                write_capture_record(output / 'capture-execution.json', witness)
                written = True
            if failure is not None: raise failure
    except BaseException as error:
        witness['status'] = 'failed'
        witness['error'] = type(error).__name__ + ': ' + str(error)
        raise
    finally:
        if not written:
            witness['completed_utc'] = datetime.now(timezone.utc).isoformat()
            write_capture_record(output / 'capture-execution.json', witness)
    print(json.dumps({'artifacts': str(output), 'generated_locks': str(output / 'locks'),
                      'repository': str(args.repository_output), 'guest_disposable_root': job + '/rootfs',
                      'capture_execution': str(output / 'capture-execution.json'),
                      'image_built': False, 'hardware_qualified': False}, indent=2))


def load_input_context(candidate_context=None):
    """Load an explicit pre-image subject set without redirecting source paths."""
    if candidate_context is None:
        return None
    selected = runpy.run_path(str(ROOT / 'image/zero_inputs.py'))['load_inputs'](ROOT, candidate_context)
    return selected if selected.candidate else None


def canonical_metadata(candidate_context=None):
    profile_path = ROOT / 'image/profiles/tyrell-zero.json'
    profile = json.loads(profile_path.read_text())
    inputs = load_input_context(candidate_context)
    runtime = {'tyrell-zero-apt.json': 'apt', 'tyrell-zero-apps.json': 'apps',
               'tyrell-zero-native-compat.json': 'native_compat'}
    result = dict(schema=1, profile='tyrell-zero', profile_id='tyrell-zero', build_mode='zero-native',
                apt_profile='zero-frozen', stages=profile['stages'], selected_power_preset='baseline',
                profile_sha256=sha(profile_path),
                hardware_contract_sha256=profile['contracts']['hardware']['sha256'],
                power_contract_sha256=profile['contracts']['power']['sha256'],
                locks_sha256={name: inputs.sha256(role) if inputs else sha(ROOT / 'locks' / name)
                              for name, role in runtime.items()},
                pi_gen_commit=profile['pins']['pi_gen_commit'], drivers_commit=profile['pins']['bsp_commit'],
                kernel_release=profile['pins']['kernel_release'], applaunch_version=profile['pins']['applaunch_version'],
                output=profile['output'], image_name=profile['output']['basename'],
                hardware_qualified=False, battery_qualified=False)
    if inputs:
        # SOURCE may later reference this runtime report/metadata. Keep SOURCE,
        # BUILD and their descriptor hash out of runtime identity to avoid a
        # qualification-pointer cycle; the execution witness records them.
        result['pre_image_candidate'] = True
    return result


def qualification_files(profile):
    """Exact repository payload authenticated by an offline root qualifier."""
    return ['image/zero_activation.py', 'image/verify-zero.py', 'image/profiles/tyrell-zero.json',
            'image/contracts/tyrell-zero-splash.json',
            profile['contracts']['hardware']['path'], profile['contracts']['power']['path'],
            'packages/tyrell-zero-session/src/state.py', 'packages/tyrell-zero-store/activate-image.py',
            'packages/tyrell-zero-store/guard.py', 'locks/tyrell-zero-apt.json',
            'locks/tyrell-zero-apps.json', 'locks/tyrell-zero-native-compat.json']


def qualification_sources(profile, candidate_context=None):
    """Preserve logical guest member names while selecting bound subject bytes."""
    inputs = load_input_context(candidate_context)
    roles = {'locks/tyrell-zero-apt.json': 'apt', 'locks/tyrell-zero-apps.json': 'apps',
             'locks/tyrell-zero-native-compat.json': 'native_compat'}
    return [(inputs.path(roles[name]) if inputs and name in roles else ROOT / name, name)
            for name in qualification_files(profile)]


def qualification_archive_manifest(archive):
    """Select exact bounded, regular member bytes for the privileged handoff."""
    identity = capture_identity(archive)
    if not 0 < identity['bytes'] <= 128 * 1024 * 1024:
        raise ValueError('Qualifier archive exceeds byte budget')
    members = {}
    with tarfile.open(archive, 'r:') as stream:
        for member in stream:
            path = PurePosixPath(member.name)
            if (len(members) >= 64 or not path.parts or str(path) != member.name or path.is_absolute()
                    or '..' in path.parts or '\\' in member.name
                    or any(part.startswith('.env') for part in path.parts)
                    or member.name == 'input.tar' or member.name in members
                    or member.type not in {tarfile.REGTYPE, tarfile.AREGTYPE} or member.sparse is not None
                    or not 0 <= member.size <= 128 * 1024 * 1024):
                raise ValueError('Unexpected qualifier archive member')
            with stream.extractfile(member) as source:
                digest = hashlib.sha256(); remaining = member.size
                while remaining:
                    data = source.read(min(1024 * 1024, remaining))
                    if not data: raise ValueError('Short qualifier archive member')
                    digest.update(data); remaining -= len(data)
                if source.read(1): raise ValueError('Qualifier archive member grew')
            members[member.name] = dict(sha256=digest.hexdigest(), bytes=member.size)
    if not members or sum(item['bytes'] for item in members.values()) > 128 * 1024 * 1024:
        raise ValueError('Qualifier member budget exceeded')
    if identity != capture_identity(archive):
        raise ValueError('Qualifier archive changed while selecting member bytes')
    return dict(archive={key: identity[key] for key in ('sha256', 'bytes')}, members=members)


def qualify_guest_inputs(api, job, selected, output, phase):
    response = api['guest']('sudo', '-n', 'python3', '-I', '-c', GUEST_QUALIFIER_INPUTS,
                            job, phase, json.dumps(selected, sort_keys=True), stdout=subprocess.PIPE, text=True)
    if len(response.stdout.encode()) > 256 * 1024:
        raise ValueError('Qualifier input verification exceeds output budget')
    value = json.loads(response.stdout)
    if (type(value.get('schema')) is not int or value['schema'] != 1
            or value.get('kind') != 'zero-root-qualification-input-verification'
            or value.get('guest_job') != job or value.get('phase') != phase
            or value.get('platform', {}).get('system') != 'Linux'
            or value.get('platform', {}).get('machine') not in {'aarch64', 'arm64'}):
        raise ValueError('Qualifier input verification identity differs')
    def sealed(item):
        return dict(sha256=item['sha256'], bytes=item['bytes'], uid=0, gid=0, mode=0o444, nlink=1)
    expected = dict(archive=sealed(selected['archive']),
                    members={name: sealed(item) for name, item in selected['members'].items()})
    if any(json.dumps(value.get(key), sort_keys=True) != json.dumps(item, sort_keys=True)
           for key, item in expected.items()):
        raise ValueError('Qualifier transferred archive/member bytes differ')
    target = output / ('qualifier-inputs-before.json' if phase == 'before-actions' else 'qualifier-inputs-after.json')
    write_capture_record(target, value)
    identity = capture_identity(target); identity['path'] = target.name
    return value, identity


def export_activation_receipt(api, guest_root, output):
    """Retain exact receipt bytes without accepting links or an unbounded read."""
    code = '''import os,pathlib,stat,sys
p=pathlib.Path(sys.argv[1])/'usr/share/tyrell-zero/image-activation.json'
if not os.path.lexists(p):sys.exit(3)
fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
with os.fdopen(fd,'rb') as stream:
 info=os.fstat(stream.fileno())
 if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_size>16*1024*1024:raise RuntimeError('untrusted or oversized activation receipt')
 data=stream.read(16*1024*1024+1)
 if len(data)>16*1024*1024:raise RuntimeError('activation receipt grew beyond limit')
 sys.stdout.buffer.write(data)
'''
    try:
        data = api['guest']('sudo', '-n', 'python3', '-I', '-c', code, guest_root,
                            stdout=subprocess.PIPE).stdout
    except subprocess.CalledProcessError as error:
        if error.returncode == 3:
            return None
        raise
    if len(data) > 16 * 1024 * 1024:
        raise ValueError('Activation receipt export exceeds limit')
    target = output / 'activation-receipt.json'
    with target.open('xb') as stream:
        stream.write(data)
    return dict(path=target.name, sha256=sha(target), bytes=len(data))


def qualify_root(args):
    """Activate and independently verify one fresh, already captured guest root."""
    api = runpy.run_path(str(ROOT / 'scripts/builder'))
    inputs = load_input_context(getattr(args, 'candidate_context', None))
    validator = runpy.run_path(str(ROOT / 'image/zero-lock.py'))['validate_inputs']
    if inputs:
        validator(ROOT, candidate_context=inputs)
    else:
        validator(ROOT)
    if not args.guest_root.startswith('/var/tmp/tyrell-zero-lock-') or not args.guest_root.endswith('/rootfs'):
        raise ValueError('Only this workflow\'s disposable guest roots may be qualified')
    verify_only = args.action == 'verify-root'
    vendor = args.vendor_source.resolve() if not verify_only else None
    profile = json.loads((ROOT / 'image/profiles/tyrell-zero.json').read_text())
    if not verify_only and subprocess.check_output(['git', '-C', str(vendor), 'rev-parse', 'HEAD'], text=True).strip() != profile['pins']['pi_gen_commit']:
        raise ValueError('Pinned vendor source required for runtime APT configuration')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + uuid.uuid4().hex[:8]
    output = ROOT / 'artifacts/tyrell-zero-root-qualification' / stamp; output.mkdir(parents=True)
    canonical = canonical_metadata(inputs)
    if verify_only:
        metadata = json.loads(args.metadata.read_text())
        if any(metadata.get(key) != value for key, value in canonical.items()):
            raise ValueError('Existing root metadata differs from current runtime locks/profile; use a fresh capture')
    else:
        metadata = canonical; metadata['job_id'] = stamp
    (output / 'image-metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    apps = inputs.read_json('apps') if inputs else json.loads((ROOT / 'locks/tyrell-zero-apps.json').read_text())
    files = qualification_sources(profile, inputs)
    if not verify_only:
        for name in ['debian.sources', 'raspi.sources']:
            text = (vendor / 'stage0/00-configure-apt/files' / name).read_text().replace('RELEASE', 'trixie')
            (output / name).write_text(text)
    archive = output / 'input.tar'
    with tarfile.open(archive, 'w') as stream:
        for path, name in files: stream.add(path, arcname=name, recursive=False)
        for name in ['image-metadata.json', *([] if verify_only else ['debian.sources', 'raspi.sources'])]:
            stream.add(output / name, arcname=name, recursive=False)
        stream.add(ROOT / apps['qualification']['input_path'], arcname='pre-image-qualification.json', recursive=False)
    selected_inputs = qualification_archive_manifest(archive)
    if inputs:
        inputs.verify()
    guest = '/var/tmp/tyrell-zero-root-qualification-' + stamp
    capture_stamp = Path(args.guest_root).parent.name.removeprefix('tyrell-zero-lock-')
    capture_artifacts = ROOT / 'artifacts/tyrell-zero-locks' / capture_stamp
    witness = dict(schema=1, kind='zero-root-qualification-execution', action=args.action,
                   guest_root=args.guest_root, guest_job=guest,
                   input_archive_sha256=selected_inputs['archive']['sha256'], metadata_sha256=sha(output / 'image-metadata.json'),
                   qualifier_inputs_before=None, qualifier_inputs_after=None,
                   qualifier_inputs_verified_before_actions=False, qualifier_inputs_unchanged_after_actions=False,
                   activation_receipt_existed_before=None, prepare_runtime_completed=False,
                   activation_completed=False, verifier_exit_code=None, activation_receipt=None,
                   capture_artifacts=(str(capture_artifacts.relative_to(ROOT))
                                      if capture_artifacts.is_dir() and not capture_artifacts.is_symlink() else None),
                   status='failed')
    if inputs:
        witness['candidate_input_context'] = dict(descriptor=inputs.descriptor_reference,
                                                  inputs=inputs.references())
        witness['candidate_inputs_unchanged'] = False
    result = None
    with api['shared_lock']():
        before, _ = api['instance_state']()
        try:
            api['up'](); api['assert_guest_idle'](); api['guest']('mkdir', '-m', '700', guest)
            api['lima']('copy', '--backend=scp', str(archive), 'tyrell-build:' + guest + '/input.tar')
            inputs_before, witness['qualifier_inputs_before'] = qualify_guest_inputs(api, guest, selected_inputs, output, 'before-actions')
            witness['qualifier_inputs_verified_before_actions'] = True
            presence = api['guest']('sudo', '-n', 'python3', '-I', '-c',
                'import json,os,pathlib,sys;r=pathlib.Path(sys.argv[1]);'
                'assert r==r.resolve();print(json.dumps(os.path.lexists(r/"usr/share/tyrell-zero/image-activation.json")))',
                args.guest_root, stdout=subprocess.PIPE, text=True)
            existed = json.loads(presence.stdout)
            if type(existed) is not bool:
                raise ValueError('Cannot establish prior activation receipt state')
            witness['activation_receipt_existed_before'] = existed
            if not verify_only:
                api['guest']('sudo', '-n', 'python3', '-I', guest + '/image/zero_activation.py', '--prepare-runtime', '--root', args.guest_root)
                witness['prepare_runtime_completed'] = True
            code = '''from pathlib import Path
import os,runpy,stat,sys
r,s=map(Path,sys.argv[1:]);api=runpy.run_path(str(s/'image/zero_activation.py'));root=api['OfflineRoot'](r)
root.write('/etc/tyrell-image.json',(s/'image-metadata.json').read_text())
for n in ['/etc/apt/sources.list.d/00-temp.list','/etc/apt/apt.conf.d/51cache','/var/lib/dbus/machine-id']:
 root.files.secure(str(Path(n).parent),directory=True);p=root.at(n)
 if os.path.lexists(p):
  info=p.lstat()
  if info.st_uid!=0 or not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):raise RuntimeError('unsafe cleanup input')
  p.unlink()
root.write('/etc/apt/sources.list','')
# Match the pinned vendor export-image/05-finalise/01-run.sh first-boot policy.
root.write('/etc/machine-id','uninitialized\\n')
for n in ['debian.sources','raspi.sources']:
 root.write('/etc/apt/sources.list.d/'+n,(s/n).read_text())
'''
            if not verify_only:
                api['guest']('sudo', '-n', 'python3', '-I', '-c', code, args.guest_root, guest)
                # Match the image's stage99 policy without touching the retained
                # lower root or the live builder's account database.
                api['guest']('sudo', '-n', 'chroot', args.guest_root, 'passwd', '-l', 'root')
                api['guest']('sudo', '-n', 'python3', '-I', guest + '/image/zero_activation.py', '--root', args.guest_root,
                             '--qualification', guest + '/pre-image-qualification.json', '--native-compat', guest + '/locks/tyrell-zero-native-compat.json')
                witness['activation_completed'] = True
            try:
                api['guest']('sudo', '-n', 'python3', '-I', guest + '/image/verify-zero.py', '--root', args.guest_root,
                             '--metadata', guest + '/image-metadata.json', '--locks-dir', guest + '/locks', '--output-dir', guest + '/verification')
                witness['verifier_exit_code'] = 0
            except subprocess.CalledProcessError as error:
                result = error
                witness['verifier_exit_code'] = error.returncode
            export(api, guest + '/verification', output, ['image-verification.json'])
            witness['activation_receipt'] = export_activation_receipt(api, args.guest_root, output)
            inputs_after, witness['qualifier_inputs_after'] = qualify_guest_inputs(api, guest, selected_inputs, output, 'after-actions')
            if any(inputs_before[key] != inputs_after[key] for key in ('archive', 'members')):
                raise ValueError('Qualifier inputs changed after actions')
            witness['qualifier_inputs_unchanged_after_actions'] = True
            if inputs:
                inputs.verify()
                witness['candidate_inputs_unchanged'] = True
            witness['status'] = 'passed' if result is None else 'failed'
        except BaseException as error:
            witness['error'] = type(error).__name__ + ': ' + str(error)
            raise
        finally:
            try:
                if before == 'Stopped': api['lima']('stop', 'tyrell-build')
            finally:
                witness['completed_utc'] = datetime.now(timezone.utc).isoformat()
                with (output / 'qualification-execution.json').open('x') as stream:
                    json.dump(witness, stream, indent=2); stream.write('\n')
    print(json.dumps({'artifacts': str(output), 'report': str(output / 'image-verification.json')}, indent=2))
    if result is not None: raise result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    capture = commands.add_parser('capture')
    capture.add_argument('--integration-artifacts', type=Path, required=True)
    capture.add_argument('--power-deb', type=Path, required=True)
    capture.add_argument('--status-deb', type=Path, default=ROOT / 'dist/tyrell-status/0.1.0/tyrell-status_0.1.0-1_arm64.deb')
    capture.add_argument('--greetd-deb', type=Path, default=ROOT / 'build/zero-inputs/greetd_0.10.3-4_arm64.deb')
    capture.add_argument('--seed-repository', type=Path, required=True)
    capture.add_argument('--guest-seed-repository', default='/var/tmp/tyrell-apt-repository')
    capture.add_argument('--retained-root', required=True)
    capture.add_argument('--repository-output', type=Path, required=True)
    capture.add_argument('--write-locks', action='store_true', help='Replace only the three source-reviewed runtime locks after successful capture')
    check = commands.add_parser('qualify-root')
    check.add_argument('--guest-root', required=True)
    check.add_argument('--vendor-source', type=Path, required=True)
    check.add_argument('--candidate-context', type=Path,
                       help='Explicit bound pre-image candidate locks; never selects canonical inputs')
    verify = commands.add_parser('verify-root')
    verify.add_argument('--guest-root', required=True)
    verify.add_argument('--metadata', required=True, type=Path)
    verify.add_argument('--candidate-context', type=Path)
    args = parser.parse_args()
    if args.action == 'capture': qualify(args)
    else: qualify_root(args)


if __name__ == '__main__':
    main()
