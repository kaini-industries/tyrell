# CardPuterZeroOS integration review November 30 2026

CardPuterZeroOS has useful new dependency-audit, lifecycle and hardware work.
The best immediate software candidates are an offline audit of implicit app
dependencies and explicit compatibility work for the optional shell link.
Orderly physical-switch shutdown is the most important new hardware investigation.
Keep the November 25 Tyrell image fixed for Z4; adopting these changes creates
separate source/package/image qualification tasks.

Three fresh agents independently reviewed history/builds, hardware, and app
lifecycle/security. This is a source review and recommendation; no upstream
code was executed or integrated, and no device was accessed.

The [implementation plan](upstream-candidate-integration-plan.md) defines the
selected adaptations, proposed work packages, dependencies and acceptance gates.

## Reviewed source and coverage

| Reference | Pinned identity and status |
| --- | --- |
| Previous Tyrell review | `a52c5d78dbeab6dc7fc8e21604b7bbe05d7a35e5` |
| Upstream main | `8b946e4090f4c598c9a0c4a3dc2b003950366534`, November 29 |
| Tagged release | [`v0.5.2`](https://github.com/therezor/CardPuterZeroOS/releases/tag/v0.5.2), published November 29; described as beta, GitHub prerelease flag false |
| Upstream dev | `03422bde873915c949bdd4c437349abefb0fe133`, reviewed separately |
| Development image | [`test-build`](https://github.com/therezor/CardPuterZeroOS/releases/tag/test-build), published November 30; prerelease and mutable, not a pinned release identity |
| Tyrell comparison | Current source `625aef4` and selected [November image profile](../image/profiles/tyrell-zero.json); exported image remains source `9b2f09c9` |

The [previous-pin to main comparison](https://github.com/therezor/CardPuterZeroOS/compare/a52c5d78dbeab6dc7fc8e21604b7bbe05d7a35e5...8b946e4090f4c598c9a0c4a3dc2b003950366534)
contains 258 commits. Complete recursive trees reported 470 changed file-path
entries: 233 added, 17 removed and 220 modified; renames count as deletion plus
addition. The compare endpoint returns only 300 files, so its file list alone
does not establish complete coverage. Main to dev adds 21 commits. Detailed
inspection focused on the candidates below rather than every changed line.

Tyrell retains the original M5 launcher, BSP `a3fd3e8`, kernel
`6.18.39+rpt-rpi-v8`, native greetd/PAM session and guarded exact-package Store.
Gh0st uses a different `6.18.60` kernel build. A shared BSP source revision does
not make compiled modules interchangeable. The earlier H1/H3 audit's September
Tyrell BSP remains historical evidence, not this refreshed candidate.

## Recommended next software tasks

### Audit implicit app dependencies offline

**High value, independent of physical testing.** November 28 commit
[`59f1f9ec`](https://github.com/therezor/CardPuterZeroOS/commit/59f1f9ec3822d359ee0b3656897bd63c0f8e3eb3)
adds a scanner in
[`os/store/mirror.py`](https://github.com/therezor/CardPuterZeroOS/blob/8b946e4090f4c598c9a0c4a3dc2b003950366534/os/store/mirror.py).
It maps allowlisted shell commands and Python imports to Debian packages,
excludes vendored sources, checks installation in a private APT root and records
extra-dependency findings and size limits. This catches assumptions such as
calling `amixer`, `gpg` or archive tools without declaring them.

Adapt the analysis into Tyrell's qualification reports. Bind findings to exact
app/source bytes, review each provider, and resolve approved additions through
the frozen image closure. Check missing commands/imports, false positives,
scripts, dynamic modules and final isolated runtime behavior. Heuristics
supplement existing ELF/resource/runtime checks; they cannot prove complete
dependency closure.

Do not adopt Gh0st's best-effort runtime installation of extras. Tyrell's
[guarded Store](../packages/tyrell-zero-store/README.md) has an empty dependency
catalog and rejects dependencies requiring an unqualified base change. Signed
discovery also remains separate from installation authority.

### Qualify optional shell protocol compatibility

**Required before advertising current Gh0st compatibility.** Main's
[`link.rs`](https://github.com/therezor/CardPuterZeroOS/blob/8b946e4090f4c598c9a0c4a3dc2b003950366534/crates/gh0st-core/src/link.rs)
uses protocol 2; the shell sends `hello\t2` without downgrading its greeting for
an older app. Tyrell's
[`ShellLink`](../packages/tyrell-app-common/src/shell_link.cpp) accepts only
`hello\t1` and disconnects on another hello version. Updating the upstream pin
alone therefore breaks the enabled optional link. Normal M5 builds keep it off.

Define a supported version/subset and test v1/v2/unknown greetings, packet sizes
and truncation, malformed messages, UTF-8 and descriptor handling before changing
the parser. Add pinned fake-shell cases for delayed acknowledgement, queued
pause/resume, backpressure, disconnect and fresh input after restoration:

- [`ccbb39ac`](https://github.com/therezor/CardPuterZeroOS/commit/ccbb39acd9ed802e721702e0625938ada7982ba0)
  remembers that pause was sent even if acknowledgement is late, so resume is
  still delivered.
- [`c464de1e`](https://github.com/therezor/CardPuterZeroOS/commit/c464de1ec739e87b8ef446f039f4819bb0310223)
  retains messages received while waiting for `paused`, including awake-state
  changes.
- [`0b423f70`](https://github.com/therezor/CardPuterZeroOS/commit/0b423f70aec7d5a1ff3500771ef4c69b5ec64df7)
  stops paused apps reading network events and reconciles changes on resume.

The first two are shell-side repairs; all three provide useful regression
specifications.
Tyrell already handles several repeated/superseding pause/resume cases; compare
coverage before adding implementation. Its LAN policy ends interrupted sessions;
do not resume stale queued match traffic by copying network deferral behavior.

November 27 SDK commit
[`ef358567`](https://github.com/therezor/CardPuterZeroOS/commit/ef358567f4484a9f8d826c1596126096903ecfc9)
adds `hold_screen` and `hold_reads`. Useful mechanisms include suppressing
screen-only wakeups, repainting fully after release, preserving queued writes
and avoiding HUP spin during read holds. Status already suppresses hidden
telemetry/input/rendering; borrow missing deterministic tests or small primitives
where another app needs them. Preserve existing keyboard bindings and runtime.

Protocol 2 is **not** Tyrell Video's separate D1-D5 software handoff candidate. Main still
uses a 100 ms pause wait followed by process stopping. A paused response or
redraw suppression does not establish helper, KMS, audio or VT finality. Keep
[Video admission closed](video-qualified-integration.md) until its separate
shell/service/driver and physical requirements pass. No shell pin update
qualifies linked LAN or existing development binaries.

### Measure boot milestones before changing ordering

**Useful measurement work, currently dev only.** November 30 commit
[`7969f53e`](https://github.com/therezor/CardPuterZeroOS/commit/7969f53e14b129e67e10104964291a0a7dc74b04)
records systemd monotonic milestones and emits readiness after the shell's first
flush. Its
[`measurement script`](https://github.com/therezor/CardPuterZeroOS/blob/03422bde873915c949bdd4c437349abefb0fe133/scripts/measure.sh)
can inspect milestones with persistent journaling disabled.

Adapt read-only boot-state, Wizard/session and launcher-start measurements.
Supervisor startup is not proof that APPLaunch drew a usable frame; pair
timestamps with physical first-frame/input observations. Separate first setup
from configured cold boot. Systemd timestamps exclude firmware time, and
upstream boot-speed figures do not transfer to Tyrell.

Do not copy its full `systemd-user-sessions.service` replacement, lingering
`user@1000` ordering or framebuffer splash takeover. Tyrell's direct local
greetd/PAM session has different boot and ownership dependencies.

## Hardware candidates after baseline acceptance

### Investigate orderly shutdown from the side switch

**High-priority investigation, separate BSP candidate.** November 26 commit
[`2b55d7ad`](https://github.com/therezor/CardPuterZeroOS/commit/2b55d7ad17e8c875d453cfde7e8fbed740c36b76)
adds a
[`power driver`](https://github.com/therezor/CardPuterZeroOS/blob/8b946e4090f4c598c9a0c4a3dc2b003950366534/os/kernel/gh0st-power/gh0st-power.c)
that extends the controller cutoff window, requests orderly shutdown, and
shortens the window during kernel poweroff, with a bounded emergency fallback.
The selected
[`M5 power-fail source`](https://github.com/m5stack/m5stack-linux-dtoverlays/blob/a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4/modules/CardputerZero/powerfail_suo.c)
uses a remount-read-only path rather than equivalent full userspace shutdown.

First record actual November-image behavior in the power-fail Z4 subcase. A
later driver candidate must match Tyrell's kernel/controller, preserve recovery,
and pass disposable-card tests for normal/delayed shutdown, active workloads,
switch bounce/reversal, I2C failure, real cutoff and next-boot filesystem health.
Upstream reports physical timing; the reviewed commit adds no power-driver
automated suite and provides no Tyrell data-loss guarantee.

### Revisit the dark state PWM correction conditionally

**Promising narrow H1 candidate, dev only.** November 30 commit
[`d7506316`](https://github.com/therezor/CardPuterZeroOS/commit/d75063163c399745170193a2e88a4d4834c2e94e)
adds a
[`PWM backlight patch`](https://github.com/therezor/CardPuterZeroOS/blob/03422bde873915c949bdd4c437349abefb0fe133/os/kernel/m5-patches/pwm_bl_m5stack-dark.patch)
that keeps PWM enabled at zero duty for brightness zero, shutdown and suspend.
Module-version detection lets Gh0st use zero with that driver; its fallback
retains the earlier lowest-brightness workaround.

Follow [H1's reproduction procedure](backlight-investigation.md) with the current
November pins before choosing a fix. Upstream
[issue 22](https://github.com/therezor/CardPuterZeroOS/issues/22) includes a report
that stock dark behavior works, so a Gh0st fault is not a Tyrell diagnosis.
Require optical dark/dim/wake, original M5 launch/return, shutdown/reboot,
error paths and full hardware regression on an exact rebuilt candidate.
Userspace fixtures prove selection logic, not darkness or battery savings.

### Borrow Bluetooth scenarios without replacing seat policy

November 27 commits
[`4fcddf31`](https://github.com/therezor/CardPuterZeroOS/commit/4fcddf317ed8dd1d9f92e9a1870d2e44ff640870)
and
[`4705840d`](https://github.com/therezor/CardPuterZeroOS/commit/4705840dbb6df98fbddeb1ffa3fab90d7b93b015)
add pairing/reconnect/audio behavior and set a pairable timeout before enabling
pairability. Useful scenarios include refusal, timeout, reconnect, output
selection and all aliases of hold-required destructive actions. Existing fake
tests verify pairing order, refusal, scan persistence and hold-to-forget; the
timeout write order does not prove actual expiry or cleanup after a crash.

Tyrell already locks the Bluetooth audio plugin and requires an active local
seat. Gh0st's workaround disabling WirePlumber seat monitoring has no demonstrated
need here. First test existing M5 Bluetooth with speaker/TRRS/HDMI routes and
Wi-Fi coexistence. Reuse behaviors/tests if Tyrell later owns that interface;
fake-BlueZ tests do not establish audible playback or physical reconnect.
Its output parser also labels every ALSA sink as Speaker; do not copy that
assumption for Tyrell's HDMI routing.

## Secondary ideas and changes to defer

- **Memory-pressure notifications:**
  [`b574d9f2`](https://github.com/therezor/CardPuterZeroOS/commit/b574d9f2e8fb5a9995c3e521169fd872d8b89c02)
  adds event-driven PSI monitoring and low-memory callbacks. Consider bounded,
  disposable cache eviction after measurements identify a need. Verify PSI
  support and permission/error behavior; preserve game/save state and the
  existing session architecture.
- **Panel overlays:**
  [`729bab85`](https://github.com/therezor/CardPuterZeroOS/commit/729bab859bee49a88e48abfbbb8a2656e031dbe1)
  adds overlay composition; subsequent
  [`52362a7a`](https://github.com/therezor/CardPuterZeroOS/commit/52362a7a9680607626b364f398905c43625e0032)
  clears stale overlay slots during unbind, preventing a later double free.
  Carry the fix if an experiment imports that driver. Tyrell has no current
  need for a global shell overlay owner. TE/PRESENT/fast-copy work already
  existed at the prior pin; it is not a new gain from this review.
- **Account groups:**
  [`dbfb47fa`](https://github.com/therezor/CardPuterZeroOS/commit/dbfb47fa39641074ae54dfc93bc419424141aee2)
  restores `users` membership for vendor `root:users` sockets. Tyrell's retained
  [Wizard fixture](../packages/tyrell-zero-session/wizard/tests/fixtures/wizard_service.cpp)
  already includes it. Verify actual provisioned/migrated session groups in Z4;
  do not add another account-migration implementation on this evidence alone.
- **Root-app grants and broad Store compatibility:** these alter privilege,
  installation and sandbox policy. They need their own design and do not fit
  the current exact-byte guarded Store scope as a compatibility shortcut.
- **Folders, replacement shell, terminal, file browser and media stack:** these
  are largely Gh0st product expansion. The adoption plan preserves M5 and
  Tyrell's apps; they do not close the pending image hardware gates.
- **Snapshot-expiry configuration:** Tyrell already replays frozen package
  bytes and records authentication evidence. Do not copy a global expiry bypass
  or relax verification merely because upstream needed a build fix.
- **Audio parking:** moving stopped apps' Pulse streams to a null sink may
  support a later idle experiment, but asynchronous global routing/restoration
  must join Tyrell's authority accounting. It does not qualify Video handoff.

## Evidence and reuse boundaries

Upstream's November 29
[CI](https://github.com/therezor/CardPuterZeroOS/actions/runs/46306355836),
[image](https://github.com/therezor/CardPuterZeroOS/actions/runs/46307259264) and
[APT](https://github.com/therezor/CardPuterZeroOS/actions/runs/46307259258) runs
succeeded. That supersedes the earlier failed run as a statement about those
specific newer runs. Publication still lacks a dependency on the complete
CI/compatibility result and smoke execution; reviewed workflow path filters also
omit shared `native/**` source. Floating build-tool APT installs remain despite
a pinned container base. Copying those workflows would weaken Tyrell's
candidate/source/evidence binding.

The repository's own code has an
[MIT license](https://github.com/therezor/CardPuterZeroOS/blob/8b946e4090f4c598c9a0c4a3dc2b003950366534/LICENSE).
Kernel files have their own GPL declarations; preserve applicable notices and
corresponding source when adapting them. Upstream's
[image-build documentation](https://github.com/therezor/CardPuterZeroOS/blob/8b946e4090f4c598c9a0c4a3dc2b003950366534/docs/image-build.md)
also records incomplete redistribution/source-offer documentation for bundled
Raspberry Pi and M5 packages. An upstream downloadable image is not a substitute
for Tyrell's component provenance and release qualification.

Start with a report-only dependency-audit proposal and protocol-compatibility
tests as separate increments. Perform the pinned-image
[Z4 checklist](tyrell-zero-nov25-z4-checklist.md) before selecting live hardware
corrections. Each later change keeps its own exact artifact and acceptance
records; this review grants no candidate hardware or release status.
