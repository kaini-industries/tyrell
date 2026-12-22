# Tyrell Zero diagnostic image — December 1, 2026

**Diagnostic artifact: built and exported.** The fresh base passed independent
file-image verification, and the additive diagnostic derivation/export passed.
The independent audit verified all 43 exported checksum entries and reproduced
the exact 4 GiB payload with standard `xz`. Physical boot and full Z4 acceptance
are not done.

## Artifact identities

| Field | Verified base / exported diagnostic |
| --- | --- |
| Base job and attempt | `20261201T055628769930Z-eb177899`, attempt `1` |
| Base raw bytes | `4294967296` (4 GiB) |
| Base raw SHA-256 | `494d017bd086fa8a15a07d73157cdc9e951be098790f16f0ad9b776469665a4e` |
| Base XZ SHA-256 | `4ce8ff31215f62481ef5df6fea45b0105eb14f722ba71266214e0d47eae1b9a6` |
| APPLaunch / kernel | `0.6.111` / `6.18.39+rpt-rpi-v8` |
| BSP commit | `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4` |
| Custom packages | Status `0.1.0-1`, session `0.3.2-1`, Store `0.1.1-1`, power policy `0.1.1-1` |
| Power preset | `baseline` |
| Diagnostic ID | `native032-development-01` |
| Diagnostic raw bytes | `4294967296` (4 GiB) |
| Diagnostic raw SHA-256 | `e0f13edd31f29974591d5ebf667cb4e777ee14619305521a58dc97305681734f` |
| Diagnostic XZ bytes | `1180158064` |
| Diagnostic XZ SHA-256 | `5645d9fda893de0e66214688c0b4c24df69b33a387457c6af500630384d98fa0` |

The [diagnostic image record](../research/tyrell-zero-diagnostic-image-2026-12-01.json)
lists the test counts, image hashes and audit receipt. The local base build
summary is at `artifacts/tyrell-zero-diagnostic-rebuild-20261201/base-image-result.json`.
Its dated export is
`/Volumes/garage/tyrell-build/images/20261201T055628769930Z-eb177899-attempt-0001/`.
The diagnostic directory is
`/Volumes/garage/tyrell-build/diagnostic-images/native032-development-01/`, with
`tyrell-zero-native032-development-01.img`, its `.img.xz`,
`diagnostic-manifest.json` and `SHA256SUMS`. The manifest SHA-256 is
`06a6d08349846adfa30f30b2af0b99d888c4164094662aa0d985aeca6db05aa7`.
Use this diagnostic identity for its card write, rather than the base checksum.

## Included base fixes and diagnostics

The base includes three fixes from the observed development baseline:

- Synchronous splash handoff before native setup/session startup.
- Bash shell restoration and validation for the selected UID 1000 owner during
  native Wizard provisioning, addressing the prior SSH login refusal.
- Updates helper terminal-ownership checks, addressing the prior stopped helper
  and persistent Loading modal.

The selected [cohort proof](../research/tyrell-zero-native-cohort-qualification-2026-12-01.json)
passed 656 Linux ARM64 tests with zero skips, 35 runner failure checks, two
identical BSP replays and 24,520 fresh activation checks. The subsequently built
base file image passed **24,539** independent checks. These are distinct scopes.
APT, vendor/SDK/BSP pins and Status/Store/power package bytes remain unchanged.

The additive diagnostic installs the reviewed
[development collector](../scripts/diagnostics/README.md). Its exact file-delta
report records four new regular files, two new symlinks, no changed or removed
pre-existing entries, and an unchanged complete boot partition, MBR and bytes
outside the root partition. The comparison excludes directory timestamps/link
counts and filesystem bookkeeping. Read-only reopen validation, unit syntax
inspection and guest/host compressed-payload checks passed; package data and the
live builder's package database remained unchanged. No image programs or
services were executed during derivation. The diagnostics suite passed **34
Linux ARM64 tests with zero skips**.

The collector is configured for snapshots at about **45 and 105 seconds** after boot.
Each snapshot has a 12-second/2 MiB bound; the service exits within 135 seconds.
The root-private log budget is 16 snapshots and three bundles within 64 MiB.
It records service/setup state, selected logs, display ownership, package/image
identities and UID 1000 shell classification. It does not read passwords or keys.

After native setup enables administrator access, these commands print private
evidence paths:

```sh
sudo tyrell-diagnostics snapshot
sudo tyrell-diagnostics bundle
```

Keep support archives private. The collector can affect measurements; let its
boot collection finish before recording settled idle behavior.

Frozen derivation evidence is in `execution.json`,
`results/derivation-report.json` and `results/exact-file-delta.json` beside the
diagnostic image. The derivation-report SHA-256 is
`ed7a7987826758089b191b6e17f4ba17b2afffdd6be19280a657dc427e08fb71`.
The independent artifact audit passed all 43 checksum entries and the
standard-XZ payload check. The full local receipt is at
`artifacts/tyrell-zero-diagnostic-rebuild-20261201/final-artifact-audit.json`.
The audit confirmed
79,102 original entries unchanged, plus four files, two links and one directory.
This does not establish a physical device boot. The build VM was shut down cleanly.

## Spare-card test sequence

Recovery uses the preserved working stock card, whose normal launcher was
operator-observed. Backup and restore rehearsal were skipped at the user's
direction. Keep that card safely stored and use the spare for this attempt.
The controller firmware remains outside this test.

1. Record the independently audited image size/hash
   and a new private run under `device-results/`. Identify the inserted SD card
   afresh, write through command-line tools, verify the entire image-size prefix
   against the diagnostic raw SHA-256, and safely eject it.
2. Shut down normally, switch off and unplug power before swapping cards.
   Insert the verified spare and connect reliable power. Record the first
   screen, timing and keyboard response. Complete the keyboard guide and native
   Wizard; explicitly enable Wi-Fi/SSH for diagnostics and keep passwords on the
   device. Let expansion and the requested setup reboot finish uninterrupted.
3. Confirm APPLaunch returns after that reboot without repeating setup. Log in
   using `ssh USER@HOST` for the account/address actually configured. Require a
   usable shell. Record the boot ID, kernel, package versions, root capacity and
   owner shell; retain a diagnostic snapshot/bundle.
4. Open **Tyrell Status**, view both pages and return with Q or Escape. Open
   **Tyrell Zero Updates** and require the guidance screen to load, then return
   with Enter, Escape or Q. Confirm launcher navigation still works without
   stuck, repeated or echoed keys. Record a persistent Loading modal as a failure.
5. Use the normal Reboot action. Confirm APPLaunch, settings and SSH return;
   compare boot IDs to establish that an actual reboot occurred.
6. Shut down normally, wait for completion, then switch off and disconnect power
   for at least 20 seconds. Reconnect and cold boot. Confirm APPLaunch returns,
   setup stays completed and settings persist. Save final diagnostics privately.

If a static logo or blank screen persists for five minutes without visible
setup activity, record the failure and timing. Power off before removing the
spare, preserve it for offline capture, and restore the stock card while power
is disconnected. A normal stock launcher establishes card-swap recovery for
that attempt; it does not turn the failed diagnostic boot into a pass.

Continue with the full [Z4 cases](tyrell-zero-nov25-z4-checklist.md), using a new
private copy with this diagnostic's completed identity and session `0.3.2-1`.
The older checklist's November 25 checksums identify a different image. Physical
display/input, audio, peripherals, Store, power behavior and all remaining Z4
rows require their own observations. No hardware, release or battery acceptance
is claimed by the software checks above.
