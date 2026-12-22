# Tyrell Zero splash handoff diagnosis

November 30, 2026. **Status: the diagnostic reaches APPLaunch, and authenticated
SSH works after a recorded owner-shell repair. The
[observed development baseline](tyrell-zero-observed-baseline.md) now includes
live session/storage and reboot/cold-boot evidence, plus a separate Updates
failure. Full Z4 remains pending.**
The freshly written and independently verified November 25
card remained at the M5 logo for more than five minutes. Its retained journal
shows that Linux, native boot-state validation and Keyboard Guide started.
The observed failure is screen visibility during setup, rather than an
unestablished Linux boot. The original image remains frozen with that result.

The [sanitized diagnosis record](../research/tyrell-zero-splash-handoff.json)
binds the image, source revisions and hashes of private evidence. It contains
no machine identifiers, credentials or full journals. The selected image is
job `20261125T054827270121Z-dbd95ae2`, attempt 1, source
`9b2f09c9bdf8418558ca5e04d9f4dad0f8291fda`; its 4 GiB pre-boot readback matched
the [retained export identity](../research/tyrell-zero-nov19-image-validation.json).
The preserved stock card separately reached its normal launcher during recovery.

## What the captured boot establishes

Times below are seconds since the captured boot, not physical first-frame
measurements.

| Time | Retained journal observation |
| --- | --- |
| 15.08 | The LCD panel registers framebuffer `fb0` |
| 15.86–16.21 | `fb_load` opens DRM `card1`, displays its logo and waits for a watched app |
| 18.91–19.02 | `systemd-firstboot.service` starts and finishes |
| 24.58–26.37 | The disk-ID service starts and finishes |
| 24.91–30.64 | Boot-state validation finishes in setup mode with `setup-pending` |
| 35.91 | The private native Wizard starts |
| 37.47–37.64 | It starts Keyboard Guide; the guide reports a 320×170 display |
| 40.27 | The guide reports its keyboard lesson started |
| 436.03 | The power-switch handler records an emergency read-only remount |

Boot-state validation took about 5.73 seconds and did not reach its 20-second
timeout. No guide exit or crash is recorded before the power-switch event.
Those logs do not establish visible rendering, working keys or audible sound.
The partition-complete 4 GiB diagnostic capture was inspected read-only with
ext4 journal replay disabled; the unused physical card tail was omitted.

## Why the logo can hide the running guide

The pinned BSP's
[`fb_load` source](https://github.com/m5stack/m5stack-linux-dtoverlays/blob/a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4/modules/st7789v-1.0/fb_load.c)
holds its DRM framebuffer open while watching exact executable paths. It
recognizes only `/usr/share/APPLaunch/bin/M5CardputerZero-APPLaunch` and
`/usr/share/APPLaunch/bin/LaunchWizard`. Tyrell runs the private Wizard at
`/usr/libexec/tyrell-zero/LaunchWizard`; neither that path nor Keyboard Guide
matches. The normal handoff consequently does not occur in the captured boot.

The pinned Keyboard Guide
[display HAL](https://github.com/CardputerZero/Keyboard-Guide/blob/dd0c1bf630ce2eabaca218417763a66fa8efe1cc/src/hal/keyboard_guide_lvgl_hal.cpp)
and [configuration](https://github.com/CardputerZero/Keyboard-Guide/blob/dd0c1bf630ce2eabaca218417763a66fa8efe1cc/lv_conf.h)
use LVGL fbdev on `/dev/fb0`, with DRM disabled. The source-supported explanation
is that the splash remains the displayed DRM buffer while the guide writes
the separate fbdev buffer. A controlled display handoff test must confirm that
releasing the splash makes the guide visible. The operator has now confirmed
that result on the separately identified diagnostic card: “Guide is visible
and keys respond.” The operator then completed native setup and confirmed
“APPLaunch appears after the setup reboot.” These reports establish visible
setup, initial key response and the normal launcher after the controlled reboot.
They do not establish every key, audible sound or recovery UI behavior.

## Narrow diagnostic and acceptance boundary

Prepare a separate clone of the original raw image with consumer drop-ins for
`tyrell-zero-wizard.service` and `tyrell-zero-session.service`:

```ini
[Service]
ExecStartPre=/usr/bin/systemctl --system --no-ask-password stop fb_load.service
```

The synchronous pre-start command releases the known splash service before
the private Wizard or greetd/recovery UI starts. It preserves early splash
startup, the vendor unit and binary, and the guide. No mask, driver change or
firmware update is proposed. A distinct diagnostic marker and image receipt
must identify the derived card.

The diagnostic raw SHA-256 is
`30f01c1649e3df33369536e17d548bb39698cf826fb333688a87c393055685af`.
Its full 4 GiB written region passed readback before eject. Exact file comparison
found six added regular files, two symlinks and their required directories;
existing file payloads, ownership, modes and extended attributes were preserved.
Those are the preboot derivation facts. The current card is provisioned and has
the separately recorded owner-shell repair below; its runtime is not the
pristine raw image.

Native setup, its controlled reboot and the normal launcher are now
operator-confirmed on diagnostic `nov25-splash-development-02`. Retain
service-stop evidence and test the recovery UI as well. A successful
diagnostic does not repair the historical image or qualify a release: the
maintained image-policy change still needs fresh activation/runtime/image
qualification and the remaining
[Z4 checklist](tyrell-zero-nov25-z4-checklist.md) gates.

## SSH account issue after setup

The operator enabled Wi-Fi and SSH during setup. SSH accepted the configured
account's password, displayed the Linux banner and then closed with “This
account is currently not available.” That refusal is retained as the initial
result.

Read-only inspection of the original image found the existing UID 1000 `pi`
account uses `/usr/sbin/nologin`. The native Wizard's existing-account migration
sets the password but does not replace that shell, unlike its new-account path.
The configured diagnostic card then received a reviewed one-boot repair. It
restored the original normal boot arguments before changing only the selected
UID 1000 owner's shell from `/usr/sbin/nologin` to `/bin/bash`, then rebooted.
The operator confirmed APPLaunch returned. Authenticated read-only SSH now
verifies UID 1000 with Bash, restored normal boot arguments, unchanged protected
state metadata and unchanged native readiness. Passwords and SSH enablement
were preserved. The sanitized record binds the private verification receipt;
scoped live session and diagnostic collection subsequently passed as recorded in
the observed development baseline. Full Z4 remains pending.

The maintained Wizard account-provisioning fix restores and validates the
selected owner's shell before accepting readiness. It requires its own native
package and image qualification; this one-time repair does not supply those
proofs or qualify the remaining hardware.

## Development diagnostics in this card

At the operator's request, this diagnostic includes the
[bounded collector](../scripts/diagnostics/README.md). It records boot snapshots
at 45 and 105 seconds, including service results, selected journal entries,
setup markers, LCD device ownership and image identities. Each snapshot has a
12-second and 2 MiB bound. Private logs retain at most sixteen snapshots and
three support bundles within 64 MiB.

After provisioning, use existing administrator access:

```sh
sudo tyrell-diagnostics snapshot
sudo tyrell-diagnostics bundle
```

The command prints the new private report/archive path. The collector's fifteen
focused fixtures and a real ARM64 read-only worker check passed before image
creation. Native unit verification also passed. These software checks do not
establish device hardware acceptance or resource savings.
