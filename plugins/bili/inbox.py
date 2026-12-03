"""Replies addressed by the signed-in account's message center."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import time

import aiohttp

from .client import PublicBlocked, PublicUnavailable, _clean, _cookie_data, sign_wbi, wbi_key
from .owner_contact import (COMMENT, DM_THREAD, DM_SESSIONS, MENTION_FEED, MESSAGE, REPLY_FEED,
                            USER_CARDS, Delivery, _data, _json, _local_account, _login, _session,
                            dm_request, load_binding, positive_id)
from .player import item_id, BV
from .policy import now, private_material


PARAMS = {'build': 0, 'mobi_app': 'web'}
KINDS = {'reply': '回复我的', 'at': '@我的', 'dm': '私信'}
READ_LIMIT = 10
UNCONFIRMED = {'submitting', 'uncertain', 'sent_unlogged'}
READ_ERRORS = (PublicUnavailable, aiohttp.ClientError, asyncio.TimeoutError)


def info(value):
    return value if isinstance(value, dict) else {}


def display_text(value, limit):
    text = ' '.join(_clean(value, limit * 2).split())[:limit]
    return '（已省略可能的私人信息）' if text and private_material(text) else text


def integer(value):
    return int(positive_id(value) or 0)


def checked_rows(payload, name):
    data = _data(payload)
    if name not in data or not isinstance(data[name], (list, type(None))):
        raise PublicUnavailable('inbox_invalid_response', code=payload.get('code'))
    return [row for row in data.get(name) or () if isinstance(row, dict)]


@dataclass(frozen=True, slots=True)
class InboxItem:
    kind: str
    account: str
    sender: str
    ident: str
    at: int
    name: str
    preview: str
    thread: tuple = ()           # Comment parameters in the message center's reply button.
    title: str = ''
    bvid: str = ''
    unread: int = 0
    text_reply: bool = False
    target_preview: str = ''

    @property
    def key(self):
        target = self.thread if self.thread else (self.sender, self.ident)
        return sha256(json.dumps((self.account, self.kind, target)).encode()).hexdigest()

    @property
    def ref(self):
        return f'{self.kind}-{self.key[:16]}'

    @property
    def replyable(self):
        return bool(self.thread or self.text_reply)


def parse_mention(row, account):
    user, data = info(row.get('user')), info(row.get('item'))
    sender, ident = positive_id(user.get('mid')), positive_id(row.get('id'))
    if not sender or not ident or sender == account or not data:
        return None
    type_id = integer(data.get('business_id'))
    oid, parent = (positive_id(data.get(field)) for field in ('subject_id', 'source_id'))
    root = positive_id(data.get('root_id')) or parent
    thread = (type_id, oid, root, parent) if (
        data.get('hide_reply_button') is False and 0 < type_id < 2**31 and oid and parent
    ) else ()
    try:
        bvid = item_id(str(data.get('uri') or ''))
    except ValueError:
        bvid = ''
    return InboxItem('at', account, sender, ident, integer(row.get('at_time')),
                     display_text(user.get('nickname'), 60), display_text(data.get('source_content'), 600),
                     thread, display_text(data.get('title') or data.get('business'), 100),
                     bvid if BV.fullmatch(bvid or '') else '')


def parse_reply(row, account):
    user, data = info(row.get('user')), info(row.get('item'))
    sender, ident = positive_id(user.get('mid')), positive_id(row.get('id'))
    if not sender or not ident or sender == account or not data:
        return None
    type_id = integer(data.get('business_id'))
    oid, parent = (positive_id(data.get(field)) for field in ('subject_id', 'source_id'))
    root = positive_id(data.get('root_id')) or positive_id(data.get('target_id')) or parent
    thread = (type_id, oid, root, parent) if (
        data.get('hide_reply_button') is False and 0 < type_id < 2**31 and oid and parent
    ) else ()
    try:
        bvid = item_id(str(data.get('uri') or ''))
    except ValueError:
        bvid = ''
    target_preview = display_text(data.get('target_reply_content') or data.get('root_reply_content'), 300)
    return InboxItem('reply', account, sender, ident, integer(row.get('reply_time')),
                     display_text(user.get('nickname'), 60), display_text(data.get('source_content'), 600),
                     thread, display_text(data.get('title') or data.get('business'), 100),
                     bvid if BV.fullmatch(bvid or '') else '', target_preview=target_preview)


def direct_message(message, sender, account):
    return (positive_id(message.get('sender_uid')) == sender and
            positive_id(message.get('receiver_id')) == account and integer(message.get('receiver_type')) == 1)


def dm_text(message):
    if integer(message.get('msg_type')) != 1:
        return ''
    content = message.get('content')
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            return ''
    return display_text(info(content).get('content'), 600)


def parse_session(row, account):
    sender = positive_id(row.get('talker_id'))
    message = info(row.get('last_msg'))
    if (not sender or sender == account or integer(row.get('session_type')) != 1
            or row.get('system_msg_type') or row.get('is_intercept') or integer(message.get('msg_type')) == 10
            or not direct_message(message, sender, account)):
        return None
    ident = positive_id(message.get('msg_key'))
    if not ident:
        return None
    name = info(row.get('account_info')).get('name')
    preview = dm_text(message)
    return InboxItem('dm', account, sender, ident, integer(message.get('timestamp')),
                     display_text(name, 60), preview, unread=integer(row.get('unread_count')),
                     text_reply=bool(preview))


@dataclass(frozen=True, slots=True)
class Account:
    binding: object
    cookies: dict
    http: object
    nav: dict

    def sign(self, params):
        return sign_wbi({**PARAMS, **params}, wbi_key(info(self.nav.get('wbi_img'))), int(time.time()))


from data.plugins import _jingjing_short as short


class Inbox:
    def __init__(self, store):
        self.store = store
        self.path = store.root / 'inbox-replies.json'
        self.refs = {}
        self.last_check = {}
        self.ledger = self._load()

    def _load(self):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if (isinstance(value, dict) and integer(value.get('started_at'))
                    and isinstance(value.get('deliveries'), dict)):
                return value
        except FileNotFoundError:
            value = {'started_at': int(time.time()), 'deliveries': {}}
            try:
                self.store.write(self.path, value)
            except OSError:
                return None
            return value
        except (OSError, ValueError):
            pass
        return None

    @asynccontextmanager
    async def connect(self):
        binding = load_binding(self.store.root)
        cookies = _cookie_data()
        if not binding or _local_account(binding, cookies):
            raise PublicBlocked('inbox_login_unverified')
        async with _session(cookies) as http:
            nav, reason = await _login(http, binding)
            if reason:
                raise PublicBlocked('inbox_login_unverified')
            yield Account(binding, cookies, http, nav)

    def unchanged(self, account):
        return account.binding == load_binding(self.store.root) and account.cookies == _cookie_data()

    @staticmethod
    async def replies(account):
        payload = await _json(account.http, 'GET', REPLY_FEED, params={**PARAMS, 'platform': 'web'})
        return [item for row in checked_rows(payload, 'items')
                if (item := parse_reply(row, account.binding.sender))]

    @staticmethod
    async def mentions(account):
        payload = await _json(account.http, 'GET', MENTION_FEED, params={**PARAMS, 'platform': 'web'})
        return [item for row in checked_rows(payload, 'items')
                if (item := parse_mention(row, account.binding.sender))]

    @staticmethod
    async def sessions(account):
        params = account.sign({'session_type': 1, 'group_fold': 0, 'unfollow_fold': 0, 'sort_rule': 2})
        payload = await _json(account.http, 'GET', DM_SESSIONS, params=params)
        return [item for row in checked_rows(payload, 'session_list')
                if (item := parse_session(row, account.binding.sender))]

    async def listing(self, kinds, limit):
        results = {kind: ('unavailable', []) for kind in kinds}
        try:
            async with self.connect() as account:
                async def fetch(kind):
                    method = {'reply': self.replies, 'at': self.mentions}.get(kind, self.sessions)
                    try:
                        items = sorted(await method(account), key=lambda item: item.at, reverse=True)
                    except PublicBlocked:
                        return 'blocked', []
                    except READ_ERRORS:
                        return 'unavailable', []
                    if kind == 'dm':
                        items = await self._names(account, items[:limit])
                    return 'ok', items[:limit]

                values = await asyncio.gather(*(fetch(kind) for kind in kinds))
                if self.unchanged(account):
                    results = dict(zip(kinds, values, strict=True))
                else:
                    results = {kind: ('account_changed', []) for kind in kinds}
        except PublicBlocked:
            results = {kind: ('blocked', []) for kind in kinds}
        except READ_ERRORS:
            pass
        stamp = time.monotonic()
        self.refs = {ref: (item, until) for ref, (item, until) in self.refs.items()
                     if until > stamp and item.kind not in kinds}
        for kind, (status, items) in results.items():
            self.last_check[kind] = (status, stamp, items)
            if status == 'ok':
                for item in items:
                    short.emit('inbox', item, 'received', item.at)
            self.refs.update({item.ref: (item, stamp + 20 * 60) for item in items})
        return results

    @staticmethod
    async def _names(account, items):
        missing = [item.sender for item in items if not item.name]
        if not missing:
            return items
        try:
            payload = await _json(account.http, 'GET', USER_CARDS, params={**PARAMS, 'uids': ','.join(missing)})
            names = {uid: display_text(info(card).get('name'), 60) for uid, card in _data(payload).items()
                     if positive_id(info(card).get('mid')) == uid}
        except READ_ERRORS:
            return items
        return [replace(item, name=names.get(item.sender) or item.name) for item in items]

    def lookup(self, ref):
        entry = self.refs.get(ref)
        if not entry or time.monotonic() >= entry[1]:
            return None
        item = entry[0]
        binding = load_binding(self.store.root)
        if binding and binding.sender == item.account and not _local_account(binding, _cookie_data()):
            return item
        return None

    def reply_records(self, item):
        records = []
        seen = set()
        row = info((self.ledger or {}).get('deliveries', {}).get(item.key))
        hist = row.get('history')
        if isinstance(hist, list):
            for entry in hist:
                if isinstance(entry, dict) and entry.get('status') in ('sent', 'sent_unlogged'):
                    rcpt = str(entry.get('receipt') or '')
                    key = (rcpt, str(entry.get('text') or ''), str(entry.get('at') or '')[:16])
                    if key not in seen:
                        seen.add(key)
                        records.append({'时间': str(entry.get('at') or ''), '内容': str(entry.get('text') or '')})
        elif row.get('status') in ('sent', 'sent_unlogged'):
            rcpt = str(row.get('receipt') or '')
            key = (rcpt, str(row.get('text') or ''), str(row.get('at') or '')[:16])
            seen.add(key)
            records.append({'时间': str(row.get('at') or ''), '内容': str(row.get('text') or '')})
        if item.kind in ('at', 'reply') and item.thread:
            target_rpid = str(item.thread[3])
            for h in self.store.reply_history(target_rpid):
                if h.get('status') == 'ok':
                    rcpt = str(h.get('rpid') or '')
                    txt = str(h.get('text') or '')
                    at_str = str(h.get('at') or '')
                    if rcpt and any(s[0] == rcpt for s in seen if s[0]):
                        continue
                    key = (rcpt, txt, at_str[:16])
                    if key not in seen:
                        seen.add(key)
                        records.append({'时间': at_str, '内容': txt})
        return records

    def reply_status(self, item):
        if not self.ledger:
            return 'journal_unavailable'
        row = self.ledger['deliveries'].get(item.key, {})
        status = info(row).get('status', '')
        if not isinstance(row, dict) or not isinstance(status, str):
            return 'journal_unavailable'
        if item.kind in ('at', 'reply') and item.thread:
            target_rpid = str(item.thread[3])
            if status in UNCONFIRMED or self.store.comment_inflight_or_uncertain('reply', target_rpid):
                return 'uncertain'
            if status == 'sent' or self.store.comment_reply_status(target_rpid) == 'ok':
                return 'sent'
        return status

    def can_choose(self, item, *, automatic=False):
        status = self.reply_status(item)
        if not item.replyable or status in UNCONFIRMED | {'journal_unavailable'}:
            return False
        if automatic and item.at < self.ledger['started_at']:
            return False
        return True

    def is_unreplied_new(self, item):
        return self.can_choose(item, automatic=True) and not self.reply_status(item)

    def ineligible(self, item):
        status = self.reply_status(item)
        return Delivery(status or 'read_only')

    def describe(self, item):
        st = self.reply_status(item)
        state_label = {
            'sent': '已回复',
            'uncertain': '结果待确认',
            'submitting': '发送中',
            'sent_unlogged': '已送达待确认',
        }.get(st, '未回复' if item.replyable else '仅查看')
        records = self.reply_records(item)
        return {
            '编号': item.ref,
            '类别': KINDS[item.kind],
            '发送人': item.name or f'UID {item.sender}',
            'UID': item.sender,
            '时间': item.at,
            '位置': item.title,
            '来信内容': item.preview,
            **({'对方所回你的原话': item.target_preview} if item.target_preview else {}),
            '状态': state_label,
            **({'你之前的回复': records} if records else {}),
            **({'未读条数': item.unread} if item.kind == 'dm' else {}),
        }

    def counts(self):
        return {KINDS[kind]: sum(self.is_unreplied_new(item) for item in rows)
                for kind, (status, stamp, rows) in self.last_check.items()
                if status == 'ok' and time.monotonic() - stamp < 180}

    def _record(self, item, result, text=''):
        prev = info((self.ledger or {}).get('deliveries', {}).get(item.key))
        hist = list(prev.get('history') or [])
        if not hist and prev.get('status') in ('sent', 'sent_unlogged'):
            hist.append({
                'status': prev.get('status'),
                'receipt': prev.get('receipt', ''),
                'text': prev.get('text', ''),
                'at': prev.get('at', ''),
            })
        at_str = now().isoformat()
        if result.status in ('sent', 'sent_unlogged') and text:
            hist.append({'status': result.status, 'receipt': result.receipt, 'text': text, 'at': at_str})
        row = {
            'kind': item.kind,
            'status': result.status if result.status != 'rejected' or not hist else 'sent',
            'receipt': result.receipt or prev.get('receipt', ''),
            'code': result.code,
            'at': at_str,
        }
        if text:
            row['text'] = text
        elif prev.get('text'):
            row['text'] = prev['text']
        if hist:
            row['history'] = hist
        if item.kind in ('at', 'reply') and item.thread:
            row['bvid'] = item.bvid
            row['target_rpid'] = str(item.thread[3])
        state = {**self.ledger, 'deliveries': {**self.ledger['deliveries'], item.key: row}}
        self.store.write(self.path, state)
        self.ledger = state

    async def _source_current(self, account, item):
        if item.kind == 'at':
            return any(current.key == item.key and current.sender == item.sender
                       and current.preview == item.preview and current.thread == item.thread
                       for current in await self.mentions(account))
        if item.kind == 'reply':
            return any(current.key == item.key and current.sender == item.sender
                       and current.preview == item.preview and current.thread == item.thread
                       for current in await self.replies(account))
        params = account.sign({'session_type': 1, 'talker_id': item.sender, 'size': 3, 'sender_device_id': '1'})
        payload = await _json(account.http, 'GET', DM_THREAD, params=params)
        messages = checked_rows(payload, 'messages')
        latest = max(messages, key=lambda row: integer(row.get('msg_seqno')), default={})
        return (direct_message(latest, item.sender, item.account)
                and positive_id(latest.get('msg_key')) == item.ident and dm_text(latest) == item.preview)

    async def reply(self, item, text, guard, *, automatic=False, external=None):
        if not self.can_choose(item, automatic=automatic):
            return self.ineligible(item)
        if not guard():
            return Delivery('stale')
        try:
            async with self.connect() as account:
                if account.binding.sender != item.account:
                    return Delivery('account_changed')
                if not await self._source_current(account, item):
                    return Delivery('source_changed')
                csrf = account.cookies['bili_jct']
                is_comment_reply = item.kind in ('at', 'reply')
                if is_comment_reply:
                    type_id, oid, root, parent = item.thread
                    form = {**PARAMS, 'oid': oid, 'type': type_id, 'root': root, 'parent': parent,
                            'message': text, 'scene': 'msg', 'plat': 1, 'from': 'im-reply', 'csrf': csrf}
                    url, field, query = COMMENT, 'rpid', None
                else:
                    key = wbi_key(info(account.nav.get('wbi_img')))
                    query, form = dm_request(account.binding, item.sender, text, key, csrf)
                    url, field = MESSAGE, 'msg_key'

                async def submit():
                    if not guard():
                        return Delivery('stale')
                    if not self.unchanged(account):
                        return Delivery('account_changed')
                    if not self.can_choose(item, automatic=automatic):
                        return self.ineligible(item)
                    reserved_comment = False
                    try:
                        if is_comment_reply:
                            target_rpid = str(parent)
                            bvid_key = item.bvid or f'comment:{type_id}:{oid}'
                            reason = self.store.reserve_comment_target(
                                bvid_key, kind='reply', target_rpid=target_rpid)
                            if reason == 'uncertain':
                                return Delivery('uncertain')
                            if reason:
                                return Delivery('comment_quota')
                            reserved_comment = True
                        self._record(item, Delivery('submitting'))
                    except OSError:
                        if reserved_comment:
                            try:
                                self.store.finish_comment_target(
                                    item.bvid or f'comment:{type_id}:{oid}',
                                    kind='reply', target_rpid=str(parent), status='uncertain', text=text)
                            except OSError:
                                pass
                        return Delivery('journal_unavailable')
                    result = Delivery('uncertain')
                    try:
                        result = await self._post(account, url, field, query, form)
                    finally:
                        if reserved_comment:
                            finish_status = ('ok' if result.status == 'sent'
                                             else 'rejected' if result.status == 'rejected'
                                             else 'uncertain')
                            try:
                                self.store.finish_comment_target(
                                    item.bvid or f'comment:{type_id}:{oid}',
                                    kind='reply', target_rpid=str(parent),
                                    status=finish_status, sent_rpid=result.receipt or '', text=text)
                            except OSError:
                                pass
                        try:
                            self._record(item, result, text=text if result.status in ('sent', 'sent_unlogged') else '')
                        except OSError:
                            result = (Delivery('sent_unlogged', result.receipt) if result.receipt
                                      else Delivery('uncertain'))
                    short.emit('inbox', item, result.status, now(), text)
                    return result

                if external:
                    return await external(('bili_inbox', item.key), submit,
                                          lambda result: result.status not in UNCONFIRMED)
                return await submit()
        except PublicBlocked:
            return Delivery('blocked')
        except READ_ERRORS:
            return Delivery('preflight_unavailable')

    @staticmethod
    async def _post(account, url, field, query, form):
        try:
            payload = await _json(account.http, 'POST', url, params=query, form=form, inbox=True)
        except PublicBlocked as error:
            return Delivery('risk_control', code=error.code if error.code is not None else error.status)
        except READ_ERRORS:
            return Delivery('uncertain')
        code, data = payload['code'], _data(payload)
        if code:
            return Delivery('rejected', code=code)
        if data.get('ga_data') or data.get('v_voucher') or payload.get('v_voucher'):
            return Delivery('risk_control')
        receipt = positive_id(data.get(field) or info(data.get('reply')).get(field))
        return Delivery('sent', receipt) if receipt else Delivery('uncertain')
