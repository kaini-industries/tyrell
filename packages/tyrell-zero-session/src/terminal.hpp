#pragma once

#include <termios.h>
#include <unistd.h>
#if defined(__linux__)
#include <linux/kd.h>
#include <sys/ioctl.h>
#endif

namespace tyrell::zero {

inline bool foreground_terminal(int descriptor) {
    return isatty(descriptor) && tcgetpgrp(descriptor) == getpgrp();
}

// APPLaunch gives external applications their own background process group.
// Evdev/framebuffer clients must leave the launcher's controlling tty alone.
class Terminal {
    bool have_term = false;
    termios previous{};
#if defined(__linux__)
    bool have_kd = false;
    int previous_kd = KD_TEXT;
#endif
public:
    Terminal() {
        if (!foreground_terminal(STDIN_FILENO)) return;
        if (tcgetattr(STDIN_FILENO, &previous) == 0) {
            auto raw = previous;
            cfmakeraw(&raw);
            have_term = tcsetattr(STDIN_FILENO, TCSANOW, &raw) == 0;
        }
#if defined(__linux__)
        have_kd = ioctl(STDIN_FILENO, KDGETMODE, &previous_kd) == 0 &&
                  ioctl(STDIN_FILENO, KDSETMODE, KD_GRAPHICS) == 0;
#endif
    }
    ~Terminal() {
        if (!foreground_terminal(STDIN_FILENO)) return;
#if defined(__linux__)
        if (have_kd) ioctl(STDIN_FILENO, KDSETMODE, previous_kd);
#endif
        if (have_term) tcsetattr(STDIN_FILENO, TCSANOW, &previous);
    }
};

} // namespace tyrell::zero
