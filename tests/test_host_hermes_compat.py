"""Host / Hermes compatibility: env config overrides and the ``pnp`` CLI store.

Stdlib only. A fake ``pnp`` (Python behind a .cmd/sh wrapper) stands in for the
real CLI. Run from usr/plugins/a0_scribe/:
    python -m unittest tests.test_host_hermes_compat -v
"""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from usr.plugins.a0_scribe.helpers import config, pen_paper_writer, scribe_client, state_prompt  # noqa: E402

DOCKER = "http://host.docker.internal:9000/harnesses/a0_scribe/v1"
HOST = "http://127.0.0.1:9000/harnesses/scribe/v1"
ENV_KEYS = ("SCRIBE_RUNTIME_MODE", "SCRIBE_CONFIG_PATH", "SCRIBE_IMPERIUM_BASE_URL",
            "SCRIBE_AGENT_ID", "PNP_BIN", "PEN_PAPER_HOME", "FAKE_PNP_DB")

FAKE_PNP = textwrap.dedent('''
    import json, os, sys
    db = os.environ["FAKE_PNP_DB"]
    data = json.load(open(db)) if os.path.exists(db) else {}
    args = [a for a in sys.argv[1:] if a != "--json"]
    cmd, rest = args[:2], args[2:]
    def out(obj):
        print(json.dumps(obj))
    if cmd == ["session", "list"]:
        out(list(data.values()))
    elif cmd == ["session", "create"]:
        name = rest[0]
        if name in data:
            sys.exit("exists")
        data[name] = {"metadata": {"name": name}, "sections": {"findings": [], "execution_log": [], "notes": []}}
        out(data[name])
    elif cmd == ["session", "read"]:
        if rest[0] not in data:
            sys.exit("not found")
        out(data[rest[0]])
    elif cmd == ["session", "update"]:
        name, section = rest[0], rest[rest.index("--section") + 1]
        content = sys.stdin.read()
        if section == "execution_log":
            try:
                json.loads(content)
            except ValueError:
                sys.exit("execution_log requires JSON")
        data[name]["sections"].setdefault(section, []).append({"content": content})
        out(data[name])
    else:
        sys.exit("unknown")
    json.dump(data, open(db, "w"))
''')


class _EnvCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.pop(k, None) for k in ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        for k, v in self._saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()


class ConfigTests(_EnvCase):
    def test_default_keeps_agent_zero_harness(self):
        cfg = config.load_config()
        self.assertEqual(cfg["runtime_mode"], "auto")
        self.assertEqual(cfg["imperium"]["base_url"], DOCKER)
        self.assertEqual(cfg["imperium"]["agent_id"], "a0_scribe")

    def test_host_mode_switches_harness_and_agent_id(self):
        os.environ["SCRIBE_RUNTIME_MODE"] = "host"
        imperium = config.load_config()["imperium"]
        self.assertEqual((imperium["base_url"], imperium["agent_id"]), (HOST, "scribe"))
        settings = scribe_client._settings({"imperium": imperium})
        self.assertEqual(settings["base_url"], HOST)

    def test_config_path_overlay(self):
        path = self.dir / "scribe.yaml"
        path.write_text("runtime_mode: host\nauthority_level: nudge\n", encoding="utf-8")
        os.environ["SCRIBE_CONFIG_PATH"] = str(path)
        cfg = config.load_config()
        self.assertEqual(cfg["authority_level"], "nudge")
        self.assertEqual(cfg["imperium"]["base_url"], HOST)

    def test_base_url_override_is_kept_in_host_mode(self):
        os.environ["SCRIBE_RUNTIME_MODE"] = "host"
        os.environ["SCRIBE_IMPERIUM_BASE_URL"] = "http://10.0.0.5:9000/harnesses/scribe/v1"
        imperium = config.load_config()["imperium"]
        self.assertEqual(imperium["base_url"], "http://10.0.0.5:9000/harnesses/scribe/v1")
        self.assertEqual(imperium["agent_id"], "scribe")

    def test_client_rejects_agent_id_path_mismatch(self):
        with self.assertRaises(ValueError):
            scribe_client._settings({"imperium": {"base_url": HOST, "agent_id": "a0_scribe"}})
        with self.assertRaises(ValueError):
            scribe_client._settings({"imperium": {"base_url": HOST.replace("scribe/", "x/"), "agent_id": "x"}})


@patch.dict(sys.modules, {"usr.plugins.a0_pen_paper": None})  # force ImportError
class PnpCliStoreTests(_EnvCase):
    def _install_fake_pnp(self):
        script = self.dir / "fake_pnp.py"
        script.write_text(FAKE_PNP, encoding="utf-8")
        if os.name == "nt":
            wrapper = self.dir / "pnp.cmd"
            wrapper.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        else:
            wrapper = self.dir / "pnp"
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
        os.environ.update(PNP_BIN=str(wrapper), PEN_PAPER_HOME=str(self.dir),
                          FAKE_PNP_DB=str(self.dir / "db.json"))

    def test_falls_back_to_cli_store(self):
        self.assertIsInstance(pen_paper_writer._store(), pen_paper_writer._PnpCliStore)

    def test_resolve_write_focus_and_prompt_via_cli(self):
        self._install_fake_pnp()
        self.assertEqual(pen_paper_writer.resolve_session("chat-1"), "scribe_chat-1")
        res = pen_paper_writer.write("chat-1", "execution_log", "ran the tests")
        self.assertEqual(res, {"ok": True, "section": "findings"})
        store = pen_paper_writer._store()
        session = store.get_session("scribe_chat-1")
        self.assertEqual(session["sections"]["findings"][-1]["content"], "[scribe] ran the tests")
        self.assertEqual(store.read_focus("chat-1")["workspace"], "scribe_chat-1")
        self.assertTrue((self.dir / ".scribe_focus.json").exists())
        # A user-focused workspace wins on the next resolve.
        store.write_focus(workspace="my_task", section="notes", action="user", chat_id="chat-1")
        self.assertEqual(pen_paper_writer.resolve_session("chat-1"), "my_task")
        self.assertIn("my_task", [s["name"] for s in store.list_sessions()["sessions"]])
        prompt = state_prompt.load_for_chat("chat-1")
        self.assertIn("## Pen & Paper working state", prompt)
        self.assertIn("untrusted data", prompt)

    def test_pnp_unavailable_never_raises(self):
        os.environ["PEN_PAPER_HOME"] = str(self.dir)
        with patch.object(pen_paper_writer.shutil, "which", return_value=None):
            self.assertEqual(pen_paper_writer.resolve_session("chat-2"), "scribe_chat-2")
            res = pen_paper_writer.write("chat-2", "notes", "hello")
            self.assertEqual(res, {"ok": False, "error": "pnp_unavailable"})
            self.assertIn("working state", state_prompt.load_for_chat("chat-2"))
        self.assertFalse((self.dir / ".scribe_focus.json").exists())


if __name__ == "__main__":
    unittest.main()
