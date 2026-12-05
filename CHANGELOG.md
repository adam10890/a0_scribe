# Changelog

## [Unreleased]

### Changed

- Version 0.2.0 replaces direct model-host fallback with a single authenticated,
  pinned local Imperium harness. Router 0.13.0 is required before migration.
- Effective per-agent/project config is forwarded to the background client.

### Added

- Host runtime support (Hermes, Pi, standalone hosts): `runtime_mode: host` /
  `SCRIBE_RUNTIME_MODE=host` targets `/harnesses/scribe/v1` with agent id
  `scribe`; `SCRIBE_CONFIG_PATH`, `SCRIBE_IMPERIUM_BASE_URL` and
  `SCRIBE_AGENT_ID` overrides. Agent Zero defaults are unchanged.
- When `a0_pen_paper` is not importable, notes go through the standalone `pnp`
  CLI (`PNP_BIN` or PATH); without it writes return `pnp_unavailable` and never
  raise. State-DOX tracking still requires `a0_pen_paper`.
- Bounded HTTP timeout, busy skips, process-local failure counters and a circuit
  breaker, plus Windows/Linux hermetic client CI.

### Security

- Proxy inheritance and redirects are rejected; private-key blocks and GitHub
  token shapes are redacted before observation persistence and model requests.
- Deterministic event recording and untrusted-state framing remain intact.
