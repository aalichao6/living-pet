"""Account-scoped Bilibili pages and native action receipts."""
import asyncio
import json
import re
from urllib.parse import urlencode

import aiohttp

from .client import API, BLOCKED_CODES, PublicBlocked, PublicUnavailable, _clean, _cookie_data
from .owner_contact import _session, load_binding, positive_id
from .player import BV, EP, SEASON, WEB, item_url

READ = {
    '/x/web-interface/nav', '/x/web-interface/view', '/x/web-interface/history/cursor',
    '/x/web-interface/archive/relation', '/x/v2/history/shadow', '/x/v2/history/toview/web',
    '/x/v3/fav/folder/created/list-all', '/x/v3/fav/resource/list', '/x/relation',
    '/x/polymer/web-dynamic/v1/feed/all', '/x/polymer/web-dynamic/v1/detail',
    '/x/space/bangumi/follow/list', '/pgc/view/web/season', '/pgc/view/web/season/user/status',
}
WRITE = {
    '/x/web-interface/archive/like', '/x/web-interface/coin/add', '/x/relation/modify',
    '/x/v2/history/toview/add', '/x/v2/history/toview/del', '/x/v3/fav/folder/add',
    '/x/v3/fav/resource/deal', '/pgc/web/follow/add', '/pgc/web/follow/del',
    '/x/v2/dm/post', '/x/dynamic/feed/create/dyn',
    '/x/web-interface/feedback/dislike', '/x/dynamic/feed/create/submit_check',
}
FOLDER = re.compile(r'fav([1-9][0-9]{0,19})')
DYNAMIC = re.compile(r'dyn([1-9][0-9]{0,19})')
SECTIONS = {
    'home': '首页推荐', 'following': '关注动态', 'creator': 'UP主空间', 'category': '分区',
    'history': 'B站观看历史', 'later': '稍后再看', 'favorites': '收藏夹',
    'anime': '番剧', 'chase': '追番列表', 'episodes': '番剧选集',
}
CATEGORIES = dict(zip(
    ('动画', '游戏', '音乐', '舞蹈', '影视', '娱乐', '知识', '科技数码', '资讯', '美食', '鬼畜'),
    ('douga', 'game', 'music', 'dance', 'cinephile', 'ent', 'knowledge', 'tech', 'information', 'food', 'kichiku'),
))


def row(target, title, *, up='', duration='', url='', **extra):
    return {'bvid': target, 'title': _clean(title, 300), 'up': _clean(up, 120),
            'duration': str(duration or '')[:25], 'url': url or item_url(target),
            'content_status': 'not_read', **extra}


def archives(items):
    return [row(str(item['bvid']), item.get('title'), up=(item.get('owner') or {}).get('name'),
                duration=item.get('duration')) for item in items if BV.fullmatch(str(item.get('bvid') or ''))]


def history_identity(item):
    h = item.get('history') or {}
    if h.get('business') == 'pgc' and positive_id(h.get('epid')):
        return 'ep' + positive_id(h['epid'])
    bvid = h.get('bvid') or item.get('bvid') or ''
    return bvid if isinstance(bvid, str) and BV.fullmatch(bvid) else ''


def history_point(items, target):
    found = next((item for item in items if history_identity(item) == target), None)
    if found is None:
        return None
    identity = found.get('history') or {}
    progress = found.get('progress')
    return {'progress': progress if type(progress) is int else None,
            'at': found.get('view_at'), 'cid': positive_id(identity.get('cid')),
            'part': history_part(identity.get('page'))}


def history_part(value):
    number = positive_id(value)
    return int(number) if number else None


def history_confirms(before, after, playback):
    if not after or not playback.get('played_this', playback.get('played')) or before == after:
        return False
    if after['cid'] and playback.get('cid') and after['cid'] != playback.get('cid'):
        return False
    if after.get('part') and playback.get('part') and after['part'] != playback['part']:
        return False
    if after['progress'] == -1:
        # 2026-11-17：原来硬取 playback['ended'] / ['cid']。现在的 playback 是
        # watch 那边造的，两个键都在；换别处传进来的记录就会 KeyError——
        # 那会把「确认失败」变成「抛异常」。改成 .get()。
        return bool(playback.get('ended'))
    reported = after['progress']
    position = playback.get('verified_position', playback.get('position'))
    return (type(reported) is int and reported > 0 and position is not None
            and position - 18 <= reported <= position + 3)


class Site:
    def __init__(self, root):
        self.root = root
        self.binding = None
        self.cookies = {}
        self.session = None

    async def __aenter__(self):
        self.binding = load_binding(self.root)
        self.cookies = _cookie_data()
        if (not self.binding or not self.cookies.get('SESSDATA')
                or positive_id(self.cookies.get('DedeUserID')) != self.binding.sender):
            raise PublicBlocked('native_login_unverified')
        self.session = _session(self.cookies)
        try:
            data = await self.get('/x/web-interface/nav')
            if data.get('isLogin') is not True or positive_id(data.get('mid')) != self.binding.sender:
                raise PublicBlocked('native_login_unverified')
        except BaseException:
            await self.session.close()
            raise
        return self

    async def __aexit__(self, *_):
        await self.session.close()

    def check(self):
        if self.binding != load_binding(self.root) or self.cookies != _cookie_data():
            raise PublicBlocked('native_login_changed')

    async def get(self, path, **query):
        return await self.request('GET', path, query=query)

    async def post(self, path, *, form=None, body=None):
        self.check()
        csrf = self.cookies.get('bili_jct')
        if not csrf:
            raise PublicBlocked('native_login_unverified')
        if body is None:
            return await self.request('POST', path, form={**(form or {}), 'csrf': csrf})
        return await self.request('POST', path, query={'csrf': csrf, 'platform': 'web'}, body=body)

    async def request(self, method, path, *, query=None, form=None, body=None):
        if path not in (READ if method == 'GET' else WRITE if method == 'POST' else ()):
            raise ValueError('native_route_not_allowed')
        try:
            async with self.session.request(method, API + path, params=query, data=form, json=body,
                                            allow_redirects=False) as response:
                if response.status in (401, 403, 412, 429):
                    raise PublicBlocked('native_access_blocked', status=response.status)
                if response.status != 200:
                    raise PublicUnavailable('native_http_error', status=response.status)
                raw = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    raw.extend(chunk)
                    if len(raw) > 3_000_000:
                        raise PublicUnavailable('native_response_too_large')
        except (asyncio.TimeoutError, aiohttp.ClientError):
            raise PublicUnavailable('native_network_error') from None
        try:
            payload = json.loads(raw)
            code = payload.get('code')
            if type(code) is not int:
                raise ValueError
        except (AttributeError, ValueError, UnicodeError):
            raise PublicUnavailable('native_invalid_response') from None
        data = payload.get('data', payload.get('result'))
        if (code in BLOCKED_CODES or code == -401 or payload.get('v_voucher')
                or (isinstance(data, dict) and (data.get('v_voucher') or data.get('ga_data')))):
            raise PublicBlocked('native_access_blocked', code=code)
        if code != 0:
            raise PublicUnavailable('native_rejected', code=code)
        return data

    async def history(self):
        self.check()
        data = await self.get('/x/web-interface/history/cursor', type='all', ps=25)
        return data.get('list') or []

    async def history_enabled(self):
        return await self.get('/x/v2/history/shadow') is False

    async def folders(self, video=''):
        params = {'up_mid': self.binding.sender}
        if video:
            params.update(rid=video, type=2)
        data = await self.get('/x/v3/fav/folder/created/list-all', **params)
        return [item for item in data.get('list') or []
                if positive_id(item.get('id')) and positive_id(item.get('mid')) == self.binding.sender]

    async def later(self):
        data = await self.get('/x/v2/history/toview/web')
        return data.get('list') or []

    async def season(self, target):
        name = 'ep_id' if EP.fullmatch(target) else 'season_id'
        if not (EP.fullmatch(target) or SEASON.fullmatch(target)):
            raise ValueError('invalid_bangumi_target')
        data = await self.get('/pgc/view/web/season', **{name: target[2:]})
        if not isinstance(data, dict):
            raise PublicUnavailable('native_unavailable_episode')
        return data

    async def view(self, target):
        if BV.fullmatch(target):
            data = await self.get('/x/web-interface/view', bvid=target)
            if isinstance(data, dict) and data.get('bvid') == target and positive_id(data.get('aid')):
                return data
        elif EP.fullmatch(target):
            season = await self.season(target)
            episode = next((e for e in season.get('episodes') or [] if positive_id(e.get('id')) == target[2:]), None)
            if episode and positive_id(episode.get('cid')):
                return {**episode, 'season_id': season.get('season_id'),
                        'description': season.get('evaluate') or '',
                        'title': (season.get('title') or '') + ' ' + (episode.get('long_title') or '')}
        raise PublicUnavailable('native_target_unavailable')

    async def discovery(self, section, target=''):
        if section == 'history':
            return [row(key, item.get('title'), up=item.get('author_name'), duration=item.get('duration'),
                        progress=item.get('progress')) for item in await self.history() if (key := history_identity(item))]
        if section == 'later':
            return archives(await self.later())
        if section == 'favorites':
            folders = await self.folders()
            if not target:
                return [row('fav' + str(f['id']), f['title'], media_count=f.get('media_count'),
                            url=f'https://space.bilibili.com/{self.binding.sender}/favlist?' +
                            urlencode({'fid': f['id']})) for f in folders]
            match = FOLDER.fullmatch(target)
            if not match or not any(str(f['id']) == match.group(1) for f in folders):
                raise ValueError('unknown_favorite_folder')
            data = await self.get('/x/v3/fav/resource/list', media_id=match.group(1), pn=1, ps=20, platform='web')
            return archives([item for item in data.get('medias') or [] if item.get('type') == 2])
        if section == 'chase':
            data = await self.get('/x/space/bangumi/follow/list', vmid=self.binding.sender, type=1, ps=20, pn=1)
            return [row('ss' + ident, item.get('title'), duration=(item.get('new_ep') or {}).get('index_show'))
                    for item in data.get('list') or [] if (ident := positive_id(item.get('season_id')))]
        if section == 'episodes':
            data = await self.season(target)
            return [row('ep' + ident, ' '.join(filter(None, (data.get('title'), item.get('title'), item.get('long_title')))),
                        duration=item.get('duration'), restricted_hint=item.get('badge'))
                    for item in data.get('episodes') or [] if (ident := positive_id(item.get('id')))]
        if section == 'following':
            data = await self.get('/x/polymer/web-dynamic/v1/feed/all', type='all')
            result = []
            for item in data.get('items') or []:
                ident = positive_id(item.get('id_str'))
                if not ident or item.get('visible') is False:
                    continue
                modules = item.get('modules') or {}
                author = (modules.get('module_author') or {}).get('name') or ''
                dynamic = modules.get('module_dynamic') or {}
                description = _clean((dynamic.get('desc') or {}).get('text'), 400)
                archive = (dynamic.get('major') or {}).get('archive') or {}
                if description or not archive.get('bvid'):
                    result.append(row('dyn' + ident, description or f'{author}的动态', up=author,
                                      url=f'https://t.bilibili.com/{ident}'))
                if BV.fullmatch(str(archive.get('bvid') or '')):
                    result.append(row(archive['bvid'], archive.get('title'), up=author, duration=archive.get('duration_text')))
            return result
        raise ValueError('unknown_account_section')
