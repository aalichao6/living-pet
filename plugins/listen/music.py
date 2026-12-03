"""听歌：识别正在放什么，并找出当前唱到哪句。

设计约束（跟 listen 其它部分一致）：
- 只读音乐配置，不写记忆、不进会话存储；
- 网络失败一律静默降级（返回 None），不打扰她、不编歌名；
- 同一首歌短时间不重复花钱（缓存）；
- token 只从本机配置读，绝不写进日志。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "listen", "music_config.json")
CONFIG = os.path.abspath(CONFIG)
AUDD = "https://api.audd.io/"
LRCLIB = "https://lrclib.net/api/get"

_CACHE = {}          # key -> (ts, result)
_CACHE_TTL = 600     # 10 分钟内同一首歌不重复识
_MAX_AUDIO = 14 * 1024 * 1024


def load_config():
    """读 music_config.json；读不到或没 token 就返回 None。"""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
        if not str(cfg.get("api_token") or "").strip():
            return None
        return cfg
    except Exception:
        return None


def _post_audio(token, audio_path, timeout=25):
    """把音频文件按 multipart 传给 AudD。返回解析后的 dict。"""
    size = os.path.getsize(audio_path)
    if size > _MAX_AUDIO:
        raise ValueError("audio too large")
    boundary = "----listen" + uuid.uuid4().hex
    with open(audio_path, "rb") as f:
        audio = f.read()
    parts = []
    for name, value in (("api_token", token), ("return", "apple_music,spotify")):
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode("utf-8"))
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode("utf-8"))
    parts.append(audio)
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        AUDD, data=body, method="POST",
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                 "User-Agent": "xiaojingjing-listen/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _get_lyrics(artist, title, timeout=15):
    """LRCLIB 免费歌词库。有 syncedLyrics 就带时间轴。"""
    query = urllib.parse.urlencode({"artist_name": artist, "track_name": title})
    req = urllib.request.Request(LRCLIB + "?" + query,
                                 headers={"User-Agent": "xiaojingjing-listen/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _parse_lrc(synced):
    """LRC → [(秒, 文本)]，解析不了的跳过。"""
    out = []
    for line in (synced or "").splitlines():
        line = line.strip()
        if not line.startswith("["):
            continue
        try:
            head, text = line[1:].split("]", 1)
            mm, ss = head.split(":")[:2]
            out.append((int(mm) * 60 + float(ss), text.strip()))
        except Exception:
            continue
    return out


def _to_seconds(value):
    """AudD 的 timecode 是 "MM:SS" 或 "HH:MM:SS" 字符串，不是纯数字。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    parts = str(value).strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except Exception:
        return None
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return None


def current_line(synced, seconds):
    """按播放位置找当前那句（以及下一句）。"""
    rows = _parse_lrc(synced)
    if not rows:
        return None
    t = _to_seconds(seconds)
    if t is None:
        return None
    now = None
    for at, text in rows:
        if at <= t and text:
            now = text
        elif at > t:
            break
    return now


def _err_name(error):
    """把异常压成一个短标签，进日志用。不带 token、不带堆栈。"""
    if isinstance(error, urllib.error.HTTPError):
        return "http_%s" % error.code
    if isinstance(error, urllib.error.URLError):
        return "urlerror"
    return type(error).__name__.lower()


def _name_candidates(result):
    """AudD 常把中文歌名转成拼音（"Chi Li Shiang"），歌词库搜不到。

    优先用 Spotify / Apple Music 里的原名（通常是中文），最后才用 AudD 自己那两栏。
    """
    out = []
    spotify = result.get("spotify") or {}
    if spotify.get("name"):
        artists = spotify.get("artists") or [{}]
        out.append(((artists[0].get("name") or ""), spotify["name"]))
    apple = result.get("apple_music") or {}
    if apple.get("name"):
        out.append(((apple.get("artistName") or ""), apple["name"]))
    out.append(((result.get("artist") or ""), (result.get("title") or "")))
    seen, uniq = set(), []
    for artist, title in out:
        artist, title = (artist or "").strip(), (title or "").strip()
        if artist and title and (artist, title) not in seen:
            seen.add((artist, title))
            uniq.append((artist, title))
    return uniq


def identify_sync(audio_path, timeout=25):
    """同步识曲 + 查歌词。

    永远返回 dict —— 失败也要说得出为什么，别静默：
      {"ok": True,  "matched": False}                     处理了、没匹配到
      {"ok": False, "error": "timeout"/"http_500"/...}    没处理成
      {"ok": True,  "matched": True, title, artist, ...}  认出来了
    """
    cfg = load_config()
    if cfg is None:
        return {"ok": False, "error": "no_config"}
    token = str(cfg["api_token"]).strip()

    key = None
    try:
        key = (os.path.basename(audio_path), os.path.getmtime(audio_path))
    except Exception:
        pass

    if key and key in _CACHE:
        ts, cached = _CACHE[key]
        if time.time() - ts < _CACHE_TTL:
            return cached

    try:
        data = _post_audio(token, audio_path, timeout)
    except Exception as error:
        return {"ok": False, "error": _err_name(error)}
    if str(data.get("status")) != "success":
        return {"ok": False, "error": "status_" + str(data.get("status"))[:24]}

    result = data.get("result")
    if not result:
        info = {"ok": True, "matched": False}     # 处理了、但没匹配到
        if key:
            _CACHE[key] = (time.time(), info)
        return info

    title = (result.get("title") or "").strip()
    artist = (result.get("artist") or "").strip()
    info = {"ok": True, "matched": True, "title": title, "artist": artist,
            "album": (result.get("album") or "").strip(),
            "timecode": result.get("timecode"), "lyric": None, "line": None}

    for cand_artist, cand_title in _name_candidates(result):
        try:
            lyr = _get_lyrics(cand_artist, cand_title)
        except Exception:
            continue
        synced = lyr.get("syncedLyrics") or ""
        plain = lyr.get("plainLyrics") or ""
        if not synced and not plain:
            continue
        info["lyric"] = plain[:1200] or None
        info["line"] = current_line(synced, info.get("timecode"))
        if cand_title != title:
            info["title_local"] = cand_title      # 歌词用的是哪个名字，留个痕
        break

    if key:
        _CACHE[key] = (time.time(), info)
    return info
