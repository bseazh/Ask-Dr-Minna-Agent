"""Trusted OpenViking gateway (Spec D-5 / N-1, Phase 1).

In-process module of the business API: the only place in the repository that
holds the OpenViking root API key and the only code allowed to dial the
self-hosted OpenViking instance directly. Every other caller (brain, worker,
admin backoffice) goes through the internal HTTP routes mounted under
``/api/v1/internal/ov/*`` or, from inside the same process, through the
functions in :mod:`minna.ov_gateway.knowledge`.

Submodules:
- ``config``    — the single source of OpenViking endpoints/keys/limits;
- ``identity``  — service identity + parent identity resolved from the
  conversation id (never trusted from the caller);
- ``client``    — outbound HTTP client that injects the root key and the three
  trusted identity headers, forwards raw UTF-8 bodies and normalizes errors;
- ``knowledge`` — library methods (search / find / read / shelf / upload /
  delete) on top of ``client``;
- ``router``    — internal routes, all gated by ``X-Internal-Token``.
"""
