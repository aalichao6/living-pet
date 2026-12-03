"""One signed-in visit shared by discovery and playback."""
from contextlib import AsyncExitStack
import time

from .client import PublicBlocked, PublicUnavailable, _clean
from .daily_actions import ACTION_LABELS, LEGACY, Actions, Outcome, read_danmaku
from .owner_contact import positive_id
from .player import Browser, BV, EP, SEASON, WEB, item_url
from .policy import unsafe_topic
from .site import CATEGORIES, DYNAMIC, SECTIONS, Site
from .store import Store
from .watch import verify_history, watch

FEATURE_FILE = 'daily-capabilities.json'
SECTION_NAMES = {
    '首页推荐': 'home', '首页': 'home', '热门': 'hot', '热榜': 'hot', '搜索': 'search',
    '关注动态': 'following', 'UP主空间': 'creator', '分区': 'category', '观看历史': 'history',
    '历史': 'history', '稍后再看': 'later', '收藏夹': 'favorites', '收藏': 'favorites',
    '番剧': 'anime', '追番列表': 'chase', '选集': 'episodes',
}


def outcome_label(reason):
    return {
        'native_login_unverified': '要先用小鲸鲸的账号登录B站',
        'native_login_changed': '账号发生变化，已停下',
        'native_history_paused': 'B站账号暂停了历史记录',
        'native_access_blocked': 'B站限制了这个操作',
        'native_page_blocked': 'B站网页访问受限',
        'native_cards_unavailable': '这页没取得可用的候选',
        'native_media_missing': '官网播放器没有准备好',
        'native_playback_stalled': '播放进度没有继续',
        'native_player_paused': '播放器自行暂停后未能恢复',
        'native_player_changed_target': '官网切换了播放目标，已停下',
        'native_player_changed_part': '官网切换了分P，已停下',
        'native_sample_resume_unverified': '无法核对同一账号、视频、分P和进度，未续播',
        'native_sample_already_finished': '官网历史显示该分P已经播完',
        'native_browser_start_failed': '独立Edge没有成功启动',
        'native_browser_unavailable': '独立Edge或F盘运行目录不可用',
    }.get(reason, 'B站没有返回可核对的结果')


class Daily:
    def __init__(self, store):
        self.store = store
        self.actions = Actions(store)

    def capabilities(self):
        data = Store.load(self.store.root / FEATURE_FILE, {})
        if not isinstance(data, dict):
            return {}, {}, {}
        return tuple({key: value for key, value in data.get(group, {}).items()
                      if value in ('enabled', 'verify')}
                     if isinstance(data.get(group), dict) else {} for group in ('section', 'play', 'action'))

    def sections(self, manual=False):
        sections = self.capabilities()[0]
        return {key for key in SECTIONS if sections.get(key) == 'enabled'
                or manual and sections.get(key) == 'verify'}

    def action_ready(self, action, *, manual=False):
        state = self.capabilities()[2].get(action)
        return state == 'enabled' or bool(manual and state == 'verify')

    def available_actions(self):
        return {key for key in ACTION_LABELS if self.action_ready(key)}

    def playback_ready(self, target='', *, manual=False):
        modes = self.capabilities()[1]
        keys = ('archive',) if BV.fullmatch(target) else ('episode',) if EP.fullmatch(target) else tuple(modes)
        return any(modes.get(key) == 'enabled' or manual and modes.get(key) == 'verify' for key in keys)

    def visit(self):
        return Visit(self)


class Visit:
    def __init__(self, service):
        self.service = service
        self.scope = AsyncExitStack()
        self.site = None
        self.browser = None
        self.home_visible = False
        self.home_visited = False
        self.paused_playback = None
        self.history_check = None

    async def close(self):
        try:
            if self.history_check:
                site, browser, target, state, before, changed = self.history_check
                await verify_history(site, browser, target, state, before, depart=True)
                changed()
        finally:
            await self.scope.aclose()

    async def account(self):
        if self.site is None:
            self.site = await self.scope.enter_async_context(Site(self.service.store.root))
        self.site.check()
        return self.site

    async def page(self):
        site = await self.account()
        if self.browser is None:
            self.browser = await self.scope.enter_async_context(
                Browser(self.service.store.root / 'player', site.binding.sender, site.cookies))
        return self.browser

    async def discover(self, section, target, limit, *, refresh=False, manual=False):
        if section not in self.service.sections(manual):
            raise ValueError('native_section_not_enabled')
        site = await self.account()
        if section == 'home':
            browser = await self.page()
            rows = await browser.cards(WEB + '/', limit, home=True, refresh=refresh)
            self.home_visible = self.home_visited = True
            return rows
        self.home_visible = False
        if section == 'anime':
            return await (await self.page()).cards(WEB + '/anime/', limit)
        if section == 'category':
            slug = CATEGORIES.get(target)
            if not slug:
                raise ValueError('choose_native_category')
            return await (await self.page()).cards(f'{WEB}/c/{slug}/', limit)
        if section == 'creator':
            if BV.fullmatch(target):
                meta = await site.view(target)
                target = positive_id((meta.get('owner') or {}).get('mid'))
            if not positive_id(target):
                raise ValueError('choose_native_creator')
            return await (await self.page()).cards(f'https://space.bilibili.com/{target}/upload/video', limit)
        return (await site.discovery(section, target))[:limit]

    async def read_new(self, target, public):
        site = await self.account()
        if EP.fullmatch(target):
            item = await site.view(target)
            description = _clean(item.get('description'), 12000)
            result = {'bvid': target, 'title': item['title'], 'url': item_url(target),
                      'readable': bool(description), 'evidence': [], 'cid': item.get('cid'),
                      'description': {'status': 'ok' if description else 'missing', 'text': description,
                                      'substantive': bool(description)}, 'subtitles': {'status': 'missing'},
                      'comments': {'status': 'missing', 'items': []}}
            if description:
                result['evidence'].append({'id': 'description', 'kind': 'description', 'text': description,
                                           'source_url': result['url'], 'substantive': True})
            if BV.fullmatch(str(item.get('bvid') or '')) and item.get('aid'):
                subtitles = await public._subtitles(item['bvid'], item['aid'], item['cid'], result['url'])
                result['subtitles'] = subtitles
                if subtitles.get('text'):
                    result['evidence'].append({'id': 'subtitle', 'kind': 'subtitle', 'text': subtitles['text'],
                                               'source_url': result['url']})
                    result['readable'] = True
            return result
        match = DYNAMIC.fullmatch(target)
        if not match:
            raise ValueError('invalid_native_read_target')
        payload = await site.get('/x/polymer/web-dynamic/v1/detail', id=match.group(1))
        item = payload.get('item') or {}
        if positive_id(item.get('id_str')) != match.group(1) or item.get('visible') is False:
            raise PublicUnavailable('native_dynamic_unavailable')
        modules = item.get('modules') or {}
        desc = _clean(((modules.get('module_dynamic') or {}).get('desc') or {}).get('text'), 6000)
        url = 'https://t.bilibili.com/' + match.group(1)
        return {'bvid': target, 'title': _clean((modules.get('module_author') or {}).get('name'), 100),
                'url': url, 'readable': bool(desc), 'description': {'status': 'ok' if desc else 'missing'},
                'subtitles': {'status': 'missing'}, 'comments': {'status': 'missing', 'items': []},
                'evidence': [{'id': 'dynamic', 'kind': 'dynamic', 'text': desc, 'source_url': url}] if desc else []}

    async def play(self, target, mode, state, check, changed, *, manual=False):
        if not self.service.playback_ready(target, manual=manual):
            raise ValueError('native_play_not_enabled')
        site = await self.account()
        view = await site.view(target)
        if unsafe_topic(view.get('title', '') + view.get('desc', '') + view.get('description', '')):
            raise ValueError('content_boundary')
        browser = await self.page()
        self.home_visible = False
        keep_paused = self.service.action_ready('danmaku', manual=manual)
        before = await watch(site, browser, target, mode, state, check, changed, keep_paused=keep_paused)
        if keep_paused and state.get('status') == 'sampled':
            self.paused_playback = state
            self.history_check = (site, browser, target, state, before, changed)

    async def bullets(self, target, playback=None):
        site = await self.account()
        if playback and playback.get('target') == target and playback.get('cid'):
            return await read_danmaku(site, playback['cid'], playback.get('position'))
        row = await site.view(target)
        return await read_danmaku(site, row.get('cid'))

    async def act(self, action, target, text, folder, coins, *, check, playback=None,
                  private_quotes=(), manual=False):
        if not self.service.action_ready(action, manual=manual):
            return Outcome('disabled')
        browser = None
        if action == 'dislike':
            if not self.home_visible or self.browser is None:
                return Outcome('invalid', detail='先从当前首页卡片选择')
            browser = self.browser
        if action == 'danmaku':
            if not playback or playback is not self.paused_playback or playback.get('target') != target:
                return Outcome('invalid', detail='要在本轮试看暂停处发送')
            browser = self.browser
        try:
            return await self.service.actions.run(action, target, text, folder, coins, check=check,
                entry='qq' if manual else 'autonomous', playback=playback, browser=browser,
                private_quotes=private_quotes)
        except ValueError:
            return Outcome('invalid')
        except PublicBlocked as error:
            return Outcome('blocked', code=error.code if error.code is not None else error.status)
        except PublicUnavailable as error:
            return Outcome('preflight_failed', code=error.code, detail=outcome_label(error.reason))
        except OSError:
            return Outcome('pending', detail='行动记录无法核对，先查账号状态再决定')
