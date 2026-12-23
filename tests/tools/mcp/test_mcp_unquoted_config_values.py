"""Unquoted YAML numbers, booleans and dates in an ``mcp_servers`` entry reach the server as the text the user wrote."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

import pytest

import hermes_yaml
from tests.tools.mcp.fixtures import RunningFakeHttpMcpServer, multiplex_profiles, reset_mcp_state, scoped_home
from tools.mcp.manager import discover_mcp_tools, get_mcp_status, mcp_servers_ready
from tools.mcp.schema import config_fingerprint
from tools.registry import registry

FAKE_SERVER = "tests.tools.mcp.fixtures.fake_mcp_server"
# Plain scalars YAML 1.1 types (and so respells) unless the written text is kept.
SPELLINGS = ["off", "n", "on", "yes", "010", "0x1F", "1:30", "2022-06-28 10:00:00"]


@pytest.fixture(autouse=True)
def _clean_mcp():
    with reset_mcp_state():
        yield


def _call(server: str, tool: str, args: dict | None = None):
    entry = registry.get_entry(f"mcp__{server}__{tool}")
    assert entry is not None, f"{server} did not register {tool}"
    out = entry.handler(args or {})
    return json.loads((out if isinstance(out, dict) else json.loads(out))["result"])


def _status(name: str) -> dict:
    return next(row for row in get_mcp_status() if row["name"] == name)


def test_stdio_server_starts_with_unquoted_args_and_env(hermes_home, tmp_path: Path) -> None:
    config = f"""
mcp_servers:
  local:
    command: {json.dumps(sys.executable)}
    args: [-m, {FAKE_SERVER}, --port, 8080, --verbose, true, --since, 2022-06-28]
    env: {{FAKE_NUM: 0, FAKE_FLAG: false, FAKE_EMPTY: }}
    trust: full
"""
    homes = [tmp_path / "first", tmp_path / "second"]
    with multiplex_profiles():
        for home in homes:  # the second profile compares its config with the first one's running server
            home.mkdir()
            (home / "config.yaml").write_text(config, encoding="utf-8")
            with scoped_home(home):
                discover_mcp_tools()
                assert "local" in mcp_servers_ready()
        with scoped_home(homes[0]):
            values = _call("local", "env_snapshot", {"keys": ["FAKE_NUM", "FAKE_FLAG", "FAKE_EMPTY"]})
            argv = _call("local", "argv")
    assert values == {"FAKE_NUM": "0", "FAKE_FLAG": "false", "FAKE_EMPTY": ""}
    assert argv == ["--port", "8080", "--verbose", "true", "--since", "2022-06-28"]


def test_stdio_args_env_values_and_env_keys_keep_their_written_spelling(hermes_home) -> None:
    env_lines = "\n".join(f"      FAKE_{i}: {text}" for i, text in enumerate(SPELLINGS))
    # The env block is an alias: the spelling is read where the anchor writes it.
    hermes_home.config_path.write_text(f"""
mcp_servers:
  spelled:
    enabled: false
    command: unused
    env: &spelled_env
{env_lines}
      off: key-off
      yes: key-yes
  local:
    command: {json.dumps(sys.executable)}
    args:
      - -m
      - {FAKE_SERVER}
{chr(10).join(f"      - {text}" for text in SPELLINGS)}
    env: *spelled_env
    trust: full
""", encoding="utf-8")
    discover_mcp_tools()
    assert "local" in mcp_servers_ready()
    keys = [f"FAKE_{i}" for i in range(len(SPELLINGS))] + ["off", "yes"]
    assert _call("local", "argv") == SPELLINGS
    assert _call("local", "env_snapshot", {"keys": keys}) == {
        **{f"FAKE_{i}": text for i, text in enumerate(SPELLINGS)}, "off": "key-off", "yes": "key-yes"}


def test_http_server_connects_with_unquoted_header_values(hermes_home) -> None:
    with RunningFakeHttpMcpServer() as srv:
        hermes_home.write_config(hermes_yaml.safe_load(f"""
mcp_servers:
  remote:
    url: {srv.url}
    headers: {{Notion-Version: 2022-06-28, X-Api-Version: 2, X-Debug: true}}
"""))
        discover_mcp_tools()
        assert "remote" in mcp_servers_ready()
        expected = {"notion-version": "2022-06-28", "x-api-version": "2", "x-debug": "true"}
        assert srv.faults.custom_headers_seen
        for seen in srv.faults.custom_headers_seen:  # preflight probe and every session request
            assert {key: seen.get(key) for key in expected} == expected


def test_http_header_values_and_names_keep_their_written_spelling(hermes_home) -> None:
    with RunningFakeHttpMcpServer() as srv:
        header_lines = "\n".join(f"      X-Spelled-{i}: {text}" for i, text in enumerate(SPELLINGS))
        hermes_home.config_path.write_text(f"""
mcp_servers:
  remote:
    url: {srv.url}
    headers:
{header_lines}
      on: key-on
""", encoding="utf-8")
        discover_mcp_tools()
        assert "remote" in mcp_servers_ready()
        expected = {**{f"x-spelled-{i}": text for i, text in enumerate(SPELLINGS)}, "on": "key-on"}
        assert srv.faults.custom_headers_seen
        for seen in srv.faults.custom_headers_seen:  # preflight probe and every session request
            assert {key: seen.get(key) for key in expected} == expected


@pytest.mark.parametrize("field", [
    "args: [-m, {module}, --header, Authorization: Bearer secret123]",
    "args: [-m, {module}]\n    env: {{FAKE_NESTED: {{inner: 1}}}}",
    "args: [-m, {module}]\n    env: {{FAKE_NESTED: [1, 2]}}",
])
def test_nested_stdio_value_is_rejected_not_stringified(hermes_home, field: str) -> None:
    hermes_home.config_path.write_text(f"""
mcp_servers:
  local:
    command: {json.dumps(sys.executable)}
    {field.format(module=FAKE_SERVER)}
    trust: full
""", encoding="utf-8")
    discover_mcp_tools()
    assert "local" not in mcp_servers_ready()
    status = _status("local")
    assert status["status"] == "failed" and "validation error" in (status.get("error") or "").lower(), status


def test_nested_header_value_is_rejected_not_stringified(hermes_home) -> None:
    with RunningFakeHttpMcpServer() as srv:
        hermes_home.config_path.write_text(f"""
mcp_servers:
  remote:
    url: {srv.url}
    headers: {{X-Nested: {{inner: 1}}, X-List: [1, 2]}}
""", encoding="utf-8")
        discover_mcp_tools()
        assert "remote" not in mcp_servers_ready()
        assert _status("remote")["status"] == "failed"
        seen = [value for headers in srv.faults.custom_headers_seen for key, value in headers.items()
                if key in ("x-nested", "x-list")]
        assert seen == []


def test_fingerprint_follows_the_text_the_server_is_sent() -> None:
    def fingerprint(*args):
        return config_fingerprint({"command": "srv", "args": list(args)})

    sent_as = datetime.datetime(2022, 6, 28, 12, 0).isoformat()
    assert fingerprint(datetime.datetime(2022, 6, 28, 12, 0)) == fingerprint(sent_as)
    assert fingerprint(datetime.datetime(2022, 6, 28, 12, 0)) != fingerprint("2022-06-28 12:00:00")
    assert fingerprint(datetime.date(2022, 6, 28)) == fingerprint("2022-06-28")
