"""Metrics for the monitoring agent, as StatsD packets over UDP.

Fire and forget: a packet that cannot be sent is dropped, never an error in a
request. With no STATSD_HOST (local runs, tests) nothing is sent. The host is
looked up once a minute, not per packet, so an agent that is down costs no
blocking lookups on the request path.

Names and tags are fixed words, route templates (never real paths, which carry
document ids), status classes and counts. No email address, IP address, token,
question or document name is ever a tag, so nothing a person typed reaches the
monitoring service. StatsD is the one protocol every backend (Datadog today,
Grafana or Prometheus later) accepts, so changing backend changes agent
configuration, not this code.
"""

from __future__ import annotations

import os
import re
import socket
import threading
import time

import structlog

logger = structlog.get_logger("rag_api.metrics")

_PREFIX = "citely."
_RESOLVE_EVERY = 60.0
_SAFE = re.compile(r"[^A-Za-z0-9_./-]")

_lock = threading.Lock()
_sock: socket.socket | None = None
_target: tuple[str, int] | None = None
_resolved_at = -1e18


def reset() -> None:
    """Forget the socket and the resolved address. Tests, and after configuration changes."""
    global _sock, _target, _resolved_at
    with _lock:
        if _sock is not None:
            _sock.close()
        _sock, _target, _resolved_at = None, None, -1e18


def _destination() -> tuple[str, int] | None:
    global _sock, _target, _resolved_at
    host = os.getenv("STATSD_HOST", "").strip()
    if not host:
        return None
    now = time.monotonic()
    with _lock:
        if now - _resolved_at >= _RESOLVE_EVERY:
            _resolved_at = now
            port = int(os.getenv("STATSD_PORT", "8125"))
            try:
                family, _, _, _, address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0]
                _target = address[:2]
                if _sock is None:
                    _sock = socket.socket(family, socket.SOCK_DGRAM)
                    _sock.setblocking(False)
            except OSError as exc:
                _target = None
                logger.warning("metrics_agent_unreachable", host=host, error=str(exc))
        return _target


def _send(line: str) -> None:
    target = _destination()
    if target is None or _sock is None:
        return
    try:
        _sock.sendto((_PREFIX + line).encode(), target)
    except OSError:
        pass            # UDP to a closed port or a full buffer: dropped on purpose, never a failed request


def _tags(tags: dict) -> str:
    pairs = {"env": os.getenv("CITELY_ENV", "unknown"), **tags}
    return "|#" + ",".join(f"{_SAFE.sub('', str(key))}:{_SAFE.sub('', str(value))[:80]}" for key, value in sorted(pairs.items()))


def incr(name: str, value: int = 1, /, **tags) -> None:
    _send(f"{name}:{value}|c{_tags(tags)}")


def gauge(name: str, value: float, /, **tags) -> None:
    _send(f"{name}:{value}|g{_tags(tags)}")


def timing(name: str, milliseconds: float, /, **tags) -> None:
    _send(f"{name}:{round(milliseconds, 1)}|ms{_tags(tags)}")
