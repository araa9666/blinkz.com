"""
core/notifier.py — Immediate cross-platform desktop notifications.

actions/reminder.py schedules a *detached* script (via Task Scheduler /
LaunchAgent / systemd) that must still work after VEXA itself has closed,
so it writes its own standalone notify script to disk.

This module is for the simpler case: something happening *right now*, while
VEXA is still running (e.g. a Timer firing) that just needs a native
notification fired from the current process. Same proven fallback chain as
reminder.py, no scheduling, no generated files.

Never raises — a failed notification should never crash a tool call.
"""
from __future__ import annotations

import platform

_OS = platform.system()   # "Windows" | "Darwin" | "Linux"


def notify(title: str, message: str, timeout: int = 10) -> bool:
    """Best-effort native desktop notification. Returns True if one fired."""
    # 1) plyer — cross-platform, works on all three OSes when installed
    try:
        from plyer import notification
        notification.notify(title=title, message=message, timeout=timeout)
        return True
    except Exception:
        pass

    if _OS == "Windows":
        try:
            from win10toast import ToastNotifier
            ToastNotifier().show_toast(title, message, duration=timeout, threaded=True)
            return True
        except Exception:
            pass
        try:
            import winsound
            for freq in (900, 1200):
                winsound.Beep(freq, 150)
            return True
        except Exception:
            pass

    elif _OS == "Darwin":
        try:
            import subprocess
            safe_title = title.replace("\\", "").replace('"', "'")
            safe_msg   = message.replace("\\", "").replace('"', "'")
            script = f'display notification "{safe_msg}" with title "{safe_title}"'
            subprocess.run(["osascript", "-e", script], check=False)
            return True
        except Exception:
            pass

    else:  # Linux
        try:
            import subprocess
            subprocess.run(
                ["notify-send", "--urgency=normal", f"--expire-time={timeout * 1000}",
                 title, message],
                check=False,
            )
            return True
        except Exception:
            pass

    return False
