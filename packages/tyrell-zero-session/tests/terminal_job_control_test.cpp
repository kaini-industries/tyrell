#include "../src/terminal.hpp"

#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <initializer_list>
#include <memory>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>

namespace {
enum class Ownership { background, foreground, lost_before_restore };

bool same(const termios &a, const termios &b) {
    return a.c_iflag == b.c_iflag && a.c_oflag == b.c_oflag &&
           a.c_cflag == b.c_cflag && a.c_lflag == b.c_lflag &&
           std::memcmp(a.c_cc, b.c_cc, sizeof(a.c_cc)) == 0 &&
           cfgetispeed(&a) == cfgetispeed(&b) && cfgetospeed(&a) == cfgetospeed(&b);
}

bool receive(int fd) {
    pollfd input{fd, POLLIN, 0};
    char value = 0;
    return poll(&input, 1, 2000) == 1 && read(fd, &value, 1) == 1;
}

bool foreground(pid_t group) {
    // Only the fixture controller may be temporarily in the background while
    // returning ownership after a child exits. Children retain default signals.
    sigset_t blocked{}, previous{};
    sigemptyset(&blocked);
    sigaddset(&blocked, SIGTTOU);
    if (sigprocmask(SIG_BLOCK, &blocked, &previous)) return false;
    const bool result = tcsetpgrp(STDIN_FILENO, group) == 0;
    sigprocmask(SIG_SETMASK, &previous, nullptr);
    return result;
}

bool exercise(Ownership ownership) {
    termios original{};
    if (tcgetattr(STDIN_FILENO, &original)) return false;
    int start[2], ready[2], resume[2];
    if (pipe(start) || pipe(ready) || pipe(resume)) return false;
    const pid_t child = fork();
    if (child < 0) return false;
    if (child == 0) {
        close(start[1]); close(ready[0]); close(resume[1]);
        if (setpgid(0, 0) || !receive(start[0])) _exit(10);
        const bool initial_foreground = ownership != Ownership::background;
        if (tyrell::zero::foreground_terminal(STDIN_FILENO) != initial_foreground) _exit(11);
        auto terminal = std::make_unique<tyrell::zero::Terminal>();
        termios during{};
        if (tcgetattr(STDIN_FILENO, &during)) _exit(12);
        if (initial_foreground && (during.c_lflag & (ICANON | ECHO))) _exit(13);
        if (!initial_foreground && !same(original, during)) _exit(14);
        if (ownership == Ownership::lost_before_restore) {
            if (write(ready[1], "r", 1) != 1 || !receive(resume[0])) _exit(15);
            if (tyrell::zero::foreground_terminal(STDIN_FILENO)) _exit(16);
        }
        terminal.reset();
        termios after{};
        if (tcgetattr(STDIN_FILENO, &after)) _exit(17);
        const termios &expected = ownership == Ownership::lost_before_restore ? during : original;
        if (!same(expected, after)) {
            std::fprintf(stderr, "termios mismatch iflag=%lu/%lu oflag=%lu/%lu cflag=%lu/%lu lflag=%lu/%lu speed=%lu/%lu,%lu/%lu\n",
                static_cast<unsigned long>(expected.c_iflag), static_cast<unsigned long>(after.c_iflag),
                static_cast<unsigned long>(expected.c_oflag), static_cast<unsigned long>(after.c_oflag),
                static_cast<unsigned long>(expected.c_cflag), static_cast<unsigned long>(after.c_cflag),
                static_cast<unsigned long>(expected.c_lflag), static_cast<unsigned long>(after.c_lflag),
                static_cast<unsigned long>(cfgetispeed(&expected)), static_cast<unsigned long>(cfgetispeed(&after)),
                static_cast<unsigned long>(cfgetospeed(&expected)), static_cast<unsigned long>(cfgetospeed(&after)));
            _exit(18);
        }
        _exit(0);
    }
    close(start[0]); close(ready[1]); close(resume[0]);
    bool okay = setpgid(child, child) == 0;
    if (ownership != Ownership::background) okay = foreground(child) && okay;
    okay = write(start[1], "s", 1) == 1 && okay;
    if (ownership == Ownership::lost_before_restore) {
        okay = receive(ready[0]) && okay;
        okay = foreground(getpgrp()) && okay;
        okay = write(resume[1], "r", 1) == 1 && okay;
    }
    int status = 0;
    bool exited = false;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    while (std::chrono::steady_clock::now() < deadline) {
        const auto waited = waitpid(child, &status, WNOHANG | WUNTRACED);
        if (waited == child) {
            if (WIFSTOPPED(status)) {
                std::fprintf(stderr, "terminal child stopped by signal %d\n", WSTOPSIG(status));
                break;
            }
            exited = true;
            break;
        }
        if (waited < 0 && errno != EINTR) break;
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    okay = exited && WIFEXITED(status) && WEXITSTATUS(status) == 0 && okay;
    if (exited && (!WIFEXITED(status) || WEXITSTATUS(status)))
        std::fprintf(stderr, "terminal child status=%d ownership=%d\n", status, static_cast<int>(ownership));
    if (!exited) { kill(child, SIGKILL); waitpid(child, nullptr, 0); }
    okay = foreground(getpgrp()) && okay;
    termios after{};
    okay = tcgetattr(STDIN_FILENO, &after) == 0 && okay;
    if (ownership != Ownership::lost_before_restore) okay = same(original, after) && okay;
    okay = tcsetattr(STDIN_FILENO, TCSANOW, &original) == 0 && okay;
    for (int fd : {start[1], ready[0], resume[1]}) close(fd);
    return okay;
}
} // namespace

int main() {
    const int master = posix_openpt(O_RDWR | O_NOCTTY | O_CLOEXEC);
    if (master < 0 || grantpt(master) || unlockpt(master)) {
        std::perror("allocate test PTY"); return 1;
    }
    const char *name = ptsname(master);
    if (!name) { std::perror("resolve test PTY"); return 1; }
    const pid_t controller = fork();
    if (controller < 0) { std::perror("fork test session"); return 1; }
    if (controller == 0) {
        if (setsid() < 0) { std::perror("create test session"); _exit(1); }
        const int slave = open(name, O_RDWR);
        if (slave < 0 || ioctl(slave, TIOCSCTTY, 0) || dup2(slave, STDIN_FILENO) < 0) {
            std::perror("acquire test controlling tty"); _exit(1);
        }
        if (slave != STDIN_FILENO) close(slave);
        close(master);
        if (!foreground(getpgrp())) { std::perror("set test foreground group"); _exit(1); }
        if (!exercise(Ownership::background)) _exit(2);
        if (!exercise(Ownership::foreground)) _exit(3);
        if (!exercise(Ownership::lost_before_restore)) _exit(4);
        _exit(0);
    }
    int status = 0;
    while (waitpid(controller, &status, 0) < 0) if (errno != EINTR) return 1;
    close(master);
    if (!WIFEXITED(status) || WEXITSTATUS(status)) {
        std::fprintf(stderr, "terminal fixture controller status=%d\n", status); return 1;
    }
    std::puts("background tty unchanged; foreground raw/restore; lost ownership avoids restore: passed");
    return 0;
}
