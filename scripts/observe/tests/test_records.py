"""Fixture evidence cannot silently become a hardware or memory acceptance."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("observation_records", Path(__file__).parents[1] / "records.py")
records = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(records)


def plan(profile="zero"):
    value = records.prepare(profile, profile + "-fixture")
    value["conditions"] = {key: "fixture only" for key in records.CONDITIONS}
    value["collection"] = {"settle_seconds": 0, "duration_seconds": 2, "interval_seconds": 1, "pids": []}
    return value


def reading(raw, path=None):
    result = {"status": "ok", "raw": raw + "\n"}
    if path:
        result["resolved_path"] = path
    return result


def controls():
    prefix = "/sys/devices/system/cpu/cpufreq/"
    observed = {prefix + "policy0/" + key: reading(value) for key, value in (
        ("scaling_governor", "ondemand"), ("scaling_min_freq", "600000"), ("scaling_max_freq", "1000000"))}
    observed.update({prefix + "ondemand/" + key: reading(value) for key, value in (
        ("sampling_rate", "100000"), ("sampling_down_factor", "50"), ("up_threshold", "50"),
        ("ignore_nice_load", "0"), ("powersave_bias", "0"), ("io_is_busy", "0"))})
    observed["/sys/class/backlight/fake/brightness"] = reading("50")
    for group in ("/sys/bus/usb/devices/", "/sys/class/backlight/", "/sys/devices/system/cpu/cpufreq/"):
        observed[group] = {"status": "ok", "count": 1}
    # Synthetic topology deliberately uses bus9; the algorithm must not select
    # a bus number or a VID/PID without the observed ancestry and drivers.
    base = "/sys/bus/usb/devices/"
    canonical = "/sys/devices/platform/fixture/usb9"
    for name, path, mode in (("usb9", canonical, "auto"), ("9-1", canonical + "/9-1", "auto"),
                             ("9-1.2", canonical + "/9-1/9-1.2", "on")):
        observed[base + name + "/power/control"] = reading(mode, path + "/power/control")
        observed[base + name + "/power/autosuspend_delay_ms"] = reading("2000", path + "/power/autosuspend_delay_ms")
    leaf = base + "9-1.2"
    path = canonical + "/9-1/9-1.2"
    observed[leaf + "/idVendor"] = reading("0fe6")
    observed[leaf + "/idProduct"] = reading("9900")
    observed[leaf + "/uevent"] = reading("DRIVER=r8152-cfgselector", path + "/uevent")
    observed[leaf + ":1.0/uevent"] = reading("DRIVER=r8152", path + "/9-1.2:1.0/uevent")
    return observed


def bundle(directory, profile="zero", memory=100000, mutate=None, status="completed"):
    directory.mkdir()
    run_plan = plan(profile)
    samples = []
    for index in range(3):
        observed = controls()
        observed["/proc/meminfo"] = reading("MemAvailable: " + str(memory) + " kB")
        samples.append({"schema": 1, "index": index, "elapsed_seconds": index,
                        "readings": observed, "metrics": {"mem_available_kib": memory}})
    result = {"schema": 1, "kind": "tyrell-observation-result", "status": status,
              "claims_release_approval": False, "hardware_acceptance": False,
              "timing": {"settle_seconds": 0, "requested_duration_seconds": 2,
                         "elapsed_seconds_including_settle": 2, "observed_seconds": 2,
                         "observer_cpu_seconds": 0.01, "snapshot_child_cpu_seconds": 0.01, "missed_samples": 0},
              "identity": {"reference_proven": False, "kernel_release": reading(run_plan["reference"]["kernel_release"]),
                           "app_packages": {"tyrell-status": {"version": "0.1.0-1", "status": "install ok installed"}}},
              "tool_sha256": {name: records.sha(records.read_bytes(Path(records.__file__).with_name(name)))
                              for name in ("collect.py", "records.py")}}
    if mutate:
        mutate(run_plan, result, samples)
    plan_raw = records.encoded(run_plan)
    samples_raw = b"".join(records.encoded(row).replace(b"\n", b"") + b"\n" for row in samples)
    result.update(plan_sha256=records.sha(plan_raw), samples_sha256=records.sha(samples_raw), sample_count=len(samples))
    (directory / "plan.json").write_bytes(plan_raw)
    (directory / "samples.jsonl").write_bytes(samples_raw)
    (directory / "result.json").write_bytes(records.encoded(result))
    return directory


def boot_fixture(run_plan, result, samples):
    identity = "12345678-1234-1234-1234-123456789abc"
    result["boot_observation"] = {
        "schema": 1, "enabled": True, "status": "observed", "boot_id": identity,
        "session_mode": "configured", "unit_invocation_changed": [], "missing_or_invalid_samples": 0,
        "systemd_excludes_firmware_time": True, "physical_readiness": "operator_record_required",
        "journal": "not_collected"}
    for index, sample in enumerate(samples):
        start_us = (10 + index) * 1000000
        units = {name: {"status": "ok", "properties": {
            "Id": name, "LoadState": "loaded", "ActiveState": "active", "SubState": "running",
            "Result": "success", "ConditionResult": "yes", "InvocationID": "a" * 32,
            "InactiveExitTimestampMonotonic": 1000000, "ExecMainStartTimestampMonotonic": 2000000,
            "ExecMainExitTimestampMonotonic": 0, "ActiveEnterTimestampMonotonic": 3000000}, "missing_fields": []}
            for name in records.BOOT_UNITS}
        sample.update(monotonic_seconds=10 + index, capture_started_seconds=index,
                      capture_finished_seconds=index + 0.1, boot={
                          "schema": 1, "boot_id": {"status": "ok", "value": identity},
                          "boot_id_after": {"status": "ok", "value": identity}, "identity_status": "ok",
                          "clocks": {"clock": "CLOCK_MONOTONIC", "started_us": start_us + 1000,
                                     "finished_us": start_us + 2000},
                          "session": {"status": "ok", "mode": "configured", "latched_mode": "native-ready",
                                      "boot_id": identity}, "systemd": {"status": "ok", "units": units},
                          "journal": {"status": "not_collected", "reason": "Independent journal evidence required."},
                          "physical_readiness": "operator_record_required"})


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_template_is_explicitly_not_ready_and_keeps_fifteen_gates(self):
        value = records.prepare("zero", "new-run")
        self.assertEqual(len(value["acceptance"]), 15)
        with self.assertRaisesRegex(ValueError, "unrecorded"):
            records.validate_plan(value)
        records.validate_plan(plan())

    def test_legacy_prepared_records_remain_byte_identical(self):
        expected = {
            "zero": "90f870e146635a66973ccde72d7fa7896316bdff2808acc35e5e76fba60d2168",
            "control": "61e8e232a0c2eb41ec95bb75a8b378da26a560a6f733c5a05c80f9d8e5eb0521",
        }
        for profile, digest in expected.items():
            with self.subTest(profile=profile):
                self.assertEqual(records.sha(records.encoded(records.prepare(profile, "legacy-" + profile))), digest)
                self.assertNotIn("id", records.reference(profile))
                records.validate_plan(plan(profile))

    def test_november_reference_binds_exact_image_evidence_contract_and_all_gates(self):
        value = plan("zero-nov25")
        records.validate_plan(value)
        ref = value["reference"]
        self.assertEqual(ref["id"], "zero-nov25")
        self.assertEqual(ref["profile"], "zero")
        self.assertEqual(ref["raw_image_bytes"], 4294967296)
        self.assertEqual(ref["raw_image_sha256"], "167943270e90f2f5f8bf125362449181bfa31ce52f5ee91adfdde08284e59455")
        self.assertEqual(ref["export_manifest_sha256"], "07df606ea77ae755cf54bfdf3dc216bf0debaa3ecaa525228dcb33efa227e7df")
        self.assertEqual(ref["source_commit"], "9b2f09c9bdf8418558ca5e04d9f4dad0f8291fda")
        self.assertEqual(ref["bsp_commit"], "a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4")
        self.assertEqual(ref["kernel_release"], "6.18.39+rpt-rpi-v8")
        self.assertEqual(ref["evidence_sha256"], "7a8fd974347969ed78c1c92a1c9c9161932283b525c96b87cc93f075bc13cd72")
        self.assertEqual(ref["evidence_bytes"], 10450)
        self.assertEqual(ref["hardware_contract"], {
            "path": "image/contracts/tyrell-zero-hardware-nov19.json", "bytes": 2973,
            "sha256": "725610b8a319f420671a62c75d621c51da3e0a7f195fc3c90c53088fc2d72e6e"})
        self.assertEqual(ref["app_packages"], [{"name": "tyrell-status", "version": "0.1.0-1",
            "sha256": "15471a8f605e826d6f81daf3260602042b70b9c19330cb03b0bf839039533b2b"}])
        self.assertEqual(set(value["acceptance"]), {
            "boot_sd", "lcd_backlight", "keyboard", "power_gauge", "audio", "hdmi", "camera",
            "imu_compass", "rtc", "infrared", "wifi_ssh", "bluetooth", "ethernet", "usb_modes", "expansion"})
        self.assertTrue(all(row == {"result": "not-tested", "evidence": []}
                            for row in value["acceptance"].values()))

    def test_named_reference_fields_cannot_relabel_legacy_or_arbitrary_manifests(self):
        for key, bad in (("id", "zero-nov25-control"), ("profile", "control"),
                         ("raw_image_sha256", records.reference("zero")["raw_image_sha256"]),
                         ("raw_image_bytes", 4328521728), ("raw_image_bytes", 4294967296.0),
                         ("evidence_path", "/tmp/other-evidence.json"),
                         ("evidence_sha256", "0" * 64), ("bsp_commit", "0" * 40),
                         ("hardware_contract", {"path": "/tmp/other-contract.json", "sha256": "0" * 64, "bytes": 2973})):
            value = plan("zero-nov25")
            value["reference"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                records.validate_plan(value)
        value = plan("zero-nov25")
        value["reference"].pop("id")
        with self.assertRaises(ValueError):
            records.validate_plan(value)
        value = plan("zero-nov25")
        value["acceptance"].pop("power_gauge")
        with self.assertRaisesRegex(ValueError, "fifteen"):
            records.validate_plan(value)

    def test_unknown_reference_never_reads_a_user_selected_path(self):
        for unknown in ("control-nov25", "zero-nov19", "../arbitrary", None, ["zero-nov25"]):
            with self.subTest(unknown=unknown), mock.patch.object(records, "read_bytes") as read:
                with self.assertRaisesRegex(ValueError, "unknown reference"):
                    records.reference(unknown)
                read.assert_not_called()

    def test_edited_retained_evidence_and_contract_fail_before_relabelling(self):
        for name, profile in (("EVIDENCE", "zero"), ("HARDWARE", "control"),
                              ("NOV25_EVIDENCE", "zero-nov25"), ("NOV25_HARDWARE", "zero-nov25")):
            original = getattr(records, name)
            changed = self.root / name
            # Whitespace-only edits also change the retained identity.
            changed.write_bytes(records.read_bytes(original).replace(b"  ", b"\t ", 1))
            with self.subTest(name=name), mock.patch.object(records, name, changed):
                with self.assertRaisesRegex(ValueError, "retained reference"):
                    records.reference(profile)

    def test_named_reference_reads_only_bounded_retained_record_paths(self):
        original = records.read_bytes
        with mock.patch.object(records, "read_bytes", wraps=original) as read:
            records.reference("zero-nov25")
        self.assertEqual(read.call_args_list, [mock.call(records.NOV25_HARDWARE, 2973),
                                               mock.call(records.NOV25_EVIDENCE, 10450)])

    def test_november_bundle_validates_but_cannot_reuse_older_matched_control(self):
        november = bundle(self.root / "november", "zero-nov25", memory=140000)
        run_plan, _, _ = records.inspect_bundle(november)
        self.assertEqual(run_plan["reference"]["id"], "zero-nov25")
        control = bundle(self.root / "control", "control", memory=100000)
        result = records.compare(november, control)
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(any("no retained matched control" in reason for reason in result["reasons"]))
        self.assertIsNone(result["median_mem_available_difference_kib"])
        self.assertIsNone(result["target_observed_in_this_pair"])
        self.assertFalse(result["grants_release_approval"])

    def test_november_boot_milestones_bind_software_bounds_and_leave_journals_and_frames_unobserved(self):
        target = bundle(self.root / "boot", "zero-nov25", mutate=boot_fixture)
        _, result, samples = records.inspect_bundle(target)
        self.assertEqual(result["boot_observation"]["status"], "observed")
        self.assertEqual(result["boot_observation"]["journal"], "not_collected")
        self.assertEqual(result["boot_observation"]["physical_readiness"], "operator_record_required")
        self.assertEqual(samples[0]["boot"]["systemd"]["units"][records.BOOT_UNITS[0]]["properties"][
            "ExecMainExitTimestampMonotonic"], 0)
        self.assertFalse(result["hardware_acceptance"])

    def test_not_found_units_cannot_be_rehashed_as_successfully_observed(self):
        def not_found(p, r, s):
            boot_fixture(p, r, s)
            for sample in s:
                row = sample["boot"]["systemd"]["units"][records.BOOT_UNITS[0]]
                row["properties"]["LoadState"] = "not-found"
        # The fixture writes fresh valid sample/result hashes after the edits.
        # All row, systemd and summary statuses still claim the original success.
        target = bundle(self.root / "not-found-labelled-ok", "zero-nov25", mutate=not_found)
        with self.assertRaisesRegex(ValueError, "unit status contradicts"):
            records.inspect_bundle(target)
        def explicit_missing(p, r, s):
            not_found(p, r, s)
            for sample in s:
                sample["boot"]["systemd"]["units"][records.BOOT_UNITS[0]]["status"] = "missing"
                sample["boot"]["systemd"]["status"] = "partial"
            r["boot_observation"].update(status="incomplete", missing_or_invalid_samples=len(s))
        target = bundle(self.root / "not-found-explicit-missing", "zero-nov25", mutate=explicit_missing)
        self.assertEqual(records.inspect_bundle(target)[1]["boot_observation"]["status"], "incomplete")

    def test_boot_mismatches_and_timestamp_relabelling_are_rejected_even_with_valid_bundle_hashes(self):
        def props(samples):
            return samples[0]["boot"]["systemd"]["units"][records.BOOT_UNITS[0]]["properties"]
        mutations = (
            lambda r, s: r.pop("boot_observation"),
            lambda r, s: r["boot_observation"].update(physical_readiness="ready"),
            lambda r, s: r["boot_observation"].update(journal="available"),
            lambda r, s: s[0]["boot"].update(physical_readiness="ready"),
            lambda r, s: s[0]["boot"]["journal"].update(status="ok"),
            lambda r, s: s[0]["boot"]["boot_id_after"].update(value="abcdefab-1234-1234-1234-123456789abc"),
            lambda r, s: s[0]["boot"]["session"].update(boot_id="abcdefab-1234-1234-1234-123456789abc"),
            lambda r, s: s[1]["boot"]["session"].update(mode="setup", latched_mode="setup"),
            lambda r, s: s[0]["boot"]["clocks"].update(finished_us=20000000),
            lambda r, s: s[0]["boot"]["clocks"].update(started_us=True),
            lambda r, s: s[0]["boot"]["clocks"].update(clock="CLOCK_REALTIME"),
            lambda r, s: s[0]["boot"]["clocks"].update(boottime_started_us=10000000),
            lambda r, s: s[0].pop("capture_finished_seconds"),
            lambda r, s: props(s).update(ExecMainStartTimestampMonotonic=500000),
            lambda r, s: props(s).update(ActiveEnterTimestampMonotonic=500000),
            lambda r, s: props(s).update(ExecMainStartTimestampMonotonic=999999999),
            lambda r, s: props(s).update(ExecMainStartTimestampMonotonic=2000000.0),
            lambda r, s: props(s).update(Environment="private contents"),
            lambda r, s: s[0]["boot"]["systemd"]["units"].update({"arbitrary.service": {}}),
            lambda r, s: s[0].pop("boot"),
        )
        for index, mutation in enumerate(mutations):
            def mutate(p, r, s):
                boot_fixture(p, r, s)
                mutation(r, s)
            target = bundle(self.root / ("bad-boot-" + str(index)), "zero-nov25", mutate=mutate)
            with self.subTest(index=index), self.assertRaises(ValueError):
                records.inspect_bundle(target)

    def test_failed_reboot_keeps_evidence_but_cannot_complete(self):
        def reboot(p, r, s):
            boot_fixture(p, r, s)
            for sample in s[1:]:
                new_id = "abcdefab-1234-1234-1234-123456789abc"
                sample["boot"]["boot_id"]["value"] = new_id
                sample["boot"]["boot_id_after"]["value"] = new_id
                sample["boot"]["session"]["boot_id"] = new_id
            r["boot_observation"].update(status="incomplete", missing_or_invalid_samples=2)
        failed = bundle(self.root / "reboot-failed", "zero-nov25", mutate=reboot, status="failed")
        records.inspect_bundle(failed)
        completed = bundle(self.root / "reboot-completed", "zero-nov25", mutate=reboot)
        with self.assertRaisesRegex(ValueError, "missing/changed boot or session"):
            records.inspect_bundle(completed)

    def test_missing_systemd_milestone_is_explicit_incomplete_not_a_zero_or_physical_pass(self):
        def missing(p, r, s):
            boot_fixture(p, r, s)
            unit = s[0]["boot"]["systemd"]["units"][records.BOOT_UNITS[0]]
            unit.update(status="incomplete", missing_fields=["ActiveEnterTimestampMonotonic"])
            unit["properties"].pop("ActiveEnterTimestampMonotonic")
            s[0]["boot"]["systemd"]["status"] = "partial"
            r["boot_observation"].update(status="incomplete", missing_or_invalid_samples=1)
        target = bundle(self.root / "missing-milestone", "zero-nov25", mutate=missing)
        _, result, _ = records.inspect_bundle(target)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["boot_observation"]["status"], "incomplete")
        def false_summary(p, r, s):
            missing(p, r, s)
            r["boot_observation"].update(status="observed", missing_or_invalid_samples=0)
        target = bundle(self.root / "false-milestone", "zero-nov25", mutate=false_summary)
        with self.assertRaisesRegex(ValueError, "summary differs"):
            records.inspect_bundle(target)

    def test_unit_restart_and_failed_snapshot_remain_incomplete(self):
        def restart(p, r, s):
            boot_fixture(p, r, s)
            unit = records.BOOT_UNITS[0]
            s[2]["boot"]["systemd"]["units"][unit]["properties"]["InvocationID"] = "b" * 32
            r["boot_observation"].update(status="incomplete", unit_invocation_changed=[unit])
        target = bundle(self.root / "restart", "zero-nov25", mutate=restart)
        records.inspect_bundle(target)
        def failed(p, r, s):
            boot_fixture(p, r, s)
            s[2].pop("boot")
            s[2]["snapshot_failed"] = True
            r["boot_observation"].update(status="incomplete", missing_or_invalid_samples=1)
        target = bundle(self.root / "snapshot-failed", "zero-nov25", mutate=failed, status="failed")
        records.inspect_bundle(target)

    def test_changed_export_or_new_app_cannot_be_relabelled_original_control(self):
        for key in ("raw_image_sha256", "source_commit", "evidence_sha256"):
            value = plan()
            value["reference"][key] = "0" * len(value["reference"][key])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "retained baseline"):
                records.validate_plan(value)
        value = plan()
        value["reference"]["app_packages"][0]["version"] = "0.1.2-1"
        with self.assertRaises(ValueError):
            records.validate_plan(value)

    def test_plan_cannot_mark_physical_gates_passed(self):
        value = plan()
        value["acceptance"]["lcd_backlight"]["result"] = "passed"
        with self.assertRaisesRegex(ValueError, "hardware acceptance"):
            records.validate_plan(value)

    def test_plan_bounds_and_unknown_fields_are_not_silently_ignored(self):
        for key, bad in (("duration_seconds", True), ("duration_seconds", 1801),
                         ("settle_seconds", 601), ("interval_seconds", 0),
                         ("pids", [1, 1]), ("pids", [True])):
            value = plan()
            value["collection"][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                records.validate_plan(value)
        value = plan()
        value["root"] = "/arbitrary/path"
        with self.assertRaises(ValueError):
            records.validate_plan(value)

    def test_record_reads_refuse_duplicate_keys_nonfinite_fifo_link_and_oversize(self):
        target = self.root / "target"
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}'):
            target.write_bytes(raw)
            with self.assertRaises(ValueError):
                records.load_json(target)
        target.write_bytes(b"12345")
        with self.assertRaises(ValueError):
            records.load_json(target, 4)
        link = self.root / "link"
        link.symlink_to(target)
        with self.assertRaises(OSError):
            records.load_json(link)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, "regular"):
            records.load_json(fifo)

    def test_existing_report_never_overwritten(self):
        target = self.root / "report"
        records.save_new(target, {"old": 1})
        with self.assertRaises(FileExistsError):
            records.save_new(target, {"new": 2})
        self.assertEqual(records.load_json(target), {"old": 1})

    def test_bundle_mutation_and_false_completion_fail(self):
        good = bundle(self.root / "good")
        records.inspect_bundle(good)
        (good / "samples.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            records.inspect_bundle(good)
        for name, mutate in (("empty", lambda p, r, s: s.clear()),
                             ("short", lambda p, r, s: s.__setitem__(slice(None), s[:1])),
                             ("metric", lambda p, r, s: s[0]["metrics"].update(mem_available_kib=999)),
                             ("badreading", lambda p, r, s: s[0]["readings"].update({"/bad": []})),
                             ("timing", lambda p, r, s: r["timing"].update(observed_seconds=0)),
                             ("schedule", lambda p, r, s: s[1].update(elapsed_seconds=0.5)),
                             ("nonmonotonic", lambda p, r, s: s[1].update(elapsed_seconds=0))):
            target = bundle(self.root / name, mutate=mutate)
            with self.subTest(name=name), self.assertRaises(ValueError):
                records.inspect_bundle(target)

    def test_synthetic_matched_pair_only_describes_target_and_denies_acceptance(self):
        zero = bundle(self.root / "zero", memory=140000)
        control = bundle(self.root / "control", "control", memory=100000)
        result = records.compare(zero, control)
        self.assertEqual(result["status"], "descriptive-only")
        self.assertEqual(result["median_mem_available_difference_kib"], 40000)
        self.assertTrue(result["target_observed_in_this_pair"])
        self.assertFalse(result["grants_release_approval"])
        self.assertFalse(result["hardware_acceptance"])

    def test_incomplete_mismatched_or_intervention_runs_block_target_interpretation(self):
        control = bundle(self.root / "control", "control")
        mutations = (
            lambda p, r, s: r.update(status="interrupted"),
            lambda p, r, s: p.update(purpose="h1-backlight"),
            lambda p, r, s: p["conditions"].update(audio="different"),
            lambda p, r, s: r["identity"]["kernel_release"].update(raw="different"),
            lambda p, r, s: r["identity"]["app_packages"]["tyrell-status"].update(version="0.1.2-1"),
            lambda p, r, s: r["tool_sha256"].update({"collect.py": "0" * 64}),
            lambda p, r, s: [row["readings"].pop("/sys/class/backlight/fake/brightness") for row in s],
            lambda p, r, s: [row["readings"].__setitem__("/sys/bus/usb/devices/9-1.2/uevent", reading("DRIVER=other")) for row in s],
        )
        for index, mutation in enumerate(mutations):
            zero = bundle(self.root / str(index), memory=140000, mutate=mutation)
            result = records.compare(zero, control)
            with self.subTest(index=index):
                self.assertEqual(result["status"], "blocked")
                self.assertIsNone(result["target_observed_in_this_pair"])

    def test_matching_optimized_policy_is_not_the_baseline(self):
        def optimized(p, r, samples):
            for sample in samples:
                sample["readings"]["/sys/devices/system/cpu/cpufreq/ondemand/sampling_down_factor"] = reading("1")
        zero = bundle(self.root / "zero", mutate=optimized)
        control = bundle(self.root / "control", "control", mutate=optimized)
        self.assertEqual(records.compare(zero, control)["status"], "blocked")

    def test_missing_or_disappearing_policy_readback_is_not_zero_or_equal(self):
        samples = [{"readings": controls()}, {"readings": controls()}]
        samples[1]["readings"]["/sys/bus/usb/devices/9-1.2/power/control"] = {"status": "denied"}
        self.assertIsNone(records.effective_controls(samples))

    def test_stable_unsupported_interface_and_duplicate_tunables_are_allowed(self):
        samples = [{"readings": controls()}, {"readings": controls()}]
        optional = ("/sys/devices/system/cpu/cpufreq/policy0/ondemand/sampling_down_factor",
                    "/sys/bus/usb/devices/9-1.2:1.0/power/autosuspend_delay_ms")
        for sample in samples:
            sample["readings"].update({name: {"status": "missing"} for name in optional})
        self.assertIsNotNone(records.effective_controls(samples))
        samples[1]["readings"].pop(optional[0])
        self.assertIsNone(records.effective_controls(samples))

    def test_truncated_device_enumeration_blocks_comparison(self):
        samples = [{"readings": controls()}]
        samples[0]["readings"]["/sys/bus/usb/devices/"] = {"status": "oversized", "limit": 16}
        self.assertIsNone(records.effective_controls(samples))


if __name__ == "__main__":
    unittest.main()
