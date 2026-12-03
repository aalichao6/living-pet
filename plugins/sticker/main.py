"""sticker：让她能发表情包，并且「看得见」自己发了什么。

关键：发图之后，工具会把她发的那张图的描述作为返回值带回去，
这样这张图就进了她的上下文——她就能在下一句话里说出「刚那张写着抱抱」。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import json
import os
import random
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins.own_time.flow import mark_reply

DIR = str(PATHS.astrbot_data / "stickers")
INDEX = os.path.join(DIR, "index.json")
CATALOG = os.path.join(DIR, "catalog.json")
OWNER = IDS.owner_qq
ALLOWED_USERS = set(IDS.trusted_private_users)   # 可以对他们发表情包


def _load(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


MAX_MOODS = 24          # 分类总数上限，防她自己开一堆
MAX_KEY_LEN = 12


def _clean_key(value: str) -> str:
    """分类名：只留中英文数字和下划线，长度 1–12；其余一律拒。"""
    key = str(value or "").strip().lower()
    key = "".join(ch for ch in key if ch.isalnum() or ch == "_")
    return key[:MAX_KEY_LEN]


def _ensure_key(index: dict, key: str):
    """分类不存在就建。返回 (key, 是否新建) ，不合规抛 ValueError。"""
    if not key:
        raise ValueError("分类名要有一两个中文字或英文，比如「吃醋」「excited」")
    if key in index:
        return key, False
    if len(index) >= MAX_MOODS:
        raise ValueError(f"分类已经 {len(index)} 个了，太多了；先合并几个再新建")
    index[key] = []
    return key, True


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    @staticmethod
    def _owner(event: AstrMessageEvent) -> bool:
        try:
            return str(event.get_sender_id()) == OWNER and event.is_private_chat()
        except Exception:
            return False

    @llm_tool(name="list_stickers")
    async def list_stickers(self, event: AstrMessageEvent, mood: str = "") -> str:
        """看看自己有哪些表情包、每张画的是什么、写着什么字。想发之前先看一眼。

        Args:
            mood(string): 只看一类（分类名看她自己建的那些：happy/cute/sad/…，也可以是她新建的；留空看全部）
        """
        index, catalog = _load(INDEX), _load(CATALOG)
        if not index:
            return "表情包库是空的。"
        key = (mood or "").strip().lower()
        groups = {key: index.get(key, [])} if key in index else index
        lines = []
        for m, files in groups.items():
            if not files:
                continue
            lines.append(f"[{m}]")
            for fn in files:
                desc = catalog.get(fn, "")
                lines.append(f"  - {fn}" + (f"：{desc}" if desc else ""))
        return "\n".join(lines) if lines else "这个情绪下没有图。"

    @llm_tool(name="send_sticker")
    async def send_sticker(
        self, event: AstrMessageEvent, name: str = "", mood: str = ""
    ) -> str:
        """发一张自己挑好的表情包。桥接确认后返回图的内容，也算这轮已回复，可以只发图。

        Args:
            name(string): 要发的文件名，必须给（先用 list_stickers 看，按语境挑好再传文件名）
            mood(string): 只作为提示，不会替你随机发；没给 name 时只会列出来让你挑
        """
        index, catalog = _load(INDEX), _load(CATALOG)
        fn = ""
        want = (name or "").strip()
        if want:
            all_files = {f for files in index.values() for f in files}
            if want in all_files:
                fn = want
            else:
                hits = [f for f in all_files if want and want in f]
                if len(hits) == 1:
                    fn = hits[0]
                elif len(hits) > 1:
                    return "有几张都能对上：" + "、".join(hits[:5]) + "。你说具体点。"
        if not fn:
            key = (mood or "").strip().lower()
            if key in index:
                files = index.get(key) or []
                head = [f"- {f}：{catalog.get(f, '')}" for f in files[:10]]
                return (
                    "只给类别我不会随便发。从这些里挑一张，再把文件名传给我：\n"
                    + "\n".join(head)
                )
            return "要给文件名我才知道发哪张，先用 list_stickers 看看。"
        try:
            self_id = str(event.get_sender_id())
        except Exception:
            self_id = ""
        if event.is_private_chat() and self_id not in ALLOWED_USERS:
            return "表情包只给主人和他说过的那位。"

        path = os.path.join(DIR, fn)
        if not os.path.isfile(path):
            return "这张表情包找不到了。"
        desc = catalog.get(fn, "")

        try:
            if event.is_private_chat():
                result = await event.bot.call_action(
                    "send_private_msg",
                    user_id=int(event.get_sender_id()),
                    message=[{"type": "image", "data": {"file": path.replace("\\", "/")}}],
                )
            else:
                gid = None
                try:
                    gid = event.get_group_id()
                except Exception:
                    gid = None
                if gid:
                    result = await event.bot.call_action(
                        "send_group_msg",
                        group_id=int(gid),
                        message=[{"type": "image", "data": {"file": path.replace("\\", "/")}}],
                    )
                else:
                    return "这张发不出去（找不到会话）。"
            mark_reply(event, result)
        except Exception as e:
            return f"发表情包失败：{e}"

        if desc:
            return f"发出去了。这张图的内容是：{desc}（你自己心里记着，别每次都说出来）"
        return "发出去了。这张图的具体画面你也没看清，下次尽量挑认识的。"

    @llm_tool(name="view_sticker")
    async def view_sticker(self, event: AstrMessageEvent, name: str) -> str:
        """查一张表情包具体是什么样（按文件名或情绪名）。

        Args:
            name(string): 文件名（如 cute_01_抱抱.png）或者情绪名（如 cute）
        """
        index, catalog = _load(INDEX), _load(CATALOG)
        key = (name or "").strip()
        if key in catalog:
            return f"{key}：{catalog[key]}"
        if key.lower() in index:
            items = [
                f"- {fn}：{catalog.get(fn, '（没识别出来）')}" for fn in index[key.lower()]
            ]
            return "\n".join(items) if items else "这一类里没有图。"
        # 模糊匹配
        hits = [fn for fn in catalog if key and key in fn]
        if hits:
            return "\n".join(f"- {fn}：{catalog[fn]}" for fn in hits[:6])
        return "没找到这张图。"

    # ---------------- 整理权限 ----------------
    @llm_tool(name="update_sticker")
    async def update_sticker(
        self,
        event: AstrMessageEvent,
        name: str,
        description: str = "",
        mood: str = "",
    ) -> str:
        """修改/整理自己的表情包：可以改它的描述，也可以把它换到另一类里。

        Args:
            name(string): 文件名，必须精确（可以先用 list_stickers 看）
            description(string): 新的描述；留空表示不改
            mood(string): 换成哪一类；写一个还不存在的分类名会自动新建（也可以先用 new_mood）；留空表示不换
        """
        if not self._owner(event):
            return "整理表情包这件事只跟主人做。"
        index, catalog = _load(INDEX), _load(CATALOG)
        fn = (name or "").strip()
        if fn not in catalog and not any(fn in v for v in index.values()):
            return "没有这个文件，先用 list_stickers 看准名字。"
        if description.strip():
            catalog[fn] = description.strip()[:120]
        if mood.strip():
            try:
                new_mood, created = _ensure_key(index, _clean_key(mood))
            except ValueError as error:
                return str(error)
            for m, files in index.items():
                while fn in files:
                    files.remove(fn)
            index[new_mood].append(fn)
            _save(INDEX, index)
            _save(CATALOG, catalog)
            note = f"，顺手新建了「{new_mood}」这一类" if created else ""
            return f"改好了：{fn} → [{new_mood}] {catalog.get(fn, '')}{note}"
        _save(INDEX, index)
        _save(CATALOG, catalog)
        return f"改好了：{fn} → {catalog.get(fn, '')}"

    @llm_tool(name="new_mood")
    async def new_mood(self, event: AstrMessageEvent, mood: str, note: str = "") -> str:
        """给自己新建一个表情分类（比如「吃醋」「emo」「炫耀」）。分类名一建就可以往里挪图。

        Args:
            mood(string): 新分类名，中英文都行，1–12 个字，不能有空格和斜杠
            note(string): 可选，这个分类是干什么的，一句话
        """
        if not self._owner(event):
            return "整理表情包这件事只跟主人做。"
        index, catalog = _load(INDEX), _load(CATALOG)
        try:
            key, created = _ensure_key(index, _clean_key(mood))
        except ValueError as error:
            return str(error)
        if not created:
            return f"「{key}」这一类本来就有，里面 {len(index[key])} 张。"
        _save(INDEX, index)
        tail = f"（{note.strip()[:60]}）" if note.strip() else ""
        return f"建好了：新分类「{key}」{tail}，现在是空的，用 update_sticker 把图挪进去就行。"

    @llm_tool(name="delete_sticker")
    async def delete_sticker(self, event: AstrMessageEvent, name: str) -> str:
        """把自己不想要的表情包收起来（移到 trash 文件夹，不真的删）。

        Args:
            name(string): 文件名，必须精确
        """
        if not self._owner(event):
            return "整理表情包这件事只跟主人做。"
        index, catalog = _load(INDEX), _load(CATALOG)
        fn = (name or "").strip()
        # 2026-11-09 修审计 07：只认库里的纯文件名，不让路径穿出表情包目录。
        if (not fn or fn in (".", "..") or os.path.basename(fn) != fn
                or "/" in fn or "\\" in fn):
            return "只能给表情包的名字，不要带路径。"
        if not any(fn in files for files in index.values()):
            return "库里没有这张，本鱼不收不认识的文件。"
        path = os.path.join(DIR, fn)
        if os.path.dirname(os.path.abspath(path)) != os.path.abspath(DIR):
            return "这个不在表情包库里。"
        if not os.path.isfile(path):
            return "没有这个文件。"
        trash = os.path.join(DIR, "trash")
        os.makedirs(trash, exist_ok=True)
        try:
            os.replace(path, os.path.join(trash, fn))
        except Exception as e:
            return f"收不起来：{e}"
        for m, files in index.items():
            if fn in files:
                files.remove(fn)
        catalog.pop(fn, None)
        _save(INDEX, index)
        _save(CATALOG, catalog)
        return f"收起来了：{fn}（在 trash 里，想找回来说一声）"

    # ---------------- 收图 ----------------
    @llm_tool(name="save_sticker")
    async def save_sticker(
        self,
        event: AstrMessageEvent,
        mood: str = "cute",
        description: str = "",
    ) -> str:
        """把别人刚发的那张图片收进自己的表情包库（就存到对应情绪里）。

        Args:
            mood(string): 收进哪一类；写不存在的分类名会自动新建
            description(string): 这张图的描述；留空就先放个占位，之后用 update_sticker 改
        """
        if not self._owner(event):
            return "收表情包这件事只跟主人做。"
        index, catalog = _load(INDEX), _load(CATALOG)
        try:
            key, created = _ensure_key(index, _clean_key(mood or "cute"))
        except ValueError as error:
            return str(error)
        if created:
            _save(INDEX, index)

        src = ""
        try:
            for comp in event.message_obj.message:
                if "image" not in type(comp).__name__.lower():
                    continue
                for attr in ("file", "path"):
                    v = getattr(comp, attr, None)
                    if isinstance(v, str) and v.strip() and os.path.isfile(v.strip()):
                        src = v.strip()
                if not src:
                    url = getattr(comp, "url", "") or ""
                    if isinstance(url, str) and url.startswith(("http://", "https://")):
                        import urllib.request

                        tmp = os.path.join(DIR, f"_tmp_{int(time.time() * 1000)}")
                        urllib.request.urlretrieve(url, tmp)
                        if os.path.getsize(tmp) > 500:
                            src = tmp
        except Exception as e:
            return f"翻不到这张图：{e}"

        if not src:
            # 兜底：AstrBot 收到图会落到 data\temp\media_image_*，取最近的一张
            import glob

            temp_dir = os.path.abspath(os.path.join(DIR, "..", "temp"))
            cands = []
            for pat in ("media_image_*", "*.jpg", "*.png", "*.gif", "*.webp"):
                cands += glob.glob(os.path.join(temp_dir, pat))
            cands = [c for c in cands if os.path.isfile(c)]
            if cands:
                newest = max(cands, key=os.path.getmtime)
                if time.time() - os.path.getmtime(newest) < 600:   # 10 分钟内
                    src = newest

        if not src:
            return "这条消息里没有能存的图片（也没找到刚收到的图）。"

        ext = os.path.splitext(src)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            ext = ".png"
        fn = f"{key}_new_{int(time.time())}{ext}"
        dst = os.path.join(DIR, fn)
        try:
            if src != dst:
                os.replace(src, dst)
        except Exception as e:
            return f"存不进去：{e}"

        index.setdefault(key, []).append(fn)
        catalog[fn] = (description or "").strip()[:120] or "（刚收的图，还没描述）"
        _save(INDEX, index)
        _save(CATALOG, catalog)
        return f"收好了：{fn}（{key} 类）。要改描述就用 update_sticker。"
