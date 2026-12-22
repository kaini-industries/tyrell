# SPDX-License-Identifier: MIT
from importlib.util import module_from_spec, spec_from_file_location
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE))
import state
import completion

spec = spec_from_file_location("wizard_patch", HERE / "apply-patches.py")
patcher = module_from_spec(spec)
spec.loader.exec_module(patcher)
BOOT = "12345678-1234-1234-1234-123456789abc"


class Cut(BaseException):
    pass


class WizardFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.files = state.Files(Path(temporary.name), os.getuid())
        for directory in ["/etc/tyrell-zero", "/var/lib/tyrell-zero", "/var/lib/LaunchWizard",
                          "/var/lib/applaunch", "/run", "/usr/share/tyrell-zero", "/proc/sys/kernel/random"]:
            self.files.path(directory).mkdir(parents=True, exist_ok=True)
        self.files.write_json(state.INTEGRATION, {"test": "qualification validated by state integration tests"})
        # Keep transaction tests independent of integration receipt schema;
        # integration validation itself has separate fail-closed state tests.
        pin = patch.object(state, "integration", lambda files: files.digest(state.INTEGRATION))
        pin.start()
        self.addCleanup(pin.stop)
        self.files.write("/proc/sys/kernel/random/boot_id", BOOT + "\n")
        self.lookup = lambda _uid: types.SimpleNamespace(pw_name="native", pw_uid=1000,
                                                        pw_gid=1000, pw_dir="/home/native",
                                                        pw_shell="/bin/bash")
        self.reboots = []
        self.tx = completion.Completion(self.files, self.lookup, lambda: self.reboots.append(True))
        state.latch_boot(self.files, BOOT, self.lookup)
        for marker in state.MARKERS:
            self.files.write(marker, "1\n", 0o600)

    def normal(self):
        self.tx.authorize()
        self.tx.begin("native")
        for n in range(1, 6):
            self.tx.authorize()
            self.tx.advance("native", n)
        for action in ["configure", "commit", "finalize"]:
            self.tx.authorize()
            getattr(self.tx, action)("native")

    def test_normal_native_commit_cleanup_reboot_and_unchanged_latch(self):
        self.normal()
        self.assertEqual(state.decide(self.files, self.lookup)["mode"], "native-ready")
        self.assertEqual(self.reboots, [True])
        self.assertEqual(self.files.json(state.RUNTIME + "/boot-state.json")["mode"], "setup")
        self.assertTrue(self.files.exists(state.RUNTIME + "/setup"))
        self.assertFalse(self.files.exists(state.CHECKPOINT))
        self.assertEqual(self.files.path(state.ACCOUNT).stat().st_mode & 0o777, 0o600)

    def test_imager_uses_same_readiness_and_controlled_reboot(self):
        self.tx.authorize()
        self.tx.complete("native")
        self.assertEqual(state.decide(self.files, self.lookup)["mode"], "native-ready")
        self.assertEqual(self.reboots, [True])

    def test_no_username_or_legacy_checkpoint_bypass(self):
        for bad in ["root;reboot", "../native", "Native", "", "native\n", None]:
            with self.assertRaises(state.StateError):
                self.tx.begin(bad)
        self.files.write(completion.LEGACY, "old numeric checkpoint")
        with self.assertRaisesRegex(state.StateError, "legacy-checkpoint-needs-recovery"):
            self.tx.authorize()
        self.assertTrue(self.files.exists(completion.LEGACY))

    def test_only_latched_setup_of_current_boot_is_authorized(self):
        latch = self.files.json(state.RUNTIME + "/boot-state.json")
        for field, value in [("boot_id", "another-boot"), ("mode", "native-ready"),
                             ("integration_sha256", "0" * 64)]:
            self.files.write_json(state.RUNTIME + "/boot-state.json", {**latch, field: value})
            with self.assertRaisesRegex(state.StateError, "wizard-not-in-setup-boot"):
                self.tx.authorize()
        self.files.write_json(state.RUNTIME + "/boot-state.json", latch)
        self.files.write(state.RUNTIME + "/native-ready", "1\n")
        with self.assertRaisesRegex(state.StateError, "wizard-boot-mode-conflict"):
            self.tx.authorize()

    def test_keyboard_guide_and_migration_are_never_consumed(self):
        self.files.write(state.GUIDE, "1\n")
        with self.assertRaisesRegex(state.StateError, "setup-work-pending"):
            self.tx.begin("native")
        with self.assertRaisesRegex(state.StateError, "setup-work-pending"):
            self.tx.complete("native")
        self.files.path(state.GUIDE).unlink()
        journal = "version=1\nsource=pi\ntarget=native\nstage=5\nrename_group=1\nupdate_subuid=0\nupdate_subgid=0\nupdate_sudoers=1\n"
        self.files.write(state.JOURNAL, journal, 0o600)
        self.tx.authorize()
        self.tx.begin("native")
        with self.assertRaisesRegex(state.StateError, "setup-work-pending"):
            self.tx.complete("native")
        self.assertEqual(self.files.read(state.JOURNAL).decode(), journal)

    def test_checkpoints_cannot_skip_unconfirmed_provisioning(self):
        self.tx.begin("native")
        with self.assertRaisesRegex(state.StateError, "wizard-step-out-of-order"):
            self.tx.advance("native", 5)
        with self.assertRaisesRegex(state.StateError, "wizard-provisioning-incomplete"):
            self.tx.complete("native")
        with self.assertRaisesRegex(state.StateError, "wizard-provisioning-incomplete"):
            self.tx.configure("native")
        checkpoint = self.files.json(state.CHECKPOINT)
        checkpoint["target_name"] = "someone_else"
        self.files.write_json(state.CHECKPOINT, checkpoint)
        with self.assertRaises(state.StateError):
            self.tx.complete("native")

    def test_existing_username_cannot_bypass_unconfirmed_password_change(self):
        self.tx.begin("native")
        for n in range(1, 5):
            self.tx.advance("native", n)
        with self.assertRaisesRegex(state.StateError, "wizard-provisioning-incomplete"):
            self.tx.complete("native")
        self.assertEqual(self.reboots, [])

    def test_disabled_or_unexpected_owner_shell_cannot_complete_setup(self):
        for shell in ["/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/bin/zsh", "", None]:
            with self.subTest(shell=shell):
                self.tx.lookup = lambda _uid: types.SimpleNamespace(
                    pw_name="native", pw_uid=1000, pw_gid=1000,
                    pw_dir="/home/native", pw_shell=shell)
                self.tx.begin("native")
                for n in range(1, 5):
                    self.tx.advance("native", n)
                with self.assertRaisesRegex(state.StateError, "account-shell-invalid"):
                    self.tx.advance("native", 5)
                with self.assertRaisesRegex(state.StateError, "account-shell-invalid"):
                    self.tx.complete("native")
                self.assertFalse(self.files.exists(state.ACCOUNT))
                self.assertFalse(self.files.exists(state.READY))
                self.assertEqual(self.reboots, [])

    def test_imager_shortcut_and_ready_retry_require_owner_shell(self):
        good_lookup = self.tx.lookup
        self.tx.lookup = lambda _uid: types.SimpleNamespace(
            pw_name="native", pw_uid=1000, pw_gid=1000,
            pw_dir="/home/native", pw_shell="/usr/sbin/nologin")
        with self.assertRaisesRegex(state.StateError, "account-shell-invalid"):
            self.tx.complete("native")
        self.assertFalse(self.files.exists(state.READY))
        self.tx.lookup = good_lookup
        self.normal()
        self.tx.lookup = lambda _uid: types.SimpleNamespace(
            pw_name="native", pw_uid=1000, pw_gid=1000,
            pw_dir="/home/native", pw_shell="/usr/sbin/nologin")
        with self.assertRaisesRegex(state.StateError, "account-shell-invalid"):
            self.tx.restart("native")
        self.assertEqual(self.reboots, [True])

    def test_failed_reboot_keeps_durable_ready_and_can_retry(self):
        def failed():
            raise state.StateError("controlled-reboot-failed")
        self.tx.reboot_command = failed
        with self.assertRaisesRegex(state.StateError, "controlled-reboot-failed"):
            self.normal()
        self.assertEqual(state.decide(self.files, self.lookup)["mode"], "native-ready")
        self.assertEqual(self.files.json(state.RUNTIME + "/boot-state.json")["mode"], "setup")
        self.tx.reboot_command = lambda: self.reboots.append(True)
        self.tx.complete("native")
        self.assertEqual(self.reboots, [True])

    def test_account_change_and_stale_readiness_block_reboot(self):
        self.normal()
        self.files.write_json(state.READY, {"schema": 1})
        with self.assertRaisesRegex(state.StateError, "readiness-mismatch"):
            self.tx.restart("native")
        self.tx.lookup = lambda _uid: types.SimpleNamespace(pw_name="other", pw_uid=1000,
                                                           pw_gid=1000, pw_dir="/home/other")
        with self.assertRaises(state.StateError):
            self.tx.complete("native")

    def test_each_durable_transaction_boundary_is_setup_or_ready(self):
        # Interrupt immediately after every durable JSON write or cleanup unlink.
        # Each interrupted fixture is independently recreated, like a power cut.
        for cut_at in range(1, 16):
            with self.subTest(cut_at=cut_at):
                fixture = WizardFixture()
                fixture.setUp()
                try:
                    count = 0
                    write = fixture.files.write_json
                    unlink = completion._unlink
                    def cut_write(*args, **kwargs):
                        nonlocal count
                        write(*args, **kwargs)
                        count += 1
                        if count == cut_at:
                            raise Cut()
                    def cut_unlink(files, path):
                        nonlocal count
                        existed = files.exists(path)
                        unlink(files, path)
                        if existed:
                            count += 1
                            if count == cut_at:
                                raise Cut()
                    with patch.object(fixture.files, "write_json", cut_write), patch.object(completion, "_unlink", cut_unlink):
                        try:
                            fixture.normal()
                        except Cut:
                            pass
                    self.assertIn(state.decide(fixture.files, fixture.lookup)["mode"], {"setup", "native-ready"})
                    self.assertEqual(fixture.files.json(state.RUNTIME + "/boot-state.json")["mode"], "setup")
                    if fixture.files.exists(state.CHECKPOINT):
                        n = fixture.tx.checkpoint("native")
                        if n < 5:
                            with self.assertRaisesRegex(state.StateError, "wizard-provisioning-incomplete"):
                                fixture.tx.complete("native")
                        else:
                            fixture.tx.complete("native")
                            self.assertEqual(state.decide(fixture.files, fixture.lookup)["mode"], "native-ready")
                finally:
                    fixture.doCleanups()


class SourcePatch(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for relative in patcher.EXPECTED:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / "tests/fixtures" / Path(relative).name, target)

    def test_exact_source_patch_is_idempotent_and_removes_both_legacy_routes(self):
        patcher.apply(self.root)
        patcher.apply(self.root)
        service = (self.root / "projects/LaunchWizard/main/ui/wizard_service.cpp").read_text()
        for forbidden in ["handoff_to_applaunch", "configure_desktop_startup", "enable_applaunch_service",
                          '"B4"', "lightdm.conf", "run_apply_steps(", "ApplyCheckpointStore checkpoint"]:
            self.assertNotIn(forbidden, service)
        for action in ["begin", "checkpoint", "configure", "commit", "finalize", "complete", "reboot"]:
            self.assertIn('native_completion("' + action + '"', service.replace("\n                ", ""))
        before = (HERE / "tests/fixtures/wizard_service.cpp").read_text()
        guide = lambda text: text[text.index("void launch_wizard::WizardService::run_keyboard_guide()"):
                                   text.index("int launch_wizard::WizardService::finish_configured_system()")]
        self.assertEqual(guide(before), guide(service))
        account = lambda text: text[text.index("uid_t configure_account("):text.index("std::string disable_piwiz(")] if "std::string disable_piwiz(" in text else text[text.index("uid_t configure_account("):text.index("// ---------------------------------------------------------------------------\n// System integration")]
        # The vendor migration stages/journal stay intact. Completion adds only
        # the selected-owner shell check after the migration reports success.
        self.assertEqual(account(before).rstrip(), account(service).replace(
            'if (!error.empty() || !configure_owner_shell(new_user, error))',
            'if (!error.empty())').rstrip())

    def test_unknown_and_partial_sources_are_rejected_without_changes(self):
        target = self.root / next(iter(patcher.EXPECTED))
        target.write_text(target.read_text() + "\n// unknown change\n")
        other = self.root / list(patcher.EXPECTED)[1]
        before = other.read_bytes()
        with self.assertRaisesRegex(ValueError, "exact .111 source"):
            patcher.apply(self.root)
        self.assertEqual(other.read_bytes(), before)

    def test_actual_account_provisioning_restores_only_selected_owner_shell(self):
        patcher.apply(self.root)
        service = (self.root / "projects/LaunchWizard/main/ui/wizard_service.cpp").read_text()
        create = service[service.index("bool create_user("):service.index("bool file_has_identity(")]
        configure = service[service.index("bool configure_owner_shell("):
                            service.index("// ---------------------------------------------------------------------------\n// System integration")]
        # Compile the patched production functions. NSS and the command runner
        # are fixtures; no host user, password, group, file or service changes.
        harness = r'''
#include <cerrno>
#include <cstring>
#include <functional>
#include <map>
#include <pwd.h>
#include <stdexcept>
#include <string>
#include <unistd.h>
#include <vector>
#define LAUNCH_WIZARD_DRY_RUN 0
constexpr uid_t kDefaultUserUid = 1000;
const char *kAccountJournalPath = "/unexecuted/account-journal";
enum class AccountMigrationStage {
    RenameLogin, MoveHome, RenameGroup, UpdateSubuid, UpdateSubgid,
    UpdateSudoers, SetPassword, Complete
};
struct AccountMigrationRecord {
    std::string source_user, target_user;
    bool rename_group = false, update_subuid = false, update_subgid = false,
         update_sudoers = false;
};
struct AccountMigrationOps {
    std::function<bool(const AccountMigrationRecord &, std::string &)> save;
    std::function<bool(std::string &)> clear;
    std::function<bool(const AccountMigrationRecord &, AccountMigrationStage)> complete;
    std::function<bool(const AccountMigrationRecord &, AccountMigrationStage, std::string &)> execute;
};
struct Owner { uid_t uid; std::string shell; };
std::map<std::string, Owner> accounts;
std::string first_user;
std::vector<std::vector<std::string>> commands;
bool fail_shell = false, omit_shell_change = false, fail_password = false,
     fail_migration = false, wrong_uid_after_migration = false, remove_after_shell = false,
     journal_exists = false;
AccountMigrationRecord journal;
int fixture_access(const char *, int) { return journal_exists ? 0 : -1; }
#define access fixture_access
passwd *fixture_getpwnam(const char *name) {
    auto found = accounts.find(name);
    if (found == accounts.end()) return nullptr;
    static passwd entry {};
    entry.pw_uid = found->second.uid;
    entry.pw_shell = const_cast<char *>(found->second.shell.c_str());
    return &entry;
}
#define getpwnam fixture_getpwnam
bool user_exists(const std::string &name) { return accounts.count(name) != 0; }
bool uid_exists(uid_t uid) {
    for (const auto &item : accounts) if (item.second.uid == uid) return true;
    return false;
}
std::vector<std::string> initial_user_groups() { return {}; }
std::string join_groups(const std::vector<std::string> &) { return {}; }
bool command_ok(const std::vector<std::string> &args, std::string &error) {
    commands.push_back(args);
    if (args[0] == "useradd") {
        if (args != std::vector<std::string>{"useradd", "--create-home", "--user-group",
                "--uid", "1000", "--shell", "/bin/bash", args.back()})
            throw std::runtime_error("unexpected create-user arguments");
        accounts[args.back()] = {1000, "/bin/bash"};
        return true;
    }
    if (args.size() != 5 || args[0] != "usermod" || args[1] != "--shell" ||
            args[2] != "/bin/bash" || args[3] != "--")
        throw std::runtime_error("unexpected shell command arguments");
    if (fail_shell) { error = "fixture shell failure"; return false; }
    if (remove_after_shell) accounts.erase(args[4]);
    else if (!omit_shell_change) accounts.at(args[4]).shell = "/bin/bash";
    return true;
}
struct CommandResult { int code; std::string output; };
CommandResult run_command(const std::vector<std::string> &args,
                          const std::string *input = nullptr) {
    if (args == std::vector<std::string>{"chpasswd"}) {
        if (!input || *input != first_user + ":p'a$;ss\\word\n")
            throw std::runtime_error("password was not passed only through stdin");
        return {fail_password ? 1 : 0, {}};
    }
    return {0, {}};
}
bool parse_account_record(AccountMigrationRecord &record) { record = journal; return true; }
std::string current_first_user() { return first_user; }
std::string current_first_group() { return first_user; }
bool file_has_identity(const char *, const std::string &, char = ':') { return false; }
bool stop_user_sessions_for_rename(uid_t uid, std::string &) { return uid == 1000; }
bool save_account_record(const AccountMigrationRecord &, std::string &) { return true; }
bool clear_account_record(std::string &) { return true; }
bool account_user_is(const std::string &) { return true; }
bool account_home_is(const AccountMigrationRecord &) { return true; }
bool account_group_is(const std::string &) { return true; }
bool identity_migrated(const char *, const AccountMigrationRecord &, char = ':') { return true; }
std::string run_account_migration(AccountMigrationRecord &record, const AccountMigrationOps &ops) {
    if (fail_migration) return "fixture migration failure";
    if (record.source_user != record.target_user && accounts.count(record.source_user)) {
        accounts[record.target_user] = accounts.at(record.source_user);
        accounts.erase(record.source_user);
    }
    first_user = record.target_user;
    if (wrong_uid_after_migration) accounts.at(first_user).uid = 1001;
    std::string error;
    if (!ops.execute(record, AccountMigrationStage::SetPassword, error)) return error;
    journal_exists = false;
    return {};
}
'''
        harness += create + configure + r'''
void reset(const std::string &shell = "/usr/sbin/nologin") {
    accounts = {{"pi", {1000, shell}}, {"other", {1001, "/bin/zsh"}}};
    first_user = "pi"; commands.clear();
    fail_shell = omit_shell_change = fail_password = fail_migration =
        wrong_uid_after_migration = remove_after_shell = journal_exists = false;
    journal = {};
}
uid_t configure(const std::string &name = "pi") {
    std::string error;
    const uid_t result = configure_account(name, "p'a$;ss\\word", error);
    if ((result == 0) == error.empty()) throw std::runtime_error("result/error mismatch");
    return result;
}
int main() {
    reset();
    if (configure() != 1000 || accounts.at("pi").shell != "/bin/bash" ||
            accounts.at("other").shell != "/bin/zsh" || commands.size() != 1) return 1;
    if (configure() != 1000 || commands.size() != 1) return 2;
    reset();
    if (configure("chosen") != 1000 || accounts.count("pi") ||
            accounts.at("chosen").shell != "/bin/bash" || commands.back().back() != "chosen") return 3;
    reset("/bin/zsh");
    if (configure() != 1000 || accounts.at("pi").shell != "/bin/bash") return 4;
    reset(); accounts.erase("pi"); first_user.clear();
    if (configure("new_owner") != 1000 || accounts.at("new_owner").shell != "/bin/bash" ||
            commands.size() != 1 || commands[0][0] != "useradd") return 5;
    reset(); fail_shell = true;
    if (configure() != 0 || accounts.at("pi").shell != "/usr/sbin/nologin") return 6;
    reset(); omit_shell_change = true;
    if (configure() != 0) return 7;
    reset(); remove_after_shell = true;
    if (configure() != 0) return 8;
    reset(); wrong_uid_after_migration = true;
    if (configure() != 0 || !commands.empty()) return 9;
    reset(); fail_password = true;
    if (configure() != 0 || !commands.empty()) return 10;
    reset(); fail_migration = true;
    if (configure() != 0 || !commands.empty()) return 11;
    reset();
    const std::string literal = "--reference=/tmp/do not execute;$(false)";
    accounts[literal] = accounts.at("pi"); accounts.erase("pi");
    std::string error;
    if (!configure_owner_shell(literal, error) || commands.size() != 1 ||
            commands[0] != std::vector<std::string>{"usermod", "--shell", "/bin/bash", "--", literal}) return 12;
    commands.clear();
    if (configure_owner_shell("other", error) || !commands.empty() ||
            configure_owner_shell("missing", error) || !commands.empty()) return 13;
    reset(); fail_shell = true;
    if (configure("chosen") != 0 || accounts.count("pi") || journal_exists ||
            accounts.at("chosen").shell != "/usr/sbin/nologin") return 14;
    fail_shell = false;
    if (configure("chosen") != 1000 || accounts.at("chosen").shell != "/bin/bash" ||
            accounts.at("other").shell != "/bin/zsh" || commands.size() != 2) return 15;
    reset(); omit_shell_change = true;
    if (configure() != 0 || journal_exists) return 16;
    omit_shell_change = false;
    if (configure() != 1000 || accounts.at("pi").shell != "/bin/bash" ||
            accounts.at("other").shell != "/bin/zsh" || commands.size() != 2) return 17;
    reset();
    accounts["chosen"] = accounts.at("pi"); accounts.erase("pi"); first_user = "chosen";
    journal.source_user = "pi"; journal.target_user = "chosen"; journal_exists = true;
    if (configure("chosen") != 1000 || journal_exists || accounts.count("pi") ||
            accounts.at("chosen").shell != "/bin/bash" || commands.size() != 1) return 18;
    return 0;
}
'''
        source = self.root / "account.cpp"
        source.write_text(harness)
        binary = self.root / "account-test"
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=10)

    def test_expansion_keeps_native_readiness_and_reboot_as_single_owner(self):
        patcher.apply(self.root)
        service = (self.root / "projects/LaunchWizard/main/ui/wizard_service.cpp").read_text()
        header = (self.root / "projects/LaunchWizard/main/ui/wizard_service.h").read_text()
        self.assertNotIn("expand_rootfs_for_skipped_boot", service + header)
        self.assertNotIn("remove_oobe_markers", service)
        apply = service[service.index("std::string WizardService::apply("):
                        service.index("std::string WizardService::reboot()")]
        self.assertLess(apply.index('native_completion("configure"'), apply.index('apply_root_expansion)'))
        self.assertLess(apply.index('apply_root_expansion)'), apply.index('native_completion("commit"'))
        finish = service[service.index("int launch_wizard::WizardService::finish_configured_system()") :]
        self.assertLess(finish.index("should_expand_rootfs_on_skip"), finish.index('native_completion("complete"'))
        self.assertNotIn('run_command({"systemctl", "reboot"})', service)

    def test_actual_expansion_attempt_is_recorded_before_command_and_never_retried(self):
        patcher.apply(self.root)
        service = (self.root / "projects/LaunchWizard/main/ui/wizard_service.cpp").read_text()
        functions = service[service.index("bool root_expansion_enabled()"):
                            service.index("std::string WizardService::connect_wifi(")]
        # Compile the actual patched vendor functions. Only the command runner,
        # global sync and marker locations are replaced; no disk or service
        # command is executed by this host fixture.
        harness = r'''
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <stdexcept>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>
#define LAUNCH_WIZARD_DRY_RUN 0
#define sync fixture_sync
void fixture_sync() {}
std::string directory = std::getenv("TYRELL_EXPANSION_FIXTURE");
std::string factory = directory + "/factory", rearm = directory + "/rearm", resize = directory + "/resize";
const char *kFactoryOobeMarker = factory.c_str(), *kRearmOobeMarker = rearm.c_str();
const char *kResizeOnceInitScript = resize.c_str(), *kRaspiConfigPath = "/unexecuted/raspi-config";
bool should_expand_rootfs(bool factory, bool rearm) { return factory || !rearm; }
struct CommandResult { int code; std::string output; };
int commands = 0; bool fail = false;
CommandResult run_command(const std::vector<std::string>& args) {
    if(args != std::vector<std::string>{kRaspiConfigPath, "--expand-rootfs"} ||
       access(std::getenv("LAUNCH_WIZARD_EXPANSION_ATTEMPT"), F_OK) != 0)
        throw std::runtime_error("expansion command preceded attempt marker");
    ++commands;
    if(fail) return {1,"held expansion failure"};
    std::ofstream(resize).put('1'); return {0,{}};
}
'''
        harness += functions + r'''
int main() {
    std::ofstream(factory).put('1');
    const auto attempt = directory + "/attempt";
    setenv("LAUNCH_WIZARD_EXPANSION_ATTEMPT", attempt.c_str(), 1);
    if(!apply_root_expansion().empty() || commands != 1 || access(attempt.c_str(),F_OK))return 1;
    if(!apply_root_expansion().empty() || commands != 1)return 2;
    unlink(attempt.c_str()); fail = true;
    if(apply_root_expansion().empty() || commands != 2 || access(attempt.c_str(),F_OK))return 3;
    fail = false;
    if(!apply_root_expansion().empty() || commands != 2)return 4;
    unlink(attempt.c_str()); unlink(factory.c_str()); std::ofstream(rearm).put('1');
    if(!apply_root_expansion().empty() || commands != 2 || access(attempt.c_str(),F_OK)==0)return 5;
    return 0;
}
'''
        source = self.root / "expansion.cpp"
        source.write_text(harness)
        binary = self.root / "expansion-test"
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)], check=True)
        env = dict(os.environ, TYRELL_EXPANSION_FIXTURE=str(self.root))
        subprocess.run([str(binary)], env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
