"""
actions/plugin_manager.py — Lightweight plugin loader.

Ported from a separate Electron project's pluginManager.js — also called
VEXA, no relation to this assistant's own name: drop a folder in plugins/,
this app picks it up at startup and gives it real tool-calling power — no
core code edits needed to add a new capability.

The original project's plugins registered a regex-matched intent route.
This assistant's brain is Gemini's own function-calling instead of regex
intent matching, so the Python contract mirrors that: a plugin contributes
one or more Gemini function *declarations* plus a handler that gets called
when the model invokes one of them.

Plugin contract — plugins/<your_plugin>/plugin.py must define:

    PLUGIN_NAME        = "your_plugin"           # str, used in logs only
    TOOL_DECLARATIONS  = [ {...}, ... ]           # Gemini function-declaration dicts
                                                    # (same shape as main.py's TOOL_DECLARATIONS)
    def handle(name, parameters, player=None, speak=None) -> str:
        ...                                        # same calling convention as actions/*.py

See plugins/example_plugin/plugin.py for a complete, working example.

A broken plugin is logged and skipped — it can never prevent the assistant
itself from starting.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Callable, Optional

_registry: dict[str, dict] = {}   # tool name -> {"module": mod, "plugin": name}
_loaded_plugins: list[str] = []


def load_plugins(plugins_dir: Path, log: Optional[Callable[[str], None]] = None) -> list[dict]:
    """Scans `plugins_dir` for plugin.py files, imports each, and collects
    their TOOL_DECLARATIONS. Returns the combined list of new declarations
    (main.py extends its own TOOL_DECLARATIONS list with this)."""
    _log = log or (lambda msg: print(msg))
    new_declarations: list[dict] = []

    if not plugins_dir.exists():
        return new_declarations

    for entry in sorted(plugins_dir.iterdir()):
        plugin_file = entry / "plugin.py" if entry.is_dir() else (entry if entry.suffix == ".py" else None)
        if not plugin_file or not plugin_file.exists() or plugin_file.name == "__init__.py":
            continue

        plugin_id = entry.stem if entry.is_file() else entry.name
        try:
            module_name = f"vexa_plugin_{plugin_id}"
            spec = importlib.util.spec_from_file_location(module_name, plugin_file)
            if spec is None or spec.loader is None:
                raise ImportError(f"Could not load spec for {plugin_file}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

            declarations = getattr(module, "TOOL_DECLARATIONS", None)
            handler      = getattr(module, "handle", None)
            name         = getattr(module, "PLUGIN_NAME", plugin_id)

            if not isinstance(declarations, list) or not declarations:
                raise ValueError("plugin.py must define a non-empty TOOL_DECLARATIONS list")
            if not callable(handler):
                raise ValueError("plugin.py must define a callable handle(name, parameters, player, speak)")

            for decl in declarations:
                tool_name = decl.get("name")
                if not tool_name:
                    continue
                if tool_name in _registry:
                    _log(f"[Plugins] ⚠️ '{name}' tool '{tool_name}' conflicts with an already-loaded tool — skipped.")
                    continue
                _registry[tool_name] = {"module": module, "plugin": name}
                new_declarations.append(decl)

            _loaded_plugins.append(name)
            _log(f"[Plugins] ✅ Loaded '{name}' ({len(declarations)} tool(s)) from {plugin_file.parent.name}/")

        except Exception as e:
            _log(f"[Plugins] ⚠️ Failed to load '{plugin_id}': {e}")
            continue

    return new_declarations


def has_tool(name: str) -> bool:
    return name in _registry


def dispatch(name: str, parameters: dict, player=None, speak=None) -> str:
    entry = _registry.get(name)
    if entry is None:
        return f"Unknown plugin tool: {name}"
    try:
        return entry["module"].handle(name, parameters, player=player, speak=speak) or "Done."
    except Exception as e:
        return f"Plugin '{entry['plugin']}' tool '{name}' failed: {e}"


def loaded_plugin_names() -> list[str]:
    return list(_loaded_plugins)
