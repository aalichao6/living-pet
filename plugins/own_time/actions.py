"""Closed list of existing tools and their observable results."""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
from dataclasses import dataclass
from datetime import date
import json
import math
from pathlib import Path
import re
import unicodedata

from .journal import fingerprint


BV = re.compile(r"BV[0-9A-Za-z]{10}")
CREDENTIAL = re.compile(r"SESSDATA|bili_jct|Bearer\s|sk-[\w-]{8,}|(?:api[_ -]?key|password|token)\s*[:=]", re.I)
FILE_NAME = re.compile(r"[^\\/:*?\"<>|\r\n]{1,100}")
PUBLIC_PRIVATE_DATA = re.compile(r"(?:[a-z]:[\\/]|file://)", re.I)
OWNER = IDS.owner_qq
STICKERS = Path(__file__).resolve().parents[2] / "stickers"


@dataclass(frozen=True)
class Tool:
    plugin: str
    method: str
    label: str
    fields: str = ""
    success: tuple = ()


TOOLS = {
    "drawer": Tool("drawer", "drawer", "抽屉", "action name content"),
    "bili_browse": Tool("bili", "run_autonomous", "逛 B 站", "target source mode"),
    "bili_continue": Tool("bili", "run_autonomous", "接着看刚试完的 B 站视频"),
    "bili_check_inbox": Tool("bili", "run_inbox_autonomous", "看 B 站收件箱并选择回复", "kind"),
    "web_research": Tool("workspace", "run_web_research", "查公开网页", "query"),
    "room_activity": Tool("jingjing_room","run_room_activity","在家活动","action target wait"),
    "workspace_work": Tool("workspace", "run_local_work", "在工作区做东西", "goal"),
    "bili_look": Tool("bili", "look_now", "看 B 站预览画面", "bvid", ("我看到的画面",)),
    "bili_comments": Tool("bili", "read_comments_now", "看 B 站评论区", "bvid limit", ("【B站评论区】",)),
    "bili_comment": Tool("bili", "comment_now", "评 B 站视频", "bvid text", ("发出去了",)),
    "bili_reply": Tool("bili", "reply_now", "回 B 站评论", "bvid comment_id text", ("回好了",)),
    "write_diary": Tool("diary", "write_diary", "写日记", "content", ("写进日记了",)),
    "read_diary": Tool("diary", "read_diary", "读日记", "day", ("（下面是",)),
    "post_qzone": Tool("qzone", "post_qzone", "发说说", "content image friends_only", ("发出去了",)),
    "read_qzone": Tool("qzone", "read_qzone", "翻说说", "limit"),
    "read_qzone_comments": Tool("qzone", "read_qzone_comments", "读说说评论", "limit"),
    "reply_comment": Tool("qzone", "reply_comment", "在说说下留言", "tid content comment_id", ("已在说说下留言",)),
    "pc_watch": Tool("pc", "pc_watch", "看屏幕", "seconds", ("（看了",)),
    "mark_screen": Tool("pc", "mark_screen", "标注屏幕", "target note", ("画好了，圈在",)),
    "remember": Tool("memory", "remember", "写一条记忆", "content tags kind", ("记住了：",)),
    "pin_memory": Tool("memory", "pin_memory", "钉一条记忆", "keyword", ("钉住了",)),
    "recall": Tool("memory", "recall", "查记忆", "query limit who", ("- [",)),
    "look_at_my_sea": Tool("starsea", "look_at_my_sea", "看识海", "what"),
    "numen_vision": Tool("mc", "numen_vision", "看 Minecraft", "focus", ("我在 Minecraft 当前视角看到",)),
    "list_stickers": Tool("sticker", "list_stickers", "翻表情包", "mood", ("[",)),
    "view_sticker": Tool("sticker", "view_sticker", "看表情包描述", "name"),
    "send_sticker": Tool("sticker", "send_sticker", "发一张表情包", "name", ("发出去了",)),
    "say_to_owner": Tool("heartbeat", "say_to_owner", "给主人发 QQ", "text", ("已发给主人QQ",)),
    "read_manual": Tool("manual", "read_manual", "查工具手册", "topic"),
    # 2026-11-10：自主时间也能读娘的信、给娘写信（letter 插件，原本只在跟爹私聊里给）
    "read_from_mom": Tool("letter", "read_from_mom", "读娘的信", "", ("〔",)),
    "write_to_mom": Tool("letter", "write_to_mom", "给娘写信", "text reply_to", ("写好了",)),
    # 2026-11-29：角色自己的水彩画笔、画册与素材库
    "paint_picture": Tool("yueyue_paint", "paint_picture", "画一张画", "title reason scene share_with_dad reference_image reference_mode", ("画好了：《",)),
    "browse_album": Tool("yueyue_paint", "browse_album", "翻自己的画册", "limit", ("【我的画册",)),
    "save_material": Tool("yueyue_paint", "save_material", "收一张参考素材", "source title note", ("收进素材库了：《",)),
    "browse_materials": Tool("yueyue_paint", "browse_materials", "翻自己的素材库", "keyword limit", ("【我的素材库",)),
}

READ_ONLY = frozenset({"read_diary", "read_qzone", "read_qzone_comments", "bili_look", "bili_comments", "recall",
                       "look_at_my_sea", "numen_vision", "list_stickers", "view_sticker", "read_manual",
                       "read_from_mom", "browse_album", "browse_materials"})
# 只认各个旧式只读工具明确返回的空查询结果。上游异常和访问限制另算。
NO_MATCH = {
    "read_qzone": ("空间里好像还没发过说说。",),
    "read_from_mom": ("信纸还是空的", "娘还没写过"),
    "read_qzone_comments": ("空间里还没发过说说。",),
    "browse_album": ("画册里还是空的",),
    "browse_materials": ("素材库里还是空的", "素材库里没翻到"),
    "look_at_my_sea": ("识海是空的",),
    "list_stickers": ("表情包库是空的。", "这个情绪下没有图。"),
    "view_sticker": ("没找到这张图。", "这一类里没有图。"),
    "read_manual": ("手册是空的", "手册里没找到"),
    "recall": ("记忆库还是空的。", "记忆里没有「", "记忆里没有带「"),
}
EMPTY = {
    "read_qzone": ("空间里好像还没", "翻空间失败"),
    "read_from_mom": ("信纸还是空的", "娘还没写过"),
    "read_qzone_comments": ("空间里还没", "没拿到", "读评论失败"),
    "bili_comments": ("要给一个BV号", "这条视频打不开", "评论区目前访问受限", "评论区暂时", "没拿到这条视频"),
    "browse_album": ("画册里还是空的",),
    "browse_materials": ("素材库里还是空的", "素材库里没翻到"),
    "look_at_my_sea": ("识海暂时画不出来", "识海是空的"),
    "view_sticker": ("没找到", "这一类里没有图", "给个", "表情包只"),
    "read_manual": ("手册文件不见了", "手册是空的", "手册里没找到", "手册只"),
}
# The working session enforces 60 s itself; the extra second allows its
# cancellation result to reach the action log without starting any more work.
TOOL_TIMEOUTS = {"room_activity": 110, "workspace_work": 61, "web_research": 35, "bili_browse": 190, "pc_watch": 240, "mark_screen": 270, "paint_picture": 180, "save_material": 60}


def has_credentials(text):
    return bool(CREDENTIAL.search(unicodedata.normalize("NFKC", text)))


def excerpt(text, limit):
    return "" if has_credentials(text) else text[:limit]


def normal(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in text if char.isalnum()) or text.strip()


def sticker_path(name):
    if not FILE_NAME.fullmatch(name) or name in (".", ".."):
        raise ValueError("invalid_sticker")
    with (STICKERS / "index.json").open(encoding="utf-8") as stream:
        index = json.load(stream)
    if not any(name in group for group in index.values()):
        raise ValueError("unknown_sticker")
    path = STICKERS / name
    if path.resolve() != STICKERS.resolve() / name or not path.is_file():
        raise ValueError("missing_sticker")
    return path


_DSML_INVOKE = re.compile(r"invoke\s+name=\"([^\"]*)\"[^>]*>(.*?)</[^<>]*?invoke\s*>", re.S)
_DSML_PARAM = re.compile(r"parameter\s+name=\"([^\"]*)\"[^>]*>(.*?)</[^<>]*?parameter\s*>", re.S)
_ASCII_INT = re.compile(r"\d+", re.ASCII)


def _validate_choice_dict(data):
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    if action in ("stop", "resume") and set(data) == {"action"}:
        return action, None, None
    if action == "pick" and set(data) == {"action", "tool", "args"}:
        return action, data["tool"], data["args"]
    return None


def _salvage_choice_json(text, object_from_pairs):
    decoder = json.JSONDecoder(object_pairs_hook=object_from_pairs)
    found = []
    pos = 0
    length = len(text)
    while pos < length:
        idx = text.find("{", pos)
        if idx < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, idx)
        except ValueError:
            pos = idx + 1
            continue
        parsed = _validate_choice_dict(obj)
        if parsed is not None:
            found.append(parsed)
            pos = end
        else:
            pos = idx + 1
    return found[0] if len(found) == 1 else None


def _salvage_choice_dsml(text, object_from_pairs):
    blocks = _DSML_INVOKE.findall(text or "")
    if len(blocks) != 1:
        return None
    name, body = blocks[0]
    params = {}
    for key, value in _DSML_PARAM.findall(body):
        if key in params:
            return None
        params[key] = value.strip()
    act = params.pop("action", "").strip().lower()
    nm = name.strip()
    if act in ("stop", "resume") or nm.lower() in ("stop", "resume"):
        return (act if act in ("stop", "resume") else nm.lower()), None, None
    tool = params.pop("tool", "").strip() or nm
    if tool not in TOOLS:
        return None
    args = {}
    raw_args = params.pop("args", "")
    if raw_args:
        try:
            loaded = json.loads(raw_args, object_pairs_hook=object_from_pairs)
        except ValueError:
            return None
        if not isinstance(loaded, dict):
            return None
        args.update(loaded)
    for k, v in params.items():
        if k in ("limit", "seconds", "friends_only") and _ASCII_INT.fullmatch(v):
            args[k] = int(v)
        else:
            args[k] = v
    return "pick", tool, args


def parse_choice(text):
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2][:-3].strip()

    def object_from_pairs(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate_keys")
        return value

    try:
        data = json.loads(text, object_pairs_hook=object_from_pairs)
    except ValueError:
        salvaged = _salvage_choice_json(text, object_from_pairs)
        if salvaged is not None:
            return salvaged
        dsml = _salvage_choice_dsml(text, object_from_pairs)
        if dsml is not None:
            return dsml
        raise ValueError("invalid_choice")
    if not isinstance(data, dict):
        raise ValueError("expected_object")
    parsed = _validate_choice_dict(data)
    if parsed is not None:
        return parsed
    raise ValueError("invalid_choice")


def video_key(bvid):
    return fingerprint(("bili_read", bvid))


@dataclass(frozen=True)
class Choice:
    tool: str
    args: dict
    key: str
    label: str
    bvids: tuple = ()

    @property
    def can_resume(self):
        return self.tool in READ_ONLY or (self.tool == "drawer" and self.args["action"] in ("list", "read"))


REQUIRED = {
    "write_diary":"content", "post_qzone":"content", "reply_comment":"tid content comment_id",
    "mark_screen":"target", "remember":"content", "pin_memory":"keyword",
    "view_sticker":"name", "send_sticker":"name", "say_to_owner":"text", "write_to_mom":"text",
    "web_research":"query", "room_activity":"action", "workspace_work":"goal",
    "bili_look":"bvid", "bili_comments":"bvid", "bili_comment":"bvid text", "bili_reply":"bvid comment_id text",
    "paint_picture":"scene", "save_material":"source",
}


class NeedsInput(ValueError):
    """Recoverable missing information. Contains field names, never field values."""


# Only closed navigation terms can pass between a private focus and a room action.
MAP_WORDS=frozenset(("阳台观景窗 躺椅 花盆 书桌 衣柜 洗手台 马桶 淋浴 洗衣机 画廊墙 餐桌 饮水机 电视 茶几 沙发 书架 "
    "冰箱 水槽 灶台 鞋柜 卧床 圣诞树 水晶球 菜园 西草地 后草坡 木台 伞座 熟食店 暖柜 甜品店 甜品柜 全景窗 海底长椅 玻璃楼梯 花丛 树").split())
def direction_target(action,text):
    if not isinstance(text,str) or len(text)>60:return False
    if action=="turn":
        m=re.fullmatch(r"at +(\S+)",text)
        if m:return m[1] in MAP_WORDS
        return bool(re.fullmatch(r"(?:back|front|(?:left|right|up|down)(?: +\d{1,3}(?:\.\d{1,3})?)?|to +-?\d{1,3}(?:\.\d{1,3})?(?: +-?\d{1,2}(?:\.\d{1,3})?)?)",text))
    if action=="wander":
        m=re.fullmatch(r"(?:near +(\S+)|around +(\S+) +(?:left|right|behind))",text)
        if m:return (m[1] or m[2]) in MAP_WORDS
        return bool(re.fullmatch(r"(?:resume|(?:forward|back|left|right) +\d{1,2}(?:\.\d{1,3})?|-?\d{1,3}(?:\.\d{1,6})? *[,，] *-?\d{1,3}(?:\.\d{1,6})?)",text))
    return False

def require_inputs(tool, args):
    fields = REQUIRED.get(tool,"").split()
    if tool=="drawer" and args.get("action")=="read":
        fields.append("name")
    if tool=="drawer" and args.get("action") in ("write","append"):
        fields += ["name","content"]
    if tool=="room_activity" and args.get("action") in (
            "wander","turn","use","go","clip","remember","garden_resume","garden_drop","change_outfit","switch_outfit","take_snack","snack_eat","buy_dessert","shop_buy","eat_dessert","buy_meal","eat_meal"):
        fields.append("target")
    missing = [k for k in fields if args.get(k) is None or isinstance(args[k],str) and not args[k].strip()]
    if missing:
        raise NeedsInput(TOOLS[tool].label + "还缺 " + "、".join(missing) + "，本次未执行。可以补充、改选或休息。")


def make_choice(tool, args, today, *, sample=None):
    if not isinstance(tool, str) or tool not in TOOLS or not isinstance(args, dict):
        raise ValueError("tool_not_allowed")
    spec = TOOLS[tool]
    if set(args) - set(spec.fields.split()):
        raise ValueError("unexpected_arguments")
    args = dict(args)
    require_inputs(tool,args)
    for name, value in args.items():
        if name in ("limit", "seconds", "friends_only"):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("invalid_number")
            if name == "friends_only" and value not in (0, 1):
                raise ValueError("invalid_visibility")
        elif name == "share_with_dad":
            if isinstance(value, bool):
                args[name] = value
            elif isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0", "是", "否"):
                args[name] = value.strip().lower() in ("true", "1", "是")
            else:
                raise ValueError("invalid_share_flag")
        else:
            if not isinstance(value, str) or len(value) > 20000 or has_credentials(value):
                raise ValueError("invalid_text")
            args[name] = value.strip()

    label, identity, bvids = spec.label, (tool,), ()
    if tool == "drawer":
        action = args.setdefault("action", "list")
        name = args.get("name", "")
        if action not in ("list", "read", "write", "append") or (action != "list" and not FILE_NAME.fullmatch(name)):
            raise ValueError("invalid_drawer_action")
        # 2026-11-08：写/追加抽屉要按「内容」区分身份，否则连着往清单里加两条，
        # 第二条会被当成「刚做过同一件事」挡掉——她自己的清单就没法自己填了。
        content_key = fingerprint(("content", args.get("content", ""))) if action in ("write", "append") else ""
        identity = ("drawer", "edit" if action in ("write", "append") else action, name.casefold(), content_key)
        label = {"list": "翻抽屉目录", "read": "读抽屉文件", "write": "写抽屉文件", "append": "追加抽屉文件"}[action]
    elif tool == "bili_check_inbox":
        kind = args.setdefault("kind", "all")
        if kind not in ("all", "reply", "at", "dm"):
            raise ValueError("invalid_inbox_kind")
        identity = (tool, kind)
    elif tool == "bili_continue":
        if not sample:
            raise ValueError("no_completed_sample")
        args["sample_id"] = sample["round"]
        identity = (tool, sample["round"])
        label += f" · {sample['target']}"
        if BV.fullmatch(sample["target"]):
            bvids = (sample["target"],)
    elif tool == "bili_browse":
        target, source, mode = args.get("target", ""), args.get("source", ""), args.get("mode", "")
        if len(target) > 60 or source not in ("", "home", "hot", "search") or mode not in ("", "sample", "end"):
            raise ValueError("invalid_bili_selection")
        if ((source in ("home", "hot") and target) or (source == "search" and not target)):
            raise ValueError("invalid_bili_topic")
        bvids = (target,) if BV.fullmatch(target) and not source else ()
        if mode:
            label = "试播 B 站" if mode == "sample" else "播放 B 站到片尾"
            if bvids:
                label += f" · {target}"
            page = source or ("home" if not target else "")
            identity = ("bili_play", page, normal(target), mode)
        elif bvids:
            return Choice(tool, args, video_key(target), f"{label} · {target}", bvids)
        else:
            identity = (tool, source, normal(target)) if source else (tool, normal(target))
    elif tool.startswith("bili_"):
        target = args.get("bvid", "")
        if not BV.fullmatch(target):
            raise ValueError("invalid_bvid_or_topic")
        label += f" · {target}"
        if tool in ("bili_look", "bili_comments"):
            bvids = (target,)
        if tool in ("bili_comment", "bili_reply"):
            identity = (tool, target, args.get("comment_id", ""), normal(args.get("text", "")))
        else:
            identity = (tool, target, args.get("comment_id", ""))
    elif tool == "web_research":
        query = args.get("query", "")
        if not 1 <= len(query) <= 128 or PUBLIC_PRIVATE_DATA.search(query):
            raise ValueError("invalid_query")
        identity = (tool, normal(query))
    elif tool == "numen_vision":
        focus = args.get("focus", "")
        if len(focus) > 160:
            raise ValueError("invalid_vision_focus")
        identity = (tool, normal(focus))
    elif tool == "room_activity":
        action,target=args.get("action",""),args.get("target","")
        if args.get("wait","finish") not in ("finish","check"):
            raise ValueError("invalid_room_wait")
        if action not in {"window","boil","brew","brew_cocoa","make_tea","make_cocoa","sip","tea_window","cocoa_window","serve_owner","take_snack","eat_snack","snack_eat","buy_dessert","shop_buy","eat_dessert","buy_meal","eat_meal","change_outfit","switch_outfit","tree_light","snow_globe","stop","wake","sleep","toilet","use","garden_care","garden_resume","garden_drop","whale_lamp","lamp_on","lamp_off","wander","turn","go","clip","look","recall","remember","status"} or len(target)>120:
            raise ValueError("invalid_room_action")
        if action in ("wander","turn") and target and not direction_target(action,target):
            raise ValueError("invalid_room_direction")
        if action=="stop" and target and not re.fullmatch(r"[a-f0-9]{12}",target):
            raise ValueError("invalid_room_route")
        if action=="use" and not re.fullmatch(r"[a-z_]+/[a-z0-9_]+",target):
            raise ValueError("invalid_room_use")
        if action in ("garden_resume","garden_drop") and not re.fullmatch(r"garden-[1-9][0-9]{0,18}",target):
            raise ValueError("invalid_garden_target")
        if action=="tree_light":
            raw_t=target.strip()
            low_t=raw_t.lower()
            if not raw_t or raw_t in ("切换","换模式") or low_t in ("toggle","cycle","next"):
                target=""
            else:
                target={
                    "twinkle":"twinkle","blink":"twinkle","sparkle":"twinkle","starlight":"twinkle",
                    "闪烁":"twinkle","星光":"twinkle","星光闪烁":"twinkle","闪":"twinkle","闪灯":"twinkle",
                    "steady":"steady","warm":"steady","on":"steady",
                    "常亮":"steady","暖光":"steady","暖光常亮":"steady","开":"steady","开灯":"steady","亮":"steady",
                    "off":"off","close":"off",
                    "关":"off","关灯":"off","熄灭":"off","灭":"off",
                }.get(raw_t, {
                    "twinkle":"twinkle","blink":"twinkle","sparkle":"twinkle","starlight":"twinkle",
                    "steady":"steady","warm":"steady","on":"steady",
                    "off":"off","close":"off",
                }.get(low_t, ""))
                if target not in {"twinkle","steady","off"}:
                    raise ValueError("invalid_tree_light_target")
            args["target"]=target
        if action=="snow_globe":
            raw_g=target.strip()
            low_g=raw_g.lower()
            if not raw_g:
                target=""
            else:
                target={
                    "play":"play","wind":"play","start":"play","on":"play",
                    "摇":"play","摇雪花":"play","摇一摇":"play","上发条":"play","拧发条":"play","放八音盒":"play","播放":"play","放音乐":"play",
                    "shake":"shake","snow":"shake",
                    "轻摇":"shake","只摇雪花":"shake","飘雪":"shake","下雪":"shake",
                    "stop":"stop","pause":"stop","off":"stop",
                    "停":"stop","停止":"stop","停下来":"stop","关":"stop","关掉":"stop",
                    "silent_night":"silent_night","silentnight":"silent_night","silent night":"silent_night","平安夜":"silent_night","《平安夜》":"silent_night",
                    "merry_christmas":"merry_christmas","merrychristmas":"merry_christmas","merry christmas":"merry_christmas","圣诞快乐":"merry_christmas","《圣诞快乐》":"merry_christmas","祝你圣诞快乐":"merry_christmas",
                    "jingle_bells":"jingle_bells","jinglebells":"jingle_bells","jingle bells":"jingle_bells","铃儿响叮当":"jingle_bells","《铃儿响叮当》":"jingle_bells","叮叮当":"jingle_bells",
                }.get(raw_g, {
                    "play":"play","wind":"play","start":"play","on":"play",
                    "shake":"shake","snow":"shake",
                    "stop":"stop","pause":"stop","off":"stop",
                    "silent_night":"silent_night","silentnight":"silent_night","silent night":"silent_night",
                    "merry_christmas":"merry_christmas","merrychristmas":"merry_christmas","merry christmas":"merry_christmas",
                    "jingle_bells":"jingle_bells","jinglebells":"jingle_bells","jingle bells":"jingle_bells",
                }.get(low_g, ""))
                if target not in {"play","shake","stop","silent_night","merry_christmas","jingle_bells"}:
                    raise ValueError("invalid_snow_globe_target")
            args["target"]=target
        if action in ("take_snack","snack_eat"):
            target={
                "小鱼干":"fish","薯片":"chips","巧克力":"chocolate","大白兔奶糖":"rabbit","大白兔":"rabbit","奶糖":"rabbit",
                "海苔":"seaweed","脆海苔":"seaweed","脆脆的海苔":"seaweed","海苔（脆脆的）":"seaweed","海苔片":"seaweed","烤海苔":"seaweed","紫菜":"seaweed",
                "布丁":"pudding","凉布丁":"pudding","凉的布丁":"pudding","布丁（凉的）":"pudding","焦糖布丁":"pudding","小布丁":"pudding",
                "strawberry_crepe":"strawberry_crepe","crepe":"strawberry_crepe","mille_crepe":"strawberry_crepe",
                "草莓千层":"strawberry_crepe","草莓千层蛋糕":"strawberry_crepe","千层":"strawberry_crepe","千层蛋糕":"strawberry_crepe",
            }.get(target.strip(), target.strip().lower())
            if target not in {"fish","chips","chocolate","rabbit","seaweed","pudding","strawberry_crepe"}:
                raise ValueError("invalid_snack_target")
            args["target"]=target
        if action in ("buy_dessert","shop_buy","eat_dessert","buy_meal","eat_meal"):
            raw_d=target.strip()
            target={
                "strawberry_cake":"strawberry_cake","cake":"strawberry_cake","草莓味蛋糕":"strawberry_cake","草莓蛋糕":"strawberry_cake","草莓奶油蛋糕":"strawberry_cake","奶油蛋糕":"strawberry_cake","蛋糕":"strawberry_cake",
                "egg_tart":"egg_tart","tart":"egg_tart","eggtart":"egg_tart","蛋挞":"egg_tart","葡式蛋挞":"egg_tart","烤蛋挞":"egg_tart","现烤蛋挞":"egg_tart",
                "饺子":"dumplings","水饺":"dumplings","热饺子":"dumplings","jiaozi":"dumplings","dumpling":"dumplings","dumplings":"dumplings",
                "whale_cookie":"whale_cookie","鲸尾曲奇":"whale_cookie","鲸鱼曲奇":"whale_cookie","曲奇":"whale_cookie","饼干":"whale_cookie","黄油曲奇":"whale_cookie","cookie":"whale_cookie",
                "salt_bagel":"salt_bagel","海盐贝果":"salt_bagel","贝果":"salt_bagel","海盐面包":"salt_bagel","bagel":"salt_bagel",
                "croissant":"croissant","蜂蜜可颂":"croissant","可颂":"croissant","牛角包":"croissant","蜂蜜牛角包":"croissant",
                "matcha_mochi":"matcha_mochi","抹茶大福":"matcha_mochi","大福":"matcha_mochi","抹茶麻薯":"matcha_mochi","麻薯":"matcha_mochi","mochi":"matcha_mochi",
                "blueberry_donut":"blueberry_donut","蓝莓甜甜圈":"blueberry_donut","甜甜圈":"blueberry_donut","蓝莓圈":"blueberry_donut","donut":"blueberry_donut",
                "mango_ice":"mango_ice","芒果冰淇淋":"mango_ice","冰淇淋":"mango_ice","芒果冰":"mango_ice","冰激凌":"mango_ice","芒果冰激凌":"mango_ice","ice_cream":"mango_ice",
                "peach_yogurt":"peach_yogurt","蜜桃酸奶杯":"peach_yogurt","桃子酸奶":"peach_yogurt","蜜桃酸奶":"peach_yogurt","酸奶":"peach_yogurt","酸奶杯":"peach_yogurt","yogurt":"peach_yogurt",
                "shrimp_rice":"shrimp_rice","鲜虾饭团":"shrimp_rice","饭团":"shrimp_rice","虾仁饭团":"shrimp_rice","虾饭团":"shrimp_rice","onigiri":"shrimp_rice",
                "cheese_sandwich":"cheese_sandwich","芝士三明治":"cheese_sandwich","三明治":"cheese_sandwich","芝士吐司":"cheese_sandwich","奶酪三明治":"cheese_sandwich","sandwich":"cheese_sandwich",
                "chongqing_noodles":"chongqing_noodles","chongqing_beef_noodles":"chongqing_noodles","beef_noodles":"chongqing_noodles","noodles":"chongqing_noodles","重庆小面（牛肉）":"chongqing_noodles","重庆小面(牛肉)":"chongqing_noodles","重庆牛肉小面":"chongqing_noodles","牛肉重庆小面":"chongqing_noodles","牛肉小面":"chongqing_noodles","重庆小面":"chongqing_noodles","牛肉面":"chongqing_noodles","小面":"chongqing_noodles",
                "脆皮烧鸭饭":"duck_rice","烧鸭饭":"duck_rice","烧鸭":"duck_rice",
                "蜜汁叉烧":"char_siu","叉烧":"char_siu","蜜汁叉烧肉":"char_siu",
                "葱油鸡腿":"scallion_chicken","鸡腿":"scallion_chicken","葱油鸡":"scallion_chicken",
                "五香卤豆干":"braised_tofu","卤豆干":"braised_tofu","豆干":"braised_tofu","卤香干":"braised_tofu",
            }.get(raw_d, raw_d.lower())
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", target):
                raise ValueError("invalid_dessert_target")
            args["target"]=target
        if action in ("change_outfit","switch_outfit"):
            raw_o=target.strip()
            outfit_aliases={
                "原版":"default","原来":"default","原来那套":"default","蓝白":"default","蓝白裙":"default","女仆裙":"default","蓝白女仆裙":"default","original":"default","maid":"default",
                "新衣服":"claude_hoodie","卫衣":"claude_hoodie","小黄花":"claude_hoodie","小黄花卫衣":"claude_hoodie","小黄花卫衣套":"claude_hoodie","米白卫衣":"claude_hoodie","claude":"claude_hoodie","hoodie":"claude_hoodie","new":"claude_hoodie",
                "雪落鲸背":"snow_whale","冬夜暖光":"snow_whale","雪落鲸背（冬夜暖光）":"snow_whale","雪落鲸背(冬夜暖光)":"snow_whale","冬装":"snow_whale","冬日雪花":"snow_whale","冬日雪花套":"snow_whale","雪花冬装":"snow_whale","蓝白冬装":"snow_whale","毛绒冬装":"snow_whale","贝雷帽冬装":"snow_whale","winter":"snow_whale","snow":"snow_whale","winter_snow":"snow_whale","snow_whale":"snow_whale",
                "春和景明-百褶藏鲸":"song_whale","春和景明·百褶藏鲸":"song_whale","春和景明百褶藏鲸":"song_whale","百褶藏鲸":"song_whale","春和景明":"song_whale","宋韵寻鲸":"song_whale","宋韵寻鲸（春和景明）":"song_whale","宋韵寻鲸(春和景明)":"song_whale","汉服":"song_whale","宋制汉服":"song_whale","宋制":"song_whale","宋韵":"song_whale","褙子":"song_whale","花灯汉服":"song_whale","古装":"song_whale","song_whale":"song_whale","song_hanfu":"song_whale","hanfu":"song_whale","song":"song_whale",
                "xmas_cloak":"xmas_cloak","christmas":"xmas_cloak","xmas":"xmas_cloak","christmas_cloak":"xmas_cloak","糖霜小鲸":"xmas_cloak","红白圣诞小斗篷":"xmas_cloak","圣诞小斗篷":"xmas_cloak","圣诞斗篷":"xmas_cloak","圣诞装":"xmas_cloak","圣诞新衣":"xmas_cloak","圣诞冬日新衣":"xmas_cloak","圣诞小鲸斗篷":"xmas_cloak","红白斗篷":"xmas_cloak","红白圣诞裙":"xmas_cloak","圣诞斗篷裙":"xmas_cloak",
                "fluff_whale":"fluff_whale","fluff":"fluff_whale","sweater":"fluff_whale","knit":"fluff_whale","雪绒鲸":"fluff_whale","雪绒":"fluff_whale","针织毛衣":"fluff_whale","斜领毛衣":"fluff_whale","米白毛衣":"fluff_whale","白毛衣":"fluff_whale","毛衣":"fluff_whale","毛线帽":"fluff_whale","粗针织":"fluff_whale","毛边短靴":"fluff_whale",
            }
            target=outfit_aliases.get(raw_o, outfit_aliases.get(raw_o.lower(), raw_o.lower()))
            if target not in {"default","claude_hoodie","snow_whale","song_whale","xmas_cloak","fluff_whale"}:
                raise ValueError("invalid_outfit_target")
            args["target"]=target
        args["action"]=action
        identity=(tool,action,target)
        label += " · "+action+(f"({target})" if target and action in ("wander","turn","use","take_snack","snack_eat","buy_dessert","shop_buy","eat_dessert","buy_meal","eat_meal","change_outfit","switch_outfit","garden_resume","garden_drop","tree_light","snow_globe") else "")
    elif tool == "workspace_work":
        goal = args.get("goal", "")
        if not 1 <= len(goal) <= 200 or not any(c.isalnum() for c in goal) or any(
                unicodedata.category(c).startswith("C") for c in goal):
            raise ValueError("invalid_workspace_goal")
        identity = (tool, normal(goal))
    elif tool in ("write_diary", "read_diary"):
        day = date.fromisoformat(args.get("day") or today).isoformat()
        if tool == "read_diary":
            args["day"] = day
        identity = (tool, day)
        label += f" · {day}"
    elif tool in ("post_qzone", "reply_comment"):
        if PUBLIC_PRIVATE_DATA.search(args.get("content", "")):
            raise ValueError("private_path")
        identity = (tool, normal(args.get("content", ""))) if tool == "post_qzone" else (
            tool, args.get("tid", ""), args.get("comment_id", ""), normal(args.get("content", "")))
    elif tool == "paint_picture":
        title = args.get("title", "")
        reason = args.get("reason", "")
        scene = args.get("scene", "")
        ref_img = args.get("reference_image", "")
        ref_mode = args.get("reference_mode", "").lower()
        if (not 1 <= len(scene) <= 500 or len(title) > 40 or len(reason) > 200
                or len(ref_img) > 200 or ref_mode not in ("", "edit", "sketch")
                or PUBLIC_PRIVATE_DATA.search(scene)):
            raise ValueError("invalid_paint_args")
        if ref_mode:
            args["reference_mode"] = ref_mode
        args.setdefault("share_with_dad", False)
        if title:
            label += f" · {title}"
        identity = (tool, normal(title), normal(scene), normal(ref_img))
    elif tool == "save_material":
        source = args.get("source", "")
        title = args.get("title", "")
        note = args.get("note", "")
        if not 1 <= len(source) <= 500 or len(title) > 40 or len(note) > 200:
            raise ValueError("invalid_material_args")
        if title:
            label += f" · {title}"
        identity = (tool, normal(title), normal(source))
    elif tool in ("send_sticker", "view_sticker"):
        identity = (tool, args.get("name", "").casefold())
    elif tool not in ("pc_watch", "read_qzone", "read_qzone_comments", "browse_album"):
        identity = (tool, {key: normal(value) for key, value in sorted(args.items()) if isinstance(value, str) and value})
    return Choice(tool, args, fingerprint(identity), label, bvids)


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    detail: str = ""
    evidence: str = ""
    diary_day: str = ""
    cause: str = ""

    def __post_init__(self):
        if self.status not in ("done", "idle", "partial", "uncertain"):
            raise ValueError("invalid_tool_status")
        if self.cause not in ("completed", "progress", "empty", "declined", "waiting", "guard",
                               "foreground", "technical", "unconfirmed"):
            object.__setattr__(self, "cause", {"done":"completed","partial":"progress",
                                               "idle":"waiting","uncertain":"unconfirmed"}[self.status])


async def run_choice(choice, service, event, *, resume_id=None, exclude_bvids=(), playback_request=None):
    spec = TOOLS[choice.tool]
    method = getattr(service, spec.method, None)
    if not method:
        return Outcome("idle", "现有工具不可用")
    args = dict(choice.args)
    try:
        require_inputs(choice.tool,args)
    except NeedsInput as exc:
        return Outcome("idle",str(exc),cause="waiting")
    if choice.tool in ("web_research", "workspace_work", "room_activity"):
        value = await method(event.own_time, **args)
        status = value.get("status")
        if status not in ("done", "partial", "idle", "uncertain"):
            return Outcome("idle", "工具没有返回可核对的状态", cause="technical")
        return Outcome(status, value["reason"], excerpt(value.get("detail", ""), 1000), cause=value.get("cause"))
    if choice.tool == "bili_check_inbox":
        value = await method(event, **args)
        return Outcome(value["status"], value["reason"], cause=value.get("cause"))
    if choice.tool in ("bili_browse", "bili_continue"):
        if playback_request is not None:
            args["request_id"] = playback_request
        value = await method(event, **args, resume_id=resume_id, exclude_bvids=exclude_bvids)
        counts = []
        for field, name in (("candidates", "候选"), ("reads", "读到正文")):
            count = value.get(field)
            if type(count) is int and count >= 0:
                counts.append(f"{name}{count}条")

        def bili_outcome(status, reason, detail="", cause=""):
            state = value.get("status")
            if value.get("uncertain"):
                cause = "unconfirmed"
            elif state in ("failed_silent", "model_output_invalid", "close_incomplete", "invalid_selection"):
                cause = "technical"
            elif state in ("paused", "interrupted", "stopped"):
                cause = "foreground"
            return Outcome(status, reason, detail, "，".join(counts), cause=cause)

        played = bool(value.get("played"))
        progress = played or value.get("reads") or value.get("interacted")
        if value.get("uncertain"):
            return bili_outcome("partial" if progress else "uncertain", "B 站写入结果待确认")
        status = value.get("status")
        play_state = value.get("play_state")
        media = excerpt(value.get("playback", ""), 1000)
        if play_state:
            complete = play_state in ("sampled", "finished")
            if played and complete and value.get("play_history") == "confirmed":
                return bili_outcome("done", "官网播放器实播，B 站历史已确认", media)
            if played and complete:
                return bili_outcome("partial", "官网播放器实播，B 站历史待确认", media)
            reason = "播放器实播未完成" if played else "播放器未开始有效播放"
            return bili_outcome("partial" if progress else "idle", reason, media)
        if played:
            return bili_outcome("done" if status == "finished" else "partial", "官网播放器实际播放", media)
        reason = {"failed_silent": "B 站处理发生异常",
                  "model_output_invalid": "B 站选片模型没有返回有效决定",
                  "public_access_blocked": "公开访问受限，没有读到可用材料",
                  "partial_access_blocked": "已保留公开材料；部分字段受限，这轮停止请求",
                  "paused": "先停下来回复主人，可以续原轮",
                  "busy": "已有 B 站任务正在运行或暂停，实播安排仍待处理",
                  "request_expired": "这项实播安排已失效",
                  "sample_expired": "已完成的试看发生变化，未接着播放",
                  "playback_unavailable": "B 站首页或该类影片当前无法实播",
                  "invalid_selection": "需要明确的页面、公开主题或视频编号",
                  "page_unavailable": "账号首页当前不可用",
                  "daily_round_cap": "今天刷视频的 20 轮已经用满，明天再刷",
                  "close_incomplete": "最后的决定或核对未完成"}.get(status)
        if choice.tool == "bili_continue" or value.get("playback_requested") or args.get("mode"):
            return bili_outcome("partial" if progress else "idle",
                           reason or value.get("playback_note") or "本轮未启动播放器")
        if value.get("interacted") and not value.get("reads"):
            return bili_outcome("done" if status == "finished" else "partial", "B 站互动有回执，本轮没有读到正文")
        if status == "finished" and value.get("reads"):
            return bili_outcome("done", "完成这一轮公开阅读", ", ".join(value.get("bvids", ())))
        if value.get("reads"):
            return bili_outcome("partial", reason or "读到部分公开材料", ", ".join(value.get("bvids", ())))
        if status == "finished" and value.get("candidates") == 0:
            return bili_outcome("done", "查询结束，没有候选，也没有阅读或播放", cause="empty")
        return bili_outcome("idle", reason or ("只取得候选，没读到可用材料" if value.get("candidates") else "这轮没有读到可用材料"))
    if choice.tool == "send_sticker" or choice.tool=="post_qzone" and args.get("image"):
        try:
            image=sticker_path(args.get("image") if choice.tool=="post_qzone" else args.get("name",""))
        except ValueError as exc:
            if str(exc) not in ("invalid_sticker","unknown_sticker","missing_sticker"):
                return Outcome("idle","表情索引不可读，未发送",cause="technical")
            return Outcome("idle","没有找到对应表情，未发送。可用 list_stickers 选已有文件名，发说说也可自行改成纯文字。",cause="waiting")
        except OSError:
            return Outcome("idle","表情库暂时无法读取，未发送",cause="technical")
        if choice.tool == "post_qzone":
            args["image"] = str(image)
    value = await method(event, **args)
    detail_limit = 6000 if choice.tool in ("read_qzone_comments", "bili_comments", "browse_album", "browse_materials") else 2000
    if not isinstance(value, str) or not (detail := excerpt(value.strip(), detail_limit)):
        return Outcome("idle", "工具没有返回可用内容", cause="technical")
    if (choice.tool == "write_to_mom" and detail.startswith(("信未投。","这封刚写过"))
            or choice.tool == "write_diary" and detail.startswith("日记未写。")):
        return Outcome("idle", detail, detail, cause="guard")
    if detail.startswith(NO_MATCH.get(choice.tool, ())):
        return Outcome("done", "查询完成，没有匹配结果", detail, cause="empty")
    if choice.tool == "read_diary":
        day = args["day"]
        header, sep, body = value.partition("\n\n")
        if header.startswith(f"（下面是 {day} 那天的日记原文，") and sep and body.strip():
            return Outcome("done", "已读到日记正文", detail, "已读，暂无摘要", day)
        if detail == f"{day} 那天没写日记。" or (header.startswith(f"（下面是 {day} 那天的日记原文，") and sep and not body.strip()):
            return Outcome("done", "已查询当天日记，没有可读正文", cause="empty")
        return Outcome("idle", "日记读取未获确认", cause="technical")
    if ((choice.tool=="write_to_mom" and detail.startswith("信纸写入结果待核对"))
            or (choice.tool=="remember" and detail.startswith(("记忆写入没有拿到完整回执","屏幕观察写入结果待核对")))):
        return Outcome("uncertain", "保存结果待核对，先查看原记录", detail)
    if (choice.tool=="paint_picture" and detail.startswith("图片已保存，画册登记待核对")
            or choice.tool=="save_material" and detail.startswith("素材图片已保存，素材目录登记待核对")):
        return Outcome("partial", "图片文件已保存，目录登记待核对", detail, "图片已保存，登记未确认", cause="unconfirmed")
    if choice.tool=="paint_picture" and detail.startswith("这次没能确认图片已保存。"):
        # 只给本轮行动流水写固定结果，异常正文、临时链接和画面描述都不入账。
        notes = []
        for phrase, label in (
            ("等候出图超时", "等候出图超时"),
            ("代理虚拟 IP", "代理虚拟地址阻止下载"),
            ("代理下无法确认", "代理下未能确认真实公网地址"),
            ("未通过安全检查", "图片地址未通过安全检查"),
            ("图片跳转次数过多", "图片跳转过多"),
            ("无法解析图片地址", "图片地址解析失败"),
            ("图片下载超时", "下载超时"),
            ("图片下载连接失败", "下载连接失败"),
            ("图片服务器未返回", "图片服务器未返回成图"),
            ("图片大小不符合", "图片大小未通过检查"),
            ("图片传输格式", "不支持图片传输格式"),
            ("本阶段可用时间已用完", "画笔等待时间用完"),
            ("生成服务请求超时", "画笔请求超时"),
            ("生成服务返回错误", "生成服务报错"),
            ("生成服务响应无法解析", "出图响应无法解析"),
        ):
            if phrase in detail:
                notes.append(label)
        reason = "，".join(notes) if notes else "画笔没有取得可用结果"
        return Outcome("idle",reason+"，未确认保存，未分享",detail,cause="technical")
    if (choice.tool=="paint_picture" and detail.startswith(("画笔本次等待时间已用完","这次没能确认图片已保存"))
            or choice.tool=="pc_watch" and detail.startswith(("录屏没成功","看屏幕失败","录到了，但抽帧失败"))
            or choice.tool=="recall" and detail.startswith("记忆文件没读完整")):
        return Outcome("idle","未取得可用结果", detail, cause="technical")
    if choice.tool == "paint_picture" and detail.startswith("画好了：《"):
        first_line = detail.splitlines()[0]
        wants_share = args.get("share_with_dad") is True
        if wants_share and getattr(event.own_time,"delivery_confirmed",False):
            share_tag = "已发给爹"
        elif wants_share and ("发给爹的结果待确认" in first_line or "已把这张画发给爹看了" in first_line):
            share_tag = "发给爹结果待确认"
        else:
            share_tag = "收进画册未发给爹"
        review, ref_tag = "", ""
        for ln in detail.splitlines():
            if ln.startswith("【参考素材】"):
                ref_tag = ln.removeprefix("【参考素材】").strip()[:40]
            elif ln.startswith("【自己看一眼的实际画面】"):
                review = ln.removeprefix("【自己看一眼的实际画面】").strip()[:90]
        parts = [share_tag]
        if ref_tag and ref_tag not in review:
            parts.append(f"参考{ref_tag}")
        reviewed = bool(review and "本次看图复盘未成功" not in detail and "【复盘状态】未确认" not in detail)
        parts.append(f"实际画面：{review}" if reviewed else "画面未核实")
        evidence = "｜".join(parts)
        if share_tag == "发给爹结果待确认":
            return Outcome("partial", "画已收进画册，发给爹结果待核对", detail, evidence, cause="unconfirmed")
        return Outcome("done", "画好了并完成看图复盘" if reviewed else "已收进画册，画面还没核实", detail, evidence)
    if choice.tool == "save_material" and detail.startswith("收进素材库了：《"):
        summary = ""
        for ln in detail.splitlines():
            if ln.startswith("【自己看一眼的素材画面】"):
                summary = ln.removeprefix("【自己看一眼的素材画面】").strip()[:90]
                break
        if not summary or "本次看图识别未成功" in detail or "【识别状态】未确认" in detail:
            return Outcome("done", "已收进素材库，画面还没核实", detail, "素材已保存｜画面未核实")
        evidence = f"已收进素材库｜画面：{summary}" if summary else "已收进素材库"
        return Outcome("done", "已收进素材库并完成看图识别", detail, evidence)
    success = spec.success
    if (choice.tool in ("post_qzone","reply_comment","send_sticker","say_to_owner",
                        "bili_comment","bili_reply","mark_screen")
            and detail.startswith(success) and not getattr(event.own_time,"delivery_confirmed",False)):
        return Outcome("uncertain", "只有文字提示，未取得对应的发送回执，先核对再决定")
    if choice.tool == "reply_comment" and detail.startswith((
        "留言结果待确认",
        "同一说说和评论的留言正在发送或待核对",
        "这条评论上一条留言正在发送或结果待确认",
    )):
        return Outcome("uncertain", "空间留言结果待核对，别重发", detail)
    if (choice.tool in ("bili_comment", "bili_reply")
            and not detail.startswith(success)
            and ("结果待确认" in detail or "结果待核对" in detail)):
        return Outcome("uncertain", "B 站评论或回复结果待核对，别重发", detail)
    if choice.tool == "post_qzone" and detail.startswith("说说结果待核对"):
        return Outcome("uncertain", "空间说说结果待核对，别重发", detail)
    if choice.tool == "drawer":
        action = args["action"]
        if ((action == "list" and detail.startswith("抽屉是空的。")) or
                (action == "read" and detail == f"抽屉里没有「{args['name']}」。")):
            return Outcome("done", "查询了抽屉，没有匹配笔记", cause="empty")
        if detail.startswith("没写成："):
            return Outcome("idle", "抽屉读写异常", cause="technical")
        if action in ("write", "append"):
            success = ("写好了：",)
        elif action == "list":
            success = ("抽屉里有 ",)
        elif detail.startswith(("抽屉里没有", "没写成", "只能放在", "名字只能")):
            return Outcome("idle", "抽屉没有可读内容", detail)
    if choice.tool == "say_to_owner" and not detail.startswith(success):
        flag = getattr(event.own_time, "qq_delivery", "")
        if flag == "failed":
            return Outcome("idle", "QQ 桥接明确返回发送失败", cause="technical")
        if flag == "unknown":
            return Outcome("uncertain", "QQ 发送待核对，别重发")
        return Outcome("idle", "当前条件不允许再次发送", detail, cause="guard")
    if (choice.tool == "read_qzone_comments" and detail.startswith("无法确认当前空间登录账号")):
        return Outcome("idle", "无法确认当前空间账号，未读取", cause="guard")
    if detail.startswith(("翻空间失败", "读评论失败", "没拿到说说列表", "识海暂时画不出来",
                          "手册文件不见了", "写日记失败", "发表情包失败", "发说说失败")):
        return Outcome("idle", "工具返回读取或执行错误", cause="technical")
    if (success and not detail.startswith(success)) or detail.startswith(EMPTY.get(choice.tool, ())):
        return Outcome("idle", "条件不满足或未取得完成回执", detail)
    return Outcome("done", "工具已返回结果", detail)
