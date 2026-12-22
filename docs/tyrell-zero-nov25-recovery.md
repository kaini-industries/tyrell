# Tyrell Zero November 25 spare card recovery instructions

Prepared November 30, 2026. Use this procedure to preserve the working system,
write the exact November 25 Tyrell Zero image to a spare microSD card, and
return to the working system if testing fails. Follow it with the
[Z4 checklist](tyrell-zero-nov25-z4-checklist.md).

This is the reusable procedure; execution status and selected media belong in
the private run record. Fill that record before writing a card. Only the
identified spare may be erased. Keep the original card and M5IOE1/PY32
controller firmware unchanged.

## Selected image

The [file validation record](../research/tyrell-zero-nov19-image-validation.json)
is the reference for these identities. The image passed 24,402 offline checks;
boot, setup, expansion and hardware acceptance remain untested.

| Field | Required identity |
| --- | --- |
| Build completion date | November 25, 2026, America/Chicago |
| Job and attempt | `20261125T054827270121Z-dbd95ae2`, attempt `1` |
| Image source commit | `9b2f09c9bdf8418558ca5e04d9f4dad0f8291fda` |
| Official base | November 19 M5 release, APPLaunch `0.6.111` |
| Kernel | `6.18.39+rpt-rpi-v8` |
| BSP commit | `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4` |
| Power policy | `baseline`; additional tuning disabled |
| Raw image bytes | `4294967296` (4 GiB) |
| Raw SHA-256 | `167943270e90f2f5f8bf125362449181bfa31ce52f5ee91adfdde08284e59455` |
| XZ image bytes | `1192730608` |
| XZ SHA-256 | `d7e6782fe7de4bb00a5d27cc6035497331f0613de44aaae2c1d447ef57d480cb` |

Use the dated export rather than a mutable convenience link:

```text
/Volumes/garage/tyrell-build/images/20261125T054827270121Z-dbd95ae2-attempt-0001/tyrell-zero-trixie-arm64-lite.img.xz
```

The retained raw copy is:

```text
/Volumes/garage/tyrell-build/zero-nov19/raw/20261125T054827270121Z-dbd95ae2-attempt-0001.img
```

Storage modification times may differ from the recorded completion date. Select
by job, attempt and checksum. Later repository commits do not change this
image's source identity.

## 1 Record the recovery setup

Make a private working copy of this document and the checklist under a new
`device-results/nov25-z4-RUN/` directory, which Git ignores. Replace `RUN` with a
unique run label. Keep personalized whole-card backups in private backup storage,
outside release bundles; they contain credentials and device identities.

| Field | Record before execution |
| --- | --- |
| Operator, run label, date/time and timezone | UNRECORDED |
| Device model, physical label and controller version if observable | UNRECORDED |
| Original card label, make/model and capacity in exact bytes | UNRECORDED |
| Original card safe storage location | UNRECORDED |
| Selected recovery route and any operator-directed backup/rehearsal skips | UNRECORDED |
| Reader make/model and connection | UNRECORDED |
| Private whole-card backup path, bytes and SHA-256 | UNRECORDED |
| Independent source-card hash and read result | UNRECORDED |
| Backup restore rehearsal card, boot result and evidence | UNRECORDED |
| Spare card label, make/model and capacity in exact bytes | UNRECORDED |
| Spare whole-disk identifier at time of write | UNRECORDED |
| Spare contents checked and permitted to erase, operator and time | UNRECORDED |
| Selected image path, size/hash check and manifest references | UNRECORDED |
| Command-line writer/version and mount protection | UNRECORDED |
| Written-card verification result and evidence | UNRECORDED |
| Known-good recovery boot and any limitations | UNRECORDED |

Have a card reader, reliable power, the working original card and a spare with
at least 4,294,967,296 bytes. If taking a whole-card backup, prepare enough
private storage for it.
A restore rehearsal needs a spare at least as large in bytes as the **entire
original card**; nominal capacities can conceal size differences. The same
spare can be reused for Tyrell after that rehearsal and another verified write.

## 2 Preserve and verify the original card

The selected recovery route can be the preserved working stock card. If the
operator explicitly skips backup and backup-restoration rehearsal, record both
as skipped and keep the original offline. Do not connect or copy it merely to
complete the backup steps below. A later observed return to that original card
establishes card-swap recovery; it does not establish backup restoration.

1. Shut down the working system through its normal interface. Wait for shutdown,
   switch power off and disconnect power before removing the card. Label it
   physically so it cannot be confused with the spare.
2. Before connecting the original, establish read-only access with a write
   blocker or a reader known to honor a locked SD adapter; confirm the host
   reports read-only media. A lock tab alone does not prove the reader honors
   it. Alternatively use a verified host setup that prevents writable automount
   before insertion. Connect only that card in the reader and decline any offer
   to initialize, repair or format Linux partitions. If it was mounted writable,
   record the event and any observed changes rather than claiming an unchanged
   source. Establish the preservation method before continuing.
3. On macOS, compare the disk list before and after insertion, then inspect the
   newly appeared **whole physical disk**. Match capacity, reader and removable
   media identity. A built-in SD reader can report an internal connection and
   be absent from an external-only list. Confirm removable SD media rather than
   the Mac's system disk. `/dev/diskN` below is a placeholder, never a remembered
   disk number.

   ```sh
   diskutil list physical
   diskutil info /dev/diskN
   ```

4. Unmount all volumes normally; if unmounting fails, resolve the open files
   rather than forcing it. The following example reads the whole card to a
   **new private regular file**. Replace both placeholders after identification.
   Ensure the backup destination is on a different storage device, with enough
   free space for the whole card. The subshell refuses to overwrite a file.

   ```sh
   diskutil unmountDisk /dev/diskN
   umask 077
   (set -C; sudo dd if=/dev/rdiskN bs=4m > /Volumes/RECOVERY/original-card-RUN.img)
   ```

5. Require a successful `dd` exit, no read errors, and a backup size equal to
   the physical disk's exact byte count. Do not use `conv=noerror,sync` to hide
   unreadable sectors. Record these outputs:

   ```sh
   stat -f '%z' /Volumes/RECOVERY/original-card-RUN.img
   shasum -a 256 /Volumes/RECOVERY/original-card-RUN.img
   ```

6. With the card still offline and unmounted, read it again and compare its
   SHA-256 with the backup. Require the full physical byte count and success
   from both commands; a truncated read is a failed backup even if a digest is
   printed. These pipeline examples require a shell supporting `pipefail`,
   such as the Mac's zsh.

   ```sh
   (set -o pipefail; sudo dd if=/dev/rdiskN bs=4m | shasum -a 256)
   diskutil eject /dev/diskN
   ```

7. Store the original card safely. Retain the size/hash record and a second
   private backup copy on separate storage. Verify that copy's size and hash.
   Never publish the provisioned image.
8. Before relying on backup restoration, write that backup to a suitable spare
   using the custom-image workflow in step 4, with customization disabled.
   Verify the first **backup-size bytes** against the backup, then boot it and
   confirm the expected account, launcher and basic display/input. Shut down,
   power off and remove it. Record the rehearsal result; file hashing alone is
   not a demonstrated restore. Relabel that spare before reusing it for Tyrell.

## 3 Verify and retain the selected Tyrell files

1. Open the pinned validation record above. Confirm the job, attempt and source
   identity before selecting any files. Preserve its reference with the run.
2. Recheck the XZ file size and SHA-256. Both must match the Selected image table.

   ```sh
   Z4_EXPORT='/Volumes/garage/tyrell-build/images/20261125T054827270121Z-dbd95ae2-attempt-0001'
   stat -f '%z' "$Z4_EXPORT/tyrell-zero-trixie-arm64-lite.img.xz"
   shasum -a 256 "$Z4_EXPORT/tyrell-zero-trixie-arm64-lite.img.xz"
   ```

3. Retain the dated export's `image-manifest.json`, `guest-image-manifest.json`,
   `build-inputs.json`, `image-verification.json`, `attempt.json`, `SHA256SUMS`
   and `image-input.tar`. Check the metadata and archive hashes against the
   validation record, using its original guest manifest and captured archive
   identities. Keep the export intact; a missing input is not a reason to
   substitute a later capture.
4. If the writer needs the raw image, verify the retained raw copy's size/hash
   against the table before selecting it. Do not overwrite a retained export
   when decompressing another copy. A missing or changed image stops this run.

   ```sh
   Z4_RAW='/Volumes/garage/tyrell-build/zero-nov19/raw/20261125T054827270121Z-dbd95ae2-attempt-0001.img'
   stat -f '%z' "$Z4_RAW"
   shasum -a 256 "$Z4_RAW"
   ```

## 4 Write and verify only the identified spare

These are instructions for a later operator action. No disk write is performed
by preparing the runbook.

1. Remove the original card from the reader and keep it stored. Insert the
   labelled spare. Disconnect unneeded removable drives, then identify the
   spare again with `diskutil list physical` and `diskutil info`.
   Record its current whole-disk identifier and exact capacity. Recheck after
   every reader reconnect; an identifier can change.
2. Use command-line tools with the verified local raw image. The November 30
   run uses `dd`, independent full-prefix readback and a target-specific macOS
   mount-approval guard. Keep that guard active through write, readback and
   eject; it must deny mounts only for the identified spare. Do not use the
   Raspberry Pi Imager app for this run.
   The [official guide](https://docs.m5stack.com/en/compute/cardputerzero/image)
   describes the reader workflow and device orientation.
3. **Preserve the image bytes without OS customization for this first run.**
   Do not inject accounts, SSH, Wi-Fi, hostname or first-boot scripts in the
   writer. Complete provisioning through the handheld's native Wizard instead.
   If the writer cannot preserve the selected bytes, stop and correct the
   writer or host mount behavior before retrying.
4. Match the writer's destination to the recorded spare label, reader and
   capacity. Confirm that its current contents may be erased, then start the
   write. Let writing and verification finish; retain the success/error record.
   Never skip failed verification.
5. **Before the card's first boot**, verify the raw image region independently.
   Keep the card unmounted and protected from automatic mounts. Decline
   initialization/repair prompts and do not browse or edit its volumes. Read
   only the first 4 GiB; a larger card's unused tail is not part of the selected
   image. The Mac's documented `dd` supports `iflag=fullblock`. The following is
   the readback command, not the mount protection or complete write procedure.

   ```sh
   diskutil unmountDisk /dev/diskN
   (set -o pipefail; sudo dd if=/dev/rdiskN bs=4m count=1024 iflag=fullblock | shasum -a 256)
   ```

6. Require pipeline success, exactly `4294967296` bytes read and raw SHA-256
   `167943270e90f2f5f8bf125362449181bfa31ce52f5ee91adfdde08284e59455`.
   Record the digest, byte count and any writer verification. If macOS or the
   writer changed the image, preserve that failure, correct the cause and make
   a new verified write. Do not reinterpret a mismatch as a pass.

   Unmounting alone does not prevent macOS automatically mounting a newly
   written FAT boot volume. Indexing or filesystem metadata writes can then
   change its bytes before readback. If that happens, retain the failed attempt
   and inspect the difference. A retry needs a tested writer or a target-specific
   mount-approval guard kept active through write, full readback and eject.
   Such a guard must leave other disks' mount behavior alone; do not stop the
   system's disk service or treat a modified card as a pristine hash match.
7. Eject the spare safely. With the handheld powered off and disconnected,
   insert it. Reconnect reliable power and begin the Z4 checklist. Record first
   power-on time. After first boot, disk-ID randomization, expansion and setup
   legitimately change the card; never compare the running card with this
   pre-boot whole-image hash and expect equality.

## 5 Recover from a failed Tyrell test

1. Record the last successful checklist step, visible screen, time, accessories,
   power source and symptom. Stop further app installs, updates and tuning.
2. If the local interface works, use its normal shutdown. If explicitly enabled
   authenticated SSH is reachable, use that recovery connection to retain
   diagnostics and request an orderly shutdown. SSH is not available by default;
   a blank screen does not justify guessing credentials or enabling a shell.
3. If neither path responds, record the failure and allow in-progress setup or
   storage operations time to finish. A forced power-off is the last resort on
   the spare and may damage its filesystem. Record it as an intervention;
   preserve the failed card state before any repair or rewrite.
4. Once powered off, disconnect power and accessories and exchange the spare
   for the original card. Restore the known working port/switch/accessory setup
   and boot normally. Verify the expected original account, launcher, display
   and keyboard. Record the recovery outcome; do not upgrade the controller.
5. If the original works, keep the failed spare offline. Make a private whole-card
   capture if diagnostics require it, using step 2 with the failed spare as the
   source and a new filename. Inspect only a copy; automatic repair would change
   evidence. Decide whether to fix the image or rewrite a fresh test card.
6. If the original also fails, stop OS testing and check power, card seating and
   the known working hardware configuration. Use the demonstrated private-backup
   restore path on another identified spare if the original is unreadable.
   If backup restoration was skipped, record that this fallback is unavailable.
   Do not repair, format or overwrite the original as an exploratory step.

The card reader is the primary recovery path. Use the official guide's USB
`rpiboot` fallback only as a separate, prepared procedure if a reader cannot be
used. Follow its current diagrams for switches and ports. USB recovery is not
part of this candidate's existing acceptance evidence and does not restore the
separate M5IOE1/PY32 firmware.

## 6 Repeat testing without changing the evidence

Keep failed attempts and their private captures. A fresh setup test requires a
new verified write and run label; do not delete readiness, disk-ID or expansion
markers to make a booted root appear factory-fresh. Record every package or
configuration change with its resulting test state.

An Imager-preconfigured path is a separate run on another fresh write. Record
the writer version and customization recipe privately, distinguish its modified
on-card bytes from the original export, and verify the intended customization
with a suitable retained reference. Do not label the modified write as matching
the original raw hash. It must converge on the same native readiness and
controlled reboot behavior in the Z4 checklist.

No memory or battery benefit follows from this recovery exercise. The refreshed
BSP requires a new matched control for Z5/Z6 comparisons; keep the baseline
power policy selected throughout Z4.
