"""B 站公开资料与已绑定账号的互动。身份仅随对应的 API 请求发送。"""
from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import hashlib
import html
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp


API = 'https://api.bilibili.com'
MAX_RESPONSE = 2 * 1024 * 1024
CACHE_SECONDS = 600
MAX_CACHE_FILES = 200
_MIX_ORDER = (46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,
              27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,
              37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,
              22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52)
BV_RE = re.compile(r'^BV[0-9A-Za-z]{10}$')
HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'),
    'Referer': 'https://www.bilibili.com/',
    'Accept': 'application/json',
}
# 2026-11-04：B 站搜索对没有设备 cookie 的请求一律 412。
# 主人授权使用他自己的登录态（SESSDATA + buvid3），只存在这个文件里：
#   - 不进记忆、不进日志、不回显
#   - 缺失时安静退回「公开访问」，不报错
COOKIE_FILE = PATHS.astrbot_data / "bili" / "cookie.json"
COOKIE_SKIP = {'Domain', 'Path', 'Expires', 'SameSite', 'first_domain', 'gourl', 'ticket'}


def _cookie_header(data=None) -> str:
    if data is None:
        data = _cookie_data()
    pairs = ['%s=%s' % (k, v) for k, v in data.items()
             if isinstance(v, str) and v and k not in COOKIE_SKIP]
    return '; '.join(pairs)


def _cookie_data() -> dict:
    try:
        data = json.loads(COOKIE_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


BLOCKED_CODES = {-101, -111, -352, -412, -509, -799}


def wbi_key(images):
    keys = [Path(urlsplit(str(images.get(name, ''))).path).stem for name in ('img_url', 'sub_url')]
    if not all(re.fullmatch(r'[0-9a-f]{32}', key) for key in keys):
        raise PublicUnavailable('public_signing_keys_unavailable')
    material = ''.join(keys)
    return ''.join(material[i] for i in _MIX_ORDER)[:32]


def sign_wbi(params, key, timestamp):
    signed = {str(k): re.sub(r"[!'()*]", '', str(v)) for k, v in params.items()}
    signed['wts'] = str(timestamp)
    query = urlencode(sorted(signed.items()))
    signed['w_rid'] = hashlib.md5((query + key).encode('utf8')).hexdigest()
    return signed
_URL_RE = re.compile(r'https?://\S+', re.I)
_TAG_RE = re.compile(r'<[^>]*>')
_PROMO = re.compile(
    r'^(?:求?(?:关注|点赞|投币|收藏|转发|一键三连)|感谢(?:观看|支持)|'
    r'商务(?:合作|联系)|合作(?:联系|邮箱)|粉丝群|交流群|QQ[群号：:]|'
    r'微信[号：:]|未经(?:授权|许可)|禁止转载|视频仅供|素材来源|素材取自|'
    r'背景音乐|BGM[：:]|音乐[：:]|剪辑[：:]|摄影[：:]|出镜[：:])', re.I)


class PublicUnavailable(RuntimeError):
    """Safe short reason for unavailable public content, never a raw response."""
    def __init__(self, reason: str, status: int | None = None, code: int | None = None):
        self.reason, self.status, self.code = reason, status, code
        super().__init__(reason)


class PublicBlocked(PublicUnavailable):
    """Stop the round: login or platform protection is required."""


def blocked_field(field, error):
    return {'field': field, 'reason': error.reason, 'http_status': error.status, 'platform_code': error.code}


def _clean(value, limit=12000):
    return html.unescape(_TAG_RE.sub('', str(value or ''))).strip()[:limit]


def _substantive_description(text: str, title: str) -> bool:
    # A cheap minimum gate, not a semantic claim that the video was watched.
    # The decision model must still ground each statement in the returned text.
    meaningful = []
    for raw in text.splitlines():
        line = _URL_RE.sub('', raw).strip(' \t#|_-—')
        if not line or _PROMO.match(line):
            continue
        meaningful.append(line)
    body = ''.join(meaningful).replace(title, '')
    chars = ''.join(re.findall(r'[\w\u3400-\u9fff]', body))
    return len(chars) >= 40 and len(set(chars)) >= 12


def _field(status, source_url, **extra):
    return {'status': status, 'source_url': source_url, **extra}


class PublicClient:
    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self._session: aiohttp.ClientSession | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self._public_keys = None
        self._keys_at = 0.0

    async def close(self):
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _allowed(self, url, subtitle=False, image=False):
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme != 'https' or parsed.username or parsed.password or port not in (None, 443):
            return False
        host = (parsed.hostname or '').lower()
        if image:
            # 2026-11-08：只认 B 站官方的视频预览图（storyboard / videoshot）。
            return (host.endswith('.hdslb.com')
                    and parsed.path.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))
                    and ('/bfs/storyboard/' in parsed.path or '/videoshot' in parsed.path))
        if not subtitle:
            return host == 'api.bilibili.com' and parsed.path.startswith('/x/')
        allowed_host = host.endswith('.hdslb.com') or host.endswith('.bilibili.com')
        allowed_path = (parsed.path.lower().endswith('.json') or
                        '/bfs/ai_subtitle/' in parsed.path or '/bfs/subtitle/' in parsed.path)
        return allowed_host and allowed_path

    async def _get_json(self, url, *, params=None, subtitle=False, public_nav=False):
        if public_nav and url != API + '/x/web-interface/nav':
            raise PublicUnavailable('invalid_public_nav_request')
        if not self._allowed(url, subtitle):
            raise PublicUnavailable('public_url_not_allowed')
        if self._session is None or self._session.closed:
            head = dict(HEADERS)
            self._session = aiohttp.ClientSession(
                headers=head, cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(total=10), trust_env=False)
        if params:
            url += ('&' if '?' in url else '?') + urlencode(params)
        deadline = asyncio.get_running_loop().time() + 10
        try:
            for hop in range(3):
                if not self._allowed(url, subtitle):
                    raise PublicUnavailable('redirect_not_allowed')
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    raise asyncio.TimeoutError()
                headers = {}
                if not subtitle and urlsplit(url).hostname == 'api.bilibili.com':
                    cookie = _cookie_header()
                    if cookie:
                        headers['Cookie'] = cookie
                    if '/search/' in url:
                        headers['Referer'] = 'https://search.bilibili.com/'
                async with self._session.get(url, allow_redirects=False,
                                             headers=headers,
                                             timeout=aiohttp.ClientTimeout(total=left)) as response:
                    status = response.status
                    if status in (301, 302, 303, 307, 308):
                        if hop == 2:
                            raise PublicUnavailable('too_many_redirects', status=status)
                        url = urljoin(url, response.headers.get('Location', ''))
                        continue
                    if status in (401, 403, 412, 429):
                        raise PublicBlocked('public_access_blocked', status=status)
                    if status != 200:
                        raise PublicUnavailable('public_http_error', status=status)
                    if response.content_length is not None and response.content_length > MAX_RESPONSE:
                        raise PublicUnavailable('public_response_too_large')
                    media_type = response.headers.get('Content-Type', '').lower()
                    if any(part in media_type for part in ('video/', 'audio/', 'image/')):
                        raise PublicUnavailable('non_text_response')
                    parts, size = [], 0
                    async for chunk in response.content.iter_chunked(65536):
                        size += len(chunk)
                        if size > MAX_RESPONSE:
                            raise PublicUnavailable('public_response_too_large')
                        parts.append(chunk)
                    raw = b''.join(parts)
                    try:
                        data = json.loads(raw.decode('utf-8-sig'))
                    except (UnicodeError, ValueError):
                        probe = raw[:8192].decode('utf8', errors='ignore').lower()
                        if any(marker in probe for marker in ('captcha', '验证码', '安全验证', '验证中心')):
                            raise PublicBlocked('public_verification_required') from None
                        raise PublicUnavailable('invalid_public_json') from None
                    if not isinstance(data, dict):
                        raise PublicUnavailable('invalid_public_shape')
                    code = data.get('code')
                    payload = data.get('data') if isinstance(data.get('data'), dict) else {}
                    if data.get('v_voucher') or payload.get('v_voucher') or payload.get('gaia_res_type'):
                        raise PublicBlocked('public_verification_required', code=code)
                    # Anonymous nav returns code=-101 while publishing public
                    # WBI image keys. This exception applies only to this URL,
                    # never to a requested video, subtitle, or account endpoint.
                    if public_nav and code == -101 and payload.get('isLogin') is False and payload.get('wbi_img'):
                        return data
                    if code in BLOCKED_CODES:
                        raise PublicBlocked('public_login_required' if code == -101 else 'public_access_blocked', code=code)
                    return data
            raise PublicUnavailable('too_many_redirects')
        except (asyncio.TimeoutError, aiohttp.ServerTimeoutError):
            raise PublicUnavailable('public_timeout') from None
        except aiohttp.ClientError:
            raise PublicUnavailable('public_network_error') from None

    async def _api(self, path, params):
        data = await self._get_json(API + path, params=params)
        code = data.get('code')
        if code != 0:
            raise PublicUnavailable('public_api_unavailable', code=code if isinstance(code, int) else None)
        payload = data.get('data') or {}
        if not isinstance(payload, dict):
            raise PublicUnavailable('invalid_public_shape')
        return payload

    def _cache_path(self, key):
        return self.cache_dir / ('bili-' + hashlib.sha256(key.encode('utf8')).hexdigest() + '.json')

    def _load_cache(self, key):
        try:
            path = self._cache_path(key)
            if path.stat().st_size > MAX_RESPONSE:
                return None
            envelope = json.loads(path.read_text(encoding='utf8'))
            age = time.time() - float(envelope['saved_at'])
            if not 0 <= age < CACHE_SECONDS or envelope.get('key') != key:
                return None
            data = envelope['data']
            return data if isinstance(data, dict) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_cache(self, key, data):
        serialized = json.dumps({'saved_at': time.time(), 'key': key, 'data': data}, ensure_ascii=False)
        if len(serialized.encode('utf8')) > MAX_RESPONSE:
            return
        path = self._cache_path(key)
        temporary = path.with_suffix('.tmp')
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            temporary.write_text(serialized, encoding='utf8')
            temporary.replace(path)
            # Only this client's named cache entries may be pruned.
            entries = sorted(self.cache_dir.glob('bili-*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
            for i, entry in enumerate(entries):
                if i >= MAX_CACHE_FILES or time.time() - entry.stat().st_mtime >= CACHE_SECONDS:
                    entry.unlink(missing_ok=True)
        except OSError:
            # A failed cache must not turn a genuine read into a failed read.
            pass
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    async def _cached(self, key, operation):
        cached = await asyncio.to_thread(self._load_cache, key)
        if cached is not None:
            return {**cached, 'cache_hit': True}
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            try:
                cached = await asyncio.to_thread(self._load_cache, key)
                if cached is not None:
                    return {**cached, 'cache_hit': True}
                data = await operation()
                if not data.get('access_blocked'):
                    await asyncio.to_thread(self._save_cache, key, data)
                return {**data, 'cache_hit': False}
            finally:
                # Bound failed-query locks too, not just successful cache keys.
                if len(self._locks) > MAX_CACHE_FILES:
                    self._locks = {k: v for k, v in self._locks.items() if v.locked()}

    async def hot(self, page=1, limit=10):
        page, limit = max(1, min(int(page), 50)), max(1, min(int(limit), 20))
        async def fetch():
            source = API + '/x/web-interface/popular?' + urlencode({'pn': page, 'ps': limit})
            data = await self._api('/x/web-interface/popular', {'pn': page, 'ps': limit})
            items = [self._candidate(item) for item in (data.get('list') or [])[:limit] if item.get('bvid')]
            return {'status': 'ok', 'page': page, 'items': items, 'source_url': source,
                    'has_more': not bool(data.get('no_more')) and bool(items)}
        return await self._cached(f'hot:{page}:{limit}', fetch)

    async def search(self, keyword, page=1, limit=10):
        keyword = str(keyword or '').strip()
        if not keyword or len(keyword) > 80:
            raise PublicUnavailable('invalid_search_keyword')
        page, limit = max(1, min(int(page), 50)), max(1, min(int(limit), 20))
        async def fetch():
            params = {'search_type': 'video', 'keyword': keyword, 'page': page}
            signed = await self._sign_search(params)
            data = await self._api('/x/web-interface/wbi/search/type', signed)
            if not isinstance(data.get('result'), list):
                raise PublicUnavailable('public_search_shape_unavailable')
            items = [self._candidate(item) for item in (data.get('result') or [])[:limit] if item.get('bvid')]
            return {'status': 'ok', 'query': keyword, 'page': page, 'items': items,
                    'source_url': API + '/x/web-interface/wbi/search/type?' + urlencode(params),
                    'has_more': page < int(data.get('numPages') or page) and bool(items)}
        return await self._cached(f'search-wbi:{keyword}:{page}:{limit}', fetch)

    async def _sign_search(self, params):
        if self._public_keys is None or time.monotonic() - self._keys_at > 3600:
            nav = await self._get_json(API + '/x/web-interface/nav', public_nav=True)
            public = nav.get('data') or {}
            # 2026-11-04：原来这里硬要求 isLogin is False（纯匿名）。
            # 主人授权带上登录态后 nav 会返回 isLogin=True，签名键照样拿得到——
            # 只要 wbi_img 在，就能签名，跟登不登录无关。
            images = public.get('wbi_img') or {}
            self._public_keys = wbi_key(images)
            self._keys_at = time.monotonic()
        return sign_wbi(params, self._public_keys, int(time.time()))

    @staticmethod
    def _candidate(item):
        bvid = str(item.get('bvid') or '')
        owner = item.get('owner') or {}
        return {'bvid': bvid, 'title': _clean(item.get('title'), 300),
                'up': _clean(owner.get('name') or item.get('author'), 80),
                'url': f'https://www.bilibili.com/video/{bvid}',
                'content_status': 'not_read',
                'duration': str(item.get('duration') or '')[:30]}

    async def read(self, bvid):
        bvid = str(bvid or '').strip()
        if not BV_RE.fullmatch(bvid):
            raise PublicUnavailable('invalid_bvid')
        return await self._cached('read:' + bvid, lambda: self._read(bvid))

    async def _read(self, bvid):
        video_url = f'https://www.bilibili.com/video/{bvid}'
        # 2026-11-04：老的 /x/web-interface/view 现在一律 412（带不带 cookie 都一样），
        # 必须走 wbi 签名版 /x/web-interface/wbi/view。签名参数跟搜索是同一套。
        signed = await self._sign_search({'bvid': bvid})
        data = await self._api('/x/web-interface/wbi/view', signed)
        title = _clean(data.get('title'), 300)
        description = _clean(data.get('desc'), 12000)
        substantive = _substantive_description(description, title)
        result = {'status': 'ok', 'bvid': bvid, 'title': title, 'url': video_url, 'cid': None,
                  'description': _field('ok' if description else 'missing', video_url,
                                        text=description, substantive=substantive),
                  'subtitles': _field('missing', video_url, text=''),
                  'comments': _field('missing', video_url + '#reply', items=[]),
                  'evidence': []}
        if description:
            result['evidence'].append({'id': 'description', 'kind': 'description', 'text': description,
                                       'source_url': video_url, 'substantive': substantive})
        aid, cid = data.get('aid'), data.get('cid')
        if not cid and data.get('pages'):
            cid = data['pages'][0].get('cid')
        if aid and cid:
            result['aid'] = aid
            result['cid'] = cid
            result['owner_mid'] = (data.get('owner') or {}).get('mid')
            try:
                result['subtitles'] = await self._subtitles(bvid, aid, cid, video_url)
            except PublicBlocked as error:
                result['access_blocked'] = blocked_field('subtitles', error)
                result['subtitles'] = _field('blocked', video_url, text='', reason=error.reason)
                result['comments'] = _field('skipped_after_block', video_url + '#reply', items=[])
        if aid and not result.get('access_blocked'):
            try:
                result['comments'] = await self._comments(aid, video_url)
            except PublicBlocked as error:
                result['access_blocked'] = blocked_field('comments', error)
                result['comments'] = _field('blocked', video_url + '#reply', items=[], reason=error.reason)
        subtitle = result['subtitles']
        if subtitle['status'] == 'ok' and subtitle.get('text'):
            result['evidence'].append({'id': 'subtitle', 'kind': 'subtitle', 'text': subtitle['text'],
                                       'source_url': subtitle['source_url']})
        for index, item in enumerate(result['comments']['items']):
            if item.get('self'):
                continue
            result['evidence'].append({'id': f'comment:{index}', 'kind': 'comment', 'text': item['text'],
                                       'source_url': video_url + '#reply'})
        result['readable'] = substantive or (subtitle['status'] == 'ok' and bool(subtitle.get('text')))
        # Comments and fetch metadata do not change the identity of video content.
        canonical = json.dumps({'description': description, 'subtitle': subtitle.get('text', '')},
                               ensure_ascii=False, sort_keys=True)
        result['content_hash'] = hashlib.sha256(canonical.encode('utf8')).hexdigest()
        return result

    async def _subtitles(self, bvid, aid, cid, video_url):
        try:
            data = await self._api('/x/player/v2', {'bvid': bvid, 'aid': aid, 'cid': cid})
            subtitles = data.get('subtitle') or {}
            tracks = subtitles.get('subtitles') or []
            if not tracks:
                return _field('needs_login' if subtitles.get('need_login_subtitle') else 'missing',
                              video_url, text='')
            # First Chinese public track if present; do not request all tracks.
            track = next((t for t in tracks if str(t.get('lan', '')).startswith(('zh', 'ai-zh'))), tracks[0])
            asset = str(track.get('subtitle_url') or '')
            if asset.startswith('//'):
                asset = 'https:' + asset
            if not asset:
                return _field('missing', video_url, text='')
            content = await self._get_json(asset, subtitle=True)
            rows = content.get('body') or []
            lines = []
            for row in rows:
                text = _clean(row.get('content'), 500)
                if text:
                    lines.append(text)
            text = '\n'.join(lines)[:24000]
            return _field('ok' if text else 'missing', video_url,
                          text=text, language=str(track.get('lan') or '')[:20],
                          partial=True, scope='first_part_public_subtitle_up_to_24000_chars')
        except PublicBlocked as error:
            if error.reason == 'public_login_required':
                return _field('needs_login', video_url, text='', reason=error.reason)
            raise
        except PublicUnavailable as error:
            return _field('unavailable', video_url, text='', reason=error.reason)

    def _parse_reply_items(self, replies_raw, *, limit=20):
        self_uid = str(_cookie_data().get('DedeUserID') or '').strip()
        items = []
        for row in (replies_raw or [])[:limit]:
            if not isinstance(row, dict):
                continue
            text = _clean((row.get('content') or {}).get('message'), 1000)
            if not text:
                continue
            rpid = str(row.get('rpid') or '')
            member = row.get('member') or {}
            mid = str(member.get('mid') or '').strip()
            uname = _clean(member.get('uname'), 60)
            ctime = int(row.get('ctime') or 0) if str(row.get('ctime') or '').isdigit() else 0
            rcount = int(row.get('rcount') or 0) if str(row.get('rcount') or '').isdigit() else 0
            is_self = bool(self_uid and mid == self_uid)
            sub_replies = []
            for sr in (row.get('replies') or [])[:5]:
                if not isinstance(sr, dict):
                    continue
                stext = _clean((sr.get('content') or {}).get('message'), 400)
                if not stext:
                    continue
                smem = sr.get('member') or {}
                smid = str(smem.get('mid') or '').strip()
                suname = _clean(smem.get('uname'), 60)
                sctime = int(sr.get('ctime') or 0) if str(sr.get('ctime') or '').isdigit() else 0
                sub_replies.append({
                    'id': str(sr.get('rpid') or ''),
                    'uname': suname,
                    'mid': smid,
                    'ctime': sctime,
                    'self': bool(self_uid and smid == self_uid),
                    'text': stext,
                })
            items.append({
                'id': rpid,
                'uname': uname,
                'mid': mid,
                'ctime': ctime,
                'text': text,
                'self': is_self,
                'reply_count': rcount,
                'replied_by_self': any(s['self'] for s in sub_replies),
                'sub_replies': sub_replies,
            })
        return items

    async def _comments(self, aid, video_url):
        try:
            # 2026-11-09：看评论不设上限（接口一页最多 20 条），记忆另有条数上限。
            data = await self._api('/x/v2/reply', {'type': 1, 'oid': aid, 'sort': 2, 'pn': 1, 'ps': 20})
            items = self._parse_reply_items(data.get('replies'), limit=20)
            # An empty public response does not prove that the video has no comments.
            return _field('ok' if items else 'empty_public_response', video_url + '#reply', items=items,
                          interpretation='viewer_opinions_only')
        except PublicBlocked as error:
            if error.reason == 'public_login_required':
                return _field('needs_login', video_url + '#reply', items=[], reason=error.reason,
                              interpretation='viewer_opinions_only')
            raise
        except PublicUnavailable as error:
            return _field('unavailable', video_url + '#reply', items=[], reason=error.reason)

    async def comments_for(self, bvid: str, limit: int = 10):
        """实时拉取视频信息与评论区（包含楼中楼追评和作者标识）。"""
        ps = max(1, min(20, int(limit or 10)))
        video_url = f'https://www.bilibili.com/video/{bvid}'
        signed = await self._sign_search({'bvid': bvid})
        view = await self._api('/x/web-interface/wbi/view', signed)
        aid = view.get('aid')
        title = _clean(view.get('title'), 300)
        if not aid:
            return {'status': 'missing', 'bvid': bvid, 'aid': None, 'title': title, 'items': [], 'url': video_url + '#reply'}
        data = await self._api('/x/v2/reply', {'type': 1, 'oid': aid, 'sort': 2, 'pn': 1, 'ps': ps})
        items = self._parse_reply_items(data.get('replies'), limit=ps)
        return {
            'status': 'ok' if items else 'empty',
            'bvid': bvid,
            'aid': aid,
            'title': title,
            'items': items,
            'url': video_url + '#reply',
        }

    async def inspect_reply_target(self, aid, rpid, doc=None):
        """只读核对目标评论是不是自己发的，或是否已经回复过。"""
        target = str(rpid or '').strip()
        if not target.isdigit():
            return ''
        self_uid = str(_cookie_data().get('DedeUserID') or '').strip()
        if not self_uid:
            return ''
        if isinstance(doc, dict):
            for c in (doc.get('comments') or {}).get('items') or []:
                if str(c.get('id') or '') == target:
                    if c.get('self') or str(c.get('mid') or '').strip() == self_uid:
                        return 'self_comment'
                    if c.get('replied_by_self'):
                        return 'already_replied'
        try:
            data = await self._api('/x/v2/reply/reply', {'type': 1, 'oid': int(aid), 'root': int(target), 'pn': 1, 'ps': 20})
        except (PublicUnavailable, PublicBlocked):
            return ''
        root_obj = data.get('root') or {}
        if isinstance(root_obj, dict):
            root_mid = str((root_obj.get('member') or {}).get('mid') or '').strip()
            if root_mid == self_uid:
                return 'self_comment'
        for sr in (data.get('replies') or []):
            smid = str((sr.get('member') or {}).get('mid') or '').strip()
            if smid == self_uid:
                return 'already_replied'
        return ''

    async def resolve_bvid(self, url: str):
        """把 b23.tv / bilibili 的视频链接跟跳转，取出 BV 号（2026-11-09 加）。

        只跟 Location，不下载页面；最多三跳；拿不到就返回 None，
        让调用方退回搜索，不把「没解析出来」变成一次失败。
        """
        if not str(url or '').startswith(('http://', 'https://')):
            return None
        current = url
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                for _ in range(3):
                    async with session.get(current, allow_redirects=False, timeout=6) as resp:
                        location = str(resp.headers.get('Location') or '')
                        if not location:
                            break
                        found = re.search(r'BV[0-9A-Za-z]{10}', location)
                        if found:
                            return found.group(0)
                        current = urljoin(current, location)
        except Exception:
            return None
        return None

    # ------------------------------------------------------------------
    # 2026-11-08：没字幕的时候，去看画面。
    # B 站每个视频都带一张 storyboard 缩略图（x_len × y_len 的网格，
    # 每格 x_size × y_size），按时间顺序排。这里取那张图、裁成几帧。
    # 只认 /bfs/storyboard/ 这一个来源，别的一律不下载。
    # ------------------------------------------------------------------
    async def _get_bytes(self, url, limit):
        if not self._allowed(url, image=True):
            raise PublicUnavailable('public_url_not_allowed')
        if self._session is None or self._session.closed:
            head = dict(HEADERS)
            self._session = aiohttp.ClientSession(
                headers=head, cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(total=15), trust_env=False)
        try:
            async with self._session.get(url, allow_redirects=False,
                                         headers={'Accept': 'image/*'},
                                         timeout=aiohttp.ClientTimeout(total=15)) as response:
                if response.status in (401, 403, 412, 429):
                    raise PublicBlocked('public_access_blocked', status=response.status)
                if response.status != 200:
                    raise PublicUnavailable('public_http_error', status=response.status)
                if response.content_length is not None and response.content_length > limit:
                    raise PublicUnavailable('image_too_large')
                chunks, size = [], 0
                async for chunk in response.content.iter_chunked(65536):
                    size += len(chunk)
                    if size > limit:
                        raise PublicUnavailable('image_too_large')
                    chunks.append(chunk)
                return b''.join(chunks)
        except asyncio.TimeoutError:
            raise PublicUnavailable('public_timeout') from None
        except aiohttp.ClientError:
            raise PublicUnavailable('public_network_error') from None

    # ------------------------------------------------------------------
    # 2026-11-08：主人给了评论权限。评论是拿他的号说话，比读重一档，
    # 所以这里是「能不能发」的最底层：没有 bili_jct 就一步不动。
    # ------------------------------------------------------------------
    def _writing_account(self):
        # Reuse the local identity binding of direct messages. No network probe.
        from .owner_contact import load_binding, _local_account
        binding = load_binding(self.cache_dir.parent)
        cookies = _cookie_data()
        if not binding:
            return None, 'binding_missing'
        reason = _local_account(binding, cookies)
        if not reason and not all(isinstance(cookies.get(k), str) and cookies[k].strip()
                                  for k in ('SESSDATA','bili_jct')):
            reason = 'credential_missing'
        return (None, reason) if reason else (cookies, '')

    def can_comment(self):
        return self._writing_account()[0] is not None

    async def _post_form(self, path, data, *, cookie):
        url = API + path
        if not self._allowed(url):
            raise PublicUnavailable('public_url_not_allowed')
        if self._session is None or self._session.closed:
            head = dict(HEADERS)
            self._session = aiohttp.ClientSession(
                headers=head, cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(total=15), trust_env=False)
        try:
            async with self._session.post(url, data=data,
                                          headers={'Referer': 'https://www.bilibili.com/', 'Cookie': cookie},
                                          allow_redirects=False,
                                          timeout=aiohttp.ClientTimeout(total=15)) as response:
                if response.status in (401, 403, 412, 429):
                    raise PublicBlocked('public_access_blocked', status=response.status)
                if response.status != 200:
                    raise PublicUnavailable('public_http_error', status=response.status)
                raw = await response.read()
                if len(raw) > 65536:
                    raise PublicUnavailable('public_response_too_large')
                try:
                    return json.loads(raw.decode('utf-8'))
                except ValueError:
                    raise PublicUnavailable('invalid_public_shape') from None
        except asyncio.TimeoutError:
            raise PublicUnavailable('public_timeout') from None
        except aiohttp.ClientError:
            raise PublicUnavailable('public_network_error') from None

    async def _write(self, path, form):
        """Use one local account snapshot per write, including the request header."""
        cookies, reason = self._writing_account()
        if not cookies:
            return {'status':'credential_missing', 'reason': reason}
        data = dict(form, csrf=cookies['bili_jct'])
        try:
            payload = await self._post_form(path, data, cookie=_cookie_header(cookies))
        except PublicBlocked as exc:
            if exc.status in (401,403,412,429):
                return {'status':'rejected','reason':'platform_blocked','code':exc.status}
            raise
        except PublicUnavailable as error:
            return {'status': 'failed', 'reason': str(error)}
        if not isinstance(payload,dict) or type(payload.get('code')) is not int:
            return {'status':'failed','reason':'missing_result_code'}
        code = payload['code']
        if code != 0:
            return {'status': 'rejected', 'code': code,
                    'reason':'platform_blocked' if code in BLOCKED_CODES else 'rejected'}
        if path != '/x/v2/reply/add':
            return {'status': 'ok', 'rpid': ''}
        result = payload.get('data')
        if not isinstance(result,dict):
            return {'status':'failed','reason':'missing_comment_id'}
        reply = result.get('reply')
        ids = set()
        for row in (result,reply):
            if not isinstance(row,dict):
                continue
            for field in ('rpid_str','rpid'):
                value = row.get(field)
                if value in (None, ''):
                    continue
                if type(value) not in (str,int) or not re.fullmatch(r'[1-9][0-9]{0,24}', str(value)):
                    return {'status':'failed','reason':'invalid_comment_id'}
                ids.add(str(value))
        if len(ids)!=1:
            return {'status':'failed','reason':'unconfirmed_comment_id'}
        return {'status':'ok', 'rpid':ids.pop()}

    async def comment(self, aid, text, root=None):
        """发一条评论；root 有值就是在回复那条评论。"""
        form = {'oid': int(aid), 'type': 1, 'message': text, 'plat': 1}
        if root:
            form['root'] = str(root)
            form['parent'] = str(root)
        return await self._write('/x/v2/reply/add', form)

    async def like(self, aid):
        return await self._write('/x/web-interface/archive/like', {'aid': int(aid), 'like': 1})

    async def coin(self, aid, multiply=1):
        return await self._write('/x/web-interface/coin/add',
                                 {'aid': int(aid), 'multiply': max(1, min(2, int(multiply))), 'select_like': 0})

    async def toview(self, aid):
        return await self._write('/x/v2/history/toview/add', {'aid': int(aid)})

    async def follow(self, mid):
        return await self._write('/x/relation/modify', {'fid': int(mid), 'act': 1, 're_src': 11})

    async def frames_for(self, bvid, want=4):
        """只看画面的轻路径：拿 cid 就够了，不拉字幕、不拉评论。

        完整 read() 会顺带取 2 万多字字幕和十条评论，聊天里临时看一眼用不着，
        串起来要七十多秒，她会以为断线了。
        """
        if not BV_RE.fullmatch(str(bvid or '')):
            return {'status': 'missing', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'invalid_bvid'}
        try:
            payload = await self._get_json(API + '/x/player/pagelist', params={'bvid': bvid})
        except PublicBlocked:
            raise
        except PublicUnavailable:
            return {'status': 'unavailable', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'pagelist_unavailable'}
        pages = payload.get('data') or []
        cid = None
        if isinstance(pages, list) and pages and isinstance(pages[0], dict):
            cid = pages[0].get('cid')
        if not cid:
            return {'status': 'missing', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'no_cid'}
        return await self.frames(bvid, cid, want)

    async def frames(self, bvid, cid, want=4):
        """取视频预览帧（B 站自带的 videoshot 网格图），裁成单张图。

        返回 {'status', 'frames': [路径], 'times': [秒], 'grid': (x, y), 'note'}。
        status: ok / missing（这视频没有预览图）/ unavailable（拿不到）
        只写缓存目录下的 frames/，最多留 24 张，旧的自动删。
        """
        if not cid:
            return {'status': 'missing', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'no_cid'}
        try:
            shot = await self._api('/x/player/videoshot', {'bvid': bvid, 'cid': cid, 'index': 1})
        except PublicBlocked:
            raise
        except PublicUnavailable:
            return {'status': 'unavailable', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'videoshot_unavailable'}
        images = shot.get('image') or []
        if isinstance(images, str):
            images = [images]
        images = [('https:' + u if str(u).startswith('//') else str(u)) for u in images if u]
        try:
            x_len = int(shot.get('img_x_len') or 0)
            y_len = int(shot.get('img_y_len') or 0)
            x_size = int(shot.get('img_x_size') or 0)
            y_size = int(shot.get('img_y_size') or 0)
        except (TypeError, ValueError):
            x_len = y_len = x_size = y_size = 0
        times = shot.get('index') or []
        if not isinstance(times, list):
            times = []
        per = x_len * y_len
        if not images or min(x_len, y_len, x_size, y_size) <= 0:
            return {'status': 'missing', 'frames': [], 'times': [], 'grid': (0, 0), 'note': 'no_videoshot'}
        total = per * len(images)
        if times:
            total = min(total, len(times))
        if total <= 0 or x_size * y_size > 4 * 1000 * 1000:
            return {'status': 'missing', 'frames': [], 'times': [], 'grid': (x_len, y_len), 'note': 'implausible_grid'}
        # 按时间均匀取样（want 张），偏移 +1 避开片头黑屏/LOGO
        span = max(1, total - 1)
        picks = []
        for i in range(max(1, want)):
            pick = 1 + int(round(i * (span - 1) / max(1, want - 1))) if want > 1 else 1
            picks.append(min(total - 1, max(0, pick)))
        try:
            from io import BytesIO
            from PIL import Image
            folder = self.cache_dir / 'frames'
            folder.mkdir(parents=True, exist_ok=True)
            sheets, paths, seconds = {}, [], []
            for order, pick in enumerate(picks):
                sheet_index = pick // per
                tile_index = pick % per
                if sheet_index not in sheets:
                    try:
                        sheets[sheet_index] = await self._get_bytes(images[sheet_index], 6 * 1024 * 1024)
                    except PublicBlocked:
                        raise
                    except PublicUnavailable:
                        continue
                with Image.open(BytesIO(sheets[sheet_index])) as sheet:
                    sheet = sheet.convert('RGB')
                    col, row = tile_index % x_len, tile_index // x_len
                    tile = sheet.crop((col * x_size, row * y_size, (col + 1) * x_size, (row + 1) * y_size))
                    if tile.width < 480:
                        ratio = 480 / max(1, tile.width)
                        tile = tile.resize((480, max(1, int(tile.height * ratio))))
                    path = folder / f'{bvid}-{order}.jpg'
                    tile.save(path, 'JPEG', quality=82)
                    paths.append(str(path))
                    if pick < len(times):
                        try:
                            seconds.append(int(times[pick]))
                        except (TypeError, ValueError):
                            seconds.append(None)
                    else:
                        seconds.append(None)
            for old in sorted(folder.glob('*.jpg'), key=lambda p: p.stat().st_mtime, reverse=True)[24:]:
                try:
                    old.unlink()
                except OSError:
                    pass
            if not paths:
                return {'status': 'unavailable', 'frames': [], 'times': [], 'grid': (x_len, y_len), 'note': 'no_frame_downloaded'}
            return {'status': 'ok', 'frames': paths, 'times': seconds, 'grid': (x_len, y_len), 'note': ''}
        except PublicBlocked:
            raise
        except ImportError:
            return {'status': 'unavailable', 'frames': [], 'times': [], 'grid': (x_len, y_len), 'note': 'pillow_missing'}
        except Exception:
            return {'status': 'unavailable', 'frames': [], 'times': [], 'grid': (x_len, y_len), 'note': 'image_decode_failed'}


