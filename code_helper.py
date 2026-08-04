"""
actions/timer_engine.py — Real in-session countdown timers.

Ported from a separate Electron project's timerEngine.js — also called VEXA,
no relation to this assistant's own name ("set a timer for 10 minutes" → a
real countdown owned by the main process, native notification when it fires).

Distinct from actions/reminder.py:
  - reminder.py   → scheduled via OS Task Scheduler / LaunchAgent / systemd,
                    fires at an absolute future date/time, survives the app
                    being closed in the meantime.
  - timer_engine  → a short in-memory countdown (seconds/minutes/hours),
                    lives only while this process is running — reset on
                    restart, same as this project's own clipboard history /
                    activity log.

Native notification on fire uses core/notifier.py (immediate, in-process),
and — if a `speak` callback was supplied when the timer was started —
the assistant also announces it out loud via the live voice session.
"""
from __future__ import annotations

import re
import threading
import time
from itertools import count
from typing import Callable, Optional

from core.notifier import notify

_lock       = threading.Lock()
_timers: dict[int, dict] = {}
_id_counter = count(1)

_DURATION_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)",
    re.IGNORECASE,
)
_UNIT_SECONDS = {
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
}


def parse_duration(text: str) -> Optional[float]:
    """Parses '10 minutes', '90s', '1h 30m', '45' (bare number = seconds), etc."""
    if text is None:
        return None
    text = str(text).strip()
    if not text:
        return None

    matches = _DURATION_RE.findall(text)
    if matches:
        total = 0.0
        for value, unit in matches:
            total += float(value) * _UNIT_SECONDS[unit.lower()]
        return total if total > 0 else None

    # Bare number → treat as seconds
    try:
        val = float(text)
        return val if val > 0 else None
    except ValueError:
        return None


def _fire(timer_id: int) -> None:
    with _lock:
        entry = _timers.pop(timer_id, None)
    if entry is None:
        return
    label = entry.get("label") or "Timer"
    msg   = f"⏰ {label} is up!"
    notify("VEXA Timer", msg, timeout=15)
    player = entry.get("player")
    if player is not None:
        try:
            player.write_log(f"TIMER: {msg}")
        except Exception:
            pass
    speak: Optional[Callable[[str], None]] = entry.get("speak")
    if speak is not None:
        try:
            speak(
                f"[SYSTEM_ALERT] The timer \"{label}\" just finished. "
                f"Tell the user naturally, in their own language."
            )
        except Exception:
            pass


def start_timer(duration_seconds: float, label: str = "", player=None,
                 speak: Optional[Callable[[str], None]] = None) -> dict:
    with _lock:
        timer_id = next(_id_counter)
        end_ts   = time.monotonic() + duration_seconds
        t = threading.Timer(duration_seconds, _fire, args=(timer_id,))
        t.daemon = True
        entry = {
            "id": timer_id, "label": label or f"Timer {timer_id}",
            "end_ts": end_ts, "duration": duration_seconds,
            "thread": t, "player": player, "speak": speak,
        }
        _timers[timer_id] = entry
        t.start()
        return entry


def list_timers() -> list[dict]:
    now = time.monotonic()
    with _lock:
        out = []
        for e in _timers.values():
            remaining = max(0.0, e["end_ts"] - now)
            out.append({"id": e["id"], "label": e["label"], "remaining": remaining})
        return sorted(out, key=lambda x: x["remaining"])


def cancel_timer(timer_id: Optional[int] = None, query: str = "") -> bool:
    with _lock:
        target_id = timer_id
        if target_id is None and query:
            q = query.strip().lower()
            for tid, e in _timers.items():
                if q in e["label"].lower():
                    target_id = tid
                    break
        entry = _timers.pop(target_id, None) if target_id is not None else None
        if entry is None:
            return False
        try:
            entry["thread"].cancel()
        except Exception:
            pass
        return True


def clear_timers() -> int:
    with _lock:
        n = len(_timers)
        for e in _timers.values():
            try:
                e["thread"].cancel()
            except Exception:
                pass
        _timers.clear()
        return n


def _fmt_remaining(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s   = divmod(rem, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


# ── Tool entry point (same calling convention as every other actions/*.py) ──

def timer_action(parameters: dict, player=None, speak=None) -> str:
    action = (parameters.get("action") or "start").strip().lower()

    if action == "start":
        duration_raw = parameters.get("duration")
        seconds = parse_duration(duration_raw)
        if not seconds:
            return "Sir, I need a valid duration for the timer — e.g. '10 minutes'."
        if seconds > 24 * 3600:
            return "That duration is too long for an in-app timer, sir — try a reminder instead for anything over a day."
        label = (parameters.get("label") or "").strip()
        entry = start_timer(seconds, label=label, player=player, speak=speak)
        if player:
            try:
                player.write_log(f"TIMER: started '{entry['label']}' — {_fmt_remaining(seconds)}")
            except Exception:
                pass
        return f"Timer set: {entry['label']} — {_fmt_remaining(seconds)}."

    if action == "list":
        timers = list_timers()
        if not timers:
            return "No active timers, sir."
        lines = [f"{t['label']} — {_fmt_remaining(t['remaining'])} remaining" for t in timers]
        return "Active timers:\n" + "\n".join(lines)

    if action in ("cancel", "stop", "remove"):
        timer_id = parameters.get("id")
        try:
            timer_id = int(timer_id) if timer_id not in (None, "") else None
        except (TypeError, ValueError):
            timer_id = None
        query = parameters.get("label") or parameters.get("query") or ""
        ok = cancel_timer(timer_id=timer_id, query=query)
        return "Timer cancelled, sir." if ok else "I couldn't find that timer."

    if action == "clear":
        n = clear_timers()
        return f"Cleared {n} timer(s)." if n else "There were no active timers."

    return f"Unknown timer action: {action}"
