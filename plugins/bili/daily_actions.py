"""Normal account interactions with observed state and durable dispatch reservations."""
import asyncio
from dataclasses import asdict, dataclass
import json

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .client import API, PublicBlocked, PublicUnavailable, _clean
from .owner_contact import positive_id
from .player import BV, EP, SEASON
from .policy import CONTACT, HOSTILE, PROMISE, now, private_material
from .site import FOLDER, Site
from .store import Store

ACTION_LABELS = {
    'like': '点赞', 'unlike': '取消点赞', 'coin': '投币', 'triple': '三连',
    'favorite': '收藏', 'unfavorite': '取消收藏', 'folder': '新建收藏夹',
    'later': '加稍后再看', 'unlater': '移出稍后再看',
    'follow': '关注', 'unfollow': '取关', 'chase': '追番', 'unchase': '取消追番',
    'dislike': '不感兴趣', 'danmaku': '发弹幕', 'dynamic': '发文字动态', 'repost': '转发视频',
}
POSTS = {'danmaku', 'dynamic', 'repost'}
ARCHIVE = {'like', 'unlike', 'coin', 'triple', 'favorite', 'unfavorite', 'later', 'unlater',
           'dislike', 'repost'}
LEGACY = {'like', 'unlike', 'coin', 'follow', 'later'}
STATUS_TEXT = {
    'confirmed': '已核对成功', 'unchanged': '已经是这个状态', 'pending': '结果待核对',
    'blocked': 'B站拦截，已停止', 'rejected': 'B站拒绝', 'disabled': '等待验收后开放',
    'quota': '额度已用完', 'duplicate': '相同发布已经提交过', 'invalid': '目标或参数不合适',
    'uncertain': '结果待核对', 'preflight_failed': '操作前核对失败',
}


@dataclass(frozen=True)
class Outcome:
    status: str
    receipt: str = ''
    code: int | None = None
    detail: str = ''

    def text(self, action):
        details = f'（{self.detail}）' if self.detail else ''
        receipt = f'，平台编号 {self.receipt}' if self.receipt else ''
        code = f'，平台代码 {self.code}' if self.code is not None else ''
        return f'B站{ACTION_LABELS[action]}{STATUS_TEXT.get(self.status, self.status)}{details}{receipt}{code}。'


def clean_public(action, text, private_quotes=()):
    value = ' '.join(str(text or '').split())
    if len(value) > (50 if action == 'danmaku' else 240) or not value:
        raise ValueError('invalid_public_text')
    if (private_material(value) or CONTACT.search(value) or HOSTILE.search(value) or PROMISE.search(value)
            or '@' in value or '＠' in value
            or any(len(q) >= 8 and q in value for q in private_quotes)):
        raise ValueError('private_or_invalid_public_text')
    return value


def arguments(action, target, text, folder, coins):
    if action not in ACTION_LABELS:
        raise ValueError('unknown_action')
    target, folder = str(target or '').strip(), str(folder or '').strip()
    if action in ('folder', 'dynamic') and target:
        raise ValueError('unexpected_target')
    if action in ARCHIVE and not BV.fullmatch(target):
        raise ValueError('invalid_archive')
    if action in ('follow', 'unfollow') and not (BV.fullmatch(target) or positive_id(target)):
        raise ValueError('invalid_creator')
    if action in ('chase', 'unchase') and not (SEASON.fullmatch(target) or EP.fullmatch(target)):
        raise ValueError('invalid_season')
    if action == 'danmaku' and not (BV.fullmatch(target) or EP.fullmatch(target)):
        raise ValueError('invalid_danmaku_target')
    if folder and not FOLDER.fullmatch(folder):
        raise ValueError('invalid_folder')
    if action in ('coin', 'triple') and (type(coins) not in (int, float) or coins not in (1, 2)):
        raise ValueError('invalid_coin_count')
    return target, folder, int(coins) if action in ('coin', 'triple') else 1


class Journal:
    def __init__(self, store):
        self.store = store
        self.path = store.root / 'daily-actions.json'

    def _entries(self):
        try:
            rows = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}
        except (ValueError, UnicodeError) as error:
            raise OSError('daily journal unavailable') from error
        if not isinstance(rows, dict):
            raise OSError('daily journal unavailable')
        return rows

    def existing(self, key):
        previous = self._entries().get(key, {})
        if not isinstance(previous, dict):
            raise OSError('daily journal entry unavailable')
        return previous

    def write(self, key, action, target, result, entry, wanted=None):
        rows = self._entries()
        rows[key] = {'action': action, 'target': target, 'entry': entry,
                     'at': now().isoformat(), 'wanted': wanted, **asdict(result)}
        Store.write(self.path, rows)
        self.store.audit('daily_action', action=action, target=target, entry=entry,
                         result=result.status, code=result.code, receipt=result.receipt)


class Actions:
    def __init__(self, store):
        self.store = store
        self.journal = Journal(store)
        self.lock = asyncio.Lock()

    async def run(self, action, target, text, folder, coins, *, entry, check, playback=None,
                  browser=None, private_quotes=()):
        target, folder, coins = arguments(action, target, text, folder, coins)
        if action in POSTS or action == 'folder':
            text = clean_public(action, text, private_quotes)
        if action == 'folder' and len(text) > 20:
            raise ValueError('folder_title_length')
        async with self.lock:
            async with Site(self.store.root) as site:
                return await self._run(site, action, target, text, folder, coins, entry, check, playback, browser)

    async def _run(self, site, action, target, text, folder, coins, entry, check, playback, browser,
                   missing_only=False):
        if action == 'triple':
            parts = []
            for step in ('like', 'coin', 'favorite'):
                answer = await self._run(site, step, target, '', folder, coins, entry, check, playback, browser,
                                         missing_only=True)
                parts.append((step, answer))
                if answer.status in ('blocked', 'pending'):
                    break
            detail = '、'.join(ACTION_LABELS[step] + STATUS_TEXT[reply.status] for step, reply in parts)
            return Outcome('confirmed' if len(parts) == 3 and all(r.status in ('confirmed', 'unchanged')
                                                                 for _, r in parts) else 'pending', detail=detail)
        doc = await site.view(target) if BV.fullmatch(target) or EP.fullmatch(target) else {}
        aid = positive_id(doc.get('aid'))
        path, form, body, query, wanted = await self.prepare(site, action, target, aid, doc, text, folder, coins,
                                                            playback, browser)
        key = site.binding.digest('daily', action, target, text, folder, coins)
        previous = self.journal.existing(key)
        if query is not None:
            actual = await query()
            if (action != 'coin' and actual == wanted) or (
                    previous.get('status') == 'pending' and actual is not None and actual == previous.get('wanted')) \
                    or (action == 'coin' and missing_only and type(actual) is int and actual >= coins):
                outcome = Outcome('unchanged')
                if previous.get('status') == 'pending':
                    self.journal.write(key, action, target, outcome, entry)
                return outcome
            if action == 'coin':
                if type(actual) is not int or actual < 0 or actual + coins > (2 if doc.get('copyright') == 1 else 1):
                    return Outcome('quota', detail='稿件投币上限')
                wanted = actual + coins
        if previous.get('status') == 'pending':
            return Outcome('pending')
        if action in POSTS or action == 'folder':
            if previous.get('status') == 'confirmed' and (action == 'folder' or
                    str(previous.get('at', '')).startswith(now().date().isoformat())):
                return Outcome('duplicate', previous.get('receipt') or '')
        await check()
        site.check()
        if action == 'coin' and not self.store.reserve_action('coin', target, 5, units=coins):
            return Outcome('quota')
        if action == 'follow':
            mid = form['fid']
            if not self.store.reserve_action('follow', mid, 1):
                return Outcome('quota')
        self.journal.write(key, action, target, Outcome('pending'), entry, wanted)
        submitted = False
        try:
            if body is not None:
                await site.post('/x/dynamic/feed/create/submit_check',
                                body={'content': body['dyn_req']['content']})
                await check()
            if action == 'dislike':
                data = await browser.dislike(target, check)
            elif action == 'danmaku':
                data = await browser.danmaku(target, playback, text, check)
            else:
                data = await site.post(path, form=form, body=body)
            submitted = True
            if query is not None:
                observed = await query()
                if observed != wanted:
                    await asyncio.sleep(.6)
                    observed = await query()
                answer = Outcome('confirmed' if observed == wanted else 'pending')
            elif action == 'danmaku':
                ident = positive_id((data or {}).get('dmid_str') or (data or {}).get('dmid'))
                answer = Outcome('confirmed', ident) if ident else Outcome('pending')
            elif action in ('dynamic', 'repost'):
                ident = positive_id((data or {}).get('dyn_id_str') or (data or {}).get('dynamic_id') or
                                    (data or {}).get('dyn_id'))
                answer = Outcome('confirmed', ident) if ident else Outcome('pending')
            elif action == 'dislike':
                answer = Outcome('confirmed' if data else 'pending')
            else:
                answer = Outcome('pending')
        except PublicBlocked as error:
            answer = Outcome('pending' if submitted else 'blocked',
                             code=error.code if error.code is not None else error.status)
        except PublicUnavailable as error:
            if not submitted and error.reason in ('native_danmaku_control_unavailable', 'native_feedback_not_on_page',
                                                 'native_control_missing'):
                answer = Outcome('preflight_failed', detail='官网当前页面的操作按钮不可用')
            else:
                answer = Outcome('rejected' if not submitted and error.reason == 'native_rejected' else 'pending',
                                 code=error.code)
        self.journal.write(key, action, target, answer, entry, wanted)
        return answer

    async def prepare(self, site, action, target, aid, doc, text, folder, coins, playback, browser):
        request, form, body, query, wanted = '', {}, None, None, True
        if action in ('like', 'unlike', 'coin'):
            async def relation():
                data = await site.get('/x/web-interface/archive/relation', aid=aid)
                return data.get('coin' if action == 'coin' else 'like')
            query = relation
            if action == 'coin':
                # The exact target balance is assigned after the preflight read.
                wanted = None
                request, form = '/x/web-interface/coin/add', {'aid': aid, 'multiply': coins, 'select_like': 0}
            else:
                wanted = action == 'like'
                request, form = '/x/web-interface/archive/like', {'aid': aid, 'like': 1 if wanted else 2}
        elif action in ('favorite', 'unfavorite', 'folder'):
            folders = await site.folders(aid) if aid else await site.folders()
            if action == 'folder':
                async def exists():
                    return any(f.get('title') == text for f in await site.folders())
                query = exists
                request, form = '/x/v3/fav/folder/add', {'title': text, 'intro': '', 'privacy': 1}
            else:
                chosen = (next((f for f in folders if 'fav' + str(f['id']) == folder), None) if folder else
                          next((f for f in folders if f.get('title') == '默认收藏夹'), None))
                if not chosen:
                    raise ValueError('choose_a_favorite_folder')
                folder_id = str(chosen['id'])
                async def favorite():
                    match = next((f for f in await site.folders(aid) if str(f['id']) == folder_id), None)
                    if match is None or type(match.get('fav_state')) not in (bool, int):
                        raise PublicUnavailable('native_favorite_state_missing')
                    return bool(match['fav_state'])
                query, wanted = favorite, action == 'favorite'
                request, form = '/x/v3/fav/resource/deal', {'rid': aid, 'type': 2,
                    'add_media_ids': folder_id if wanted else '', 'del_media_ids': '' if wanted else folder_id}
        elif action in ('later', 'unlater'):
            async def later():
                return any(positive_id(item.get('aid')) == aid for item in await site.later())
            query, wanted = later, action == 'later'
            request, form = '/x/v2/history/toview/' + ('add' if wanted else 'del'), {'aid': aid}
        elif action in ('follow', 'unfollow'):
            mid = positive_id((doc.get('owner') or {}).get('mid')) or positive_id(target)
            if not mid or mid == site.binding.sender:
                raise ValueError('invalid_creator')
            async def followed():
                data = await site.get('/x/relation', fid=mid)
                return data.get('attribute') in (2, 6)
            query, wanted = followed, action == 'follow'
            request, form = '/x/relation/modify', {'fid': mid, 'act': 1 if wanted else 2, 're_src': 11}
        elif action in ('chase', 'unchase'):
            sid = positive_id(doc.get('season_id')) or (target[2:] if SEASON.fullmatch(target) else '')
            if not sid:
                raise ValueError('invalid_season')
            async def followed():
                data = await site.get('/pgc/view/web/season/user/status', season_id=sid)
                return bool(data['follow'])
            query, wanted = followed, action == 'chase'
            request, form = '/pgc/web/follow/' + ('add' if wanted else 'del'), {'season_id': sid}
        elif action == 'danmaku':
            if (not playback or playback.get('target') != target or not playback.get('played')
                    or playback.get('position') is None or not playback.get('duration')
                    or not positive_id(playback.get('cid')) or browser is None):
                raise ValueError('danmaku_requires_playback')
        elif action in ('dynamic', 'repost'):
            content = {'contents': [{'raw_text': text, 'type': 1, 'biz_id': ''}]}
            request, body = '/x/dynamic/feed/create/dyn', {'dyn_req': {'content': content, 'scene': 2}}
            if action == 'repost':
                if not aid:
                    raise ValueError('invalid_archive')
                body['dyn_req']['scene'] = 5
                body['web_repost_src'] = {'revs_id': {'dyn_type': 8, 'rid': int(aid)}}
        elif action == 'dislike' and browser is None:
            raise ValueError('dislike_needs_active_home')
        return request, form, body, query, wanted


async def read_danmaku(site, cid, position=None):
    cid = positive_id(cid)
    if not cid:
        raise ValueError('invalid_danmaku_cid')
    async with site.session.get(API + '/x/v1/dm/list.so', params={'oid': cid}, allow_redirects=False) as resp:
        if resp.status in (401, 403, 412, 429):
            raise PublicBlocked('native_access_blocked', status=resp.status)
        if resp.status != 200:
            raise PublicUnavailable('native_danmaku_unavailable', status=resp.status)
        raw = bytearray()
        async for chunk in resp.content.iter_chunked(16384):
            raw.extend(chunk)
            if len(raw) > 1_000_000:
                raise PublicUnavailable('native_danmaku_too_large')
    try:
        doc = ElementTree.fromstring(raw)
    except (ValueError, ElementTree.ParseError, DefusedXmlException):
        raise PublicUnavailable('native_danmaku_unavailable') from None
    out = []
    for element in doc.findall('d'):
        try:
            at = float(element.attrib.get('p', '').partition(',')[0])
        except ValueError:
            continue
        if position is not None and abs(position - at) > 25:
            continue
        if value := _clean(element.text, 90):
            out.append({'position': round(at, 1), 'text': value})
        if len(out) == 24:
            break
    return out
