"""Idle behavior and the requested appearance of the bound Numen companion."""

import json
import random
import time

from .numen_play import _marker


BODY_READY = """local task = numen.task.status()
local owner = numen.status.owner()
if task.task_id or not owner.online or not owner.same_dimension then return "JJ_AUTO_REST" end
return "JJ_AUTO_READY"
"""

# This program runs in the game. Walking only uses short routes that leave blocks alone.
# Food selection is limited to ordinary food already in her own inventory.
WANDER = """local me = numen.status.self()
local owner = numen.status.owner()
local task = numen.task.status()
if task.task_id or not owner.online or not owner.same_dimension or not owner.pos or not owner.distance then
    return "JJ_AUTO_REST"
end
if not me.on_ground or me.in_water or me.in_lava or me.hp <= 0 then return "JJ_AUTO_REST" end
local threats = numen.scan.entities("hostile", {radius=7})
if #threats > 0 then return "JJ_AUTO_WARY" end
if me.hunger <= 14 then
    local food = {
        ["minecraft:bread"]=true, ["minecraft:cooked_beef"]=true,
        ["minecraft:cooked_porkchop"]=true, ["minecraft:cooked_chicken"]=true,
        ["minecraft:cooked_mutton"]=true, ["minecraft:baked_potato"]=true,
        ["minecraft:apple"]=true, ["minecraft:carrot"]=true
    }
    for _, stack in ipairs(numen.inv.items()) do
        if food[stack.item] and stack.count > 0 then
            numen.inv.eat(stack.item)
            if numen.status.self().hunger > me.hunger then return "JJ_AUTO_ATE" end
            return "JJ_AUTO_REST"
        end
    end
end
if me.hp <= 6 or me.hunger <= 6 or owner.distance > 36 then return "JJ_AUTO_REST" end
local close = owner.distance < 16
if not close then
    local dx, dz = owner.pos.x-me.pos.x, owner.pos.z-me.pos.z
    local d = math.sqrt(dx*dx+dz*dz)
    if d < 4 then return "JJ_AUTO_REST" end
    offsets = {{dx*6/d, dz*6/d}}
end
for _, offset in ipairs(offsets) do
    local x, z = me.pos.x+offset[1], me.pos.z+offset[2]
    local dx, dz = x-owner.pos.x, z-owner.pos.z
    if not close or dx*dx+dz*dz < 20*20 then
        local p = numen.route.plan({to={x=x,y=me.pos.y,z=z},arrive="near",range=1,
            costs={dig=false,place=false,consent=false},avoid={"water","door"}})
        if p.ok and p.steps >= 2 and p.seconds <= 6 then
            local moved = numen.move.go(p)
            if moved.pos and (math.abs(moved.pos.x-me.pos.x)+math.abs(moved.pos.z-me.pos.z)>0.9) then
                return {activity="JJ_AUTO_WALKED", from=me.pos, pos=moved.pos}
            end
            return "JJ_AUTO_REST"
        end
    end
end
return "JJ_AUTO_NO_ROUTE"
"""

SKIN_API = """local doc = numen.api.help("ysm.model.options")
if type(doc) == "string" and string.find(doc, "ysm.model.options", 1, true) then
    return "JJ_SKIN_API"
end
return "JJ_SKIN_WAIT_MOD"
"""

SKIN = """local options = ysm.model.options()
if options.current_model == requested then return "JJ_SKIN_APPLIED" end
for _, id in ipairs(options.models or {}) do
    if id == requested then
        ysm.model.switch(id)
        local after = ysm.model.options()
        if after.current_model == id then return "JJ_SKIN_APPLIED" end
        return "JJ_SKIN_VERIFY"
    end
end
return "JJ_SKIN_NOT_LISTED"
"""

ROAM_OUTCOMES = {
    "JJ_AUTO_WALKED": "walked",
    "JJ_AUTO_ATE": "ate",
    "JJ_AUTO_REST": "resting",
    "JJ_AUTO_WARY": "near_hostiles",
    "JJ_AUTO_NO_ROUTE": "no_route",
}

DIRECTIONS = ((6, 0), (4, 4), (0, 6), (-4, 4), (-6, 0), (-4, -4), (0, -6), (4, -4))


def wander_code():
    order = random.sample(DIRECTIONS, 4)
    offsets = ",".join("{%d,%d}" % offset for offset in order)
    return "local offsets = {" + offsets + "}\n" + WANDER


def skin_code(model):
    # User-provided model id is a file name, quoted as Lua UTF-8 text. It is never executable code.
    return "local requested = " + json.dumps(model, ensure_ascii=False) + "\n" + SKIN


class FreePlay:
    """Schedule at most one background turn on the shared game connection."""

    def __init__(self, settings=None):
        settings = settings if isinstance(settings, dict) else {}
        self.enabled = settings.get("freeplay") is True
        model = settings.get("skin_model")
        self.model = model if (
            isinstance(model, str) and 4 < len(model) <= 100 and model.endswith(".ysm")
            and not any(ord(c) < 32 or c in '\\/:*?"<>|' for c in model)
        ) else None
        self.activity = "waiting"
        self.walks = 0
        self.skin_state = "waiting" if self.model else "unset"
        self.next_activity = self.next_skin = 0.0

    def settings(self):
        return {"freeplay": self.enabled, "skin_model": self.model}

    def snapshot(self):
        return {
            "freeplay": self.enabled, "freeplay_activity": self.activity if self.enabled else "paused",
            "freeplay_walks": self.walks, "skin_state": self.skin_state,
            "skin_model": self.model if self.skin_state == "applied" else None,
        }

    def connected(self):
        now = time.monotonic()
        self.next_activity = now + 4
        self.next_skin = now + 2
        if self.model:
            self.skin_state = "waiting"

    def owner_spoke(self):
        self.next_activity = max(self.next_activity, time.monotonic() + 7)

    def set_enabled(self, enabled):
        self.enabled = enabled
        if enabled:
            self.activity = "waiting"
            self.next_activity = time.monotonic() + 4

    def next_job(self, actions):
        if actions.busy() or actions.blocked:
            return None
        now = time.monotonic()
        if self.model and self.skin_state != "applied" and now >= self.next_skin:
            return "skin"
        if self.enabled and now >= self.next_activity:
            return "roam"
        return None

    async def run(self, job, actions, valid):
        if job == "skin":
            self.next_skin = time.monotonic() + 28
            api = await actions.execute(SKIN_API, valid, observe=True)
            if not valid():
                return
            if _marker(api, "JJ_SKIN_API") is None:
                self.skin_state = "waiting_for_ysm"
                return
            result = await actions.execute(skin_code(self.model), valid)
            if not valid():
                return
            self.skin_state = {
                "JJ_SKIN_APPLIED": "applied", "JJ_SKIN_VERIFY": "waiting_for_confirmation",
                "JJ_SKIN_NOT_LISTED": "model_not_listed",
            }.get(_marker(result, "JJ_SKIN_APPLIED", "JJ_SKIN_VERIFY", "JJ_SKIN_NOT_LISTED"), "switch_failed")
            return

        self.next_activity = time.monotonic() + 14
        ready = await actions.execute(BODY_READY, valid, observe=True)
        if not valid():
            return
        if _marker(ready, "JJ_AUTO_READY") is None:
            self.activity = "resting" if ready.ok else "waiting_for_world"
            return
        receipt = await actions.execute(wander_code(), valid)
        if not valid():
            return
        self.activity = ROAM_OUTCOMES.get(_marker(receipt, *ROAM_OUTCOMES), "waiting_for_world" if receipt.uncertain else "failed")
        if self.activity == "walked":
            self.walks += 1
        self.next_activity = max(self.next_activity, time.monotonic() + 5)

