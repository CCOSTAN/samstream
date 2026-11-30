"""The pairing token never reaches a log."""

# The library's private methods make its real log lines without a TV.
# ruff: noqa: SLF001

import json
import logging

import pytest
from aiosamstream import SamsungTV  # noqa: F401 - importing it installs the filter
from samsungtvws import helper
from samsungtvws.async_remote import SamsungTVWSAsyncRemote

TOKEN = "48151623"


def test_token_is_hidden_in_samsungtvws_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="samsungtvws")
    remote = SamsungTVWSAsyncRemote(host="192.0.2.1", port=8002, token=TOKEN)
    reply = {
        "event": "ms.channel.connect",
        "data": {"token": TOKEN, "clients": [{"attributes": {"token": TOKEN}}]},
    }
    # The library's own log calls, as a connection makes them.
    url = remote._format_websocket_url("samsung.remote.control")
    logging.getLogger("samsungtvws.async_connection").debug("WS url %s", url)
    helper.process_api_response(json.dumps(reply))
    remote._websocket_event("ms.channel.connect", reply)
    remote._websocket_event("ms.error", reply)
    remote._check_for_token(reply)

    assert TOKEN in url
    assert TOKEN not in caplog.text
    for line in ("token=***", "New token ***", "Got token ***", "'token': '***'"):
        assert line in caplog.text
