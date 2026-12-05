"""Config loader for a0_scribe.

Safe to import and run outside the Agent Zero runtime: falls back to the bundled
``default_config.yaml`` and then to hard defaults. Inside A0 it overlays the
plugin's per-agent/per-project config.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

PLUGIN_NAME = "a0_scribe"
DOCKER_BASE_URL = "http://host.docker.internal:9000/harnesses/a0_scribe/v1"

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "authority_level": "observe",
    "runtime_mode": "auto",
    "imperium": {
        "base_url": DOCKER_BASE_URL,
        "host_base_url": "http://127.0.0.1:9000/harnesses/scribe/v1",
        "agent_id": "a0_scribe",
        "api_key_env": "IMPERIUM_API_KEY",
        "timeout_seconds": 60,
        "priority": "low",
        "circuit_threshold": 3,
        "circuit_cooldown_seconds": 120,
    },
    "observe": {
        "debounce_seconds": 4,
        "max_batch": 12,
        "max_queue": 1000,
        "ignore_tools": ["response", "scribe"],
    },
    "budget": {
        "max_calls_per_chat": 500,
        "max_tokens_per_call": 512,
        "temperature": 0.3,
    },
    "session": {
        "name_prefix": "scribe",
        "default_section": "execution_log",
        "prefer_chat_focus": True,
    },
    "feedback": {
        "max_pending_per_chat": 5,
        "inject_max_per_turn": 3,
    },
    "state": {
        "inject_working_state": True,
        "prompt_max_chars": 2500,
    },
    "runtime_dir": "usr/scribe",
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _read_yaml(path: Path) -> dict:
    try:
        if path.exists() and yaml is not None:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _read_default_yaml() -> dict:
    return _read_yaml(Path(__file__).resolve().parents[1] / "default_config.yaml")


def _apply_env(cfg: dict) -> dict:
    """Host overrides: SCRIBE_RUNTIME_MODE, SCRIBE_IMPERIUM_BASE_URL, SCRIBE_AGENT_ID."""
    imperium = cfg["imperium"] = dict(cfg.get("imperium") or {})
    mode = os.environ.get("SCRIBE_RUNTIME_MODE") or cfg.get("runtime_mode") or "auto"
    cfg["runtime_mode"] = mode
    if os.environ.get("SCRIBE_IMPERIUM_BASE_URL"):
        imperium["base_url"] = os.environ["SCRIBE_IMPERIUM_BASE_URL"]
    if os.environ.get("SCRIBE_AGENT_ID"):
        imperium["agent_id"] = os.environ["SCRIBE_AGENT_ID"]
    # ponytail: "auto" keeps Agent Zero behavior; host must be opted into explicitly.
    if mode == "host":
        if imperium.get("base_url") == DOCKER_BASE_URL:
            imperium["base_url"] = imperium.get("host_base_url") or DEFAULTS["imperium"]["host_base_url"]
        if not os.environ.get("SCRIBE_AGENT_ID") and imperium.get("agent_id", "a0_scribe") == "a0_scribe":
            imperium["agent_id"] = "scribe"
    return cfg


def load_config(agent=None) -> dict[str, Any]:
    """Return the effective config.

    DEFAULTS < default_config.yaml < A0 config < $SCRIBE_CONFIG_PATH < env vars.
    """
    cfg = _deep_merge(DEFAULTS, _read_default_yaml())
    try:
        from helpers.plugins import get_plugin_config

        a0_cfg = get_plugin_config(PLUGIN_NAME, agent=agent) or {}
        cfg = _deep_merge(cfg, a0_cfg)
    except Exception:
        pass
    if os.environ.get("SCRIBE_CONFIG_PATH"):
        cfg = _deep_merge(cfg, _read_yaml(Path(os.environ["SCRIBE_CONFIG_PATH"])))
    return _apply_env(cfg)
