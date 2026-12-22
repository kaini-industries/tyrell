# Refreshing the native Zero cohort

`builder/zero-native-cohort.py` stages freshly built session packages and their
source, runtime and pipeline evidence without temporarily replacing selected locks.
The unchanged-native tooling and splash binders retain their narrower scopes.
This workflow requires the baseline OS, launcher/SDK/BSP pins and exact Status,
power-policy and Store package bytes to remain unchanged. A Store byte change
requires separate investigation and version coordination.

The [current status record](../research/tyrell-zero-native-cohort-2026-11-30.json)
now records the selected session `0.3.2-1` cohort. The fresh ARM64 Wizard and
session/Store integration passed all three suites, seven session/two Store
CTest targets and nine Store lifecycle checks. After the authorized APFS reset,
a fresh frozen seed reproduced the exact stage0/1/2 inventories of 206/239/943
packages. Its replacement runtime capture and fresh activation then passed.

The selected [pipeline proof](../research/tyrell-zero-native-cohort-qualification-2026-12-01.json)
binds 24,520 activation checks, all six Linux ARM64 suites (656 tests, zero
skips), 35 runner failure checks, current captured preparation and two identical
BSP replays of 16 modules and 391 overlays each. APT, Status, power-policy and
Store package bytes and vendor/SDK/BSP pins remain unchanged. The sole installed
package version change is session `0.3.1-1` to `0.3.2-1`. Guarded selection
preserved all five previous locks under
`artifacts/tyrell-zero-diagnostic-rebuild-20261201/previous-selected-locks/`, and
the authoritative profile reports source build readiness.

A fresh base image on Garage passed 24,539 independent file-image checks and
export verification. Its additive development diagnostic is also built and
exported, with 34 Linux diagnostics tests (zero skips), an exact four-file/two-link
delta and unchanged boot/package bytes. See the [diagnostic identity and test
guide](tyrell-zero-diagnostic-2026-12-01.md). The separate independent diagnostic
artifact audit passed all 43 checksum entries and a full standard-XZ payload
check. Physical testing remains pending; hardware, full Z4, release and battery
acceptance are not claimed. The earlier storage-related failed
capture remains failed evidence, and its previous status bytes are preserved under
`artifacts/tyrell-zero-diagnostic-rebuild-20261201/status-before-cohort-reconcile/`.
The [storage reset record](build-storage-validation.md) distinguishes the erased
old guest filesystem from the fresh seed and builder. Its bounded checks do not
establish long-term drive reliability.

The five candidate subjects are SOURCE, BUILD, APT, APPS and COMPAT. Their
descriptor names every regular file by repository-relative path, SHA-256 and
size. Source code and evidence still resolve inside the real checkout. Candidate
capture is for pre-image qualification; host and guest launch guards reject it
as an executable image job. Normal image builds require canonical selection.

`finalize` and `bind` require absolute, canonical paths for their evidence
files; relative paths or symlinked aliases are refused. Replace
`/ABSOLUTE/CHECKOUT` below with the real checkout path. Keep those evidence
files inside that checkout, even when repositories and VM storage use Garage.

1. Coordinate a new session version, then run the maintained offline native
   build and integration. Keep both artifact/job directories:

   ```sh
   python3 builder/zero.py build-wizard
   python3 builder/zero.py build-integration --wizard-artifacts artifacts/tyrell-zero-native/NEW_WIZARD_JOB
   ```

2. Run `builder/zero-lock.py capture` with the new integration artifacts and the
   retained seed inputs. Omit `--write-locks`. The actual capture keeps the old
   canonical lock identities as invocation history. It does not claim those old
   subjects were transferred to the guest or qualify the new candidate yet.

3. Stage candidate subjects into a fresh directory whose parent already exists:

   ```sh
   python3 builder/zero-native-cohort.py candidate \
     --capture-artifacts artifacts/tyrell-zero-locks/NEW_CAPTURE \
     --wizard-artifacts artifacts/tyrell-zero-native/NEW_WIZARD_JOB \
     --integration-artifacts artifacts/tyrell-zero-native/NEW_INTEGRATION_JOB \
     --output-directory artifacts/NEW_CANDIDATE
   ```

   Staging verifies the real Wizard and integration job archives, source
   inventories, outputs, execution results and logs. It checks the prior
   selected proof still binds the old four source/runtime subjects and custom
   versions. Fresh APPS/COMPAT bytes become candidate subjects; APT retains its
   original bytes after semantic comparison with the new solver result. The
   provisional SOURCE is explicitly incomplete, and BUILD drops the stale
   pipeline pointer. `expected-locks.json` records all five old identities.

4. Qualify the fresh captured root with that context:

   ```sh
   python3 builder/zero-lock.py qualify-root \
     --guest-root /var/tmp/tyrell-zero-lock-NEW_CAPTURE/rootfs \
     --vendor-source /path/to/exact/pinned/pi-gen \
     --candidate-context artifacts/NEW_CANDIDATE/candidate-input-context.json
   ```

   The privileged handoff seals and verifies the selected runtime bytes before
   and after activation. Runtime metadata binds APT/APPS/COMPAT only. The
   execution witness separately preserves the initial descriptor and all five
   invocation subjects, avoiding a SOURCE/report hash cycle.

5. Finalize SOURCE in a second fresh directory using the actual successful root
   report and execution witness:

   ```sh
   python3 builder/zero-native-cohort.py finalize \
     --candidate-context artifacts/NEW_CANDIDATE/candidate-input-context.json \
     --runtime-report /ABSOLUTE/CHECKOUT/artifacts/tyrell-zero-root-qualification/NEW_QUALIFIER/image-verification.json \
     --runtime-metadata /ABSOLUTE/CHECKOUT/artifacts/tyrell-zero-root-qualification/NEW_QUALIFIER/image-metadata.json \
     --qualification-execution /ABSOLUTE/CHECKOUT/artifacts/tyrell-zero-root-qualification/NEW_QUALIFIER/qualification-execution.json \
     --output-directory artifacts/FINAL_CANDIDATE
   ```

   Only SOURCE changes between these contexts. Its new qualification date comes
   from the actual qualifier job's UTC identity; previous qualification details
   remain in history. The retained pi-gen stage2 source is identified as retained.

6. Use the final context for `builder/zero-tooling-prepare.py` and
   `builder/zero-tooling-tests.py` via `--candidate-context`. Supply the exact
   frozen repository and two-replay BSP inputs as their command help describes.
   Tests retain canonical files in their source snapshot and stage all five
   candidate subjects separately. The BSP replay reads candidate COMPAT. Require
   all six Linux ARM64 suites with zero skips, actual runner failure fixtures,
   current captured preparation and two identical baseline BSP rebuilds.

7. Run `builder/zero-native-cohort.py bind --help` to supply those fresh reports,
   the activation receipt and input archive, and the final context. Binding
   reconstructs the complete evidence graph and writes a new proof and BUILD
   proposal. It leaves all canonical locks untouched. Final proof file hashes
   exclude SOURCE/BUILD; its lock map binds final SOURCE/APT/APPS/COMPAT.

8. Select with the recorded old identities and a fresh backup directory:

   ```sh
   python3 builder/zero-native-cohort.py select \
     --build-lock-proposal artifacts/NEW_BUILD_PROPOSAL.json \
     --expected-locks artifacts/NEW_CANDIDATE/expected-locks.json \
     --previous-locks-output artifacts/NEW_COHORT_BACKUP
   ```

   Selection takes the shared builder lock, revalidates all evidence, checks and
   backs up all five old byte strings, then publishes APPS, COMPAT, SOURCE and
   BUILD last. APT stays unchanged. The authoritative profile gate must pass.
   Failure restores only files still containing this transaction's proposal
   bytes; unrelated, missing or redirected files are preserved while other
   owned files are rolled back. This serializes cooperating writers and does not
   promise filesystem-wide atomicity against arbitrary external writers.

After selection, build and independently verify a new exported image using the
normal Zero image workflow. New native/root/pipeline qualification does not
establish a file-image or physical Z4 pass. Keep the preserved stock recovery
route and the [observed diagnostic baseline](tyrell-zero-observed-baseline.md)
separate from new-image acceptance.
