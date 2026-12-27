"""Single-object model boundary, without changing the normal chat provider."""
import copy
import hashlib
import uuid
import json
import re

from .daily_actions import ACTION_LABELS, arguments
from .player import BV, EP, PLAY_MODES
from .site import SECTIONS


class ModelOutputError(ValueError):
    pass


def _pairs(rows):
    result = {}
    for key, value in rows:
        if key in result:
            raise ModelOutputError('duplicate_json_key')
        result[key] = value
    return result


def _constant(value):
    raise ModelOutputError('nonfinite_json_value')


def parse_json(text):
    """Accept a whole object or one clearly wrapped object; never patch JSON.

    If the object starts at the beginning, decoding must cover it in full.
    Do not rescue a nested object from a truncated/invalid outer document.
    """
    if not isinstance(text, str) or len(text) > 32000:
        raise ModelOutputError('invalid_output_size')
    value = text.strip().lstrip('\ufeff').strip()
    if not value:
        raise ModelOutputError('blank_output')
    decoder = json.JSONDecoder(object_pairs_hook=_pairs, parse_constant=_constant)
    try:
        if value.startswith(('{', '[')):
            try:
                result = decoder.decode(value)
            except json.JSONDecodeError as error:
                if error.msg == 'Extra data':
                    _, end = decoder.raw_decode(value)
                    if '{' in value[end:] or '[' in value[end:]:
                        raise ModelOutputError('ambiguous_multiple_outputs') from error
                raise
        else:
            start = value.find('{')
            if start < 0 or '[' in value[:start]:
                raise ModelOutputError('missing_single_object')
            result, end = decoder.raw_decode(value, start)
            if '{' in value[end:] or '[' in value[end:]:
                raise ModelOutputError('ambiguous_multiple_outputs')
        if not isinstance(result, dict):
            raise ModelOutputError('object_required')
        return result
    except json.JSONDecodeError as error:
        raise ModelOutputError('invalid_json') from error


def validate_result(result, purpose):
    if purpose == 'evidence_review':
        accepted = result.get('accepted')
        if (not isinstance(accepted, list) or len(accepted) > 3
                or any(not isinstance(v, str) or not re.fullmatch(r's[1-3]', v) for v in accepted)
                or len(set(accepted)) != len(accepted)):
            raise ModelOutputError('invalid_review_schema')
        return result
    action = result.get('action')
    if not isinstance(action, str) or action not in ('hot', 'search', 'read', 'skip', 'stop', 'finish',
                                                     'comment', 'reply', 'dm_owner', 'comment_at_owner',
                                                     'like', 'coin', 'toview', 'follow', 'browse', 'play',
                                                     'act', 'danmaku_read'):
        raise ModelOutputError('invalid_action_schema')
    if purpose == 'finish_decision' and action not in ('finish', 'stop'):
        raise ModelOutputError('closing_action_not_allowed')
    if 'reason' in result and not isinstance(result['reason'], str):
        raise ModelOutputError('invalid_action_schema')
    if action == 'browse':
        if (not isinstance(result.get('section'), str) or result['section'] not in SECTIONS
                or not isinstance(result.get('target', ''), str)
                or type(result.get('refresh', False)) is not bool
                or result.get('refresh') and result['section'] != 'home'):
            raise ModelOutputError('invalid_native_browse')
    if action in ('play', 'danmaku_read'):
        target = result.get('target')
        if not isinstance(target, str) or not (BV.fullmatch(target) or EP.fullmatch(target)):
            raise ModelOutputError('invalid_native_target')
        if action == 'play' and (not isinstance(result.get('mode', 'sample'), str)
                                 or result.get('mode', 'sample') not in PLAY_MODES):
            raise ModelOutputError('invalid_playback_mode')
    if action == 'act':
        _daily_action(result)
    for name in ('page', 'limit'):
        if name in result and (type(result[name]) not in (int, float) or not 1 <= result[name] <= 100):
            raise ModelOutputError('invalid_action_schema')
    if action == 'search':
        # 2026-11-11：一次调用可以带多个搜索词（最多 5 个），它们全在同一次调用里搜完。
        # 原来一次只能一个词，她一轮搜两三个词就把模型调用预算吃光了，一条都读不上。
        words = result.get('keywords')
        if words is not None:
            if (not isinstance(words, list) or not words or len(words) > 5
                    or any(not isinstance(word, str) or not word.strip() or len(word) > 40 for word in words)):
                raise ModelOutputError('invalid_action_schema')
        elif not isinstance(result.get('keyword'), str) or not result['keyword'].strip():
            raise ModelOutputError('invalid_action_schema')
    if action in ('read', 'skip') and not isinstance(result.get('bvid'), str):
        raise ModelOutputError('invalid_action_schema')
    if action == 'dm_owner' and not isinstance(result.get('text'), str):
        raise ModelOutputError('invalid_action_schema')
    if action in ('comment', 'reply', 'comment_at_owner'):
        if not isinstance(result.get('bvid'), str) or not isinstance(result.get('text'), str):
            raise ModelOutputError('invalid_action_schema')
        if action == 'reply' and (not isinstance(result.get('comment_id'), str)
                                  or not result['comment_id'].strip().isdigit()):
            raise ModelOutputError('invalid_action_schema')
    if action in ('like', 'coin', 'toview', 'follow') and not isinstance(result.get('bvid'), str):
        raise ModelOutputError('invalid_action_schema')
    if action == 'coin' and 'multiply' in result and type(result['multiply']) is not int:
        raise ModelOutputError('invalid_action_schema')
    if action == 'finish':
        if 'interaction' in result:
            _daily_action(result['interaction'])
        if not isinstance(result.get('selected', []), list) or any(not isinstance(v, dict) for v in result.get('selected', [])):
            raise ModelOutputError('invalid_action_schema')
        if 'share' in result and type(result['share']) is not bool:
            raise ModelOutputError('invalid_action_schema')
        # 2026-11-09：跟主人说什么由她自己写，不套模板；这里只挡长度。
        if 'share_text' in result:
            text = result['share_text']
            if not isinstance(text, str) or len(text) > 200:
                raise ModelOutputError('invalid_action_schema')
        if 'memory_bvid' in result and not isinstance(result['memory_bvid'], str):
            raise ModelOutputError('invalid_action_schema')
        # 2026-11-08：一轮可以记多条（主人解除了「只记一条」）。
        if 'memory_bvids' in result:
            bvids = result['memory_bvids']
            if (not isinstance(bvids, list) or len(bvids) > 3
                    or any(not isinstance(v, str) or len(v) > 14 for v in bvids)):
                raise ModelOutputError('invalid_action_schema')
    return result


def _daily_action(value):
    if not isinstance(value, dict) or not isinstance(value.get('kind'), str) or value['kind'] not in ACTION_LABELS:
        raise ModelOutputError('invalid_native_action')
    if any(not isinstance(value.get(name, ''), str) for name in ('target', 'text', 'folder')):
        raise ModelOutputError('invalid_native_action')
    try:
        arguments(value['kind'], value.get('target', ''), value.get('text', ''),
                  value.get('folder', ''), value.get('coins', 1))
    except ValueError:
        raise ModelOutputError('invalid_native_action') from None


class StructuredProvider:
    """Own an isolated client/settings copy for this one background round.

    The installed SDK drops per-call response_format kwargs. Its payload/query
    methods are used here so the format reaches the API and one logical call
    cannot silently rotate keys or retry a failed HTTP request.
    """
    def __init__(self, source, *, origin="", round_id=""):
        from astrbot.core.provider.sources.openai_source import ProviderOpenAIOfficial
        config = copy.deepcopy(source.provider_config)
        config['model'] = source.get_model()
        extra = config.get('custom_extra_body')
        config['custom_extra_body'] = {**(extra if isinstance(extra, dict) else {}),
                                       'response_format': {'type': 'json_object'}}
        self.provider = ProviderOpenAIOfficial(config, copy.deepcopy(source.provider_settings))
        self._source = source
        self._entry = ("own_time" if origin == "autonomous" else
                       "qq_private" if origin in ("manual", "conversation_self") else "other")
        self._corr = "bv-" + hashlib.sha256(str(round_id or uuid.uuid4().hex).encode()).hexdigest()[:16]

    async def text_chat(self, *, prompt, contexts, system_prompt, func_tool=None):
        payload, _ = await self.provider._prepare_chat_payload(
            prompt, contexts=contexts, system_prompt=system_prompt)
        # Resolve the optional hook anew on each call. The instance is local to
        # this round. Never bind the source itself or replay a failed query.
        detach = None
        try:
            attach = getattr(getattr(self._source, "_send_prepared", None), "_ds_meter_child", None)
            if callable(attach):
                detach = attach(self.provider, entry=self._entry, purpose="bili", corr_id=self._corr)
        except Exception:
            pass
        try:
            return await self.provider._query(payload, None, request_max_retries=1)
        finally:
            if callable(detach):
                try:
                    detach()
                except Exception:
                    pass

    async def close(self):
        await self.provider.terminate()


def structured_provider(source, *, origin="", round_id=""):
    from astrbot.core.provider.sources.openai_source import ProviderOpenAIOfficial
    return StructuredProvider(source, origin=origin, round_id=round_id) if type(source) is ProviderOpenAIOfficial else None
