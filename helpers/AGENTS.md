# DOX contract - a0_scribe/helpers

## Purpose

Scribe helper layer: event normalization, background worker, state prompt
rendering, model client, budgets, observation/feedback queues, and Pen & Paper
adapter code.

## Ownership

- `state_events.py` owns deterministic event tags and workflow routing.
- `scribe_worker.py` owns background processing and model patch application.
- `state_prompt.py` owns compact ego working-state rendering.
- `pen_paper_writer.py` is the only durable Pen & Paper write adapter.

## Local Contracts

- Model patches must not override deterministic routing fields.
- Failures must be swallowed or logged; helpers must not break the ego loop.
- Do not store runtime session state in this plugin.

## Work Guidance

- Keep pure state/event logic testable without Agent Zero runtime.
- Preserve safe deterministic behavior when Pen & Paper or Imperium is missing; never add model/host fallback.

- The worker passes its effective config to the pinned client. Budget gates only inference.
- The HTTP client ignores proxies, rejects redirects, uses env auth and sanitized counters.
- `config.load_config()` order: DEFAULTS < `default_config.yaml` < A0 config <
  `$SCRIBE_CONFIG_PATH` < env (`SCRIBE_RUNTIME_MODE`, `SCRIBE_IMPERIUM_BASE_URL`,
  `SCRIBE_AGENT_ID`). `runtime_mode: auto` keeps Agent Zero behavior; only
  `host` swaps the Docker default URL for `imperium.host_base_url` and agent id
  `scribe`. The client pins the path to `/harnesses/<agent_id>/v1` with
  `agent_id` in `{a0_scribe, scribe}`; both also go in `X-Agent-Id`/`X-App-Id`.
- `pen_paper_writer._store()` returns `a0_pen_paper.sessions_store` when
  importable, else `_PnpCliStore` over `pnp --json` (`$PNP_BIN` or PATH). The CLI
  store keeps focus in `$PEN_PAPER_HOME/.scribe_focus.json` (or `runtime_dir`),
  routes non-JSON `execution_log` prose to `findings`, prefixes `[scribe]`
  (no CLI author flag), and has no State-DOX: state reads return `{}`.
  With no `pnp`, writes return `{"ok": False, "error": "pnp_unavailable"}`.
- `state_prompt.load_for_chat` reads through `pen_paper_writer._store()`.

## Verification

- Run `python -m unittest tests.test_state_tracking -v` for state behavior.
- Run `python -m unittest tests.test_host_hermes_compat -v` when changing config,
  client identity, or the Pen & Paper store fallback.
- Run `python -m py_compile` on touched helper files.

## Child DOX Index

No child AGENTS.md files yet.
