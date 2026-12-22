# Tyrell Zero observed development baseline

November 30, 2026, America/Chicago. A recoverable development boot/session
baseline is now observed. The diagnostic reaches APPLaunch, runs a normal-user
native session, supports authenticated SSH, and returns after an orderly reboot
and shutdown/cold boot. **Tyrell Zero Updates failed to draw; full Z4 and a new
native package/image remain unqualified.**

The [sanitized observation record](../research/tyrell-zero-observed-baseline-2026-11-30.json)
binds retained private captures and build regression evidence. It separates
operator observations from software identity checks and keeps missing coverage
visible. No upstream feature or driver change was integrated by this work.

## Exact configuration and recovery

The frozen November 25 image still has its observed setup-visibility failure:
the M5 logo remained for more than five minutes. Its original artifact and
receipts are unchanged. The separate diagnostic `nov25-splash-development-02`
has preboot raw SHA-256
`30f01c1649e3df33369536e17d548bb39698cf826fb333688a87c393055685af`.
It adds the reviewed splash handoff and bounded development diagnostics to a
fresh clone of the frozen image; its full 4 GiB written region passed readback.

The current card is provisioned and has a recorded one-time owner-shell repair.
Only the configured UID 1000 owner's shell changed from `/usr/sbin/nologin` to
`/bin/bash`; normal boot arguments were restored and native readiness, passwords
and SSH enablement were preserved. The preboot raw checksum identifies the
creation artifact, not the later provisioned card contents. See the
[splash and account diagnosis](tyrell-zero-splash-handoff.md).

Kernel `6.18.39+rpt-rpi-v8`, BSP `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4`
and the baseline power policy remain selected. Installed versions are APPLaunch
`0.6.111`, Status `0.1.0-1`, session `0.3.1-1`, Store `0.1.1-1` and power policy
`0.1.1-1`. The preserved stock card separately reached its normal launcher with
the same power cable, followed by return to the diagnostic spare. Original-card
backup was skipped at the operator's direction; a backup restore rehearsal was
not performed.

## Observed results

| Area | Result and evidence boundary |
| --- | --- |
| Native setup | Operator confirmed a visible responsive guide, completed Wizard and APPLaunch after the controlled setup reboot. Exact first-frame timing and every key were not recorded. |
| Native session | Live captures show UID 1000, `Class=user`, `Seat=seat0`, VT7, active and local. The actual launcher process includes the `users` group and expected device groups. |
| Services | Native session and SSH run; the splash is inactive after handoff. Global failed-service queries were empty at the verified reboot and cold-boot snapshots. |
| Storage | The 31,267,487,744-byte card has an expanded 30,722,228,224-byte root partition. Ext4 is mounted `rw,noatime`; about 25.64 GB was available after cold boot. |
| Reboot/cold boot | An explicit orderly administrator SSH reboot and a later orderly poweroff/operator cold boot each produced a new boot ID and restored the native session and SSH. APPLaunch return was operator-confirmed. |
| Status | Operator reported Status worked. The retained CLI is version 0.1.0 and reported no warnings in the captured sample. This is not a complete graphical lifecycle or idle benchmark. |
| Wi-Fi/SSH | A known 1,077-byte file passed upload/device-digest/download comparison and was removed. SSH reconnected after reboot/cold boot; effective Wi-Fi power saving read `on` at those checkpoints. Controlled network interruption remains untested. |
| Diagnostics | The final private 884,481-byte archive contains twelve snapshots. Its remote digest and internal manifest hashes match. Collection is bounded evidence, not a hardware or resource qualification. |

## Updates failure and recovery

The operator reported that **Tyrell Zero Updates** never appeared and APPLaunch's
Loading modal remained. Captures found the Updates helper and wrapper stopped by
`SIGTTOU` (22): their process group was in the background relative to the native
TTY. The helper changed terminal attributes before rendering its first frame.

Only the verified stopped app group was terminated. The launcher process stayed
unchanged, and the operator confirmed the menu recovered. This establishes a
targeted recovery, not successful Updates operation or complete failure recovery.

The maintained source now leaves the launcher's TTY untouched for background
framebuffer/evdev clients. Independent review passed. Actual Linux ARM64 PTY tests
cover background operation, foreground raw-mode restoration and ownership loss;
the original Terminal implementation reproduces `SIGTTOU` in the negative
control. Full recovery compilation and fixed text/render checks passed. This
fix is **not deployed on the current card** and has no new native package or
image qualification.

## Remaining acceptance

No complete hardware category is accepted. The required boot/app-handoff scope
contains the Updates failure; the other complete categories remain **NOT TESTED**
until all required subcases in the
[Z4 checklist](tyrell-zero-nov25-z4-checklist.md) have evidence. Observed subcases
do not turn an incomplete category into PASS.

| Category | Remaining coverage |
| --- | --- |
| `boot_sd` | FAIL for the required Updates handoff; complete boot/app/recovery coverage remains incomplete. |
| `lcd_backlight` | Brightness, dim/off/wake, colors, edges and orientation. |
| `keyboard` | Every key/modifier, repeat/release and complete app handoffs. |
| `power_gauge` | Charging/gauge transitions, low battery and disposable-card physical-switch power fail. |
| `audio` | Audible playback, both microphone routes, TRRS, reopen/reboot and underruns. |
| `hdmi` | Physical picture/audio, hotplug, abnormal-exit recovery and idle return. |
| `camera` | Capture/preview/recording, saved outputs, reopen and idle return. |
| `imu_compass` | Observed sensor channels and initialization. |
| `rtc` | Persistence without network time; synchronized NTP alone is insufficient. |
| `infrared` | Known-code transmit and receive with an identified peer. |
| `wifi_ssh` | Controlled network interruption and subsequent recovery/power-policy persistence. |
| `bluetooth` | Peripheral function, reconnect/reboot and Wi-Fi coexistence. |
| `ethernet` | Link/traffic and automatic cable-insertion wake after idle. |
| `usb_modes` | Normal-user storage, host/gadget/mode routing and hotplug. |
| `expansion` | Identified compatible fixtures for each supported bus/route. |

Store transactions, interrupted/rearmed/preprovisioned setup, fixed recovery UI
and complete launcher/session/media failure scenarios also remain untested.
Audio input-selection warnings remain unresolved; earlier captures contain
Wi-Fi authentication and IR warnings. The bounded cold-boot warning capture
contains vendor regulator/staging/module and audio messages, with no captured
panic, MMC I/O or filesystem error identified. Device enumeration does not
establish a working peripheral.

## Next base work

Coordinate session `0.3.2-1` for the owner-shell and terminal fixes, then build the
native Wizard and native/Store integration from the pinned vendor inputs. Capture
and verify the new native/runtime/compatibility cohort, fresh activation and
current tooling/exported-image evidence through a guarded new-cohort workflow.
Keep historical receipts intact; the splash-only binder cannot select changed
native inputs.

Retest that exact new image on the spare, including Updates rendering/exit and
the remaining selected Z4 scope, before upstream driver integration. This
observed development baseline supplies reproducible starting behavior and a
working recovery route. It supplies no release, matched-control memory or
battery-improvement claim. The broader
[base preparation](tyrell-zero-base-preparation.md) and
[upstream integration plan](upstream-candidate-integration-plan.md) retain their
separate qualification gates.
