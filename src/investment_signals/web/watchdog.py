"""Tell systemd that the dashboard still answers.

``Restart=always`` starts a program that has ended. A program that runs but no
longer answers needs a watchdog: with ``WatchdogSec`` systemd restarts the
service when it has not heard from it in time. The message is sent only after a
real request to the dashboard, so a server that is stuck stops sending it.
"""

from __future__ import annotations

import http.client
import logging
import os
import socket
import threading
from collections.abc import Mapping

CHECK_PATH = "/login?check"
_TIMEOUT = 20.0


def answers(port: int, *, timeout: float = _TIMEOUT) -> bool:
    """Whether the dashboard on this machine gives an answer that is not a server error."""

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", CHECK_PATH)
        answer = connection.getresponse()
        answer.read()
        return answer.status < 500
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def start_watchdog(port: int, environ: Mapping[str, str] | None = None) -> threading.Event | None:
    """Start the messages when systemd asks for them. Setting the event ends them."""

    environ = os.environ if environ is None else environ
    address = environ.get("NOTIFY_SOCKET", "")
    limit = environ.get("WATCHDOG_USEC", "")
    if not address or not limit.isdecimal() or int(limit) == 0:
        return None
    seconds = int(limit) / 1_000_000 / 3
    target = "\0" + address[1:] if address.startswith("@") else address
    # Opened now: a program that has run out of files could not open it later.
    channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC)
    stopped = threading.Event()

    def job() -> None:
        with channel:
            while not stopped.wait(seconds):
                if answers(port, timeout=min(_TIMEOUT, seconds)):
                    try:
                        channel.sendto(b"WATCHDOG=1", target)
                    except OSError:
                        logging.getLogger(__name__).warning("systemd could not be told")

    logging.getLogger("uvicorn.access").addFilter(_not_a_check)
    threading.Thread(target=job, name="watchdog", daemon=True).start()
    return stopped


def _not_a_check(record: logging.LogRecord) -> bool:
    """Leave the checks out of the access log, or they would fill it."""

    args = record.args
    return not (isinstance(args, tuple) and CHECK_PATH in args)
