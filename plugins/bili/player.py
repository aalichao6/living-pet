"""The account's own Bilibili web player, controlled only by this plugin."""
import asyncio
from collections import deque
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit
try:
    import winreg
except ImportError:
    winreg = None

import aiohttp

from .client import PublicBlocked, PublicUnavailable
from .owner_contact import positive_id


def _detect_edge() -> Path:
    candidates = []
    for env_key in ('ProgramFiles(x86)', 'ProgramFiles', 'LocalAppData'):
        base = os.environ.get(env_key)
        if base:
            candidates.append(Path(base) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe')
    for exe in ('msedge', 'microsoft-edge', 'microsoft-edge-stable', 'chromium', 'google-chrome'):
        found = shutil.which(exe)
        if found:
            candidates.append(Path(found))
    for p in candidates:
        if p.is_file():
            return p
    return candidates[0] if candidates else Path('msedge')


EDGE = _detect_edge()
WEB = 'https://www.bilibili.com'
WEB_HOSTS = {'www.bilibili.com', 'api.bilibili.com', 'search.bilibili.com',
             't.bilibili.com', 'space.bilibili.com'}
COOKIE_NAMES = {'SESSDATA', 'bili_jct', 'DedeUserID', 'DedeUserID__ckMd5',
                'sid', 'buvid3', 'b_nut', 'buvid4'}
BV = re.compile(r'BV[0-9A-Za-z]{10}')
EP = re.compile(r'ep[1-9][0-9]{0,14}')
SEASON = re.compile(r'ss[1-9][0-9]{0,14}')
PLAY_MODES = {'sample', 'end'}
NATIVE_FEEDBACK = {
    'https://api.bilibili.com/x/web-interface/feedback/dislike',
    'https://api.bilibili.com/x/v2/dm/post',
    'https://api.bilibili.com/x/dynamic/feed/create/dyn',
}


def checked_url(url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.hostname not in WEB_HOSTS or parts.port not in (None, 443)
            or parts.username or parts.password):
        raise PublicUnavailable('native_url_not_allowed')
    return url


def item_id(link):
    parts = urlsplit(link if not link.startswith('//') else 'https:' + link)
    if parts.netloc and (parts.scheme != 'https' or parts.netloc != 'www.bilibili.com'):
        return ''
    match = re.fullmatch(r'/video/(BV[0-9A-Za-z]{10})/?|/bangumi/play/((?:ep|ss)[1-9][0-9]{0,14})/?',
                         parts.path)
    return (match.group(1) or match.group(2)) if match else ''


def item_url(target):
    if BV.fullmatch(target):
        return f'{WEB}/video/{target}/'
    if EP.fullmatch(target) or SEASON.fullmatch(target):
        return f'{WEB}/bangumi/play/{target}'
    raise ValueError('invalid_playback_target')


def _edge_policy_ok():
    if winreg is None:
        return True
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\Policies\Microsoft\Edge') as key:
                for name in ('UserDataDir', 'HeadlessModeEnabled', 'DeveloperToolsAvailability'):
                    try:
                        value, _ = winreg.QueryValueEx(key, name)
                    except FileNotFoundError:
                        continue
                    if name == 'UserDataDir' and value or name == 'HeadlessModeEnabled' and value == 0:
                        return False
                    if name == 'DeveloperToolsAvailability' and value == 2:
                        return False
        except FileNotFoundError:
            pass
    return True


class DevTools:
    def __init__(self, socket):
        self.socket = socket
        self.sequence = 0
        self.feedback = deque(maxlen=8)

    async def call(self, method, **params):
        self.sequence += 1
        identifier = self.sequence
        try:
            async with asyncio.timeout(8):
                await self.socket.send_json({'id': identifier, 'method': method, 'params': params})
                while True:
                    message = await self.socket.receive()
                    if message.type != aiohttp.WSMsgType.TEXT:
                        raise PublicUnavailable('native_browser_disconnected')
                    reply = json.loads(message.data)
                    if reply.get('method') == 'Network.responseReceived':
                        response = reply.get('params') or {}
                        url = (response.get('response') or {}).get('url', '').split('?')[0]
                        if url in NATIVE_FEEDBACK and response.get('type') != 'Preflight':
                            self.feedback.append((url, response))
                    if reply.get('id') == identifier:
                        if 'error' in reply:
                            raise PublicUnavailable('native_browser_command_failed')
                        return reply.get('result', {})
        except (asyncio.TimeoutError, aiohttp.ClientError, ValueError):
            raise PublicUnavailable('native_browser_timeout') from None


class Browser:
    def __init__(self, root, sender, cookies):
        self.root = Path(root).resolve()
        self.sender = sender
        self.cookies = cookies
        self.process = None
        self.session = None
        self.tab = None
        self.control = None

    async def __aenter__(self):
        try:
            await self.start()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(self, *_):
        await self.close()

    async def start(self):
        edge_bin = EDGE if EDGE.is_file() else _detect_edge()
        if not edge_bin.is_file() or not _edge_policy_ok():
            raise PublicUnavailable('native_browser_unavailable')
        profile, cache, scratch = (self.root / name for name in ('profile', 'disk-cache', 'tmp'))
        for path in (profile, cache, scratch):
            if not path.resolve().is_relative_to(self.root):
                raise PublicUnavailable('native_browser_directory_invalid')
            path.mkdir(parents=True, exist_ok=True)
        endpoint = profile / 'DevToolsActivePort'
        endpoint.unlink(missing_ok=True)
        environment = {**os.environ, **dict.fromkeys(('TEMP', 'TMP', 'TMPDIR'), str(scratch))}
        self.process = await asyncio.create_subprocess_exec(
            str(edge_bin), '--headless=new', '--mute-audio', '--no-first-run', '--no-default-browser-check',
            '--disable-extensions', '--disable-background-networking', '--disable-component-update',
            '--disable-sync', '--disable-breakpad', '--disable-crash-reporter',
            '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0', '--window-size=1280,850',
            f'--user-data-dir={profile}', f'--disk-cache-dir={cache}', '--disk-cache-size=134217728',
            f'--crash-dumps-dir={scratch}', 'about:blank',
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=environment, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        until = time.monotonic() + 12
        while not endpoint.is_file() and time.monotonic() < until and self.process.returncode is None:
            await asyncio.sleep(0.1)
        try:
            lines = endpoint.read_text(encoding='ascii').splitlines()
            port = int(lines[0])
            address = lines[1]
        except (OSError, UnicodeError, IndexError, ValueError):
            raise PublicUnavailable('native_browser_start_failed') from None
        if not 1 <= port <= 65535 or not re.fullmatch(r'/devtools/browser/[0-9a-f-]+', address):
            raise PublicUnavailable('native_browser_bad_endpoint')
        self.session = aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=8))
        socket = await self.session.ws_connect(f'ws://127.0.0.1:{port}{address}')
        self.control = DevTools(socket)
        async with self.session.get(f'http://127.0.0.1:{port}/json/list', allow_redirects=False) as response:
            targets = await response.json(content_type=None)
        row = next((row for row in targets if row.get('type') == 'page' and row.get('url') == 'about:blank'), {})
        target = urlsplit(row.get('webSocketDebuggerUrl', ''))
        if (target.scheme != 'ws' or target.hostname not in ('127.0.0.1', 'localhost') or target.port != port
                or not re.fullmatch(r'/devtools/page/[0-9a-fA-F]+', target.path)):
            raise PublicUnavailable('native_browser_no_tab')
        self.tab = DevTools(await self.session.ws_connect(f'ws://127.0.0.1:{port}{target.path}'))
        await self.tab.call('Page.enable')
        await self.tab.call('Network.setCookies', cookies=[
            {'name': key, 'value': val, 'domain': '.bilibili.com', 'path': '/',
             'secure': True, 'httpOnly': key == 'SESSDATA'}
            for key, val in self.cookies.items() if key in COOKIE_NAMES and isinstance(val, str) and val
        ])
        await self.open('https://api.bilibili.com/x/web-interface/nav')
        raw = await self.eval('document.body ? document.body.innerText : ""')
        try:
            result = json.loads(raw)
            data = result.get('data') or {}
        except (TypeError, ValueError, AttributeError):
            raise PublicBlocked('native_login_unverified') from None
        if result.get('code') != 0 or data.get('isLogin') is not True or positive_id(data.get('mid')) != self.sender:
            raise PublicBlocked('native_login_unverified')

    async def close(self):
        try:
            if self.control:
                try:
                    async with asyncio.timeout(2):
                        await self.control.call('Browser.close')
                except (PublicUnavailable, TimeoutError):
                    pass
        finally:
            try:
                if self.session:
                    await self.session.close()
            finally:
                if self.process and self.process.returncode is None:
                    try:
                        async with asyncio.timeout(3):
                            await self.process.wait()
                    except TimeoutError:
                        if self.process.returncode is None:
                            self.process.terminate()
                            await self.process.wait()

    async def eval(self, expression):
        result = await self.tab.call('Runtime.evaluate', expression=expression, returnByValue=True,
                                     awaitPromise=True, userGesture=True)
        if result.get('exceptionDetails'):
            raise PublicUnavailable('native_browser_page_read_failed')
        return result.get('result', {}).get('value')

    async def open(self, url):
        checked_url(url)
        result = await self.tab.call('Page.navigate', url=url)
        # Media CDNs are page subresources. Commands and extracted targets stay on Bilibili.
        if result.get('errorText'):
            raise PublicUnavailable('native_page_unavailable')
        expected = urlsplit(url)
        until = time.monotonic() + 12
        while time.monotonic() < until:
            page = await self.eval('({url:location.href,title:document.title,ready:document.readyState})')
            current = urlsplit(page['url'])
            if re.search(r'安全验证|访问受限|出错啦|验证码', page['title'] or ''):
                raise PublicBlocked('native_page_blocked')
            if current.scheme == 'https' and current.hostname not in WEB_HOSTS:
                raise PublicUnavailable('native_url_not_allowed')
            if (current.hostname == expected.hostname and current.path.rstrip('/') == expected.path.rstrip('/')
                    and page['ready'] in ('interactive', 'complete')):
                return
            await asyncio.sleep(.2)
        raise PublicUnavailable('native_page_timeout')

    async def cards(self, url, limit, *, home=False, refresh=False):
        if not refresh:
            await self.open(url)
        else:
            if await self.eval('location.origin') != WEB or await self.eval('location.pathname') != '/':
                raise PublicUnavailable('native_refresh_needs_home')
            changed = await self.eval("""(() => {
                const button = [...document.querySelectorAll('.feed2 button, .bili-feed4-layout button')]
                  .find(x => x.textContent.trim().includes('换一换') && x.getClientRects().length);
                if (!button) return false;
                button.click();
                return true;
            })()""")
            if not changed:
                raise PublicUnavailable('native_refresh_unavailable')
            await asyncio.sleep(1)
        selector = '.feed2 .recommended-container_floor-aside .bili-feed-card' if home else (
            '.bili-video-card, .bili-video-card__wrap, .video-card, .season-card, .media-card, a[href*="/bangumi/play/"]')
        expression = """(() => Array.from(document.querySelectorAll(SELECTOR)).slice(0, 100).map(c => {
            const link = c.matches('a') ? c : c.querySelector('a[href*="/video/BV"], a[href*="/bangumi/play/"]');
            if (VISIBLE && !link?.getClientRects().length) return null;
            const title = c.querySelector('h3, .bili-video-card__title, .bili-video-card__info--tit, .title, .media-card-title');
            const author = c.querySelector('.bili-video-card__info--author, .bili-video-card__author, .up-name');
            const length = c.querySelector('.bili-video-card__stats__duration, .bili-cover-card__duration, .duration');
            return {link:link?.href, title:(title?.title || title?.textContent || c.title || link?.title ||
              (c.matches('a') ? c.textContent : '') || '').trim().slice(0,300),
              up:(author?.textContent || '').trim().slice(0,100), duration:length?.textContent?.trim()};
        }).filter(Boolean))()""".replace('SELECTOR', json.dumps(selector)).replace('VISIBLE', str(home).lower())
        until = time.monotonic() + 8
        while time.monotonic() < until:
            result, seen = [], set()
            for row in await self.eval(expression) or ():
                key = item_id(row.get('link') or '')
                if key and row.get('title') and key not in seen:
                    result.append({'bvid': key, 'title': row['title'], 'up': row.get('up') or '',
                                   'duration': row.get('duration') or '', 'url': item_url(key),
                                   'content_status': 'not_read'})
                    seen.add(key)
                    if len(result) == limit:
                        break
            if result:
                return result
            await asyncio.sleep(.35)
        raise PublicUnavailable('native_cards_unavailable')

    async def media(self):
        return await self.eval(MEDIA)

    async def pause(self):
        return await self.eval("""(() => {
             const media = document.querySelector('#bilibili-player video, #bilibili-player bwp-video, video, bwp-video');
             media?.pause?.();
             return true;
        })()""")

    async def start_media(self):
        return await self.eval("""(() => {
            const media = document.querySelector('#bilibili-player video, #bilibili-player bwp-video, video, bwp-video');
            if (!media || typeof media.play !== 'function') return false;
            window.__ownedPlaybackHold = false;
            media.muted = true;
            if (!media.paused) return true;
            Promise.resolve(media.play()).catch(() => {});
            return true;
        })()""")

    async def stop_autonext(self):
        return await self.eval("""(() => {
            const scope = document.querySelector('#bilibili-player') || document;
            for (const label of scope.querySelectorAll('label, .bpx-player-ctrl-setting-item, .bpx-player-ctrl-setting-autoplay')) {
                if (!/^(自动连播|自动播放下一集)$/.test(label.textContent.trim())) continue;
                const box = label.querySelector('input[type=checkbox], [role=switch], .bui-switch');
                if (box?.checked || box?.getAttribute('aria-checked') === 'true' ||
                    box?.classList.contains('bui-switch-active')) box.click();
            }
            return true;
        })()""")

    async def restrict_playback(self, url, *, hold=False):
        # Keep an official end event for the selected item, and pause any automatically queued media.
        target = json.dumps(urlsplit(url).path.rstrip('/'))
        script = """(() => {
            if (window !== window.top || location.hostname !== 'www.bilibili.com') return;
            const target = TARGET;
            window.__ownedPlaybackHold = HOLD && location.pathname.replace(/\\/$/, '') === target;
            const isMedia = p => /^\\/(video\\/BV|bangumi\\/play\\/ep)/.test(p);
            const other = () => isMedia(location.pathname) && location.pathname.replace(/\\/$/, '') !== target;
            const timeline = new WeakMap();
            let sequence = 0;
            const mark = media => {
                if (!timeline.has(media)) timeline.set(media, ++sequence);
                return timeline.get(media);
            };
            window.__ownedPlaybackMark = mark;
            for (const name of ['seeking', 'emptied']) {
                document.addEventListener(name, e => {
                    if (e.target instanceof HTMLMediaElement) timeline.set(e.target, ++sequence);
                }, true);
            }
            const play = HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play = function() {
                if (other() || window.__ownedPlaybackEnd || window.__ownedPlaybackHold) {
                    this.pause();
                    return Promise.reject(new DOMException('Selected playback finished', 'AbortError'));
                }
                return play.apply(this, arguments);
            };
            document.addEventListener('play', e => {
                if ((other() || window.__ownedPlaybackEnd || window.__ownedPlaybackHold) &&
                        e.target instanceof HTMLMediaElement)
                    e.target.pause();
            }, true);
            document.addEventListener('ended', e => {
                const media = e.target;
                if (!(media instanceof HTMLVideoElement) || other() || !media.ended ||
                        location.pathname.replace(/\\/$/, '') !== target) return;
                window.__ownedPlaybackEnd = {
                    ready:true, path:location.pathname, time:media.currentTime, duration:media.duration,
                    paused:true, ended:true, seeking:false, readyState:media.readyState, timeline:mark(media),
                    part:Number(new URL(location.href).searchParams.get('p')) || 1,
                    cid:'', episode:target.split('/').pop().replace(/^ep/, ''), bvid:''
                };
            }, true);
        })()""".replace('TARGET', target).replace('HOLD', str(hold).lower())
        result = await self.tab.call('Page.addScriptToEvaluateOnNewDocument', source=script)
        return result.get('identifier')

    async def remove_restriction(self, script_id):
        if script_id:
            await self.tab.call('Page.removeScriptToEvaluateOnNewDocument', identifier=script_id)

    async def resume_at(self, position):
        return await self.eval("""(() => {
            const target = POSITION;
            const m = document.querySelector('#bilibili-player video, #bilibili-player bwp-video, video, bwp-video');
            if (!m || !Number.isFinite(m.duration) || target >= m.duration - 1) return false;
            if (Math.abs(m.currentTime - target) > .5) m.currentTime = target;
            return true;
        })()""".replace('POSITION', json.dumps(position)))

    async def point(self, element, *, scroll=True):
        # Element expressions are supplied by the typed browser operations below.
        return await self.eval("""(() => {
            const el = ELEMENT;
            if (!el || !el.getClientRects().length) return null;
            if (SCROLL) el.scrollIntoView({block:'center', inline:'nearest'});
            const r = el.getBoundingClientRect();
            return {x:r.x + r.width / 2, y:r.y + r.height / 2};
        })()""".replace('SCROLL', str(scroll).lower()).replace('ELEMENT', element))

    async def click(self, element, *, scroll=True):
        point = await self.point(element, scroll=scroll)
        if not point:
            raise PublicUnavailable('native_control_missing')
        await self.tab.call('Input.dispatchMouseEvent', type='mouseMoved', **point)
        await self.tab.call('Input.dispatchMouseEvent', type='mousePressed', button='left', clickCount=1, **point)
        await self.tab.call('Input.dispatchMouseEvent', type='mouseReleased', button='left', clickCount=1, **point)

    async def capture_feedback(self):
        await self.tab.call('Network.enable')
        self.tab.feedback.clear()

    async def feedback(self, path):
        url = 'https://api.bilibili.com' + path
        until = time.monotonic() + 7
        while time.monotonic() < until:
            await self.eval('true')
            while self.tab.feedback:
                received, params = self.tab.feedback.popleft()
                if received != url:
                    continue
                status = (params.get('response') or {}).get('status')
                if status in (403, 412, 429):
                    raise PublicBlocked('native_access_blocked', status=status)
                data = await self.tab.call('Network.getResponseBody', requestId=params['requestId'])
                if data.get('base64Encoded'):
                    raise PublicUnavailable('native_feedback_result_unavailable')
                try:
                    payload = json.loads(data.get('body') or '{}')
                except ValueError:
                    raise PublicUnavailable('native_feedback_result_unavailable') from None
                if payload.get('code') == 0:
                    return payload.get('data') or {}
                if payload.get('code') in (-101, -352, -401, -412, -509):
                    raise PublicBlocked('native_access_blocked', code=payload.get('code'))
                if type(payload.get('code')) is int:
                    raise PublicUnavailable('native_rejected', code=payload['code'])
                raise PublicUnavailable('native_feedback_result_unavailable')
            await asyncio.sleep(.25)
        raise PublicUnavailable('native_feedback_result_unavailable')

    async def dislike(self, target, check):
        if not BV.fullmatch(target):
            raise ValueError('invalid_feedback_target')
        card = """(() => {
            const target = TARGET;
            const wrapper = [...document.querySelectorAll('.feed2 .recommended-container_floor-aside .bili-feed-card')]
              .find(c => [...c.querySelectorAll('a')].some(a => new URL(a.href).pathname.split('/').includes(target)));
            return wrapper?.querySelector('.bili-video-card') || wrapper;
        })()""".replace('TARGET', json.dumps(target))
        point = await self.point(card)
        if not point:
            raise PublicUnavailable('native_feedback_not_on_page')
        await self.tab.call('Input.dispatchMouseEvent', type='mouseMoved', **point)
        await asyncio.sleep(.3)
        icon = f"({card})?.querySelector('.bili-video-card__info--no-interest')"
        point = await self.point(icon, scroll=False)
        if not point:
            raise PublicUnavailable('native_feedback_not_on_page')
        await self.tab.call('Input.dispatchMouseEvent', type='mouseMoved', **point)
        reason = """[...document.querySelectorAll('.bili-video-card__info--no-interest-panel--item')]
            .find(x => x.getClientRects().length && x.textContent.trim() === '内容不感兴趣')"""
        until = time.monotonic() + 2
        while not await self.point(reason, scroll=False):
            if time.monotonic() >= until:
                raise PublicUnavailable('native_feedback_not_on_page')
            await asyncio.sleep(.15)
        await self.capture_feedback()
        await check()
        await self.click(reason, scroll=False)
        await self.feedback('/x/web-interface/feedback/dislike')
        return True

    async def danmaku(self, target, playback, text, check):
        field = "document.querySelector('input.bpx-player-dm-input:not([disabled])')"
        await check()
        media = await self.media()
        position = seconds(media.get('time'))
        cid = positive_id(media.get('cid'))
        if (not media_matches(target, media) or not media.get('paused') or media.get('seeking') or media.get('ended')
                or (cid and cid != positive_id(playback['cid'])) or media.get('part') != playback.get('part')
                or position is None or abs(position - playback['position']) > 3):
            raise PublicUnavailable('native_danmaku_control_unavailable')
        await self.click(field)
        if not await self.eval(f"document.activeElement === ({field}) && !document.activeElement.value"):
            raise PublicUnavailable('native_danmaku_control_unavailable')
        await self.tab.call('Input.insertText', text=text)
        await self.capture_feedback()
        await check()
        await self.click("document.querySelector('.bpx-player-dm-btn-send')")
        return await self.feedback('/x/v2/dm/post')


MEDIA = """(() => {
    if (window.__ownedPlaybackEnd) return window.__ownedPlaybackEnd;
    const m = document.querySelector('#bilibili-player video, #bilibili-player bwp-video, video, bwp-video');
    const state = window.__INITIAL_STATE__ || {};
    const movie = state.videoData || {};
    const episode = state.epInfo || state.episode || {};
    const part = Number(new URL(location.href).searchParams.get('p')) || 1;
    const p = window.player;
    let cid = '';
    try { cid = String(p?.getCid?.() || movie.pages?.[part-1]?.cid || episode.cid || movie.cid || ''); } catch {}
    if (!m) return {ready:false, path:location.pathname};
    return {ready:true, path:location.pathname, time:Number(m.currentTime), duration:Number(m.duration),
            paused:!!m.paused, ended:!!m.ended, seeking:!!m.seeking,
            readyState:m.readyState, timeline:window.__ownedPlaybackMark?.(m),
            part, cid, episode:String(episode.ep_id || episode.epId || episode.id || ''),
            bvid:String(movie.bvid || state.bvid || '')};
})()"""


def media_matches(target, state):
    if not state or not state.get('ready'):
        return False
    at = item_id(state.get('path') or '')
    if BV.fullmatch(target):
        return at == target and state.get('bvid') in ('', target)
    ep = positive_id(state.get('episode')) or (at[2:] if EP.fullmatch(at) else '')
    return bool(ep and (target == 'ep' + ep if EP.fullmatch(target) else at == target))


def seconds(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
