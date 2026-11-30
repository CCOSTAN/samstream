"""Keep the TV's pairing token out of logs.

samsungtvws writes it in clear: in the connection URL, in what the TV answers
and in its own "New token" lines. Debug logs end up pasted in bug reports.
"""

import logging
import re

# What comes before the token in each of those lines, then the token itself.
_TOKEN = re.compile(
    r"""(\btoken=|["']token["']\s*:\s*["']?|(?:New|Got) token |Save token to file: )"""
    r"""[^&\s"',}\]]+"""
)
# A filter only sees the records of the logger it is on, not of its children.
_LOGGERS = (
    "samsungtvws.async_connection",
    "samsungtvws.connection",
    "samsungtvws.helper",
)


class _HideToken(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        hidden = _TOKEN.sub(r"\1***", message)
        if hidden != message:
            record.msg, record.args = hidden, None
        return True


_FILTER = _HideToken()


def hide_tokens_in_logs() -> None:
    """Redact pairing tokens in what samsungtvws logs (safe to call again)."""
    for name in _LOGGERS:
        logging.getLogger(name).addFilter(_FILTER)
