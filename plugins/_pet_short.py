"""Optional in-process short-term memory observer and transient view wire helper."""

import logging
from urllib.parse import urlsplit

from ._pet_config import IDS

_listener = None
_log = logging.getLogger(__name__)


def attach(listener):
    global _listener
    _listener = listener


def detach(listener):
    global _listener
    if _listener is listener:
        _listener = None


def emit(name, *args):
    if _listener is not None:
        try:
            handler = getattr(_listener, name)
            with _listener.ledger.receipt():
                return handler(*args)
        except Exception as exc:
            _log.warning("短记采集未完成 [%s/%s]", name, type(exc).__name__)


def wire(provider, audience, query="", guard=None, exclude=""):
    base = getattr(provider, "provider_config", {}).get("api_base") or ""
    host = (urlsplit(base).hostname or "").lower()
    if (
        _listener is None
        or not getattr(provider, "supports_transient_view", False)
        or urlsplit(base).scheme != "https"
        or (IDS.transient_view_hosts and host not in IDS.transient_view_hosts)
    ):
        return {}
    try:
        view = _listener.view(audience, query, guard, exclude)
        return {"transient_view": view} if view else {}
    except Exception:
        return {}
