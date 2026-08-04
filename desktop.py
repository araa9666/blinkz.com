"""
actions/notes_manager.py — Persisted notes ("take a note: buy milk").

Ported from a separate Electron project's notesStore.js — also called VEXA,
no relation to this assistant's own name. Distinct from memory/memory_manager.py:
- memory_manager stores durable *facts about the user* (name, preferences,
  projects) that get silently folded into this assistant's system prompt context.
- notes_manager stores arbitrary *things the user asked the assistant to
  write down* — a simple persisted list, shown as its own panel in the UI,
  never injected into the prompt wholesale (only listed on request).

Storage: memory/notes.json, via core/json_store's atomic read/write.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from threading import Lock

from core.json_store import read_json, write_json

_lock = Lock()


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


NOTES_PATH = _base_dir() / "memory" / "notes.json"
MAX_NOTES  = 200   # safety cap — oldest dropped beyond this


def _load() -> list[dict]:
    data = read_json(NOTES_PATH, [])
    return data if isinstance(data, list) else []


def _save(notes: list[dict]) -> None:
    write_json(NOTES_PATH, notes[-MAX_NOTES:])


def list_notes() -> list[dict]:
    """Returns notes as a list of {id, text, created} dicts, oldest first."""
    with _lock:
        return list(_load())


def add_note(text: str) -> dict:
    text = (text or "").strip()
    with _lock:
        notes    = _load()
        next_id  = (max((n.get("id", 0) for n in notes), default=0)) + 1
        entry    = {
            "id":      next_id,
            "text":    text[:500],
            "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        notes.append(entry)
        _save(notes)
        return entry


def delete_note(note_id: int | None = None, query: str = "") -> bool:
    """Delete by exact id, or (if no id) the most recent note whose text
    contains `query` (case-insensitive). Returns True if something was removed."""
    with _lock:
        notes = _load()
        if note_id is not None:
            new_notes = [n for n in notes if n.get("id") != note_id]
        elif query:
            q = query.strip().lower()
            new_notes = list(notes)
            for n in reversed(new_notes):
                if q in n.get("text", "").lower():
                    new_notes.remove(n)
                    break
        else:
            return False
        if len(new_notes) == len(notes):
            return False
        _save(new_notes)
        return True


def clear_notes() -> int:
    with _lock:
        notes = _load()
        _save([])
        return len(notes)


# ── Tool entry point (same calling convention as every other actions/*.py) ──

def notes_action(parameters: dict, player=None, speak=None) -> str:
    action = (parameters.get("action") or "list").strip().lower()
    text   = (parameters.get("text") or "").strip()

    if action == "add":
        if not text:
            return "Sir, I need something to write down."
        entry = add_note(text)
        if player:
            try:
                player.write_log(f"NOTE: #{entry['id']} — {entry['text'][:60]}")
            except Exception:
                pass
        return f"Noted: \"{entry['text']}\""

    if action == "list":
        notes = list_notes()
        if not notes:
            return "You have no saved notes, sir."
        lines = [f"#{n['id']}: {n['text']}" for n in notes[-15:]]
        return "Your notes:\n" + "\n".join(lines)

    if action in ("delete", "remove", "forget"):
        note_id = parameters.get("id")
        try:
            note_id = int(note_id) if note_id not in (None, "") else None
        except (TypeError, ValueError):
            note_id = None
        query = parameters.get("query") or text
        ok = delete_note(note_id=note_id, query=query)
        return "Note deleted, sir." if ok else "I couldn't find that note."

    if action == "clear":
        n = clear_notes()
        return f"Cleared {n} note(s)." if n else "There were no notes to clear."

    return f"Unknown notes action: {action}"
