"""Catalog and metadata loader for all 36 living-pet plugins."""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Canonical catalog covering all 36 plugins with categories, risk tiers, and config bindings.
PLUGIN_CATALOG: list[dict[str, Any]] = [
    # 1. 记忆与识海
    {"name": "memory", "title": "长期记忆账本", "category": "memory", "risk": "standard", "summary": "五类长期记忆（规矩/事实/教训/事件/状态）、钉住(Pin)、冲销作废、每日手记与夜间遗忘衰减。"},
    {"name": "day_memory", "title": "48小时当日记忆", "category": "memory", "risk": "standard", "summary": "48小时滚动事件账本，按会话受众隔离，防止跨群串线。"},
    {"name": "sieve", "title": "行动流水筛", "category": "memory", "risk": "standard", "summary": "收集工具调用与行动回执供当日记忆和反思使用，不污染聊天历史。"},
    {"name": "groupmem", "title": "群聊印象本", "category": "memory", "risk": "standard", "summary": "独立记录群友印象与群内梗，与主人私密记忆完全隔离。"},
    {"name": "starsea", "title": "识海星图", "category": "memory", "risk": "standard", "summary": "只读投影长期记忆为 WebGL2 交互式三维星图与关系连线。"},
    {"name": "histtool", "title": "聊天记录回查", "category": "memory", "risk": "standard", "summary": "检索本地 OneBot 镜像库与会话存档，支持按人/关键词翻旧账。"},
    {"name": "archive", "title": "深度归档", "category": "memory", "risk": "standard", "summary": "长文和重要对话片段归档索引。"},
    # 2. 自主生活与时间感
    {"name": "own_time", "title": "自主时间引擎", "category": "autonomy", "risk": "budget", "config_key": "autonomy.own_time_enabled", "summary": "24小时自主生活循环（看房、写日记、画画、看B站等），默认关闭以防新手账单爆炸。"},
    {"name": "heartbeat", "title": "主动问候心跳", "category": "autonomy", "risk": "budget", "config_key": "autonomy.heartbeat_enabled", "summary": "定时轻度感知与主动问候机制，默认关闭，受作息与预算熔断保护。"},
    {"name": "jingjing_clock", "title": "精准时钟与节律", "category": "autonomy", "risk": "standard", "summary": "提供精确本地时间与瞬态视图注入，避免污染历史消息前缀缓存。"},
    {"name": "catchup", "title": "离线补看追更", "category": "autonomy", "risk": "standard", "summary": "重启或睡醒后补看未读消息与动态，避免失忆。"},
    {"name": "silence_off", "title": "群静默/免打扰管理", "category": "autonomy", "risk": "standard", "summary": "控制指定群聊的响应静默与恢复，避免刷屏。"},
    # 3. 房间、桌面与创作
    {"name": "jingjing_room", "title": "3D 房间与衣柜服务", "category": "creative", "risk": "standard", "summary": "内置 13110 端口房间后端、衣柜换装、互动日志与桌面伴侣桥接。"},
    {"name": "yueyue_paint", "title": "水彩画画与素材库", "category": "creative", "risk": "standard", "summary": "支持 ModelScope / 智谱 / 硅基流动免费画画、图生图参考融合、画册与素材库。"},
    {"name": "diary", "title": "日记本", "category": "creative", "risk": "standard", "summary": "在 ./home/diary/ 下读写角色日记，严格限定于家庭沙箱目录。"},
    {"name": "drawer", "title": "小抽屉", "category": "creative", "risk": "standard", "summary": "在 ./home/drawer/ 收藏笔记、清单与小物件，严格沙箱隔离。"},
    {"name": "letter", "title": "家人信箱", "category": "creative", "risk": "standard", "summary": "读写 ./home/letters/ 信件，支持跨日通信。"},
    {"name": "daybook", "title": "生活流水手账", "category": "creative", "risk": "standard", "summary": "记录每日零散生活点滴与日程备忘。"},
    {"name": "workspace", "title": "创作草稿工作区", "category": "creative", "risk": "standard", "summary": "提供 ./home/workspace/ 沙箱草稿区供写作与整理使用。"},
    # 4. 多模态表达与互动
    {"name": "emoji", "title": "QQ 表情语义", "category": "expression", "risk": "standard", "summary": "把 QQ 原生表情转译为自然情绪语义并在瞬态层提示，不污染对话记忆。"},
    {"name": "sticker", "title": "表情包管家", "category": "expression", "risk": "standard", "summary": "按情绪分类管理表情包，发送后回传图面描述让角色知道自己发了什么。"},
    {"name": "voice", "title": "语音合成", "category": "expression", "risk": "standard", "summary": "在允许的私聊与语音群发送语音消息。"},
    {"name": "ear", "title": "语音识别听觉", "category": "expression", "risk": "standard", "summary": "把收到的语音转写为文字，让角色听懂语音留言。"},
    {"name": "videolook", "title": "视频抽帧看图", "category": "expression", "risk": "standard", "summary": "对收到的短视频抽帧并用视觉模型理解画面。"},
    {"name": "motion", "title": "动作与神态微表现", "category": "expression", "risk": "standard", "summary": "协调角色房间动作与交互反馈状态。"},
    {"name": "botbuddy", "title": "伙伴机器人交互", "category": "expression", "risk": "standard", "summary": "识别白名单伙伴机器人并控制防无限互回冷却。"},
    # 5. 网络、社区与外部世界
    {"name": "browse", "title": "网页阅读浏览", "category": "external", "risk": "standard", "summary": "读取公开网页正文供讨论与查资料。"},
    {"name": "bili", "title": "B 站巡游与互动", "category": "external", "risk": "external", "summary": "浏览 B 站动态/视频、回复评论并内置每日防风控配额上限。"},
    {"name": "qzone", "title": "QQ 空间动态", "category": "external", "risk": "external", "summary": "查看与互动 QQ 空间说说动态。"},
    # 6. 系统计量与工具手册
    {"name": "ds_meter", "title": "Token 与缓存精准计量", "category": "system", "risk": "standard", "summary": "无侵入记录每次底层 API 尝试的缓存命中/未命中与预估费用，驱动预算熔断。"},
    {"name": "ctxmeter", "title": "上下文水位监控", "category": "system", "risk": "standard", "summary": "观测会话上下文长度与压缩触发水位。"},
    {"name": "manual", "title": "按需工具手册", "category": "system", "risk": "standard", "summary": "按关键词按节查阅操作手册（单节截断 1800 字），大幅节省常驻人设 Token。"},
    # 7. 高权限本机能力（默认关闭，需二次确认）
    {"name": "fskit", "title": "沙箱文件读写工具", "category": "high_privilege", "risk": "high_privilege", "config_key": "high_privilege.fskit_enabled", "summary": "允许角色操作 ./home/ 内白名单子目录文件，严禁越界触碰系统盘。默认关闭。"},
    {"name": "pc", "title": "电脑感知与白名单控制", "category": "high_privilege", "risk": "high_privilege", "config_key": "high_privilege.pc_enabled", "summary": "查看屏幕状态或启动白名单应用（需显式授权，默认关闭）。"},
    {"name": "listen", "title": "本机音乐/音频感知", "category": "high_privilege", "risk": "high_privilege", "config_key": "high_privilege.listen_enabled", "summary": "感知当前播放音乐状态以陪听聊天（默认关闭）。"},
    {"name": "mc", "title": "Minecraft 联机陪玩", "category": "high_privilege", "risk": "high_privilege", "config_key": "high_privilege.mc_enabled", "summary": "连接本地 Minecraft 实例进行游戏陪玩（默认关闭）。"},
]

CATEGORY_LABELS: dict[str, str] = {
    "memory": "记忆与识海",
    "autonomy": "自主时间与节律",
    "creative": "房间与创作空间",
    "expression": "多模态与表达",
    "external": "网络与外部平台",
    "system": "计量与系统底座",
    "high_privilege": "高权限本机能力",
}


def _read_yaml_meta(meta_path: Path) -> dict[str, str]:
    """Minimal key:value parser for AstrBot metadata.yaml without hard YAML deps."""
    out: dict[str, str] = {}
    if not meta_path.is_file():
        return out
    try:
        for raw in meta_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _get_nested(cfg: dict[str, Any], dotted_key: str) -> Any:
    cur: Any = cfg
    for part in dotted_key.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def list_plugins_status(repo_root: Path, raw_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    plugins_dir = repo_root / "plugins"
    known_names = {p["name"] for p in PLUGIN_CATALOG}
    result: list[dict[str, Any]] = []

    for item in PLUGIN_CATALOG:
        pdir = plugins_dir / item["name"]
        meta = _read_yaml_meta(pdir / "metadata.yaml")
        cfg_key = item.get("config_key")
        enabled_val = bool(_get_nested(raw_cfg, cfg_key)) if cfg_key else True
        result.append({
            **item,
            "category_label": CATEGORY_LABELS.get(item["category"], item["category"]),
            "installed": pdir.is_dir() and (pdir / "main.py").is_file(),
            "version": meta.get("version") or "1.0.0",
            "author": meta.get("author") or "living-pet",
            "meta_desc": meta.get("desc") or item["summary"],
            "enabled": enabled_val,
            "toggleable": bool(cfg_key),
        })

    # Include any extra plugin directories discovered on disk
    if plugins_dir.is_dir():
        for child in sorted(plugins_dir.iterdir()):
            if child.is_dir() and not child.name.startswith(("_", ".")) and child.name not in known_names:
                if (child / "main.py").is_file():
                    meta = _read_yaml_meta(child / "metadata.yaml")
                    result.append({
                        "name": child.name,
                        "title": meta.get("name") or child.name,
                        "category": "system",
                        "category_label": CATEGORY_LABELS["system"],
                        "risk": "standard",
                        "summary": meta.get("desc") or "自定义扩展插件",
                        "installed": True,
                        "version": meta.get("version") or "1.0.0",
                        "author": meta.get("author") or "custom",
                        "meta_desc": meta.get("desc") or "",
                        "enabled": True,
                        "toggleable": False,
                    })
    return result
