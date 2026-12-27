"""Filter only identified, historical synthetic pairs on transport/summary copies."""
import hashlib
from functools import wraps

_RECEIPTS = frozenset(['5cdc8f44eb4a440c15fd88bb8e8e4c5883c872450887f9d1b0f5d775aca49ac3', 'e143456b5c315ef5d29dbbfe3126eba9fc716a4fb279e61eaef92cc681afa729'])


def _get(msg, k):
    return msg.get(k) if isinstance(msg,dict) else getattr(msg,k,None)


def _text(msg):
    value = _get(msg,"content")
    if isinstance(value,list) and len(value)==1 and _get(value[0],"type")=="text":
        value = _get(value[0],"text")
    return value if isinstance(value,str) else ""


def without_legacy(items):
    if not isinstance(items,list) or len(items)<2:
        return items
    remove = set()
    for i in range(len(items)-1):
        first, second = items[i], items[i+1]
        if (_get(first,"role")=="user" and _text(first)=="Output your last task result below."
                and _get(second,"role")=="assistant"
                and hashlib.sha256(_text(second).encode("utf-8",errors="replace")).hexdigest() in _RECEIPTS):
            remove.update((i,i+1))
    return [m for i,m in enumerate(items) if i not in remove] if remove else items


def protect_summary():
    from astrbot.core.agent.context import compressor
    original = compressor.sanitize_contexts_by_modalities
    @wraps(original)
    def sanitize(items,*args,**kwargs):
        try:
            clean=without_legacy(items)
        except Exception:
            clean=items
        return original(clean,*args,**kwargs)
    def release():
        if compressor.sanitize_contexts_by_modalities is sanitize:
            compressor.sanitize_contexts_by_modalities=original
    compressor.sanitize_contexts_by_modalities=sanitize
    return release
