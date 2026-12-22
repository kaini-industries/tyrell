# Tyrell Zero November 25 spare card Z4 checklist

Use this checklist to test the exact November 25, 2026 Tyrell Zero image on an
identified spare microSD card. Complete the companion
[recovery instructions](tyrell-zero-nov25-recovery.md) before writing or booting
the card. Preparing this checklist does not select a disk or execute a test.

All results start **NOT TESTED**. A checked preparation box records completion
of that action; it does not establish hardware acceptance. Record observations
for each test before changing its result to PASS or FAIL. An unavailable
accessory, unsafe setup or missing observation remains NOT TESTED with a reason.

## 1 Record the test identity

Copy this checklist into a private run folder. Keep provisioned backups,
passwords, Wi-Fi secrets, private keys and unredacted logs outside Git and release
bundles. Retain failed attempts; use a new attempt ID after rewriting the card,
changing the image, adding packages or changing the test configuration.

| Field | Record before testing |
| --- | --- |
| Run and attempt ID | TO RECORD |
| Operator and start time with timezone | TO RECORD |
| Device model, physical identity and board revision if known | TO RECORD |
| Original card storage location and verified recovery record | TO RECORD |
| Spare card label, model, serial if exposed, capacity and reader | TO RECORD |
| Card write and readback verification evidence | TO RECORD |
| Evidence folder and private backup location | TO RECORD |
| Power supply, battery state and every connected cable/accessory | TO RECORD |
| Provisioning route and selected account, locale, Wi-Fi and SSH choices | TO RECORD without secrets |
| Planned timeout and recovery route for each potentially disruptive test | TO RECORD |

The starting artifact is fixed:

| Identity | Required value |
| --- | --- |
| Image | `tyrell-zero-trixie-arm64-lite.img.xz` |
| Build | `20261125T054827270121Z-dbd95ae2`, attempt 1 |
| Source commit | `9b2f09c9bdf8418558ca5e04d9f4dad0f8291fda` |
| Compressed bytes | `1192730608` |
| Compressed SHA-256 | `d7e6782fe7de4bb00a5d27cc6035497331f0613de44aaae2c1d447ef57d480cb` |
| Raw bytes | `4294967296` |
| Raw SHA-256 | `167943270e90f2f5f8bf125362449181bfa31ce52f5ee91adfdde08284e59455` |
| Kernel | `6.18.39+rpt-rpi-v8` |
| BSP | `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4` |
| APPLaunch | `0.6.111` |
| Custom packages | Status `0.1.0-1`, session `0.3.1-1`, Store `0.1.1-1`, power policy `0.1.1-1` |
| Power preset | `baseline`; tuning disabled |
| Hardware contract | [`tyrell-zero-hardware-nov19.json`](../image/contracts/tyrell-zero-hardware-nov19.json) |

The [export validation record](tyrell-zero-nov19-refresh.md#exported-file-image)
describes file qualification. Do not substitute the older `image-artifacts-zero`
export, a current development app package or a mutable latest download.

## 2 Prepare the bench and preserve recovery

- [ ] Complete the recovery record and selected recovery route in the companion
  instructions. Record any operator-directed backup/rehearsal skips explicitly;
  preserve the working original card and controller firmware.
- [ ] Verify the selected export and written spare card before its first boot.
- [ ] Prepare a camera for screen observations and a clock for boot/recovery
  timing. Record the maximum wait for setup and boot before starting.
- [ ] Identify accessories needed for the fifteen hardware categories below:
  HDMI display/audio, TRRS headset, network/cables, Bluetooth device, USB storage,
  IR peer and suitable expansion test accessories. Record missing items now.
- [ ] Start with only the intended power connection and necessary peripherals.
  Use a comfortable speaker volume. Check power source and USB routing before
  connecting a host; preserve an independent recovery path during mode changes.
- [ ] Use the unmodified exported image and native Wizard for the primary run.
  Record any writer-applied account/network/SSH customization as a separate
  preprovisioned variant, with its own write and test evidence.

## 3 First boot and native session

Perform these actions in order. Record every unexpected screen, reboot, error
and intervention rather than treating a later successful boot as the first result.

1. With power off, insert the verified spare card and confirm the original card
   is safely stored. Start the device and time its route into native setup.
2. Complete the keyboard guide and native Wizard using the recorded choices.
   Check guide audio and keyboard response. Let the disk-ID and expansion work
   finish; do not interrupt it or start a second UI.
3. Confirm setup requests its controlled reboot. After that reboot, confirm the
   original M5 APPLaunch interface appears without repeating setup or presenting
   a desktop/login shell. Confirm only one visible UI owns the LCD and keyboard.
4. Check filesystem capacity against the spare card's usable layout and confirm
   boot/root mounts are healthy. Record actual partition/filesystem sizes and
   errors; the original 4 GiB image file size is not the expanded card capacity.
5. Through authenticated SSH only if explicitly enabled during provisioning,
   record the boot ID, kernel, installed package versions, service status and
   local session identity. Inspect the local launcher session rather than the
   separate remote SSH session. The native service is
   `tyrell-zero-session.service`; packaged `greetd.service` is intentionally
   masked. Expected local properties are UID1000, `Class=user`, `Seat=seat0`,
   `VTNr=7`, `Active=yes`, `Remote=no`. Confirm the launcher and tested child app
   use that normal account, its runtime bus and audio session. Record the
   provisioned account's supplementary groups, including `users`; check actual
   session membership after the reboot, not only the group database. This
   matters for vendor services using `root:users` sockets.
6. Open settings and Tyrell Status. Check both Status pages and return with Q or
   Escape. Open **Tyrell Zero Updates**, read the base-update guidance and return
   using Enter, Escape or Q. Verify normal keyboard navigation and no echoed keys
   or stale input after returning to APPLaunch.
7. Perform an orderly reboot, then an orderly shutdown and cold boot. Repeat
   normal reboot once more. Confirm account/settings persist, setup stays
   completed, the filesystem remains healthy, and normal-user apps still work.
8. Before hardware exercises or app installation, establish this run's idle
   reference. Record the settle interval, brightness, audio route/volume,
   network connections, USB topology and every accessory. Retain available
   device-state readbacks and a screen observation after settling. Later
   idle-return checks must use equivalent conditions. If an added app changes
   the configuration, establish a separate idle reference for that configuration.

Read-only diagnostic examples for a provisioned SSH session:

```sh
uname -r
cat /proc/sys/kernel/random/boot_id
findmnt /
df -B1 /
lsblk -b -o NAME,SIZE,FSTYPE,MOUNTPOINTS
dpkg-query -W applaunch tyrell-status tyrell-zero-session tyrell-zero-store tyrell-zero-power-policy
systemctl --no-pager status tyrell-zero-boot-state.service tyrell-zero-wizard.service tyrell-zero-session.service cardputerzero-diskid.service
loginctl list-sessions
ps -eo user,pid,ppid,sid,tty,args
tyrell-status --version
tyrell-status --json
```

After selecting the local session ID from the observed process/session records,
use `loginctl show-session SESSION_ID -p User -p Class -p Seat -p VTNr -p Active
-p Remote`. Replace `SESSION_ID` with that observed value. A skipped one-shot
Wizard/disk-ID unit after completed setup can be expected; retain its condition
and journal evidence rather than requiring every listed unit to be active.
Permission failures remain missing evidence; do not broaden device permissions
or enable a desktop/root session to make a test pass.

Use `getent passwd 1000` and `id ACCOUNT_NAME` for account/group lookup after
resolving the actual account name. Correlate that result with the local launcher
process's `Uid`, `Gid` and `Groups` fields in `/proc/PID/status`; replace `PID`
with its observed PID. A newly edited group database alone does not prove an
already running session has the expected groups.

## 4 Test the fifteen hardware categories

For every numbered category, record each subcase separately using the evidence
record in section 7. A category passes only when all its required subcases pass.
Use the included vendor application where it supplies the test; record its
package identity. Do not install arbitrary diagnostic packages or run a
FactoryTest controller-firmware upgrade.

1. **`boot_sd`: boot, storage and recovery.** Complete section 3, observe clean
   shutdown, then rehearse return to the original/reference card using the
   recovery instructions. Return to the test card with power off. Record both
   cards' boot outcomes and filesystem health.
2. **`lcd_backlight`: LCD and brightness.** Check readable full-screen output,
   colors, edges and orientation. Exercise existing brightness, dim/off and wake
   controls; confirm the prior visible state and usable keyboard return. Record
   any flashing or failure to remain off. Restore the starting brightness.
3. **`keyboard`: all keys.** Use the existing guide or input UI to record every
   physical key, modifier combination and expected symbol. Exercise tap, rapid
   taps, held repeat, key release and app exit. Confirm no lost/stuck keys and
   normal-user access after each app handoff.
4. **`power_gauge`: battery and power handling.** Observe plausible battery
   state and charging transitions with the intended supply connected and removed.
   Record gauge behavior after reboot and the state used by the low-battery
   indication/shutdown path. Exercise low-battery and the physical-switch
   power-fail path only in the separate disposable-card scenario below; record
   them as NOT TESTED until completed. Do not infer runtime or energy savings
   from short gauge readings.
5. **`audio`: each route.** Play a known local clip through the speaker; record
   with the built-in microphone and replay it. Insert the identified TRRS
   headset, check output, headset microphone and insertion/removal routing.
   Repeat playback after app exit/reopen and reboot. Record audible glitches,
   underruns and permissions, then restore the starting volume and route.
6. **`hdmi`: display and sound.** With an identified qualified native playback
   app/source, check picture, aspect, captions where supported and TV audio.
   Disconnect/reconnect HDMI and repeat exit/reopen. Confirm the handheld controls
   remain usable and APPLaunch's LCD/input/audio/VT ownership returns after exit.
   Abnormal-exit recovery needs its own recorded scenario; normal exit alone
   does not pass that subcase. Tyrell Video is an additional exact approved
   package, not part of the initial baseline payload.
   If it is needed, first retain the untouched baseline observations, follow
   section 5 to install the exact approved bytes in a separately recorded
   configuration, then return to this HDMI test and its idle-return checks.
7. **`camera`: full capture cycle.** Use the bundled Camera app for preview,
   still capture and a short recording. Open the saved outputs, exit and reopen
   the camera. After exit, confirm resources and physical device state return to
   the established idle baseline; repeat after reboot.
8. **`imu_compass`: motion and heading.** Observe accelerometer and gyroscope
   response to gentle orientation changes and magnetometer/compass response to
   rotation away from strong magnetic interference. Record sensor initialization
   and firmware errors, calibration conditions and any missing channel.
9. **`rtc`: persistence and synchronization.** Record time and synchronization
   state. Shut down, disconnect the external supply for a recorded interval,
   restart without network time available, and check persistence. Restore the
   network and observe time synchronization. Record battery/power conditions;
   a network-corrected clock alone does not prove RTC persistence.
10. **`infrared`: both directions.** Use a known safe IR code and an identified
    peer. Confirm the Zero receives that code and the peer receives the Zero's
    transmission. Record code, distance and observed response; opening an app
    does not establish IR operation.
11. **`wifi_ssh`: network and recovery access.** Associate using explicit setup
    choices, establish authenticated SSH if enabled, transfer a known test file
    and compare its digest. Reconnect after a controlled network interruption
    and reboot. Record effective Wi-Fi power-saving state before and after
    provisioning/reconnect using an available readback; do not infer it from an
    unset profile field. Keep unavailable readbacks NOT TESTED.
12. **`bluetooth`: pairing and reconnect.** Pair the identified supported
    peripheral through normal controls, exercise its intended function, then
    disconnect/reconnect and reboot. Check coexistence with Wi-Fi and restore
    the initial pairing/audio state afterward.
13. **`ethernet`: traffic and cable insertion.** Check link negotiation and
    bidirectional traffic, then remove the cable for the recorded idle interval.
    Reinsert it and require automatic link/traffic recovery without a manual wake
    command or SSH polling keeping it awake. Repeat and record observed USB/link
    state. Keep the baseline Ethernet power policy unchanged.
14. **`usb_modes`: storage, host and gadget.** Identify the physical selector,
    ports, power direction and host before each mode change. Test supported host
    peripherals, hotplug and a known test storage device. As the normal local
    user, mount, read/write a disposable test file, eject and reconnect storage.
    Exercise the supported gadget/mode-switch path, retaining independent
    recovery access. Do not expose the active root card as writable storage or
    change mode during provisioning/package/storage writes.
15. **`expansion`: routes and accessories.** With power off before wiring, use
    identified, electrically compatible accessories or loopback fixtures for
    Grove I2C/UART and the expansion GPIO/I2C/SPI/UART routes. Check required
    routing, LEDs and accessory power, then return to the initial configuration.
    Record each bus separately; an I2C result does not pass SPI/UART/GPIO. Leave
    unconnected or unverified electrical setups NOT TESTED.

## 5 Guarded Store and app lifecycle

Run this phase after the unmodified baseline observations. Record it as a
package-modified configuration with its own before/after inventory and exact DEB
hashes. Preserve the original image file and first-boot evidence.

1. Open the vendor Store through APPLaunch as the normal user. Confirm navigation,
   authentication and return to the same usable launcher. Record the exact
   protected-base/package inventory and Store policy/catalog identities before
   a transaction.
2. Select only a retained exact package approved by this base's catalog. Current
   approvals are Status `0.1.0-1` and Video `0.1.6-1`/`0.1.7-1`; verify archive
   hashes against the installed catalog before starting. Identify the intended
   installed state, test package and transaction. A matching version label alone
   is insufficient. Do not select a moving latest Store release.
3. Through the supported vendor Store action, install the approved test package,
   confirm its launcher entry appears, launch it and return normally. Reinstall
   where supported, then remove the test package and confirm entry cleanup and
   continued native launcher operation. Preserve preinstalled Status or record
   any deliberate change to it as a separate subcase.
4. Exercise upgrade/downgrade only between approved exact Video bytes when both
   are retained and explicitly selected. Confirm expected version and app behavior
   after each supported action. Restore the agreed end state.
5. Observe repair/rollback only for an authenticated app-scoped transaction with
   retained root-owned prior/target bytes and a recorded recovery scenario.
   Capture its Store result and transaction evidence, final package version and
   successful app launch. Do not fabricate journals, edit catalog/base receipts,
   kill dpkg, delete package files or run global `dpkg --configure -a`. If no
   safely planned qualifying transaction exists, repair/rollback remain
   NOT TESTED and block a full Store acceptance claim.
6. Recheck protected package/file identities, diversion, updater masks and the
   normal-user launcher. The vendor launcher and bulk app updaters remain
   unsupported/masked; do not use Settings update actions to bypass the guard.
   Rejection of an unsupported package is expected policy behavior, not permission
   to install it directly as root.

Use the current [Store implementation guide](../packages/tyrell-zero-store/README.md)
for supported behavior. A software fixture or an ordinary successful install
does not pass the real repair/rollback subcases.

## 6 Recovery and interrupted state scenarios

Use a fresh verified spare-card copy for each destructive setup scenario. Record
its planned trigger, affected process/state, timeout, expected safe state and
recovery path before execution. Preserve evidence off the test card first. Do
not improvise corruption or disconnect power during first filesystem expansion.

- [ ] **Preprovisioned setup:** separately record the writer's personalization
  and follow its native completion route. Require the controlled reboot and the
  same normal-user session checks; an existing username cannot bypass setup.
- [ ] **Interrupted setup and account migration:** use a reviewed disposable-card
  scenario at a known setup boundary. On restart, require safe setup/resume or
  fixed recovery, with user data/account consistency and no simultaneous launcher.
- [ ] **Rearm/reset and inconsistent readiness:** use only an identified supported
  procedure or a separately reviewed offline fixture. Require setup or fixed
  recovery as appropriate; do not edit live readiness/checkpoint files to force
  autologin. Record unsupported procedures as NOT TESTED.
- [ ] **Launcher and child-app abnormal exit:** use a recorded, targeted scenario
  after normal operation passes. Require bounded cleanup/restart, no surviving
  competing app, usable VT/input/audio, and fixed recovery at the crash limit.
- [ ] **Full native-session failure/restart:** verify fixed recovery rather than
  a root app, shell or repeated autologin. The once-per-boot greetd authorization
  file must survive service restart; do not delete it to manufacture another
  login. Recover by the planned authenticated route or controlled reboot.
- [ ] **Low battery and physical-switch power fail:** schedule on the disposable
  card with work saved, no active package/expansion/storage transaction, the
  normal battery/supply arrangement and an operator present. Exercise documented
  controls and ordinary battery depletion only; do not undervolt, bypass battery
  protection or disconnect the internal battery. Record warning/shutdown behavior,
  next boot and filesystem condition. Do not intentionally deep-discharge.
- [ ] **Media/HDMI abnormal exit:** identify the exact app and permitted termination
  method in advance; require released media resources and restored LCD/input/VT/
  audio. A forced power cycle is recovery evidence, not successful app cleanup.

If a scenario lacks a reviewed safe procedure or required accessory, retain its
NOT TESTED status and reason. Preparing a checklist supplies no physical result.

## 7 Record evidence and decide Z4 status

Create one record per subcase, including negative and recovery observations:

```text
Run / attempt / test ID:
Operator / timestamp / timezone / boot ID:
Image SHA-256 / card identity / current package configuration:
Accessory and power/network topology:
Action and any intervention:
Expected outcome:
Actual outcome and elapsed time:
Result: NOT TESTED | PASS | FAIL
Evidence paths and SHA-256 values:
Missing coverage, failure reason and follow-up:
Restored state and recovery outcome:
```

Use photos/video for visible output and keyboard behavior; use retained diagnostic
output for identity, session, storage and service observations. Successful module
loads do not prove a working peripheral. After media, HDMI, camera, USB and
network exercises, close the consumer normally, wait the recorded settle interval,
and compare display/audio/connection state and available device-state readbacks
with the same run's established idle baseline. Record unexplained retained
activity and any manual recovery. This is a functional idle-return check, not a
battery or Z5 memory result.

Use `scripts/observe/records.py prepare --reference zero-nov25` for this exact
image, then fill the conditions and validate the plan before collection.
`collect.py --boot-milestones` optionally retains bounded software milestones;
manual first-frame/input and all physical Z4 records remain separate. The older
`prepare --profile zero` workflow still binds the November 24 pair. Never
relabel it or compare the November image with that older control; a matching
November control remains unavailable. See the
[observation workflow](baseline-observations.md).

| Required area | Result | Actual outcome and evidence reference |
| --- | --- | --- |
| boot_sd | NOT TESTED | TO RECORD |
| lcd_backlight | NOT TESTED | TO RECORD |
| keyboard | NOT TESTED | TO RECORD |
| power_gauge | NOT TESTED | TO RECORD |
| audio | NOT TESTED | TO RECORD |
| hdmi | NOT TESTED | TO RECORD |
| camera | NOT TESTED | TO RECORD |
| imu_compass | NOT TESTED | TO RECORD |
| rtc | NOT TESTED | TO RECORD |
| infrared | NOT TESTED | TO RECORD |
| wifi_ssh | NOT TESTED | TO RECORD |
| bluetooth | NOT TESTED | TO RECORD |
| ethernet | NOT TESTED | TO RECORD |
| usb_modes | NOT TESTED | TO RECORD |
| expansion | NOT TESTED | TO RECORD |
| Native setup, session and permissions | NOT TESTED | TO RECORD |
| Preprovisioned/interrupted/rearmed setup | NOT TESTED | TO RECORD |
| Store install/remove/reinstall/repair/rollback and base preservation | NOT TESTED | TO RECORD |
| Launcher/session/media failure and recovery | NOT TESTED | TO RECORD |
| Final cold boot, idle return and reference-card recovery | NOT TESTED | TO RECORD |

Stop on wrong identity, filesystem/I/O errors, unexpected firmware/update activity,
unsafe power/temperature, inaccessible recovery, duplicate UI ownership, root
application/shell fallback, protected-base changes or failed shutdown. Preserve
logs and the failed card state; follow the recovery instructions rather than
repairing a failed acceptance record in place.

- [ ] Copy evidence off the card; retain originals and redact a separate review copy.
- [ ] Record final package inventory, configuration, card state and shutdown outcome.
- [ ] Review every required subcase; keep failed and missing evidence visible.
- [ ] Record reviewer, review time, exact artifact/configuration, accepted scope and
  remaining limitations. **Overall Z4 result: NOT TESTED.**

Full Z4 acceptance requires passing evidence for the complete selected hardware,
session, Store and recovery scope. These records do not qualify changed app
packages, a later image, optimized power, battery savings or a memory comparison.
The [release evidence rules](immutable-candidates.md#reviewed-promotion-and-qualification)
bind claims to exact artifact bytes.
