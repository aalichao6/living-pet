"""Send text and public mentions from the pinned Bilibili account to one UID."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import re
import time

import aiohttp

from .client import API, BLOCKED_CODES, HEADERS, PublicBlocked, PublicUnavailable
from .client import _cookie_data, _cookie_header, sign_wbi, wbi_key
from .policy import comment_text, private_material

SETTINGS = 'owner-contact.json'
DM = 'dm_owner'
MENTION = 'comment_at_owner'
NAV = API + '/x/web-interface/nav'
CARD = API + '/x/web-interface/card'
VIDEO = API + '/x/web-interface/view'
COMMENT = API + '/x/v2/reply/add'
MESSAGE = 'https://api.vc.bilibili.com/web_im/v1/web_im/send_msg'
WEB = 'https://www.bilibili.com'
IM_WEB = 'https://message.bilibili.com'
MENTION_FEED = API + '/x/msgfeed/at'
REPLY_FEED = API + '/x/msgfeed/reply'
DM_SESSIONS = 'https://api.vc.bilibili.com/session_svr/v1/session_svr/get_sessions'
DM_THREAD = 'https://api.vc.bilibili.com/svr_sync/v1/svr_sync/fetch_session_msgs'
USER_CARDS = API + '/x/polymer/pc-electron/v1/user/cards'
IM_READ = {MENTION_FEED, REPLY_FEED, DM_SESSIONS, DM_THREAD, USER_CARDS}
ROUTES = ({('GET', NAV), ('GET', CARD), ('GET', VIDEO), ('POST', COMMENT), ('POST', MESSAGE)}
          | {('GET', url) for url in IM_READ})


def positive_id(value):
    if type(value) not in (str, int):
        return ''
    value = str(value)
    return value if re.fullmatch(r'[1-9][0-9]{0,19}', value) else ''


@dataclass(frozen=True)
class Binding:
    sender: str
    receiver: str
    device: str
    dm: str
    mention: str

    def mode(self, kind):
        return self.dm if kind == DM else self.mention

    def digest(self, *parts):
        values = json.dumps((self.sender, self.receiver, *parts), ensure_ascii=False)
        return hashlib.sha256(values.encode('utf-8')).hexdigest()


def load_binding(root):
    try:
        data = json.loads((root / SETTINGS).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    sender, receiver = (positive_id(data.get(key)) for key in ('sender_uid', 'receiver_uid'))
    device = data.get('dm_device_id')
    dm, mention = data.get('dm'), data.get('mention')
    if (not sender or not receiver or sender == receiver or not isinstance(device, str)
            or not re.fullmatch(r'[0-9A-F-]{36}', device)
            or dm not in ('verify', 'enabled', 'off') or mention not in ('verify', 'enabled', 'off')):
        return None
    return Binding(sender, receiver, device, dm, mention)


@dataclass(frozen=True)
class Delivery:
    status: str
    receipt: str = ''
    code: int | None = None


def contact_text(kind, value, private_quotes=(), *, public_minimum=6):
    if not isinstance(value, str):
        raise ValueError('invalid_text')
    if kind == MENTION:
        if '@' in value or '＠' in value:
            raise ValueError('mention_in_text')
        text = comment_text(value, minimum=public_minimum)
    else:
        text = ' '.join(value.split())
        if not 1 <= len(text) <= 200 or private_material(text):
            raise ValueError('dm_text')
    for raw in private_quotes:
        quote = ' '.join(raw.split())
        if min(len(text), len(quote)) >= 8 and (quote in text or text in quote):
            raise ValueError('private_quote')
    return text


def has_video_evidence(doc):
    return bool(doc.get('readable') and any(
        str(e.get('text') or '').strip()
        and (e.get('kind') in ('subtitle', 'frames')
             or e.get('kind') == 'description' and e.get('substantive') is True)
        for e in doc.get('evidence', ())))


async def _json(session, method, url, *, params=None, form=None, inbox=False):
    if (method, url) not in ROUTES:
        raise PublicUnavailable('contact_route_not_allowed')
    web = IM_WEB if url == MESSAGE or url in IM_READ or inbox and url == COMMENT else WEB
    headers = {'Referer': web + '/'}
    if method == 'POST':
        headers['Origin'] = web
    async with session.request(method, url, params=params, data=form, headers=headers,
                               allow_redirects=False) as response:
        if response.status in (401, 403, 412, 429):
            raise PublicBlocked('contact_access_blocked', status=response.status)
        if response.status != 200:
            raise PublicUnavailable('contact_http_error', status=response.status)
        chunks = bytearray()
        async for chunk in response.content.iter_chunked(16384):
            chunks.extend(chunk)
            if len(chunks) > 512 * 1024:
                raise PublicUnavailable('contact_response_too_large')
    try:
        data = json.loads(chunks)
    except ValueError:
        raise PublicUnavailable('contact_non_json') from None
    if not isinstance(data, dict) or type(data.get('code')) is not int:
        raise PublicUnavailable('contact_invalid_response')
    if data['code'] in BLOCKED_CODES - {-101, -111}:
        raise PublicBlocked('contact_access_blocked', code=data['code'])
    return data


def _data(payload):
    data = payload.get('data')
    return data if payload.get('code') == 0 and isinstance(data, dict) else {}


def _session(cookies):
    return aiohttp.ClientSession(headers={**HEADERS, 'Cookie': _cookie_header(cookies)},
                                 cookie_jar=aiohttp.DummyCookieJar(), trust_env=False,
                                 timeout=aiohttp.ClientTimeout(total=8))


def _local_account(binding, cookies):
    if not cookies.get('SESSDATA') or not cookies.get('bili_jct'):
        return 'credential_missing'
    if positive_id(cookies.get('DedeUserID')) != binding.sender:
        return 'account_mismatch'
    return ''


async def _login(session, binding):
    data = _data(await _json(session, 'GET', NAV))
    if data.get('isLogin') is not True:
        return data, 'credential_missing'
    if positive_id(data.get('mid')) != binding.sender:
        return data, 'account_mismatch'
    return data, ''


async def _profile(session, binding):
    data = _data(await _json(session, 'GET', CARD, params={'mid': binding.receiver}))
    card = data.get('card')
    if not isinstance(card, dict) or positive_id(card.get('mid')) != binding.receiver:
        return ''
    name = card.get('name')
    if not isinstance(name, str) or not name.strip() or re.search(r'[@＠\x00-\x1f\x7f]', name):
        return ''
    return name


async def probe(binding):
    """Only validate the active login and the recipient's public profile."""
    cookies = _cookie_data()
    if reason := _local_account(binding, cookies):
        return reason, False, False
    async with _session(cookies) as session:
        nav, reason = await _login(session, binding)
        if reason:
            return reason, False, False
        images = nav.get('wbi_img')
        try:
            signing_ready = bool(isinstance(images, dict) and wbi_key(images))
        except PublicUnavailable:
            signing_ready = False
        return 'ok', signing_ready, bool(await _profile(session, binding))


def dm_request(binding, receiver, text, key, csrf):
    timestamp = int(time.time())
    query = sign_wbi({'w_sender_uid': binding.sender, 'w_receiver_id': receiver,
                      'w_dev_id': binding.device}, key, timestamp)
    fields = {'sender_uid': binding.sender, 'receiver_id': receiver,
              'receiver_type': 1, 'msg_type': 1, 'msg_status': 0, 'new_face_version': 0,
              'content': json.dumps({'content': text}, ensure_ascii=False),
              'dev_id': binding.device, 'timestamp': timestamp}
    form = {f'msg[{name}]': value for name, value in fields.items()}
    form.update(csrf=csrf, csrf_token=csrf, build=0, from_firework=0, mobi_app='web')
    return query, form


async def deliver(binding, kind, text, bvid, aid, reserve):
    """Read using a credential snapshot. Persist the attempt immediately before the POST."""
    cookies = _cookie_data()
    if reason := _local_account(binding, cookies):
        return Delivery(reason)
    submitted = False
    try:
        async with _session(cookies) as session:
            nav, reason = await _login(session, binding)
            if reason:
                return Delivery(reason)
            csrf = cookies['bili_jct']
            if kind == DM:
                images = nav.get('wbi_img')
                key = wbi_key(images if isinstance(images, dict) else {})
                query, form = dm_request(binding, binding.receiver, text, key, csrf)
                url, id_field = MESSAGE, 'msg_key'
            else:
                if not aid:
                    view = _data(await _json(session, 'GET', VIDEO, params={'bvid': bvid}))
                    aid = positive_id(view.get('aid')) if view.get('bvid') == bvid else ''
                if not aid:
                    return Delivery('video_unavailable')
                name = await _profile(session, binding)
                if not name:
                    return Delivery('recipient_unavailable')
                mentions = json.dumps({name: int(binding.receiver)}, ensure_ascii=False)
                form = {'oid': aid, 'type': 1, 'plat': 1, 'message': f'@{name} {text}',
                        'at_name_to_mid': mentions, 'csrf': csrf}
                query, url, id_field = None, COMMENT, 'rpid'
            if cookies != _cookie_data():
                return Delivery('account_changed')
            if reason := reserve():
                return Delivery(reason)
            submitted = True
            answer = await _json(session, 'POST', url, params=query, form=form)
    except PublicBlocked as error:
        return Delivery('risk_control', code=error.code if error.code is not None else error.status)
    except (PublicUnavailable, aiohttp.ClientError, asyncio.TimeoutError):
        return Delivery('uncertain' if submitted else 'preflight_unavailable')
    code = answer['code']
    if code:
        return Delivery('credential_missing' if code in (-101, -111) else 'rejected', code=code)
    receipt = positive_id(_data(answer).get(id_field))
    return Delivery('sent', receipt) if receipt else Delivery('uncertain')
