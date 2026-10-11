"""Credential loading for real LLM backends.

The research prototype searched the filesystem for a key file next to the
source tree. That is removed here: a published library must never go looking
for credentials outside its own configuration, and a key file inside a
repository is exactly how secrets get published by accident.

Keys are read from the environment only:

    SPECHARNESS_LLM_KEY     the API key (required for real backends)
    SPECHARNESS_LLM_BASE    base URL (optional; defaults to the DeepSeek endpoint)

Kept in its own module so secrets never travel through code paths that print.
"""

from __future__ import annotations

import os

DEFAULT_BASE = "https://api.deepseek.com"

KEY_ENV = "SPECHARNESS_LLM_KEY"
BASE_ENV = "SPECHARNESS_LLM_BASE"

# Refuse obviously-wrong values early rather than sending them to a server.
_MIN_KEY_LEN = 16


class MissingCredential(RuntimeError):
    """No API key was configured."""


def load_api_key(env: str = KEY_ENV) -> str:
    raw = (os.environ.get(env) or "").strip()
    if not raw:
        raise MissingCredential(
            "no API key found in $%s. Real backends need one; offline tests and the "
            "`callable` backend do not. Set it in your shell, never in a file you commit."
            % env
        )
    if len(raw) < _MIN_KEY_LEN:
        raise MissingCredential(
            "$%s is set but looks too short (%d chars) to be a real key" % (env, len(raw))
        )
    return raw


# Backwards-compatible alias used by the ported task-family backends.
def load_deepseek_key() -> str:
    return load_api_key()


def base_url(env: str = BASE_ENV) -> str:
    return (os.environ.get(env) or "").strip() or DEFAULT_BASE
