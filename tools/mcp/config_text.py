"""The text an ``mcp_servers`` entry's ``args``, ``env`` and ``headers`` send.

argv, child env and HTTP headers are text to the SDK and httpx, but YAML 1.1 types an unquoted
``8080``, ``off``, ``0x1F`` or ``2022-06-28 10:00:00`` before Hermes sees it, and the typed value
no longer carries the spelling (``off`` and ``n`` are both ``False``, ``010`` is ``8``, ``1:30`` is
``90``). :func:`as_written` restores the spelling from the same file read without typing;
:func:`config_text` is the fallback for a value with no file behind it.
"""

from __future__ import annotations

import datetime
from typing import Any

WRITTEN_FIELDS = ("args", "env", "headers")
# What YAML 1.1 types a plain scalar as (besides null). ``datetime`` is a ``date``.
_YAML_TYPED = (bool, int, float, datetime.date)
# Containers stay as they are so the SDK / httpx still reject a nested value instead of sending its repr.
_PASS_THROUGH = (str, bytes, dict, list, tuple, set, frozenset)


def config_text(value: Any) -> Any:
    """A YAML-typed scalar as text, for a value with no written spelling to restore (a config built
    in code, a non-file config backend). Strings (rendered ``${VAR}`` values included), bytes, None
    and containers pass through."""
    if value is None or isinstance(value, _PASS_THROUGH):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def as_written(value: Any, typed: Any, written: Any) -> Any:
    """*value* (from the loaded config) with each YAML-typed scalar, mapping keys included, swapped
    for the text the user file holds at the same place. *typed* and *written* are that place in
    the file read with and without YAML typing. A value that differs from the file (a managed
    override, a migration) or a structure that does not line up (a ``<<`` merge key) keeps the
    loaded value."""
    if isinstance(value, dict):
        return _mapping_as_written(value, typed, written)
    if isinstance(value, list):
        if not (isinstance(typed, list) and isinstance(written, list)) or not len(value) == len(typed) == len(written):
            return value
        return [as_written(*place) for place in zip(value, typed, written)]
    return _scalar_as_written(value, typed, written)


def _mapping_as_written(value: dict, typed: Any, written: Any) -> dict:
    # Keys pair by position: typing can merge two written keys into one (``off`` and ``n``), which
    # changes the length, and a merge key reorders them; neither lines up, so both keep the loaded mapping.
    if not (isinstance(typed, dict) and isinstance(written, dict)) or len(typed) != len(written) or "<<" in written:
        return value
    spelled = dict(zip(typed, written.items()))
    out = {}
    for key, item in value.items():
        if key not in spelled:
            out[key] = item
            continue
        written_key, written_item = spelled[key]
        out[_scalar_as_written(key, key, written_key)] = as_written(item, typed[key], written_item)
    return out


def _scalar_as_written(value: Any, typed: Any, written: Any) -> Any:
    if isinstance(value, _YAML_TYPED) and type(value) is type(typed) and value == typed and isinstance(written, str):
        return written
    return value
