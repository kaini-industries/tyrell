# Tyrell Zero baseline and BSP preparation

November 30, 2026. The base work adds exact November-image observation support
and an inactive BSP input-capture boundary. The November 25 image, selected
profile, package locks and historical receipts retain their original bytes.
Software preparation does not establish a physical boot or complete Z4.

The [local validation record](../research/tyrell-zero-base-preparation.json)
binds the selected implementation/test hashes and retained baseline inputs.
All 547 local fixture tests passed with zero skips: 65 observation, 322 image,
64 builder, 34 panel and 62 CI checks. This is macOS source-fixture evidence;
Linux ARM64 build/runtime and physical qualification remain separate.

The subsequent [baseline tooling refresh](../research/tyrell-zero-baseline-tooling-refresh-2026-11-30.json)
passed 515 Linux ARM64 tests with zero skips, 30 actual runner failure/interruption
assertions, fresh captured preparation and two disposable baseline BSP replays
(16 modules and 391 overlays each). The current verifier also passed 24,383
checks against the unchanged retained activated root. The builder package
database remained unchanged. These are separate scopes from the earlier 547
macOS checks; their counts are not a combined unique-test total.

The canonical build-input lock now selects that new tooling proof. Its prior
bytes and the historical November proof are retained; source, runtime and
package locks are unchanged. At that selection,
`image/profiles.py check --require-ready` passed for the baseline. That restored source build readiness without qualifying a
new image, a fresh native build/activation or physical hardware. That tooling
selection predates the subsequently observed [splash handoff defect](tyrell-zero-splash-handoff.md).
Its maintained activation-policy fix requires a new fresh-activation proof;
the earlier tooling receipt does not qualify that later source change. Current
source readiness remains pending refreshed qualification, including the account
shell provisioning fix identified during the diagnostic card's SSH check.

## November image observations

The [observation workflow](baseline-observations.md) now accepts
`prepare --reference zero-nov25`. It binds the 4 GiB raw image, export manifest,
source revision, retained evidence and all fifteen categories from the November
hardware contract. Existing `--profile zero` and `--profile control` plans keep
their original meaning and prepared bytes. A missing November matched control
cannot be replaced by the older control.

Collection remains explicit and bounded. `--boot-milestones` adds a fixed
read-only system-manager query and a small no-secret boot-latch observation.
Boot/session changes, missing services/properties, later invocations, deadlines
and cancellation remain visible. Software service timestamps never establish
the first usable frame or working input. Journal evidence and physical results
still require their own records.

Use the [recovery procedure](tyrell-zero-nov25-recovery.md) and
[Z4 checklist](tyrell-zero-nov25-z4-checklist.md) for actual card, provisioning,
hardware and recovery work. Keep execution details and private evidence in the
ignored `device-results/` tree. Record the operator's selected recovery route
and any explicitly skipped backup steps instead of claiming an unperformed
backup/restore rehearsal. Preserve the original card and controller firmware.

## Inactive BSP input capture

[`image/bsp/variant.py`](../image/bsp/variant.py) provides strict inspection and
deterministic offline capture/replay. The
[descriptor guide](../image/bsp/variants/README.md) defines exact baseline,
kernel/header, ordered patch, source/license, replacement and complete output
identities. No driver patch is selected or applied by this increment.

An explicit `bsp_variant` reference on a profile copy can describe proposed
inputs, but the profile reports `bsp-variant-unqualified`. Image preparation,
capture replay, baseline BSP replay and independent verification reject attempts
to use that descriptor as an enabled image. Editing a completion flag cannot
remove this boundary. Unselected inactive variant material stays outside the
baseline image input selection.

Capture checks complete declared hardware/header inventories, ARM64 module
headers, kernel-release markers and the declared single power-fail owner. It
does not establish actual patch application, compiler/header provenance, symbol
CRC compatibility, physical GPIO/IRQ ownership, successful driver binding or
runtime behavior. Those require the remaining build and device gates.

## Gates before driver integration

1. Select an exact reviewed driver/patch set and extend the coherent overlay,
   module-index and loading/binding policy support. Replace the original
   power-fail owner explicitly; never activate two competing owners.
2. Prepare verified source and matching kernel/header inputs, then perform two
   independent disposable builds and verify all resulting hardware-tree bytes.
3. Capture the frozen runtime, compatibility locks and offline activation, then
   independently verify a new exported file image. Keep its source/input and
   artifact identities separate from the November 25 baseline.
4. On an identified spare, use recorded baseline behavior and working recovery
   to test the exact candidate and all advertised hardware/app/session/Store
   scenarios. A recorded baseline failure may lead to an isolated fix once its
   recovery and relevant prerequisites pass.

An implementation proof intentionally becomes stale when its pipeline helpers
change. The maintained `builder/zero-tooling-prepare.py`,
`builder/zero-tooling-tests.py` and `builder/zero-tooling-bind.py` provide the
baseline-only refresh used above. They require current captured preparation,
the exact six Linux suites without skips, actual runner fixtures, two BSP
replays and a verifier recheck retaining the original activation identity.
Binding writes a new proof and proposal; selection separately checks the old
build-lock hash, preserves its bytes and requires authoritative profile
validation. The workflow refuses changed native/package/activation sources and
selected BSP variants. See the command help for required report paths.

The retained November image remains the selected hardware-test artifact.
Never rewrite historical receipt hashes to make new code appear qualified.
Inactive descriptor capture is not the completed BSP1 build/activation workflow.

The [integration plan](upstream-candidate-integration-plan.md) keeps dependency
audits and optional shell work independent from these hardware gates. Resource
or battery improvement claims additionally need a matched control and the
applicable Z5/Z6 evidence.

The diagnostic card subsequently completed the native Wizard and controlled
reboot, then reached APPLaunch. SSH password authentication succeeded but the
pre-created `pi` account retained pi-gen's disabled login shell. The maintained
Wizard patch now restores `/bin/bash` only for the selected UID 1000 owner after
successful migration; completion validates that shell before accepting the
account or readiness. Its 22 Wizard tests include compiled patched production
functions and failed updates followed by replay. Independent source review
passed. This does not qualify a new native package or image.

Keep the running card's one-time repair separate from the factory fix. The next
source-image qualification needs a coordinated session version (`0.3.2-1`), a
fresh offline Wizard build and native/Store integration, a new captured runtime
and compatibility cohort, fresh activation and independent verification, and
current tooling/image evidence. The splash-only activation binder deliberately
requires unchanged native inputs and cannot select this new cohort. Preserve
the November receipts and use a new guarded native-cohort selection workflow;
do not rerun the historical one-shot binder over retained evidence.
