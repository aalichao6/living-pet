"""Local Minecraft actions for the bound Numen body."""

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from data.plugins._pet_config import IDS


ACTION_GUIDE = """使用自己的 Numen 身体，遵守当前存档和模组规则。可先 numen_observe，细节查 numen_guide。
位置和状态：numen.status.self() / owner() / world()；numen.task.status()；numen.inv.items()。
寻路：numen.move.to(坐标或实体,{arrive="near",range=3})；也可先 numen.route.plan({to=目标,arrive="use"})，同段脚本再 numen.move.go(plan)。
跟随：先取得主人实体 ID，再 numen.move.follow(owner.id,{distance=3,seconds=15})；路线要能走通。单次靠近主人可直接用 numen_approach。
侦察：numen.scan.entities("hostile",{radius=12})、numen.scan.blocks({"iron_ore"},{radius=16})、numen.scan.block(坐标)、numen.scan.container(坐标)。
挖掘、拾取、钓鱼：numen.work.dig(已核实的坐标)，numen.work.collect({radius=6})，numen.work.fish()。
建造：numen.build.place({{name="cobblestone",pos={x=0,y=64,z=0}}})（换成真实位置）；numen.shape 设计形状，numen.build.diff/raise 检查/施工。
交互：numen.use.block(坐标,{item="minecraft:bucket"})；numen.use.entity(实体ID,{item="minecraft:shears"})；numen.use.item、hit、sleep。
背包：numen.inv.recipes(物品ID)、craft(物品ID,{count=数量})、eat、drop；numen.gear.hold/wear/remove。
容器与机器：走到操作范围后 numen.use.block(坐标)，再 numen.gui.view/put/take/move/quick/close；熔炼可用 numen.inv.smelt。
战斗：先扫描确认怪物的真实实体 ID、位置与装备，再 numen.fight.attack(ID)。采集、种植、驯养、交易、红石与模组机器通常可由放置、物品、实体和界面交互组合完成。
进阶：numen.locate.structure/biome；乘船可用 route 的 boat 模式；已启用的模组联动可查 numen_guide。创造取物仍须模组允许的创造模式。
"""

CORE_GROUPS = (
    "status", "scan", "route", "move", "work", "build", "shape", "fight", "use",
    "gui", "inv", "gear", "locate", "time", "task", "creative",
)
ADDONS = ("kaleidoscope", "tlm", "ysm", "ftbquests")
CORE_SKILLS = (
    "tier_progression", "containers", "combat_basics", "nether_entry", "blaze_rods",
    "ender_pearls", "stronghold_finding", "dragon_combat", "end_game_overview",
    "world_atlas", "building_design",
)
SKILLS = {key: "skills/" + key + "/SKILL.md" for key in CORE_SKILLS} | {
    "kaleidoscope_cooking": "plugins/kaleidoscope/skills/kaleidoscope_cooking/SKILL.md",
    "ftb_quests": "plugins/ftbquests/skills/ftb_quests/SKILL.md",
    "maid_keeping": "plugins/tlm/skills/maid_keeping/SKILL.md",
    "maid_look": "plugins/tlm/skills/maid_look/SKILL.md",
    "ysm_look": "plugins/ysm/skills/ysm_look/SKILL.md",
}
GUIDE = (
    ACTION_GUIDE + "\n内置手册主题：" + "、".join(SKILLS)
    + "。接口帮助示例：numen.move.follow、numen.route.plan、numen.gui、tlm.maid、kaleidoscope.pot。"
)
MAX_SCRIPT = 6000
MAX_RECEIPT = 5000
MAX_NATIVE_CALLS = 10

# A second, game-only scope inside Numen's own instruction-, memory- and time-limited Lua VM.
# The saved environment is reachable only through these closures. Do not expose loading,
# global tables, module editing, chat, memory, or arbitrary MCP.
def _lua_keys(keys):
    return "{" + ",".join(f'["{key}"]=true' for key in keys) + "}"


LUA_GAME_SCOPE = """local _ENV = (function(base, native)
    local groups = %s
    local addons = %s
    return setmetatable({
        numen = setmetatable({}, {
            __index = function(_, key)
                if key == "task" then
                    return {status = native.task.status, stop = native.task.stop}
                end
                if groups[key] then return native[key] end
            end,
            __metatable = false
        }),
        math = math, string = string, table = table, pairs = pairs, ipairs = ipairs,
        next = next, type = type, tostring = tostring, tonumber = tonumber,
        select = select, pcall = pcall, assert = assert, error = error,
        print = print, raise = raise
    }, {
        __index = function(_, key) if addons[key] then return base[key] end end,
        __metatable = false
    })
end)(_ENV, numen)
""" % (_lua_keys(CORE_GROUPS), _lua_keys(ADDONS))

OBSERVE_CODE = """local m = numen.status.self()
local o = numen.status.owner()
local t = numen.task.status()
return {me = m, owner = {online=o.online, same_dimension=o.same_dimension, id=o.id, pos=o.pos,
    distance=o.distance}, task = t}
"""

APPROACH_CODE = """local o = numen.status.owner()
if not o.online or not o.pos then return "JJ_OWNER_OFFLINE" end
if not o.same_dimension then return "JJ_OWNER_DIMENSION" end
if o.distance and o.distance <= 2.5 then return "JJ_ALREADY_NEAR" end
local p = numen.route.plan({to=o.pos, arrive="near", range=2, costs={dig=false,place=false,consent=false}})
if not p.ok then return {status="JJ_NO_PATH", why=p.why} end
local walk = numen.move.go(p)
local latest = numen.status.owner()
if latest.same_dimension and latest.distance and latest.distance <= 3 then
    return {status="JJ_ARRIVED", distance=latest.distance, pos=walk.pos}
end
return {status="JJ_NOT_NEAR", distance=latest.distance, pos=walk.pos}
"""

STOP_CODE = """local active = numen.task.status()
if not active.task_id then return "JJ_IDLE" end
numen.task.stop(active.task_id)
return "JJ_STOPPED"
"""

STATUS_CODE = """local m = numen.status.self()
local t = numen.task.status()
return string.format("位置 %.1f, %.1f, %.1f，生命 %.1f；身体任务：%s。",
    m.pos.x, m.pos.y, m.pos.z, m.hp, t.task or "空闲")
"""

OWNER_APPROACH = {
    "到我这里来", "到我这儿来", "到我这来", "来我这里", "来我身边", "走过来", "过来",
    "走到我旁边", "走到我身边", "到我身边", "过来一下", "走过来吧", "来我旁边",
}
OWNER_STOP = {"停", "停下", "停一下", "停止行动", "停止游戏行动", "别动", "别动了", "先停下", "停止自由活动", "暂停自由活动"}
OWNER_STATUS = {"行动状态", "游戏状态", "游戏行动状态", "报位置"}
OWNER_FREEPLAY = {"自由活动", "开始自由活动", "继续自由活动", "恢复自由活动"}


def owner_command(query):
    names = "|".join(re.escape(n) for n in sorted(IDS.wake_names, key=len, reverse=True)) if IDS.wake_names else re.escape(IDS.bot_name)
    text = re.sub(rf"^(?:(?:{names})[，,、 ]+|请)", "", query.strip()).rstrip("。！!？?，, ")
    if text in OWNER_APPROACH:
        return "approach"
    if text in OWNER_STOP:
        return "stop"
    if text in OWNER_STATUS:
        return "status"
    if text in OWNER_FREEPLAY:
        return "freeplay"
    return None


def game_script(code):
    if (
        not isinstance(code, str) or not code.strip() or len(code) > MAX_SCRIPT
        or any(ord(c) < 32 and c not in "\t\n\r" for c in code)
    ):
        raise ValueError("动作脚本须为 1–6000 字的游戏 Lua。")
    return LUA_GAME_SCOPE + code + "\n"


def guide_topic(topic):
    if not isinstance(topic, str):
        return None
    value = topic.strip().lower()
    if value in ("", "总览", "overview", "list"):
        return "overview"
    if value in SKILLS:
        return value
    if re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,3}", value):
        parts = value.split(".")
        if parts[0] in ADDONS or (parts[0] == "numen" and parts[1] in CORE_GROUPS):
            return value
    return None


def skill_text(pack, name):
    # Only read built-in skills from this pack, never a model-supplied file path.
    paths = list((Path(pack) / "mods").glob("*numen-forge-1.20.1-0.1.4.1-all.jar"))
    if len(paths) != 1:
        return "没有找到对应版本的 Numen 内置手册。"
    try:
        with ZipFile(paths[0]) as source, source.open(SKILLS[name]) as entry:
            data = entry.read(11_000).decode("utf-8", errors="replace")
        return data
    except (OSError, KeyError, BadZipFile):
        return "这个模组手册当前不可读。"


@dataclass(frozen=True)
class Receipt:
    ok: bool
    text: str
    uncertain: bool = False

    def as_tool(self):
        label = "未获确认" if self.uncertain else "程序有回执" if self.ok else "程序失败"
        return f"【{label}】\n" + self.text[:MAX_RECEIPT]


def _marker(receipt, *names):
    if not receipt.ok:
        return None
    # Only use for our own fixed scripts; never infer action success from arbitrary Lua output.
    result = receipt.text.partition("\nreturned: ")[2].splitlines()
    if not result:
        return None
    for name in names:
        if re.search(r'(?:"' + name + r'"|' + name + r')(?=[" ,}]|$)', result[0]):
            return name
    return None


def approach_reply(receipt):
    return {
        "JJ_OWNER_OFFLINE": "我没找到你在线的位置，没走。",
        "JJ_OWNER_DIMENSION": "咱俩不在同一个维度，我没法直接走到你身边。",
        "JJ_ALREADY_NEAR": "我已经在你旁边了。",
        "JJ_NO_PATH": "我找到你了，但没有能直接走过去的路。",
        "JJ_ARRIVED": "我走到你旁边了。",
        "JJ_NOT_NEAR": "我走了一段，但还没到你身边。",
    }.get(
        _marker(receipt, "JJ_OWNER_OFFLINE", "JJ_OWNER_DIMENSION", "JJ_ALREADY_NEAR",
                "JJ_NO_PATH", "JJ_ARRIVED", "JJ_NOT_NEAR"),
        "游戏没确认我走到你身边。把存档恢复运行后，可以先发「行动状态」看看。"
        if receipt.uncertain else "我这次没走到你身边，游戏没有返回到达结果。",
    )


class GameActions:
    """One in-flight Lua RPC per companion; interruption never implies physical stop."""

    def __init__(self, client):
        self.client = client
        self.pending = None
        self.blocked = False
        self.stopping = False
        self.interrupted = False
        self.sent = 0
        self.confirmed = 0
        self.last = "还没有动作"

    def _launch(self, code, valid):
        async def send():
            if not valid():
                return Receipt(False, "这轮已结束。")
            self.sent += 1
            return await self.client.lua(code)

        rpc = asyncio.create_task(send(), name="numen-native-lua")

        def settled(task):
            # Retrieve exceptions even when the owner interrupted the waiting coroutine.
            if not task.cancelled():
                task.exception()

        rpc.add_done_callback(settled)
        self.pending = rpc
        return rpc

    async def execute(self, code, valid, *, observe=False):
        if self.stopping or (self.pending and not self.pending.done()):
            return Receipt(False, "游戏还有一段动作没返回；不要并发调用。")
        if self.blocked and not observe:
            return Receipt(False, "上一段结果还没确认。先发「停止行动」，核对身体停止后再开始。", True)
        rpc = self._launch(code, valid)
        try:
            result = await asyncio.wait_for(asyncio.shield(rpc), 14 if observe else 60)
        except asyncio.CancelledError:
            if not rpc.done() and not observe:
                self.blocked = self.interrupted = True
                self.last = "已打断规划，身体状态待确认"
            raise
        except Exception:
            if not observe:
                self.blocked = True
            result = Receipt(False, "没有收到游戏回执，动作结果不明；不要自动重试。", True)
        if result.uncertain and not observe:
            self.blocked = True
        if result.ok:
            self.confirmed += 1
        if not observe:
            self.last = "收到程序回执" if result.ok else "动作未获确认" if result.uncertain else "程序失败"
        return result

    async def stop(self, valid):
        if self.stopping:
            return "正在向游戏确认停止。"
        self.stopping = self.blocked = True
        try:
            # An owner query is urgent in Numen. Wait briefly for any previous script receipt
            # before sending a stop, so an older request cannot be dispatched after the stop.
            old = self.pending
            if old and not old.done():
                try:
                    await asyncio.wait_for(asyncio.shield(old), timeout=5)
                except TimeoutError:
                    self.last = "旧动作未返回，停止待确认"
                    return "我不再接着做；游戏还没确认身体停下。请恢复游戏运行，或用 Numen 的停止按钮。"
                except Exception:
                    pass
            if not valid():
                return "当前本机存档已经离开，无法核对身体状态。"
            rpc = self._launch(STOP_CODE, valid)
            try:
                result = await asyncio.wait_for(asyncio.shield(rpc), timeout=9)
            except Exception:
                result = Receipt(False, "", True)
            mark = _marker(result, "JJ_STOPPED", "JJ_IDLE")
            if mark:
                self.blocked = self.interrupted = False
                self.last = "已停止" if mark == "JJ_STOPPED" else "身体空闲"
                return "停下了。" if mark == "JJ_STOPPED" else "我已经停下，游戏确认当前没有身体任务。"
            self.last = "游戏未确认停止"
            return "我不再接着做；还没收到身体停止的回执。请恢复游戏运行，或用 Numen 的停止按钮。"
        finally:
            self.stopping = False

    def busy(self):
        return self.stopping or (self.pending is not None and not self.pending.done())

    async def close(self):
        if self.pending and not self.pending.done():
            self.pending.cancel()
            await asyncio.gather(self.pending, return_exceptions=True)


class PlayTurn:
    def __init__(self, actions, valid, pack, wait_for_background=None):
        self.actions, self.valid, self.pack = actions, valid, pack
        self.wait_for_background = wait_for_background
        self.calls = self.mutations = self.successes = 0
        self.uncertain = False

    async def _run(self, code, *, observe=False):
        if self.wait_for_background is not None and self.valid():
            await self.wait_for_background()
        if not self.valid():
            return Receipt(False, "这轮已被打断。")
        if self.calls >= MAX_NATIVE_CALLS:
            return Receipt(False, "本轮游戏调用预算已用完，报告已做到哪里；不要说后续也完成了。")
        self.calls += 1
        if not observe:
            self.mutations += 1
        result = await self.actions.execute(code, self.valid, observe=observe)
        if not observe:
            self.uncertain |= result.uncertain
            self.successes += int(result.ok)
        return result

    async def observe(self):
        return (await self._run(OBSERVE_CODE, observe=True)).as_tool()

    async def status(self):
        if self.actions.busy():
            return "有游戏请求正在处理。要中止它，直接发「停止行动」。"
        result = await self._run(STATUS_CODE, observe=True)
        quoted = result.text.partition("\nreturned: ")[2]
        if result.ok and quoted:
            return quoted.strip().strip('"')[:240]
        return "游戏还没返回位置和状态。先回到存档继续运行，再问我。"

    async def guide(self, topic):
        name = guide_topic(topic)
        if name == "overview":
            return GUIDE
        if name in SKILLS:
            return await asyncio.to_thread(skill_text, self.pack, name)
        if name is None:
            return "用「总览」、列出的内置手册名，或 numen.move.follow 这样的已开放游戏接口名。"
        code = "return numen.api.help(" + json.dumps(name) + ")"
        return (await self._run(code, observe=True)).as_tool()

    async def approach(self):
        return approach_reply(await self._run(APPROACH_CODE))

    async def play(self, code):
        try:
            code = game_script(code)
        except ValueError as exc:
            return str(exc)
        return (await self._run(code)).as_tool()

