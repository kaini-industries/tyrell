"""Synthetic boot observations only: no host manager, journal, device or session."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import test_collect as support

collector = support.collector
records = support.records
BOOT = "01234567-89ab-cdef-0123-456789abcdef"
OTHER_BOOT = "abcdef01-2345-6789-abcd-ef0123456789"


def properties(*, omit=(), invocation="1" * 32):
    blocks = []
    for unit in collector.BOOT_UNITS:
        if unit in omit:
            continue
        fields = {"Id": unit, "LoadState": "loaded", "ActiveState": "active", "SubState": "running",
                  "Result": "success", "ConditionResult": "yes", "InvocationID": invocation,
                  "InactiveExitTimestampMonotonic": "10", "ExecMainStartTimestampMonotonic": "20",
                  "ExecMainExitTimestampMonotonic": "0", "ActiveEnterTimestampMonotonic": "30"}
        blocks.append("\n".join(key + "=" + fields[key] for key in collector.BOOT_PROPERTIES))
    return ("\n\n".join(blocks) + "\n").encode()


class BootCollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        self.write(collector.BOOT_ID_PATH, BOOT + "\n")
        self.latch()

    def write(self, name, content):
        path = self.root / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def latch(self, mode="native-ready", identity=BOOT):
        self.write(collector.BOOT_STATE_PATH, json.dumps({"schema": 1, "mode": mode, "boot_id": identity,
                   "account": {"name": "PRIVATE_ACCOUNT", "home": "/home/PRIVATE_ACCOUNT"},
                   "config_sha256": "PRIVATE_CONFIG", "unrecognized": "PRIVATE_VALUE"}))

    def observe(self, output=None):
        return collector.observe_boot(collector.Reader(self.root),
                                      lambda: {"status": "ok", "stdout": output or properties()})

    def plan(self):
        plan = records.prepare("zero-nov25", "synthetic-boot")
        plan["conditions"] = {name: "synthetic fixture only" for name in records.CONDITIONS}
        plan["collection"] = {"settle_seconds": 0, "duration_seconds": 2, "interval_seconds": 1, "pids": []}
        return plan

    def collect(self, *, change=None, cancelled=lambda: False):
        clock = support.VirtualClock()
        clock.now = 1.0
        counter = [0]
        def take(*args, **kwargs):
            index = counter[0]
            counter[0] += 1
            if change:
                change(index)
            with patch.object(collector.time, "monotonic_ns", return_value=int(clock.now * 1e9)):
                boot = self.observe()
            return {"readings": {}, "metrics": {}, "boot": boot}
        output = Path(self.temp.name) / "output"
        result = collector.collect(self.plan(), output, self.root, clock=clock.clock, sleep=clock.sleep,
                                   take_snapshot=take, cancelled=cancelled, boot_milestones=True)
        return result, output

    def test_exact_systemd_properties_and_no_secret_latch_classification(self):
        boot = self.observe()
        self.assertEqual(boot["identity_status"], "ok")
        self.assertEqual(boot["session"], {"status": "ok", "mode": "configured",
                         "latched_mode": "native-ready", "boot_id": BOOT})
        self.assertEqual(boot["systemd"]["status"], "ok")
        row = boot["systemd"]["units"][collector.BOOT_UNITS[0]]
        self.assertEqual(row["properties"]["ExecMainStartTimestampMonotonic"], 20)
        self.assertEqual(row["properties"]["ExecMainExitTimestampMonotonic"], 0)
        self.assertEqual(boot["physical_readiness"], "operator_record_required")
        self.assertNotIn("first_frame", json.dumps(boot))
        self.assertNotIn("PRIVATE", json.dumps(boot))

    def test_setup_configured_and_recovery_are_latched_modes_only(self):
        for latched, mode in (("setup", "setup"), ("native-ready", "configured"), ("recovery", "recovery")):
            self.latch(latched)
            self.assertEqual(self.observe()["session"]["mode"], mode)
        self.latch("configured")
        self.assertEqual(self.observe()["session"]["status"], "malformed")

    def test_missing_unit_and_uncollected_journal_are_explicit(self):
        missing = collector.BOOT_UNITS[-1]
        boot = self.observe(properties(omit=(missing,)))
        self.assertEqual(boot["systemd"]["status"], "partial")
        self.assertEqual(boot["systemd"]["units"][missing]["status"], "missing")
        self.assertEqual(set(boot["systemd"]["units"][missing]["missing_fields"]), set(collector.BOOT_PROPERTIES))
        self.assertEqual(boot["journal"]["status"], "not_collected")
        self.assertNotIn("available", boot["journal"])

    def test_fixture_root_never_executes_the_host_manager(self):
        with patch.object(collector.subprocess, "Popen", side_effect=AssertionError("host command")):
            boot = collector.observe_boot(collector.Reader(self.root))
            snapshot = collector.snapshot(self.root, [], [], False, include_boot=True)
        self.assertEqual(boot["systemd"]["status"], "not_collected")
        self.assertEqual(snapshot["boot"]["systemd"]["status"], "not_collected")

    def test_duplicate_unknown_units_or_properties_are_rejected_without_raw_output(self):
        original = properties()
        for invalid in (original + b"\nId=unreviewed.service\nResult=success\n",
                        original.replace(b"Result=success", b"Result=success\nEnvironment=PRIVATE_SECRET", 1),
                        original.replace(b"Result=success", b"Result=success\nResult=success", 1),
                        original + b"\xff"):
            report = collector.systemd_properties({"status": "ok", "stdout": invalid}, 100)
            self.assertEqual(report["status"], "malformed")
            self.assertNotIn("PRIVATE_SECRET", json.dumps(report))
            self.assertNotIn("stdout", report)

    def test_malformed_and_out_of_order_properties_never_become_milestones(self):
        for invalid in (b"-1", b"NaN", b"9999999999999999999999999999", b"101"):
            output = properties().replace(b"ExecMainStartTimestampMonotonic=20",
                                          b"ExecMainStartTimestampMonotonic=" + invalid, 1)
            row = collector.systemd_properties({"status": "ok", "stdout": output}, 100)["units"][collector.BOOT_UNITS[0]]
            self.assertEqual(row["status"], "malformed")
            self.assertEqual(row["properties"], {})
        output = properties().replace(b"InactiveExitTimestampMonotonic=10", b"InactiveExitTimestampMonotonic=25", 1)
        self.assertEqual(collector.systemd_properties({"status": "ok", "stdout": output}, 100)
                         ["units"][collector.BOOT_UNITS[0]]["status"], "malformed")

    def test_inactive_service_exit_cannot_precede_start(self):
        output = properties().replace(b"ActiveState=active", b"ActiveState=inactive", 1)
        output = output.replace(b"ExecMainExitTimestampMonotonic=0", b"ExecMainExitTimestampMonotonic=15", 1)
        row = collector.systemd_properties({"status": "ok", "stdout": output}, 100)["units"][collector.BOOT_UNITS[0]]
        self.assertEqual(row["status"], "malformed")

    def test_missing_malformed_or_other_boot_latch_is_not_configured(self):
        path = self.root / collector.BOOT_STATE_PATH.lstrip("/")
        path.unlink()
        self.assertEqual(self.observe()["session"]["status"], "missing")
        for text in ('{"schema":1,"schema":1}', '{"schema":1,"mode":[],"boot_id":"' + BOOT + '"}', "bad JSON"):
            self.write(collector.BOOT_STATE_PATH, text)
            self.assertEqual(self.observe()["session"]["status"], "malformed")
        self.latch(identity=OTHER_BOOT)
        self.assertEqual(self.observe()["session"]["status"], "boot_mismatch")

    def test_boot_id_change_during_command_is_not_a_single_boot_observation(self):
        def reboot():
            self.write(collector.BOOT_ID_PATH, OTHER_BOOT + "\n")
            self.latch(identity=OTHER_BOOT)
            return {"status": "ok", "stdout": properties()}
        boot = collector.observe_boot(collector.Reader(self.root), reboot)
        self.assertEqual(boot["identity_status"], "changed")
        self.assertEqual(boot["session"]["status"], "changed")

    def test_stable_boot_bundle_is_software_observation_only(self):
        result, output = self.collect()
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["boot_observation"]["status"], "observed")
        self.assertFalse(result["hardware_acceptance"])
        self.assertFalse(result["claims_release_approval"])
        samples = [json.loads(line) for line in (output / "samples.jsonl").read_text().splitlines()]
        self.assertTrue(all(sample["boot"]["physical_readiness"] == "operator_record_required" for sample in samples))
        self.assertEqual(records.inspect_bundle(output)[1]["boot_observation"], result["boot_observation"])

    def test_reboot_or_session_mode_changes_fail_completion(self):
        for change in ("boot", "mode"):
            with self.subTest(change=change):
                def change_after_first(index):
                    if index == 1:
                        if change == "boot":
                            self.write(collector.BOOT_ID_PATH, OTHER_BOOT + "\n")
                            self.latch(identity=OTHER_BOOT)
                        else:
                            self.latch("setup")
                result, output = self.collect(change=change_after_first)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["sample_count"], 2)
                self.assertEqual(result["boot_observation"]["status"], "incomplete")
                self.assertEqual(records.inspect_bundle(output)[1]["status"], "failed")
                for path in output.iterdir():
                    path.unlink()
                output.rmdir()
                self.write(collector.BOOT_ID_PATH, BOOT + "\n")
                self.latch()

    def test_later_service_invocations_are_explicitly_incomplete(self):
        original = self.observe
        calls = [0]
        def restarted(*args):
            calls[0] += 1
            boot = original(*args)
            if calls[0] > 1:
                for row in boot["systemd"]["units"].values():
                    row["properties"]["InvocationID"] = "2" * 32
            return boot
        with patch.object(self, "observe", side_effect=restarted):
            result, output = self.collect()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["boot_observation"]["status"], "incomplete")
        self.assertEqual(result["boot_observation"]["unit_invocation_changed"], sorted(collector.BOOT_UNITS))
        self.assertEqual(records.inspect_bundle(output)[1]["boot_observation"], result["boot_observation"])

    def test_missing_units_make_the_boot_summary_incomplete_without_invented_zero(self):
        original = self.observe
        with patch.object(self, "observe", side_effect=lambda: original(properties(omit=(collector.BOOT_UNITS[0],)))):
            result, output = self.collect()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["boot_observation"]["status"], "incomplete")
        self.assertEqual(result["boot_observation"]["missing_or_invalid_samples"], 3)
        self.assertEqual(records.inspect_bundle(output)[1]["boot_observation"], result["boot_observation"])

    def test_missing_boot_identity_fails_collection_and_keeps_an_inspectable_partial_record(self):
        (self.root / collector.BOOT_ID_PATH.lstrip("/")).unlink()
        result, output = self.collect()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["sample_count"], 1)
        self.assertIsNone(result["boot_observation"]["boot_id"])
        self.assertEqual(result["boot_observation"]["missing_or_invalid_samples"], 1)
        self.assertEqual(records.inspect_bundle(output)[1]["status"], "failed")

    def test_timeout_or_denied_manager_is_missing_evidence_not_a_successful_milestone(self):
        for failure in ("timeout", "denied", "missing", "oversized", "error"):
            report = collector.systemd_properties({"status": failure}, 100)
            self.assertEqual(report["status"], failure)
            self.assertTrue(all(row["status"] == failure and not row["properties"]
                                for row in report["units"].values()))

    def test_command_is_fixed_and_environment_does_not_inherit_session_secrets(self):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, properties())
        os.close(write_fd)
        stream = os.fdopen(read_fd, "rb")
        process = Mock(stdout=stream)
        process.wait.return_value = 0
        process.poll.return_value = 0
        with patch.object(collector.subprocess, "Popen", return_value=process) as popen:
            command = collector.systemd_show()
        self.assertEqual(command["status"], "ok")
        args, kwargs = popen.call_args
        self.assertEqual(args, (collector.BOOT_COMMAND,))
        self.assertNotIn("shell", kwargs)
        self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", kwargs["env"])
        self.assertNotIn("HOME", kwargs["env"])
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertFalse(any(arg in collector.BOOT_COMMAND for arg in ("start", "restart", "enable", "status")))

    def test_command_output_and_timeout_have_hard_bounds(self):
        for data, expected in ((b"x" * 65, "oversized"), (b"", "timeout")):
            read_fd, write_fd = os.pipe()
            if data:
                os.write(write_fd, data)
            process = Mock(stdout=os.fdopen(read_fd, "rb"))
            process.poll.return_value = None
            process.wait.return_value = 0
            try:
                started = time.monotonic()
                with patch.object(collector.subprocess, "Popen", return_value=process), \
                        patch.object(collector, "BOOT_COMMAND_BYTES", 32), \
                        patch.object(collector, "BOOT_COMMAND_SECONDS", 0.02):
                    command = collector.systemd_show()
                self.assertEqual(command, {"status": expected})
                self.assertLess(time.monotonic() - started, 0.5)
                process.kill.assert_called_once()
            finally:
                os.close(write_fd)

    def test_cancelled_boot_capture_is_interrupted_and_retains_no_completion(self):
        result, output = self.collect(cancelled=lambda: True)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(result["sample_count"], 0)
        self.assertEqual(result["boot_observation"]["status"], "incomplete")
        self.assertEqual((output / "samples.jsonl").read_bytes(), b"")
        self.assertEqual(records.inspect_bundle(output)[1]["status"], "interrupted")

    def test_supervisor_can_cancel_a_stalled_boot_snapshot_without_waiting_for_timeout(self):
        polls = [0]
        def cancelled():
            polls[0] += 1
            return polls[0] >= 3
        with patch.object(collector, "snapshot", side_effect=lambda *args, **kwargs: time.sleep(1)):
            started = time.monotonic()
            result = collector.supervised_snapshot(self.root, [], [], False, include_boot=True,
                                                   timeout=1, cancelled=cancelled)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertTrue(result["snapshot_failed"])
        self.assertEqual(result["readings"]["collector"]["status"], "cancelled")

    def test_inflight_cancel_keeps_failed_snapshot_and_a_valid_interrupted_bundle(self):
        clock = support.VirtualClock()
        stopped = [False]
        def take(*args, **kwargs):
            stopped[0] = True
            return {"readings": {"collector": {"status": "cancelled"}}, "metrics": {}, "snapshot_failed": True}
        output = Path(self.temp.name) / "output"
        result = collector.collect(self.plan(), output, self.root, clock=clock.clock, sleep=clock.sleep,
                                   take_snapshot=take, cancelled=lambda: stopped[0], boot_milestones=True)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(result["sample_count"], 1)
        self.assertEqual(result["boot_observation"]["missing_or_invalid_samples"], 1)
        self.assertEqual(records.inspect_bundle(output)[1]["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
