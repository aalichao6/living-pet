"""Owner-only QQ Space tools, with a durable receipt for each comment target."""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import time
from uuid import uuid4
from aiocqhttp.exceptions import ActionFailed, ApiNotAvailable

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins.own_time.flow import bridge_accepted, qzone_post_receipt
from data.plugins._jingjing_access import private_access, owner_cron

OWNER = IDS.owner_qq
DIR = str(PATHS.astrbot_data / "qzone")
LOG = os.path.join(DIR, "actions.log")
REPLIED = os.path.join(DIR, "replied.json")
COMMENT_SENDS = os.path.join(DIR, "comment_sends.json")
LEGACY_PAIR = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}):\d{2} OK reply_comment tid=(\S+) cid=(\S+) ->\s*(.*)$")
QZONE_AT = re.compile(r"@\{[^}]*?nick:([^,}]+)[^}]*\}")
MIN_ACTIVE_COMMENT_TS = 1760000000
TZ = timezone(timedelta(hours=8))
DAILY_LIMIT = 0  # 0 = 不限

REFUSE = "发说说、回评论这些事只跟主人私下聊，群里我不做。"


def _log(msg: str) -> None:
    os.makedirs(DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def _is_owner(event: AstrMessageEvent, tool: str) -> bool:
    try:
        if owner_cron(event):
            return tool in ("read_qzone_comments", "reply_comment")
        return private_access(event, tool)
    except Exception:
        return False


def _today_count() -> int:
    if not os.path.exists(LOG):
        return 0
    today = time.strftime("%Y-%m-%d")
    n = 0
    with open(LOG, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith(today) and " OK post_qzone" in line:
                n += 1
    return n


def _read_object(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError("invalid comment record")
    return value


def _legacy_comments():
    """Recover exact old pairs and texts from the existing log without rewriting it."""
    replied = _read_object(REPLIED)
    pairs = {}
    receipts = set()
    try:
        with open(LOG, "r", encoding="utf-8") as stream:
            for line in stream:
                if match := LEGACY_PAIR.match(line):
                    when, tid, cid, tail = match.groups()
                    if cid:
                        text = tail.strip()
                        if len(text) >= 2 and text[0] in ("'", '"') and text[-1] == text[0]:
                            text = text[1:-1]
                        pairs[(tid, cid)] = {"time": when, "text": text}
                        receipts.add((cid, when))
    except FileNotFoundError:
        pass
    return pairs, {cid for cid, when in replied.items() if (cid, str(when)) not in receipts}


def _clean_qzone_text(text) -> str:
    cleaned = QZONE_AT.sub(r"@\1 ", str(text or ""))
    return " ".join(cleaned.split())


def _fmt_ts(ts) -> str:
    try:
        val = int(ts)
        if val <= 0:
            return "未知时间"
        return datetime.fromtimestamp(val, TZ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "未知时间"


def _parse_str_ts(value: str) -> int:
    try:
        dt = datetime.strptime(str(value or "").strip()[:19], "%Y-%m-%d %H:%M:%S")
        return int(dt.replace(tzinfo=TZ).timestamp())
    except ValueError:
        try:
            dt = datetime.strptime(str(value or "").strip()[:16], "%Y-%m-%d %H:%M")
            return int(dt.replace(tzinfo=TZ).timestamp())
        except ValueError:
            return 0


def _comment_sig(tid, uin, ctime, content) -> str:
    payload = json.dumps(
        [str(tid), str(uin or ""), int(ctime or 0), _clean_qzone_text(content)],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return "sig:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _comment_key(tid, cid):
    return json.dumps([tid, cid], ensure_ascii=False, separators=(",", ":"))


def _comment_entry(tid, cid, sends, legacy, *, sig="", parent_self_cid=""):
    pairs, ambiguous = legacy
    row = sends.get(_comment_key(tid, cid))
    if row is not None:
        status = row.get("status") if isinstance(row, dict) else None
        if status not in ("posting", "uncertain", "confirmed"):
            raise ValueError("invalid comment status")
        return status, row
    if (tid, cid) in pairs:
        return "confirmed", pairs[(tid, cid)]
    if sig:
        for entry in sends.values():
            if isinstance(entry, dict) and entry.get("sig") == sig:
                status = entry.get("status")
                if status not in ("posting", "uncertain", "confirmed"):
                    raise ValueError("invalid comment status")
                return status, entry
    if parent_self_cid:
        prow = sends.get(_comment_key(tid, parent_self_cid))
        if prow is not None:
            status = prow.get("status") if isinstance(prow, dict) else None
            if status not in ("posting", "uncertain", "confirmed"):
                raise ValueError("invalid comment status")
            return status, prow
        if (tid, parent_self_cid) in pairs:
            return "confirmed", pairs[(tid, parent_self_cid)]
    return ("uncertain", None) if cid in ambiguous else (None, None)


def _comment_history(entry, self_posts) -> list:
    if not isinstance(entry, dict):
        return []
    hist = entry.get("history")
    if isinstance(hist, list) and hist:
        return [
            {"time": str(item.get("time") or ""), "text": str(item.get("text") or "")}
            for item in hist
            if isinstance(item, dict) and item.get("text")
        ]
    txt = str(entry.get("last_text") or entry.get("text") or "").strip()
    if txt:
        return [{"time": str(entry.get("time") or ""), "text": txt}]
    rec_ts = _parse_str_ts(entry.get("time") or "")
    if rec_ts and self_posts:
        best = min(self_posts, key=lambda item: abs(item[0] - rec_ts))
        if abs(best[0] - rec_ts) <= 180 and best[1]:
            return [{"time": _fmt_ts(best[0]), "text": best[1]}]
    return []


def _save_comment_sends(sends):
    os.makedirs(DIR, exist_ok=True)
    tmp = f"{COMMENT_SENDS}.{uuid4().hex}.tmp"
    created = False
    try:
        with open(tmp, "x", encoding="utf-8") as f:
            created = True
            json.dump(sends, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, COMMENT_SENDS)
    finally:
        if created:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass


def _record_comment_result(key, status, *, history=None, last_text="", pending_text="", **fields):
    try:
        sends = _read_object(COMMENT_SENDS)
        prev = sends.get(key) if isinstance(sends.get(key), dict) else {}
        hist = list(history) if history is not None else list(prev.get("history") or [])
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        if status == "confirmed" and last_text:
            hist.append({"time": now_str, "text": last_text, "sent_id": fields.get("sent_id", "")})
        row = {
            **{k: v for k, v in prev.items() if k in ("sig", "target_uin", "last_text")},
            "status": status,
            "time": now_str,
            **fields,
        }
        if hist:
            row["history"] = hist
        if status == "confirmed" and last_text:
            row["last_text"] = last_text
            row.pop("pending_text", None)
        elif pending_text:
            row["pending_text"] = pending_text
        sends[key] = row
        _save_comment_sends(sends)
    except (OSError, ValueError):
        # The prior "posting" entry remains durable and blocks a duplicate.
        return False
    return True


def _unwrap(ret):
    """aiocqhttp 的 call_action 可能已剥掉外层信封，也可能没有——两种都兼容。"""
    if isinstance(ret, dict):
        if "data" in ret and isinstance(ret.get("data"), (dict, list)):
            return ret["data"]
        if "msglist" in ret or "list" in ret or "comments" in ret:
            return ret
    return ret
def _posts_of(data) -> list:
    if isinstance(data, dict):
        return data.get("msglist") or data.get("list") or []
    if isinstance(data, list):
        return data
    return []


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._self_uin = ""

    # ---------------- 发说说 ----------------

    def _get_bot(self, event):
        """普通消息事件自带 bot；定时任务（CronMessageEvent）没有，就从平台实例取。"""
        bot = getattr(event, "bot", None)
        if bot is not None:
            return bot
        try:
            inst = self.context.get_platform_inst(event.get_platform_id())
            client = inst.get_client()
            if client is not None:
                return client
        except Exception:
            pass
        try:
            for inst in self.context.platform_manager.platform_insts:
                try:
                    client = inst.get_client()
                    if client is not None:
                        return client
                except Exception:
                    continue
        except Exception:
            pass
        return None

    async def _call(self, bot, action, **kwargs):
        if bot is None:
            raise RuntimeError("拿不到 bot（平台没连上）")
        return await bot.call_action(action, **kwargs)

    async def _resolve_self_uin(self, bot, event) -> str:
        if self._self_uin:
            return self._self_uin
        try:
            info = _unwrap(await asyncio.wait_for(self._call(bot, "get_login_info"), 10))
            uid = str(info.get("user_id") or "").strip() if isinstance(info, dict) else ""
            if uid.isdigit() and int(uid) > 0:
                self._self_uin = uid
                return uid
        except Exception:
            pass
        try:
            sid = str(event.get_self_id() or "").strip()
            if sid.isdigit() and int(sid) > 0:
                self._self_uin = sid
                return sid
        except Exception:
            pass
        return ""

    async def _fetch_detail(self, bot, tid: str, num: int = 50):
        try:
            return await asyncio.wait_for(self._call(bot, "get_qzone_msg_detail", tid=tid, num=num), 20)
        except Exception:
            await asyncio.sleep(1.2)
            return await asyncio.wait_for(self._call(bot, "get_qzone_msg_detail", tid=tid, num=num), 20)

    @llm_tool(name="post_qzone")
    async def post_qzone(
        self,
        event: AstrMessageEvent,
        content: str,
        image: str = "",
        friends_only: float = 1,
    ) -> str:
        """发一条 QQ 空间说说。只把确认成功的桥接回执算作发出。明确拒绝时说明失败；结果待核对时先查看空间，别重复提交。

        Args:
            content(string): 说说正文，一到三句，别太长
            image(string): 可选，配图本地绝对路径（可以从表情包库里挑一张）
            friends_only(number): 1 表示只有好友可见（默认，比较稳），0 表示所有人可见
        """
        if not _is_owner(event, "post_qzone"):
            _log(f"DENY post_qzone by {event.get_sender_id()}")
            return REFUSE
        text = (content or "").strip()
        if not text:
            return "内容空的，发不了。"
        if len(text) > 600:
            return "太长了，说说写短一点。"
        if DAILY_LIMIT > 0 and _today_count() >= DAILY_LIMIT:
            return f"今天已经发了 {DAILY_LIMIT} 条了，明天再说吧。"

        params = {"content": text, "ugc_right": 4 if int(friends_only or 0) else 1}
        img = (image or "").strip()
        if img:
            if not os.path.isfile(img):
                return "配图不存在，整条说说未发送。可以重新选图或明确改成纯文字。"
            params["images"] = [img]

        bot = self._get_bot(event)
        if bot is None:
            return "发说说失败：QQ 桥接没有连接。"
        try:
            async with asyncio.timeout(20):
                receipt = qzone_post_receipt(await self._call(bot, "send_qzone_msg", **params))
        except (ActionFailed, ApiNotAvailable):
            receipt = "rejected"
        except Exception:
            receipt = "unknown"
        try:
            _log({"accepted": "OK", "rejected": "REJECTED", "unknown": "UNKNOWN"}[receipt] + " post_qzone")
            audit_note = ""
        except OSError:
            audit_note = "（本地记录保存失败。）"
        if receipt == "accepted":
            return f"发出去了：{text}{audit_note}"
        if receipt == "rejected":
            return "发说说失败：QQ 桥接明确拒绝了这次发送。" + audit_note
        return "说说结果待核对：先查看空间有没有这条，再决定是否重试。" + audit_note

    @llm_tool(name="read_qzone")
    async def read_qzone(self, event: AstrMessageEvent, limit: float = 5) -> str:
        """看看自己空间里最近发过什么说说，带评论数。

        Args:
            limit(number): 看几条，1 到 10，默认 5
        """
        if not _is_owner(event, "read_qzone"):
            _log(f"DENY read_qzone by {event.get_sender_id()}")
            return REFUSE
        n = max(1, min(int(limit or 5), 10))
        try:
            ret = await self._call(self._get_bot(event), "get_qzone_msg_list", count=n)
            data = _unwrap(ret)
            if not bridge_accepted(ret) or not (isinstance(data,list) or isinstance(data,dict) and
                    any(isinstance(data.get(k),list) for k in ("msglist","list"))):
                return "翻空间失败：空间未返回可核对的列表。"
            posts = _posts_of(data)[:n]
            if not posts:
                _log("OK empty list")
                return "空间里好像还没发过说说。"
            lines = []
            for p in posts:
                tid = str(p.get("tid") or "")
                content = str(p.get("content") or "").replace("\n", " ")[:60]
                lines.append(
                    f"说说[{tid}]：{content}（评论 {p.get('comment_num', 0)} 条）"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"翻空间失败：{e}"

    # ---------------- 看评论 ----------------
    @llm_tool(name="read_qzone_comments")
    async def read_qzone_comments(
        self, event: AstrMessageEvent, limit: float = 1
    ) -> str:
        """读取最近说说及其评论，展示每条是否已回、你之前的回复原话与时间、你自己的留言以及对方追评。

        Args:
            limit(number): 看最近几条说说，1 到 3，默认 1
        """
        if not _is_owner(event, "read_qzone_comments"):
            _log(f"DENY read_qzone_comments by {event.get_sender_id()}")
            return REFUSE
        n = max(1, min(int(limit or 1), 3))
        bot = self._get_bot(event)
        if bot is None:
            return "读评论失败：空间桥接未连接。"
        self_uin = await self._resolve_self_uin(bot, event)
        if not self_uin:
            return "无法确认当前空间登录账号，暂不读取评论。"
        try:
            ret = await self._call(bot, "get_qzone_msg_list", count=n)
            data = _unwrap(ret)
            if not bridge_accepted(ret) or not (isinstance(data,list) or isinstance(data,dict) and
                    any(isinstance(data.get(k),list) for k in ("msglist","list"))):
                return "读评论失败：空间未返回可核对的列表。"
            posts = _posts_of(data)[:n]
            if not posts:
                _log("OK empty comments")
                return "空间里还没发过说说。"
            legacy = _legacy_comments()
            out = []
            unreplied_new = 0
            for p in posts:
                tid = str(p.get("tid") or "")
                if not tid:
                    continue
                out.append(f"说说[{tid}]：{str(p.get('content') or '')[:60]}")
                detail = await self._fetch_detail(bot, tid, num=50)
                d = _unwrap(detail)
                if not bridge_accepted(detail) or not isinstance(d, dict) or not isinstance(d.get("comments"), list):
                    return "读评论失败：没有取得可核对的评论列表，稍后再看。"
                comments = d["comments"]
                # Refresh AFTER each network wait. Do not clobber concurrent sends
                # under this tid or any other tid with an earlier snapshot.
                sends, sends_dirty = _read_object(COMMENT_SENDS), False
                if not comments:
                    out.append("  （还没有评论）")
                    continue
                self_posts = []
                for c in comments:
                    if str(c.get("uin") or "").strip() == self_uin:
                        traw = c.get("time")
                        cts = int(traw) if isinstance(traw, (int, float)) or str(traw or "").isdigit() else 0
                        self_posts.append((cts, _clean_qzone_text(c.get("content") or "")))
                # Auto-reconcile any uncertain send for this tid if matching self post exists
                for sk, sentry in list(sends.items()):
                    if not isinstance(sentry, dict) or sentry.get("status") != "uncertain":
                        continue
                    try:
                        parsed_key = json.loads(sk)
                    except ValueError:
                        continue
                    if isinstance(parsed_key, list) and len(parsed_key) >= 1 and parsed_key[0] == tid:
                        ptxt = _clean_qzone_text(sentry.get("pending_text") or "")
                        pts = _parse_str_ts(sentry.get("time") or "")
                        proofs = [ts for ts, body in self_posts if body==ptxt and pts and pts-2 <= ts <= pts+120]
                        same = sum(1 for k, v in sends.items() if isinstance(v,dict)
                                   and v.get("status") in ("posting","uncertain")
                                   and _clean_qzone_text(v.get("pending_text") or "")==ptxt)
                        if ptxt and len(proofs)==1 and same==1 and not any(
                            _clean_qzone_text(h.get("text") or "")==ptxt for h in sentry.get("history",[]) if isinstance(h,dict)) :
                            hist = list(sentry.get("history") or [])
                            hist.append({"time": sentry.get("time") or time.strftime("%Y-%m-%d %H:%M:%S"), "text": ptxt, "sent_id": ""})
                            sentry["status"] = "confirmed"
                            sentry["history"] = hist
                            sentry["last_text"] = ptxt
                            sentry.pop("pending_text", None)
                            sends_dirty = True
                for c in comments:
                    cid = str(c.get("comment_id") or "")
                    cuin = str(c.get("uin") or "").strip()
                    cname = str(c.get("name") or "")
                    ctime_raw = c.get("time")
                    ctime = int(ctime_raw) if isinstance(ctime_raw, (int, float)) or str(ctime_raw or "").isdigit() else 0
                    t_str = _fmt_ts(ctime)
                    craw = str(c.get("content") or "")
                    cclean = _clean_qzone_text(craw)
                    if cuin == self_uin:
                        suffix = f"  [cid={cid}]" if cid else ""
                        out.append(f"  【你自己的留言 · {t_str}】 {cname}（{cuin}）：{cclean}{suffix}")
                    else:
                        csig = _comment_sig(tid, cuin, ctime, craw)
                        status, entry = _comment_entry(tid, cid, sends, legacy, sig=csig) if cid else (None, None)
                        if not cid:
                            mark = f"【缺评论编号 · {t_str}】"
                        elif status == "confirmed":
                            mark = f"【已回 · {t_str}】"
                        elif status in ("posting", "uncertain"):
                            mark = f"【发送结果待核对 · {t_str}】"
                        elif 0 < ctime < MIN_ACTIVE_COMMENT_TS:
                            mark = f"【早年未回 · {t_str}】"
                        else:
                            mark = f"【未回 · {t_str}】"
                            unreplied_new += 1
                        suffix = f"  [cid={cid}]" if cid else ""
                        out.append(f"  {mark} {cname}（{cuin}）：{cclean}{suffix}")
                        for hitem in _comment_history(entry, self_posts):
                            out.append(f"    ↳ 〔你上次于 {hitem['time']} 回过〕：「{hitem['text']}」")

                    for r in (c.get("replies") or []):
                        rcid = str(r.get("comment_id") or "")
                        sub_cid = f"{cid}:{rcid}" if (cid and rcid) else ""
                        ruin = str(r.get("uin") or "").strip()
                        rname = str(r.get("name") or "")
                        rtime_raw = r.get("time")
                        rtime = int(rtime_raw) if isinstance(rtime_raw, (int, float)) or str(rtime_raw or "").isdigit() else 0
                        rt_str = _fmt_ts(rtime)
                        rraw = str(r.get("content") or "")
                        rclean = _clean_qzone_text(rraw)
                        if ruin == self_uin:
                            rsuffix = f"  [cid={sub_cid}]" if sub_cid else ""
                            out.append(f"    ↳ 【你自己的追评 · {rt_str}】 {rname}（{ruin}）：{rclean}{rsuffix}")
                        else:
                            rsig = _comment_sig(tid, ruin, rtime, rraw)
                            parent_self = (
                                cid if (cuin == self_uin and rcid == "1"
                                        and not (isinstance(sends.get(_comment_key(tid, cid)), dict)
                                                 and sends[_comment_key(tid, cid)].get("target_uin") == self_uin)
                                        and (not rtime or not isinstance(sends.get(_comment_key(tid, cid)), dict)
                                             or rtime <= (_parse_str_ts(sends[_comment_key(tid, cid)].get("time") or "") or rtime)))
                                else ""
                            )
                            rstatus, rentry = (
                                _comment_entry(tid, sub_cid, sends, legacy, sig=rsig, parent_self_cid=parent_self)
                                if sub_cid else (None, None)
                            )
                            if not sub_cid:
                                rmark = f"【缺评论编号 · {rt_str}】"
                            elif rstatus == "confirmed":
                                rmark = f"【对方追评·已回 · {rt_str}】"
                            elif rstatus in ("posting", "uncertain"):
                                rmark = f"【对方追评·待核对 · {rt_str}】"
                            elif 0 < rtime < MIN_ACTIVE_COMMENT_TS:
                                rmark = f"【对方早年追评 · {rt_str}】"
                            else:
                                rmark = f"【对方追评·未回 · {rt_str}】"
                                unreplied_new += 1
                            rsuffix = f"  [cid={sub_cid}]" if sub_cid else ""
                            out.append(f"    ↳ {rmark} {rname}（{ruin}）：{rclean}{rsuffix}")
                            for hitem in _comment_history(rentry, self_posts):
                                out.append(f"      ↳ 〔你上次于 {hitem['time']} 回过〕：「{hitem['text']}」")
                if sends_dirty:
                    try:
                        _save_comment_sends(sends)
                    except OSError:
                        out.append("  （本次查到的发送结果未能回存，别据此重复发送。）")
            if not out:
                return "没拿到说说列表。"
            if unreplied_new == 0:
                out.append("（提示：当前没有新的未回他人评论；已回过的评论若无对方新追评一般不必再回，真有新话想补充也可以用 reply_comment 发送。）")
            else:
                out.append(f"（提示：有 {unreplied_new} 条未回的新评论/追评；已回过且无新追评的一般不必重复回，由你自己决定回哪条或略过。）")
            return "\n".join(out)
        except Exception as e:
            return f"读评论失败：{e}"

    @llm_tool(name="reply_comment")
    async def reply_comment(
        self, event: AstrMessageEvent, tid: str, content: str, comment_id: str = ""
    ) -> str:
        """在自己的说说下发表顶层留言回应评论。准备回复前先用 read_qzone_comments 看清是否已回过以及自己之前说过的话；只有发送结果待核对时才暂缓避免网络重发撞车。

        Args:
            tid(string): read_qzone_comments 返回的说说 ID
            content(string): 要放在说说下面的文字，一两句
            comment_id(string): 必填，read_qzone_comments 返回的评论 ID（如 1 或 3:1）；缺失时先读取，不猜编号
        """
        if not _is_owner(event, "reply_comment"):
            _log(f"DENY reply_comment by {event.get_sender_id()}")
            return REFUSE
        text = (content or "").strip()
        tid = str(tid or "").strip()
        cid = str(comment_id or "").strip()
        if not cid or len(cid) > 128 or any(ch.isspace() for ch in cid):
            return "需要对应的评论编号。先用 read_qzone_comments 读取实际编号，别猜。"
        if not text or not tid or len(tid) > 128 or any(ch.isspace() for ch in tid):
            return "请提供实际说说 ID 和留言内容。"
        bot = self._get_bot(event)
        if bot is None:
            return "空间桥接未连接，留言未发送。"
        self_uin = await self._resolve_self_uin(bot, event)
        if not self_uin:
            return "无法确认当前空间登录账号，留言未发送。"
        try:
            detail = await self._fetch_detail(bot, tid, num=50)
        except Exception:
            return "暂时无法核对这条说说的评论列表，留言未发送；请稍后再试，别盲发。"
        d = _unwrap(detail)
        if not bridge_accepted(detail) or not isinstance(d,dict) or not isinstance(d.get("comments"),list):
            return "暂时无法核对这条说说的评论列表，留言未发送；请稍后再试，别盲发。"
        comments = d["comments"]
        target_comment = None
        parent_self_cid = ""
        for c in comments:
            top_cid = str(c.get("comment_id") or "")
            if top_cid == cid:
                target_comment = c
                break
            for r in (c.get("replies") or []):
                rcid = str(r.get("comment_id") or "")
                if top_cid and rcid and f"{top_cid}:{rcid}" == cid:
                    target_comment = r
                    if str(c.get("uin") or "").strip() == self_uin and rcid == "1":
                        parent_self_cid = top_cid
                    break
            if target_comment is not None:
                break
        if target_comment is None:
            return "在这条说说下没找到对应的评论编号，请先用 read_qzone_comments 读取实际编号，别猜。"
        target_uin = str(target_comment.get("uin") or "").strip()
        ttime_raw = target_comment.get("time")
        target_time = int(ttime_raw) if isinstance(ttime_raw, (int, float)) or str(ttime_raw or "").isdigit() else 0
        target_content = str(target_comment.get("content") or "")
        sig = _comment_sig(tid, target_uin, target_time, target_content)
        key = _comment_key(tid, cid)
        prev_history = []
        try:
            sends = _read_object(COMMENT_SENDS)
            if parent_self_cid:
                prow = sends.get(_comment_key(tid, parent_self_cid))
                if isinstance(prow, dict) and (
                    prow.get("target_uin") == self_uin
                    or (target_time and _parse_str_ts(prow.get("time") or "") and target_time > _parse_str_ts(prow.get("time") or ""))
                ):
                    parent_self_cid = ""
            legacy = _legacy_comments()
            status, existing_row = _comment_entry(
                tid, cid, sends, legacy, sig=sig, parent_self_cid=parent_self_cid
            )
            if status in ("posting", "uncertain"):
                return "这条评论上一条留言正在发送或结果待确认，请先用 read_qzone_comments 查看空间里是否已发出，避免网络延迟重发。"
            if isinstance(existing_row, dict):
                prev_history = list(existing_row.get("history") or [])
                if not prev_history and (existing_row.get("last_text") or existing_row.get("text")):
                    prev_history = [{
                        "time": str(existing_row.get("time") or ""),
                        "text": str(existing_row.get("last_text") or existing_row.get("text") or ""),
                    }]
            # No await between reading and reserving. Chat, cron and own time
            # share this file and run on the same AstrBot event loop.
            row = {
                "status": "posting",
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "sig": sig,
                "target_uin": target_uin,
                "pending_text": text,
            }
            if prev_history:
                row["history"] = prev_history
                row["last_text"] = prev_history[-1].get("text", "")
            sends[key] = row
            _save_comment_sends(sends)
        except (OSError, ValueError):
            return "空间留言的发送记录无法保存或核对，留言未发送。"
        try:
            result = await asyncio.wait_for(self._call(bot, "comment_qzone", tid=tid, content=text), 20)
            if qzone_post_receipt(result) != "accepted":
                raise RuntimeError("comment_delivery_unconfirmed")
        except asyncio.CancelledError:
            _record_comment_result(
                key, "uncertain", history=prev_history, pending_text=text, sig=sig, target_uin=target_uin
            )
            raise
        except Exception:
            _record_comment_result(
                key, "uncertain", history=prev_history, pending_text=text, sig=sig, target_uin=target_uin
            )
            return "留言结果待确认，请先用 read_qzone_comments 在空间核对，别盲重发。"
        try:
            confirm = getattr(event, "_yue_daily_confirm", None)
            if callable(confirm):
                confirm("reply_comment")
        except Exception:
            pass
        payload = _unwrap(result)
        sent_id = str(payload.get("comment_id") or "")[:128] if isinstance(payload, dict) else ""
        saved = _record_comment_result(
            key, "confirmed", history=prev_history, last_text=text, sent_id=sent_id, sig=sig, target_uin=target_uin
        )
        try:
            _log(f"OK reply_comment tid={tid} cid={cid} target_uin={target_uin} -> {text!r}")
        except OSError:
            pass
        suffix = "" if saved else "（桥接已确认，记录的完成状态暂未保存，请勿重发。）"
        return f"已在说说下留言：{text}{suffix}"
