# Tyrell upstream candidate integration plan

Plan revision 1, November 30, 2026. Status: **planned; no candidate implemented
or qualified by this plan**.

Base preparation now implements OBS1's immutable November reference and bounded
boot observations, plus BSP1's inactive descriptor/capture/replay boundary.
Their [software scope and remaining gates](tyrell-zero-base-preparation.md)
are separate from upstream feature integration, real BSP builds and physical Z4.

Integrate the useful CardPuterZeroOS work through Tyrell's existing build checks,
optional C++ app library, observation tools and frozen image pipeline. Keep the
November 25 image as the unchanged physical baseline. Software work can proceed
while Z4 is pending; live hardware changes need recorded baseline behavior and
working recovery first.

This extends the [Gh0st adoption plan](gh0st-adoption-plan.md) using the
[November 30 review](gh0st-upstream-review-2026-11-30.md). The reviewed upstream
sources remain main `8b946e4090f4c598c9a0c4a3dc2b003950366534` and dev
`03422bde873915c949bdd4c437349abefb0fe133`. Dev-only ideas remain explicitly
experimental; a moving branch or test-build asset is never a build input.

## Product decisions

The default Tyrell OS continues to use original M5 APPLaunch, native greetd/PAM,
the guarded Store and the complete supported hardware stack. Integration should
improve that product without requiring a replacement shell or another app runtime.

| Candidate | Selected treatment |
| --- | --- |
| Implicit app dependencies | Add offline source analysis and frozen-runtime qualification to the build chain |
| Current Gh0st shell | Support a bounded legacy lifecycle subset in explicitly enabled experimental app builds |
| Boot milestones | Extend observation tooling; pair software timing with physical first-frame observations |
| Orderly side-switch shutdown | Prepare a separate BSP candidate and qualify it against recorded baseline behavior |
| Zero-duty backlight patch | Prepare source review; build a correction only if the M5-owned dark failure reproduces |
| Bluetooth changes | Adopt relevant test scenarios first; add backend/UI code only for a demonstrated Tyrell gap |
| Low-memory notification | Defer implementation until measurements identify useful disposable caches |
| Panel overlays | Defer without a Tyrell ownership/use-case requirement; retain the upstream unbind fix in any later driver audit |
| Account groups | Verify actual provisioned/migrated session groups in Z4; current Wizard already represents `users` |
| Root-app grants, runtime APT extras, replacement shell and broad session overrides | Exclude from this integration scope |

Build-time audits do not ship a daemon. Optional shell support remains off in
normal M5 packages. Gh0st protocol compatibility does not enable Video's managed
handoff, linked LAN, new Store approvals or additional default-image apps.

## Delivery sequence

Each row is a proposed, reviewable work package. Paths described as new below
do not exist yet; no new CLI is claimed to be available.

| Order | Work package | Depends on | Completion gate |
| --- | --- | --- | --- |
| 1 in parallel | DEP1 source dependency audit | Pinned source/package inputs | Deterministic report with reviewed unresolved findings and meaningful negative fixtures |
| 1 in parallel | LINK1 shell contract and peer fixtures | Pinned old/new upstream peer behavior | Explicit supported subset and fixtures that demonstrate capability handling |
| 1 in parallel | OBS1 November reference and boot observations | Exact November evidence/contract | Old references preserved; new observations correctly bound and limited |
| 2 | DEP2 assembled runtime resolution | DEP1 and retained frozen inputs | Missing-provider failures demonstrated and resolved in disposable ARM64 roots |
| 2 | LINK2 bounded adapter and Status pilot | LINK1 | Default M5 and separate experimental Status checks pass |
| 2 design and offline preparation | BSP1 strict variant plumbing | Source/driver audit; existing image contracts | Baseline rejection checks preserved; exact variant capture/replay/verifier coverage |
| 3 | LINK3 existing offline consumers | LINK2 | Per-app software and exact-package evidence; physical claims remain separate |
| 3 | PWR1 orderly switch candidate | BSP1 plus recorded baseline and recovery prerequisites for live trials | Actual cutoff/shutdown behavior and full final hardware acceptance |
| Conditional | DARK1 narrow backlight candidate | BSP1 plus reproduced baseline dark failure | Optical behavior and complete final candidate regression |
| Release | Select and seal accepted payload | Evidence for the components actually selected | Existing immutable candidate and promotion requirements pass |

DEP1, LINK1 and OBS1 are the first implementation queue. DEP2 and LINK2 can then
progress independently. Source audits and fixtures for BSP1/PWR1 can run before
device testing; driver activation and physical trials cannot inherit that proof.
The first hardware-supported alpha may use the baseline if it passes its gates;
optional integrations need not delay it.

## DEP1 Source dependency audit

Adapt the useful analysis from upstream `59f1f9ec` into a small report-only tool,
proposed as `scripts/ci/runtime_dependencies.py`, with its provider map beside
the implementation and tests under `scripts/ci/tests/`.

Inspect explicitly selected source files and verified DEB payload/control
scripts. Start with Tyrell packages and selected vendor runtime roots. Use
bounded command/import patterns and a reviewed provider map; never import the
examined Python or execute scripts discovered by scanning. Exclude generated
and vendored content deliberately. Dynamic/ambiguous references remain findings.

The report binds scanner/map/exception hashes, full source and worktree identity,
and selected package name/version/architecture/size/SHA-256. Findings retain
file identity, location, observed command/import, proposed provider and evidence.
Distinguish resolved, unresolved, needs review and documented nonrequirement.
Exceptions bind exact inputs and reasons; stale exceptions fail. An empty report
is not a claim of complete dependency closure.

Test real distinctions: executable calls versus comments/strings, optional
platform paths, maintainer scripts, absolute commands, relative/dynamic imports,
unsafe archives, tampered inputs and stale exceptions. DEP1 performs no APT,
downloads, installation or lock writes. Report incremental size where known;
do not inherit upstream's generic size threshold as Tyrell policy.

Use the existing source identity/report facilities in
[`scripts/ci/run.py`](../scripts/ci/run.py). Changes under `scripts/ci/` already
select all suites. Any new input outside those paths must receive explicit
scope coverage rather than falling through the docs-only research rule.

## DEP2 Frozen runtime resolution

Extend the existing disposable-root work in
[`builder/zero-lock.py`](../builder/zero-lock.py) and
[`builder/zero-lock-guest.py`](../builder/zero-lock-guest.py). Reuse the verified
repository, retained stage2 root, custom DEBs and installed-runtime inventory.
Resolve command paths, providers and modules against that assembled runtime.
Run only explicitly reviewed, bounded probes in the disposable root.

If a proposed addition needs APT simulation, give it private state and only the
frozen repository. Emit the proposed transaction and missing frozen bytes;
never install into the persistent builder or fetch a moving equivalent. A
required unresolved dependency blocks qualification of the affected candidate.
Optional/nonruntime findings need a reviewed disposition, not a silent waiver.

Bind runtime reports to the exact source audit, profile, APT lock/repository,
custom DEBs and installed inventory. Add that evidence to new captures only
after deliberately extending the qualification contract. Do not edit old
receipts. Preserve existing ELF/resource checks and the Store's empty dependency
catalog; package additions require an explicit frozen base selection.

Demonstrate a real missing-tool/import failure and its resolution in an isolated
Debian ARM64 runtime. Changed dependency selections require fresh source/runtime
qualification and, when shipped, a new image plus affected Z4/app acceptance.

## LINK1 and LINK2 Bounded shell interoperability

Extend [the shell contract](shell-link-status.md) and add pinned peer fixtures
under `packages/tyrell-app-common/tests/fixtures/` before changing the transport.
Keep the old `a52c5d7` peer as a separate target.

The first adapter should continue advertising `hello\t1` with a 512-byte
supported message limit, while accepting validated greetings from the pinned
v1 and v2 shells. Upstream gates file/open and long-message delivery on the app
advertising v2. Demonstrate that behavior with pinned peer fixtures and an
actual pinned-shell interoperability check before accepting the new target.
Label support as the **legacy lifecycle subset on the pinned v2 shell**.

Do not advertise complete v2 support, add an 8 KiB parser or implement file/path
delivery without an app feature and its own contract. Unknown verbs and oversized
messages must be ignored as whole packets without granting resource ownership;
unknown or contradictory greetings retain a defined fail-closed policy.

Change the existing
[`shell_link.hpp`](../packages/tyrell-app-common/include/tyrell/app/shell_link.hpp),
[`shell_link.cpp`](../packages/tyrell-app-common/src/shell_link.cpp) and
[`transport tests`](../packages/tyrell-app-common/tests/shell_link_test.cpp).
Preserve descriptor ownership/credential checks, strict UTF-8, ancillary-FD
handling, bounded input/output work and link-loss behavior. Test greetings,
repeat/contradiction, 512/513/8192-byte packets, truncation, unsupported messages
and valid lifecycle commands following discarded packets.

Use Status as the pilot. Add missing regressions for startup pause, a pause not
processed until after a stop, delayed/backpressured acknowledgement, superseding
resume, stale-ack cancellation, awake-state ordering and loss in every phase.
Require no hidden render/input/telemetry activity and a complete fresh redraw on
resume. Keep existing correct policies when the tests already cover them.

Existing CI builds default-off Status and a separate enabled pilot. Shared-library
changes already select all nine suites. Required Linux/native checks must pass
without skips; fake-shell success is software evidence, not physical compatibility
or a hard 100 ms handoff guarantee.

## LINK3 Per app adoption and reusable idle behavior

After the Status contract passes, exercise the existing offline Chess, Sandline
and Beacon consumers against the adapter. Change each app only where its own
tests expose a gap. Keep authoritative clocks, AI cancellation, saves, input
resynchronization and suspension policy app-owned.

Use upstream `hold_screen`/`hold_reads` as specifications for missing tests or
small local primitives: suppress irrelevant wakes, preserve write progress,
handle EOF/cancellation and repaint on release. Status already has much of this
behavior; do not add a second runtime or change key bindings to copy the SDK.
LAN interruptions keep their existing terminal policy; deferred network events
cannot resume an ended match.

Update the compatibility ledger with exact source/build/peer identities and
software-only results. Version changed distributable packages and retain normal
M5 and explicitly experimental artifacts separately. Physical promotion requires
original-M5 acceptance plus the exact selected Gh0st launch/pause/resume/loss
scenarios. Video's D1-D5 candidate stays on its independent ownership/finality
track; the new peer greeting does not satisfy it.

## OBS1 Reference selection and boot measurements

[`scripts/observe/records.py`](../scripts/observe/records.py) currently binds
the older baseline/control pair. Add explicitly named, immutable evidence and
hardware-contract references for the November image and future qualified
variants, preserving existing plans and validation. Do not let an arbitrary
edited manifest relabel a previous run. The unbuilt November matched control
must remain unavailable as a comparison target.

Extend the existing collector/report format for read-only systemd monotonic
milestones and recorded manual first-frame/input events. Record evidence/tool
hashes, boot ID, setup versus configured boot, measurement bounds and missing
fields. No new polling service, splash owner or boot-order override is needed.
If instrumentation changes a package, identify it as a new instrumented artifact.

Validate reference mismatches, stale evidence, missing journals, reboot/session
changes and timestamp ordering. Service/process start must never be labelled
physical display readiness. Systemd timing excludes firmware time. Run actual
observations through the [November Z4 checklist](tyrell-zero-nov25-z4-checklist.md).

## BSP1 Explicit hardware variants

A new profile JSON alone cannot select these drivers. Current
[`image/profiles.py`](../image/profiles.py),
[`builder/zero-bsp-check.py`](../builder/zero-bsp-check.py) and
[`image/verify-zero.py`](../image/verify-zero.py) enforce fixed pins, module
inventories and the original power-fail driver.

Add strict opt-in variant support through the existing pipeline, proposed under
`image/bsp/variants/` and `image/bsp/patches/`. Baseline selection must retain
today's exact checks. A variant names reviewed replacements, not an arbitrary
module allowlist or a verifier bypass.

Capture the base BSP, exact patches and ordering, aggregate source/build identity,
kernel and matching headers, complete module/overlay/firmware output identities,
load/binding policy and license/source materials. Keep kernel `6.18.39` initially;
do not combine a kernel upgrade or controller firmware change with the first
driver candidate. Preserve every other native capability.

Extend source preparation, input capture, two clean disposable BSP rebuilds,
runtime compatibility locks, offline activation and independent image verification
together. Use separate work/lock/export identities for variants. Reject mixed
ABI, missing or changed patches, stale receipts, incomplete hardware trees and
unintended driver owners. Prove existing stock/full-source and baseline Zero
validation still enforce their original contracts.

## PWR1 Orderly switch shutdown

Port the reviewed `2b55d7ad` behavior through BSP1. Replace the old power-fail
GPIO/IRQ and module-loading ownership coherently; never load a new power driver
alongside `powerfail_suo` and hope they cooperate. Package construction must not
write controller registers, load modules or activate policy in the builder.

Exercise actual transition code with stubbed I2C/shutdown callbacks or a suitable
kernel harness: switch bounce/reversal, repeated edges, I2C errors, timeout,
fallback and shutdown ordering. A separate model alone cannot prove the driver.
Verify exact modules and binding policy in the exported file image before boot.

For live trials, first demonstrate backup/reference-card recovery and the
baseline boot/storage/session prerequisites, and record the original switch
scenario. If that row fails, preserve the failure and test the isolated correction;
requiring the same failed baseline row to pass first would be circular. Other
unresolved prerequisites must be addressed before a trial that depends on them.

Use a disposable spare for normal, delayed and hung shutdown, representative
write/media/network workloads, real cutoff, repeated boots and filesystem-health
checks. Record every intervention. A clean log or SysRq request alone is not a
data-loss guarantee. Final promotion needs the complete selected hardware,
session, app/Store and recovery acceptance on the exact candidate.
Z5/Z6 are not prerequisites for a shutdown-correctness fix; resource or battery
claims still require their own comparisons.

## DARK1 Conditional backlight correction

Review and prepare `d7506316` separately from PWR1. Reproduce a real M5-owned
dim/dark/wake fault on the November image using H1's method before selecting the
patch. If the baseline works, record that outcome and omit the correction.

Use BSP1 to test the narrow zero-duty PWM change on the matching ABI, without
a global brightness watcher or an unrelated panel rewrite. Check errors,
zero/nonzero transitions, original M5 app return, shutdown/suspend/wake and
abnormal exit. Optical observations and full final hardware regression are
required; module metadata or a userspace fixture cannot prove darkness.
Initially build/test it separately from PWR1. If both are selected, give their
combination a new captured identity and repeat interaction/full acceptance.

## Release selection and remaining candidates

The [immutable candidate workflow](immutable-candidates.md) remains the delivery
path. Select only accepted changes for each release; audits and optional shell
builds do not automatically enter the OS payload. Resolve findings into explicit
package selections, regenerate affected locks/receipts, build and independently
verify a fresh image, and test the exact exported bytes. Preserve all historical
inputs, comparison images and failed attempts.

Use scoped checks during development and the complete nine-suite source and
candidate evidence required by R1 for promotion. Hardware-supported alpha requires
reviewed Z4/app acceptance; optimized power or battery claims additionally require
Z6. New resource comparisons need a control matched to the selected BSP/apps.
Retain component attribution and GPL source obligations for reused driver code.

Bluetooth initially adds timeout/reconnect/refusal/output-route test scenarios
to Z4; actual timer expiry and Settings crash cleanup need physical observation.
Implement missing behavior only when a Tyrell-owned surface needs it, preserving
the active seat and speaker/TRRS/HDMI routes. PSI/cache work waits for measured
pressure and safe disposable caches. Panel overlays, broad root grants, runtime
APT extras, global audio parking and replacement-shell services remain outside
this queue; revisit them only with a separate concrete requirement and design.
