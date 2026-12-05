"""Adapter: write scribe output into a0_pen_paper sessions.

a0_pen_paper's ``sessions_store`` is the single source of truth. Every entry the
scribe writes is tagged ``author="scribe"`` / ``source="scribe"`` so Adam can
audit exactly what the super-ego did (transparency guardrail). All imports are
lazy so this module loads even when a0_pen_paper is absent.

Outside Agent Zero (Hermes, Pi, standalone hosts) the store falls back to the
standalone ``pnp`` CLI (``$PNP_BIN`` or ``pnp`` on PATH). Without either, writes
return ``{"ok": False, "error": "pnp_unavailable"}`` and never raise.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

_UNAVAILABLE = {"ok": False, "error": "pnp_unavailable"}


class _PnpCliStore:
    """Minimal ``sessions_store`` subset over ``pnp --json``.

    ponytail: no State-DOX (events/session_state/workflows) via the CLI; state
    reads return {} and the worker's state recording logs and skips. Add when
    ``pnp`` exposes a state command.
    """

    def _bin(self) -> str | None:
        return os.environ.get("PNP_BIN") or shutil.which("pnp")

    def _run(self, *args: str, stdin: str | None = None) -> Any:
        binary = self._bin()
        if not binary:
            return dict(_UNAVAILABLE)
        try:
            proc = subprocess.run(
                [binary, "--json", *args], input=stdin, capture_output=True,
                text=True, encoding="utf-8", timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return dict(_UNAVAILABLE)
        if proc.returncode != 0:
            return {"ok": False, "error": "pnp_failed", "returncode": proc.returncode}
        try:
            return json.loads(proc.stdout or "null")
        except ValueError:
            return {"ok": False, "error": "pnp_invalid_json"}

    def _focus_path(self) -> Path:
        from . import config

        root = os.environ.get("PEN_PAPER_HOME") or config.load_config().get("runtime_dir") or "."
        return Path(root) / ".scribe_focus.json"

    def _focus_all(self) -> dict:
        try:
            data = json.loads(self._focus_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def read_focus(self, chat_id: str) -> dict:
        return self._focus_all().get(chat_id) or {}

    def write_focus(self, *, workspace: str, section: str, action: str, chat_id: str) -> None:
        if not self._bin():
            return
        data = self._focus_all()
        data[chat_id] = {"workspace": workspace, "section": section, "action": action}
        path = self._focus_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def list_sessions(self, chat_id: str | None = None, chat_only: bool = False) -> dict:
        # The CLI has no chat binding, so nothing is marked is_current_chat.
        res = self._run("session", "list")
        items = res if isinstance(res, list) else []
        return {"sessions": [
            {"name": (i.get("metadata") or {}).get("name"), "is_current_chat": False}
            for i in items if isinstance(i, dict)
        ]}

    def ensure_session(self, name: str, chat_id: str | None = None) -> Any:
        existing = self.get_session(name)
        if isinstance(existing, dict) and existing.get("metadata"):
            return {"ok": True}
        return self._run("session", "create", name, "--template", "agent-loop")

    def get_session(self, name: str) -> dict:
        res = self._run("session", "read", name)
        return res if isinstance(res, dict) else {}

    def append_section(self, name, section, content, etag="", *, author="scribe", source="scribe"):
        # pnp requires JSON steps in execution_log; scribe prose goes to findings.
        if section == "execution_log":
            try:
                json.loads(content)
            except (TypeError, ValueError):
                section = "findings"
        # pnp has no author flag; keep scribe entries auditable in the text itself.
        if section != "execution_log" and not content.startswith("[scribe]"):
            content = f"[scribe] {content}"
        res = self._run("session", "update", name, "--section", section, "--content", "-", stdin=content)
        if isinstance(res, dict) and res.get("ok") is False:
            return res
        return {"ok": True, "section": section}

    def read_session_state(self, name: str) -> dict:
        return {}

    def read_workflow_state(self, name: str, workflow_id: str) -> dict:
        return {}


def _store():
    try:
        from usr.plugins.a0_pen_paper.helpers import sessions_store
    except ImportError:
        return _PnpCliStore()
    return sessions_store


def resolve_session(
    chat_id: str, *, prefix: str = "scribe", prefer_focus: bool = True
) -> str:
    """Pick the workspace to write into: the chat's focused session if one
    exists, otherwise a per-chat scribe session (created on demand)."""
    store = _store()
    name = None
    safe = "".join(c for c in (chat_id or "session") if c.isalnum() or c in "_-")
    fallback_name = f"{prefix}_{safe or 'session'}"
    if prefer_focus and chat_id:
        try:
            focus = store.read_focus(chat_id)
            if isinstance(focus, dict):
                name = focus.get("workspace")
        except Exception:
            name = None
    if not name and prefer_focus and chat_id:
        try:
            sessions = store.list_sessions(chat_id=chat_id, chat_only=True).get("sessions") or []
            current = [
                item.get("name")
                for item in sessions
                if isinstance(item, dict) and item.get("is_current_chat") and item.get("name")
            ]
            human_named = [
                item for item in current if str(item) != fallback_name
            ]
            if human_named:
                name = str(human_named[0])
            elif current:
                name = str(current[0])
        except Exception:
            name = None
    if not name:
        name = fallback_name
    try:
        store.ensure_session(name, chat_id)
    except Exception:
        pass
    return name


def write(
    chat_id: str,
    section: str,
    content: str,
    *,
    prefix: str = "scribe",
    prefer_focus: bool = True,
) -> dict[str, Any]:
    """Append a scribe note to the resolved session. Retries once on stale etag."""
    store = _store()
    name = resolve_session(chat_id, prefix=prefix, prefer_focus=prefer_focus)

    try:
        etag = store.get_session(name).get("etag", "")
    except Exception:
        etag = ""

    res = store.append_section(
        name, section, content, etag, author="scribe", source="scribe"
    )
    if isinstance(res, dict) and not res.get("ok") and res.get("error") == "stale":
        try:
            fresh = store.get_session(name).get("etag", "")
            res = store.append_section(
                name, section, content, fresh, author="scribe", source="scribe"
            )
        except Exception:
            pass

    try:
        store.write_focus(workspace=name, section=section, action="scribe", chat_id=chat_id)
    except Exception:
        pass

    return res if isinstance(res, dict) else {"ok": False}
