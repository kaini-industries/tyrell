# Tyrell Zero implementation progress

December 1 status: the [observed development baseline](tyrell-zero-observed-baseline.md)
now records native setup, authenticated SSH, normal-user session/storage checks,
verified reboot/cold boot and saved diagnostics. The diagnostic's Updates app
failed and required targeted recovery. The owner-shell and terminal fixes now
have a fresh ARM64 Wizard build and native session `0.3.2-1`/Store integration:
all three suites, seven session and two Store CTest targets, and nine actual
Store lifecycle checks passed. Store package bytes are unchanged. The
[native-cohort status record](../research/tyrell-zero-native-cohort-2026-11-30.json)
binds these artifacts and keeps the remaining qualification gates explicit.

The guarded [native-cohort workflow](tyrell-zero-native-cohort.md) has now
selected the `0.3.2-1` cohort, and the authoritative profile reports source build
readiness. Its [current pipeline proof](../research/tyrell-zero-native-cohort-qualification-2026-12-01.json)
passed fresh activation with 24,520 checks, six Linux ARM64 suites with 656 tests
and zero skips, 35 runner failure checks, current captured preparation and two
identical BSP replays (16 modules and 391 overlays each). APT and the Status,
Store and power-policy package bytes remain unchanged, as do vendor/SDK/BSP pins.

The earlier macOS source observations (359 image tests with one policy skip and
194 passing builder tests) remain historical fixture evidence. The earlier
runtime capture failed during host post-processing when a Garage package became
unavailable and remains failed evidence. After the user authorized an APFS
reset, the fresh external builder and restored frozen inputs passed their
checks. A fresh seed reproduced all three exact installed inventories:
206/239/943 packages. The replacement capture and guarded cohort selection then
passed; all five old selected locks and the previous status bytes are preserved.

The fresh base image on Garage passed 24,539 independent file-image checks and
raw/XZ export verification. The additive [development diagnostic](tyrell-zero-diagnostic-2026-12-01.md)
is built and exported, with 34 Linux diagnostics tests and zero skips. Its
derivation verified exactly four added files/two links, unchanged boot/package
bytes and a matching compressed payload. A separate independent diagnostic
artifact audit passed all 43 checksum entries and reproduced the exact raw
payload with standard `xz`. Physical boot, full Z4, hardware, release and battery
acceptance remain open. The old external VM/root and image exports were erased
during the authorized reset; retained historical records do not imply those
external bytes were recovered. See the [storage reset record](build-storage-validation.md).

November 30 base preparation adds explicit November-image observation references,
bounded opt-in software boot milestones and a strict inactive BSP input-capture
boundary. See [base preparation](tyrell-zero-base-preparation.md) for implemented
scope and the remaining build/activation/hardware gates. The November 25 receipts
remain historical evidence; its external image exports were erased during the
later authorized reset. Physical results belong to separate execution records.
A baseline-only tooling proof passed 515 Linux ARM64
tests without skips, captured preparation, 30 runner assertions, two BSP
replays and a 24,383-check retained-runtime recheck. Its deliberate build-lock
selection restored baseline source build readiness at that point while retaining
the frozen source/runtime/package locks. The later base fixes are now qualified
by the selected native cohort above; that earlier proof does not qualify those
changes.
The older tooling proof makes no claim about the newly built file image or
physical hardware; current file-image evidence is recorded separately above.

November 25: the separate [official November 19 baseline refresh](tyrell-zero-nov19-refresh.md)
passed fresh source/native/runtime qualification, 24,402 read-only image checks
and independent raw/XZ validation. The selected profile uses APPLaunch 0.6.111,
the updated official BSP and libcamera 0.8, with session 0.3.1, Store 0.1.1 and
power policy 0.1.1. Its exact 948 OS and four custom packages remain frozen.
All nine hosted source-CI suites passed. The builder is stopped with normal
update settings restored. Physical testing remains pending. The earlier
baseline/control pair and the records below remain retained.

November 24 file-image validation is complete: Zero passed 24,478 raw-image
checks and its matched full-source control passed 134. Actual stage2 recovery
passed. All 954 common package identities/input hashes and 6,949 hardware
identities match. Allocated rootfs is 3.11 GB versus 5.64 GB. The builder is
backed up, expanded to 160 GiB and stopped with update settings restored. See the
[image validation record](tyrell-zero-image-validation.md) for exact evidence.

The November 23, 2026 increment implements the frozen dependency locks, offline
activation, profile runner and independent verifier. It qualifies a detached
runtime assembly and the pipeline's preparation and failure boundaries. The
subsequent file-image build is recorded above; physical boot remains untested.
No handheld, firmware or SD card was accessed.

## Retained September pipeline increment

The retained native inputs are build `20261123T161402256037Z-73a9f781`, with
`tyrell-zero-session 0.3.0-1` and `tyrell-zero-store 0.1.0-1`, plus the retained
Status and baseline power-policy packages. The session adds fixed Updates
guidance and retains the actual native Wizard, boot-latched readiness and
authenticated normal-user PAM supervisor. Package installation remains inactive;
only the explicit offline image integrator selects the Zero session policy.

Zero's independent stage0–2 APT lock contains the exact final 955 OS packages.
Its four separately captured custom packages bring the qualified installed
inventory to 959. The signed Debian Release/index chain authenticates the exact
greetd bytes. The original five-stage seed repository remains unchanged.

The compatibility lock binds native executables, complete library identities,
reachable ELF dependencies, runtime resources/configuration and protected
hardware trees. Mandatory runtime roots must resolve all dependencies. An
unused optional libcaca GL backend has an explicit hash-bound, noneligible
record; it cannot exempt a mandatory runtime dependency. Two clean BSP builds
in private disposable overlay roots reproduced all 16 modules and 391 overlays
exactly, while retained BSP/package/header bytes and the live builder's dpkg
database remained unchanged.

Offline activation validates the frozen installed closure, detaches temporary
runtime content, masks incompatible legacy sessions and the base updater,
configures greetd/PAM policy, captures the final guarded Store baseline and
publishes the activation receipt last. It refuses live, provisioned, redirected
or incompatible roots. The independent verifier checks that resulting root
without relying on activation's acceptance decision. Its raw-image adapter
uses read-only mounts and verifies that the image bytes remain unchanged.
The activated ARM64 root passed all 24,458 independent verification checks.

The runner captures the exact vendor source, recipes, contracts, locks,
packages, repository and evidence. Root-owned guest input copies, isolated work
directories and separate attempt logs/results bind each execution to its
original archive. Terminal stage2 retry requires the completed stage1,
authoritative failure, matching configuration and no leftover mounts. Export
checks the durable guest manifest and original archive before publishing the
independent `image-artifacts-zero` pointer.

The actual ARM64 wrapper passed 30 assertions covering deliberate child failure,
replay/result preservation, changed recipe/archive bytes, environment mismatch
and durable interruption. These are failure-only fixtures; they do not stand
in for a successful full image build. The machine-readable
[pipeline qualification](../research/tyrell-zero-pipeline.json) records final
test counts, source hashes and exact evidence references. The
[pipeline workflow](tyrell-zero-pipeline.md) documents capture, qualification,
preparation, build, observation, retry and export.

## Available now

- `make zero-check` inspects the profile without starting the VM. Build readiness
  requires matching artifact bytes, coherent locks, qualified source/runtime
  receipts and implementation/test hashes. Enabled or complete flags alone do
  not satisfy the gate. Missing local generated artifacts keep a fresh checkout
  blocked until those exact inputs are restored or requalified.
- `make zero-prepare` captures a frozen job without starting the VM. Explicit
  prepared-job status remains available before an attempt starts.
- `make image-zero` selects the baseline Zero profile. The profile-aware CLI
  supports attempt-specific status/logs/wait/export and terminal stage2 retry.
- `make zero-native-wizard` and `make zero-integration WIZARD_ARTIFACTS=...`
  build the native Wizard/session and Store packages on the existing ARM64
  builder. `make zero-packages` builds foundation
  session/power packages; generated outputs and captured sources remain local
  development artifacts.

The [source audit](../locks/tyrell-zero-session-source.json) covers the seven
selected recursive Wizard archives, inspected build/fetch definitions, own
Store guard sources and exact pinned binary/resource imports. It does not claim
that unused launcher monorepo gitlinks were recursively checked out or built.
The audit's runtime binding is distinct from assembled-image and hardware
acceptance. The [greetd record](../locks/tyrell-zero-greetd.json) likewise records
authenticated package/runtime qualification without claiming a device boot.

## Power and hardware boundaries

The power-policy package validates four presets and generation-bound
bookkeeping. Baseline application is an explicit no-op; optimized application
still exits 78. No active tuning units, sysfs writes or power-saving claims are
introduced. Normal authenticated security maintenance remains available.

H2's separate [offline power rehearsal](guarded-power-rehearsal.md) now models
eligibility, partial application, generation invalidation and guarded rollback
against synthetic snapshots. It does not change this package or install a live
backend. Real board/topology observation, boot/tmpfiles/maintenance ordering,
baseline acceptance and battery qualification remain open.

H3's [panel preparation](panel-experiment.md) adds a pinned driver/ABI/license
audit, inactive experiment metadata and recorded SPI-counter analysis. It
preserves current apps, BSP, profiles and locks. Baseline acceptance and any
candidate driver build, boot or optical/energy qualification remain pending.

Headless package, activation and verifier tests do not establish actual account
provisioning, PAM/VT/seat behavior, framebuffer/HDMI rendering, Wi-Fi/audio,
Store interaction or battery performance on the handheld. Those remain
spare-card acceptance work.

## Retained historical evidence

The November 16 native integration build
`20261116T030615312119Z-9c96e960` produced session `0.2.0-1` and Store `0.1.0-1`.
Its six native CTest targets and nine disposable dispatcher/dpkg lifecycle
checks passed; the live builder database remained unchanged. Its original
scope did not qualify the final Zero APT closure or offline image activation.
The [native integration workflow](tyrell-zero-native-integration.md) and
[implementation record](../research/tyrell-zero-implementation.json) preserve
that evidence as recorded.

The original foundation build `20261116T023454094402Z-0531c7d1` produced session
and power-policy `0.1.0-1`, with native state/recovery and disposable packaging
tests. Its power-policy DEB remains a selected baseline input. Files-only
foundation lifecycle tests used isolated dpkg roots and did not prove dependency
closure; the current runtime qualification uses a complete offline APT assembly.

## Next acceptance gates

The November 23 builder was returned to `Stopped` with 3.76 GiB free. On
November 24 it was backed up and expanded to 160 GiB for image construction.
Fresh jobs still require their measured capacity check. Retained roots and
qualification artifacts are preserved.

Z3 file construction/export and actual stage2 recovery have passed. The user
selected file-image validation for this increment. Next are Z4 spare-card setup,
session/Store and all protected hardware rows, then Z5 settled-memory/pressure
comparison and Z6 battery-policy acceptance. Disk-footprint measurements alone
do not complete those runtime gates.

The [revision 3 plan](tyrell-zero-implementation-plan.md) remains the full target.
Existing desktop-source and stock-derived image interfaces remain available.

The [Gh0st adoption plan](gh0st-adoption-plan.md) now has F1's
[compatibility ledger](compatibility-matrix.md) and
[scoped CI](continuous-integration.md). It separates historical exact artifacts
from current source checks and keeps required skips and physical gates visible.
Shared UI/help, the Status idle/lifecycle pilot, offline Chess lifecycle and
[immutable candidate/promotion tooling](immutable-candidates.md) now have source
implementations and automated checks. The separate Catalog frontend is also
implemented. [F2/H1 observation tooling](baseline-observations.md) now prepares
bounded baseline measurements and the [backlight investigation](backlight-investigation.md).
App device acceptance, physical H1 reproduction and Z4/Z5/Z6 remain separate;
these increments add no image or hardware acceptance.
