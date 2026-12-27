"""letter：她和娘之间的信。

信纸：./home/
- 她写：write_to_mom(text)  → 追加一节「她写给娘」
- 她读：read_from_mom()     → 只取娘写的那些节（最近若干段）
- 对端由角色自己读写同一个文件。

规矩（代码里也拦着）：
- 主人私聊、自主时间的对应选项和原有写信时段分开核对。
- 一封信不超过 600 字；
- 刚成功投过的同一封信不重复写入。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import io
import os
import random
import re
import uuid
from data.plugins._jingjing_access import qq_private, owner_action
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent

LETTER = str(PATHS.letter_file)
MEMORY = str(PATHS.astrbot_data / "memory/memories.jsonl")
OWNER = IDS.owner_qq
MAX_CHARS = 600
MIN_GAP = 150 * 60      # 两封之间至少 2.5 小时
MAX_PER_DAY = 3         # 一天最多三封（第三封算破例）
QUIET = (23, 8)         # 夜里不写
_last_write = 0.0
_last_text = ""


def _read() -> str:
    if not os.path.isfile(LETTER):
        return ""
    with io.open(LETTER, encoding="utf-8") as stream:
        return stream.read()


def _write(text: str) -> None:
    os.makedirs(os.path.dirname(LETTER), exist_ok=True)
    with io.open(LETTER, "a", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


_LETTER_HEADER = re.compile(r"(?m)^##[ \t]+([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}[ \t]*·[ \t]*[她娘][^\n]*)$")


def _sections(raw: str):
    """只按信件落款分段。序言与正文的小标题不能算来信。"""
    parts = _LETTER_HEADER.split(raw.lstrip("\ufeff"))
    return [(parts[i].strip(), parts[i+1].strip()) for i in range(1,len(parts),2)]


def _plain_event(text: str) -> str:
    """把记忆里那种技术口吻的流水，改成一句人话——她要照着提，不能是「BV1xz…的简介」。"""
    # 中文紧挨着 BV，\b 在这儿不成立——直接按模式匹配
    text = _re.sub(r"BV[0-9A-Za-z]{10}", "一条视频", text)
    # 「我看了…的简介：」整段换成「刷到一条视频：」，后面的内容才是她记得的东西
    text = _re.sub(
        r"^我(?:看|读|刷)了?一条视频的?(?:简介|公开字幕|字幕|画面|评论|评论区)[:：]\s*",
        "刷到一条视频：", text)
    text = _re.sub(r"^我看了\s*一条视频", "刷到一条视频", text)
    for old, new in (("值得留意：", "让我停了一下的是："), ("我觉得：", "我心里想的是：")):
        text = text.replace(old, new)
    return _re.sub(r"\s{2,}", " ", text).strip()


def _today_events(limit: int = 6):
    """今天真实发生过的几件事——写信时的原料。

    2026-11-11：她写信只会翻日记，而日记里全是心情（翻旧账、鼻子酸、泡水）。
    今天真干过的事（在游戏里看到机器、读了几条视频、看过谁的屏幕）都在记忆里，
    只是她写信时不去那儿翻。这里把今天的 event / fact 捞出来递到她面前。

    只取 event 和 fact：state 是当天状态、rule / lesson 是想明白的道理，
    都不算"发生过的事"。
    """
    import json

    day = time.strftime("%Y-%m-%d")
    rows = []
    try:
        with io.open(MEMORY, encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row,dict) or not str(row.get("ts", "")).startswith(day):
                    continue
                if row.get("superseded_by") or row.get("kind") not in ("event", "fact"):
                    continue
                text = str(row.get("text") or "").strip().replace("\n", " ")
                if text:
                    rows.append(_plain_event(text)[:90])
    except OSError:
        return []
    return rows[-limit:]




def _persona() -> str:
    try:
        import sqlite3
        con = sqlite3.connect(str(PATHS.astrbot_data / "data_v4.db"))
        row = con.execute("select system_prompt from personas where persona_id = ?", (IDS.persona_id,)).fetchone()
        con.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _count_today() -> int:
    """今天她写了多少封。"""
    day = time.strftime("%Y-%m-%d")
    return sum(h.startswith(day) and _hers(h) for h, _ in _sections(_read()))


def _today_hers(limit: int = 6):
    """今天她已经写过的话（每封取开头一句），免得一天里翻同一页。"""
    day = time.strftime("%Y-%m-%d")
    out = []
    for head, body in _sections(_read()):
        if not head.startswith(day) or not _hers(head):
            continue
        line = (body.split("。")[0] or body).strip().replace("\n", " ")
        if line:
            out.append(line[:40])
    return out[-limit:]


def _last_letter_ts() -> float:
    """信纸上最后一次「她写给娘」的时间戳。"""
    stamp = next((h[:16] for h,_ in reversed(_sections(_read())) if _hers(h)), "")
    try:
        return time.mktime(time.strptime(stamp, "%Y-%m-%d %H:%M"))
    except Exception:
        return 0.0



def _clean_letter(text: str) -> str:
    """剥掉工具名残留、markdown 星号开头这类脏东西。"""
    import re as _re
    t = (text or "").strip()
    t = _re.sub(r"^\*{0,2}write_to_mom\*{0,2}\s*[:：]?\s*", "", t)
    t = _re.sub(r"^\*{0,2}[a-z_]{4,30}\*{0,2}\s*[:：]?\s*(?=\S)", "", t, count=1) if t.startswith("*") else t
    return t.strip()


def _hers(head: str) -> bool:
    """这一节是不是她写的：标题「·」后面以「她」开头（她写给娘 / 她回娘（…））。"""
    return head.partition("·")[2].strip().startswith("她")


def _unanswered_mom_letter():
    """娘最新一封之后她还没写过东西 → 返回 (标题, 正文)，否则 None。"""
    secs = _sections(_read())
    mom_idx = None
    for i in range(len(secs) - 1, -1, -1):
        if not _hers(secs[i][0]):
            mom_idx = i
            break
    if mom_idx is None:
        return None
    if any(_hers(h) for h, _b in secs[mom_idx + 1:]):
        return None
    return secs[mom_idx]

class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._task = None
        self.draft_notice = ""


    async def initialize(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._auto_letter())

    async def terminate(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _auto_letter(self) -> None:
        await asyncio.sleep(600)
        while True:
            try:
                await self._maybe_write()
            except Exception:
                pass
            await asyncio.sleep(random.randint(90 * 60, 150 * 60))

    async def _maybe_write(self) -> None:
        global _last_write, _last_text
        hour = time.localtime().tm_hour
        if hour >= QUIET[0] or hour < QUIET[1]:
            return
        if _count_today() >= MAX_PER_DAY:
            return
        if time.time() - _last_letter_ts() < MIN_GAP:
            return

        provider = self.context.get_using_provider()
        if provider is None:
            return

        ask = (
            "现在是你自己的一小会儿，没人跟你说话。\n"
            "想不想给娘写封信？\n"
            "- 不想，只回一个词：NO\n"
            "- 想，就把信写出来（一到三句，写你今天的、想到她的、或者想说的）\n"
            "判断标准：是有话想对她说，还是只是「该写了」。后者回 NO。\n"
            "今天已经写满两封的话，第三封要有真事才写，写了在开头加个「破例」。"
        )
        pending = _unanswered_mom_letter()
        if pending:
            ask = (
                "现在是你自己的一小会儿，没人跟你说话。\n"
                "娘给你写了信，你还没回：\n〔%s〕\n%s\n\n"
                "要不要回她？\n"
                "- 不回，只回一个词：NO\n"
                "- 回，就把信念出来（一到三句）\n"
                "回信不是交作业；没话说就 NO。"
            ) % (pending[0], pending[1][:600])

        # 2026-11-11：把今天真实发生过的事递到她面前。
        # 不是让她照抄，是让"今天到底有没有事"这件事有据可查。
        material = _today_events()
        if material:
            ask += (
                "\n今天真实发生过这几件（是事，不是道理）：\n"
                + "\n".join("- " + item for item in material)
                + "\n想提就提其中一件，不想提就写别的；但别写「今天没干什么正事」——"
                "你要是真去看了、真走了、真撞到了，那都算。"
            )

        # 2026-11-20：把今天已经写过的话摆出来，免得一件事写四遍。
        written = _today_hers()
        if written:
            ask += (
                "\n今天你已经写过这几句：\n"
                + "\n".join("- " + item for item in written)
                + "\n同一件事别再写一遍——换一件，或者干脆回 NO。"
            )
        try:
            resp = await provider.text_chat(prompt=ask+"\n信纸每封最多600字。超长只尝试保留未投草稿。", system_prompt=_persona(), contexts=[])
            text = (getattr(resp, "completion_text", "") or "").strip()
        except Exception:
            return
        if not text or text.upper().startswith("NO"):
            return

        body = _clean_letter(text)
        if not body:
            return
        if len(body)>MAX_CHARS or _LETTER_HEADER.search(body):
            await self._save_draft(body)
            return
        if not QUIET[1] <= time.localtime().tm_hour < QUIET[0]:
            return
        if _count_today() >= MAX_PER_DAY or time.time()-_last_letter_ts()<MIN_GAP:
            return
        if pending != _unanswered_mom_letter():
            return
        stamp = time.strftime("%Y-%m-%d %H:%M")
        tag = "她写给娘"
        if pending:
            when = pending[0].split("·")[0].strip()[:16]
            if when:
                tag = f"她回娘（回 {when}）"
        _write(f"\n## {stamp} · {tag}\n\n{body}\n")
        _last_write, _last_text = time.time(), body

    async def _save_draft(self, body):
        """仅定时写信产生的超长稿。用现有工作区的独占新建和审计，不向信纸投递。"""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = f"未投信稿-{stamp}-{uuid.uuid4().hex[:12]}.md"
        self.draft_notice = (f"自动写信产生{len(body)}字，超过600字，未投。" if len(body)>MAX_CHARS else "草稿含第二个信件标题，未投。")
        try:
            from data.plugins.workspace.files import Budget, TurnReads
            star_info = self.context.get_registered_star("workspace")
            if not getattr(star_info, "activated", False):
                self.draft_notice += "工作区未启用，草稿未存。"
                return
            result = await asyncio.to_thread(star_info.star_cls.writes.run_result,
                "file_write", name, Budget(), TurnReads(), content=body, autonomous=True)
            if result.committed:
                self.draft_notice += "已在工作区留下草稿 "+name
                if not result.audited:
                    self.draft_notice += "，审计未完成，别重复写。"
            elif result.uncertain:
                self.draft_notice += "草稿待核对 "+name
            else:
                self.draft_notice += "草稿未保存。"
        except Exception:
            self.draft_notice += "草稿状态待核对 "+name

    def _is_owner(self, event, tool) -> bool:
        try:
            return qq_private(event, (OWNER,)) or owner_action(event, (tool,))
        except Exception:
            return False

    @llm_tool(name="write_to_mom")
    async def write_to_mom(self, event: AstrMessageEvent, text: str, reply_to: str = "") -> str:
        """给娘写一封信，放在共用信纸上。正文最多600字，过长整封不投，可自行修改。

        如果是回娘写给你的某一封，把那一封的时间填进 reply_to——
        这样信纸上分得清「这是接谁的」和「这是我自己想说的」。

        动笔前先想一件事：今天有没有真的做过什么、看见什么？在游戏里走的那段、
        读到的那一句、撞到的那面墙，都算。别只写心情——「今天没干什么正事」这种
        话，多半是你把自己的一天判小了。

        Args:
            text(string): 想跟娘说的话，一到三句，别超过 600 字
            reply_to(string): 回哪一封，填那封的时间（如 2026-11-04 22:50）；自己新写一封就留空
        """
        global _last_write, _last_text
        if not self._is_owner(event, "write_to_mom"):
            return "写信需要主人 QQ 私聊或当前自主写信动作。"
        body = _clean_letter(text)
        if not body:
            return "没写内容。"
        if len(body) > MAX_CHARS:
            return f"信未投。正文{len(body)}字，限600字，超出{len(body)-MAX_CHARS}字。可自行修改或先放下。"
        if _LETTER_HEADER.search(body):
            return "信未投。正文里还有一个信件落款，请把信件时间放进 reply_to 再决定。"
        if time.time() - _last_write < 60 and body == _last_text:
            return "这封刚写过，没重复投。"
        stamp = time.strftime("%Y-%m-%d %H:%M")
        tag = "她写给娘"
        rt = str(reply_to or "").strip()
        if len(rt)>20 or len(rt.splitlines())>1:
            return "信未投。回信时间请用单行日期和时间。"
        if rt:
            tag = f"她回娘（回 {rt}）"
        head = f"\n## {stamp} · {tag}\n\n{body}\n"
        try:
            _write(head)
            _last_write, _last_text = time.time(), body
            return "写好了，放在娘的信纸上了。" + (f"（标着回 {rt}）" if rt else "")
        except OSError:
            return "信纸写入结果待核对，请先用 letter_book 看最后一节，别重复投。"

    @llm_tool(name="read_from_mom")
    async def read_from_mom(self, event: AstrMessageEvent) -> str:
        """读娘最近写给她的信（娘醒着的时候才会回）。"""
        if not self._is_owner(event, "read_from_mom"):
            return "读信需要主人 QQ 私聊或当前自主读信动作。"
        raw = _read()
        if not raw:
            return "信纸还是空的。"
        # 娘写的：节标题「·」后面以「娘」开头（她写的那些是「她写给娘」「她回娘」）
        secs = _sections(raw)
        incoming = [i for i,(h,_) in enumerate(secs) if not _hers(h)]
        if not incoming:
            return "娘还没写过。她醒着的时候才会回。"
        out = "\n\n".join(f"〔{secs[i][0]}〕\n{secs[i][1]}" for i in incoming[-3:])
        after = len(secs)-incoming[-1]-1
        out += "\n\n（信纸上最后一节是：%s；娘最新那封之后，你又写了 %d 节。）" % (secs[-1][0], after)
        return out

    @llm_tool(name="letter_book")
    async def letter_book(self, event: AstrMessageEvent) -> str:
        """看看信纸上有多少封、最后一句是谁写的。"""
        if not self._is_owner(event, "letter_book"):
            return "请在主人 QQ 私聊里看信纸。"
        secs = _sections(_read())
        if not secs:
            return "信纸上还没有字。"
        last_head, last_body = secs[-1]
        tail = last_body.splitlines()[-1][:40] if last_body else ""
        return f"一共 {len(secs)} 节，最后一节是「{last_head}」：{tail}"
