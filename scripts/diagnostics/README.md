# Tyrell Zero development diagnostics

This tool is for a separately identified development image. It records evidence;
it does not establish hardware acceptance or control services, drivers, display
state, packages or network settings. It uses Python's standard library and the
existing system tools.

The installed `tyrell-zero-development-diagnostics.service` starts with the
normal multi-user target using `Type=exec`. Its worker takes snapshots at about
45 and 105 seconds of boot time, then exits. Each disposable snapshot worker
has a 12-second deadline and a 2 MiB output limit. The service has a 135-second
runtime limit, low CPU/I/O priority and no restart policy. Slow, failed or missing
queries remain explicit in the output. The collection can affect measurements;
record its state and allow it to finish before taking an idle reference.

Snapshots include boot/monotonic clocks, kernel and fixed image metadata,
native setup markers, fixed service state/timestamps, selected journal and
kernel warnings, LCD/backlight/DRM geometry, active VT/console state, display-device FD owners, the five
selected app/package versions and root mount/capacity. They also classify UID
1000's login shell so a disabled shell remains visible after successful setup;
account names, password fields and full account records are discarded. An
unrecognized shell is recorded as `other`, without its path. Process records include
only matched display owners or named native apps, using executable paths and
selected status fields. It does not read process arguments, environments,
shadow password files, SSH keys or network configuration. Collected logs can contain
device/account details and remain private.

After provisioning with the existing administrator account:

```sh
sudo tyrell-diagnostics snapshot
sudo tyrell-diagnostics bundle
```

Both commands print the new evidence path. They use the fixed root-private
`/var/log/tyrell-zero-development/` directory (0700); files are 0600. There is no
automatic privilege escalation or caller-selected privileged output path. Copy
a selected support archive using your existing administrator access. Archives
contain only this collector's validated snapshot JSON files and a size/hash
manifest, limited to 8 MiB of input and 10 MiB compressed output. Up to 16
snapshots and 3 support archives are retained within a 64 MiB total budget.
Unexpected files, symlinks, hardlinks and unsafe ownership/modes cause refusal.
Publication, retention and bundle reads share an exclusive directory lock with
a three-second wait limit. The lock is not held during boot delays or snapshot
collection. A snapshot or archive becomes visible only after its temporary file
is flushed and atomically renamed; validated abandoned temporary files are
removed under the same lock after an interrupted writer.

The existing persistent system journal supplies source logs. The collector does
not change its settings or vacuum it. The support command takes a fresh snapshot
before bundling, and a deadline failure is retained as an incomplete snapshot.
Snapshots remain accessible from an offline card copy if native setup or SSH is
unavailable. The service only starts when `/etc/tyrell-diagnostic.json` exists.

Install only the reviewed bytes in the development image:

| Source | Installed path | Mode/type |
| --- | --- | --- |
| `tyrell-zero-development-diagnostics` | `/usr/libexec/tyrell-zero-development-diagnostics` | 0755 regular |
| `tyrell-zero-development-diagnostics.service` | `/usr/lib/systemd/system/tyrell-zero-development-diagnostics.service` | 0644 regular |
| `README.md` | `/usr/share/doc/tyrell-zero-development-diagnostics/README.md` | 0644 regular |
| CLI alias | `/usr/bin/tyrell-diagnostics` | symlink to `/usr/libexec/tyrell-zero-development-diagnostics` |
| Enablement | `/etc/systemd/system/multi-user.target.wants/tyrell-zero-development-diagnostics.service` | symlink to `/usr/lib/systemd/system/tyrell-zero-development-diagnostics.service` |

The collector source by itself does not install anything. The postbuild tool
below binds its frozen bytes, symlink targets and diagnostic identity to a new
image derivation record.

## Creating a fresh diagnostic image

On the build Mac, first complete the normal fresh Zero image workflow and its
independent file-image verification. Its exported directory must contain the
normal `image-manifest.json`, original `guest-image-manifest.json`, `attempt.json`,
captured `image-input.tar` and compressed image. Keep the isolated ARM64 builder
running with the base job's regular raw image still present. The normal image
already supplies the splash handoff, owner-shell and Updates fixes; this tool
adds only the development collector.

Use a new output directory under an existing parent on `garage`:

```sh
mkdir -p /Volumes/garage/tyrell-build/diagnostic-images
python3 scripts/diagnostics/derive-image.py \
  --base-manifest /Volumes/garage/tyrell-build/images/NEW_JOB-attempt-0001/image-manifest.json \
  --diagnostic-id native032-development-01 \
  --output-directory /Volumes/garage/tyrell-build/diagnostic-images/native032-development-01
```

The tool requires the normal export's passed independent verification and binds
the real job, attempt, source commit, original input archive, guest/host manifests,
raw payload and compressed artifact hashes. It snapshots the reviewed collector,
service, this README and both derivation scripts into a checksum-bound input
archive before privileged execution. Later source edits cannot change the
captured payload.

The worker runs under both shared builder locks in private Linux mount and
network namespaces. It accepts only the base job's root-owned regular image,
holds a read-only descriptor, and mounts a separate clone through its own loop
device. No SD card or physical device is accepted. Image programs and services
are not run. Native unit syntax inspection temporarily permits executable-file
checks while disabling generators; the clone returns to `noexec` afterward.

Exactly four regular files are added: the collector, service, README and
`/etc/tyrell-diagnostic.json`. Two symlinks enable the CLI and bounded service;
only the missing documentation directory may be created. Every pre-existing
root entry retains its file bytes, ownership, modes, links and xattrs. Regular
file inode/hardlink identities and all non-directory timestamps are compared.
Every clone mount uses `noatime`. Directory timestamps/link counts
and filesystem journal/superblock bookkeeping are excluded. The entire FAT boot
partition, MBR and all bytes outside the root partition must remain identical.
The initial inventory is taken read-only with journal replay disabled; a later
writable mount must preserve it before any additions. The worker also detaches
and reopens the finished clone read-only to validate persistence,
then verifies compressed payload bytes on both guest and host.

Outputs include `.img`, `.img.xz`, `diagnostic-manifest.json`, `SHA256SUMS`, frozen
inputs, execution results and the exact file-delta report. Failed work is
preserved. The live builder's package database must remain unchanged.

Failure cleanup queries only associations to this job's owned clone, including
when loop allocation failed before returning a device name. Every device is
rechecked against its exact backing file, device and inode before detach, with
bounded attempts and an explicit final check for remaining associations.

This separate additive derivation does not replace or amend the normal base's
qualification. The resulting image is a development diagnostic with its own
identity and still requires spare-card boot, app/session and hardware tests.
The tool never writes media, selects locks, changes credentials, enables SSH or
alters native setup choices.
