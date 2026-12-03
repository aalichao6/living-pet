# `living-pet` 记忆存储与批量注入规范（DSH / AI 编程助手规范锚点）

> **本文档面向 DSH 及所有协助用户整理旧记忆的 AI 编程助手。**  
> 在替用户将旧聊天记录、设定集、日记或长文本迁移进 `living-pet` 前，**请务必先完整阅读并严格遵守本规范**，避免一次性塞入几万字原文打爆上下文、破坏 Prefix Cache（前缀缓存）或造成隐私越界泄漏。

---

## 1. 核心设计铁律（反膨胀 & 保缓存）

1. **绝不把大段原文直接塞进人格或记忆账本**：每次对话与自主时间都会自动拼装「人格 + 钉住记忆 + 最近 10 条记忆」。若将数万字聊天记录硬塞进去，会导致上下文迅速膨胀、缓存命中率暴跌、账单激增。
2. **四分流拆解原则**：处理用户的大量旧材料时，必须先提炼、去重、压缩，严格分流到以下 4 个落点：
   - **① 人格设定补充** → `config/persona.md`（稳定不变的性格底色、说话风格、称呼与相处边界）
   - **② 钉住（Pin）核心永久记忆** → `runtime/astrbot/data/memory/memories.jsonl`（`"pin": true`，仅放最核心的长期锚点）
   - **③ 条状长期记忆** → `runtime/astrbot/data/memory/memories.jsonl`（`"pin": false`，每条为一句原子事实/约定/经历）
   - **④ 长文原件归档** → `./home/drawer/` 或 `./home/diary/`（完整旧日记、长篇设定、旧对话摘录，供角色日后按需翻阅，不占常驻上下文）
3. **先备份再写入**：修改或追加任何记忆/人格文件前，必须先为现有文件创建时间戳备份（建议调用控制台备份接口或备份至 `runtime/backups/`）。

---

## 2. 四类数据的精确路径与格式要求

### 2.1 人格设定（`config/persona.md`）
- **路径**：`./config/persona.md`（若不存在可从 `./config/persona.example.md` 复制初始化）。
- **推荐长度**：**800 – 2,000 字**以内，结构清晰、长期稳定（不要在人格里放动态日期或流水账，以免每次改动破坏大模型前缀缓存）。
- **分工边界**：人格只写「她是谁、性格怎样、与主人的关系、不能做什么」；工具操作细节放在 `./config/manual.default.md`（单节 `## ` 正文不得超过 **1,800 字**）。

### 2.2 长期记忆账本（`runtime/astrbot/data/memory/memories.jsonl`）
- **文件格式**：UTF-8（无 BOM）换行分隔 JSON（JSONL），**每行严格对应一条完整 JSON 对象**，末尾保留换行符 `\n`。
- **代码真实上限**（见 `plugins/memory/main.py`）：
  - 总容量上限：`MAX_ITEMS = 600` 条（超出时保留全部 Pin 条目，优先淘汰最旧的非 Pin 条目）。
  - 钉住硬上限：`PIN_MAX = 17` 条；**批量导入建议仅钉住 8 – 12 条**，务必给角色预留 5+ 颗空钉，方便她在日后生活中自己决定把珍贵瞬间钉起来。
- **每行标准字段定义**：

```json
{
  "ts": "2026-06-15 21:30",
  "text": "主人习惯晚上十点半之后听轻音乐写代码，不喜欢被突然大声打断。",
  "tags": "偏好,作息",
  "kind": "fact",
  "who": "owner",
  "subject": "owner",
  "said": "我一般十点半后戴耳机听轻音乐写代码",
  "src": "dsh-batch-import",
  "feel": "",
  "refs": 0,
  "unverified": false,
  "superseded_by": null,
  "pin": true,
  "audience": "owner"
}
```

| 字段 | 类型 | 限制与说明 |
| :--- | :---: | :--- |
| `ts` | string | 事件发生时间（`"YYYY-MM-DD HH:MM"`），按原文真实时间填，未知时填导入日期 |
| `text` | string | **必填，≤ 200 字**。写成一句清晰完整的原子陈述，避免多件事混成一段 |
| `tags` | string | **≤ 60 字**，英文逗号分隔的 1–4 个关键词（如 `"偏好,饮食"`） |
| `kind` | string | **五选一**：`rule`（规矩底线）/ `fact`（稳定事实）/ `lesson`（教训经验）/ `event`（重要事件）/ `state`（阶段状态） |
| `who` | string | 说话人或记录主体（填写主人 QQ / `owner` / 角色自身标识，**不可为空**） |
| `subject` | string | 内容主语，默认与 `who` 一致 |
| `said` | string | **≤ 120 字**，对应的原话摘录（无原话可留 `""`） |
| `src` | string | 来源凭证（批量迁移统一建议填 `"dsh-batch-import 旧档整理"`） |
| `feel` | string | 可选，角色当时的主观感受（可留 `""`） |
| `refs` | int | 被翻看次数，导入时统一填 `0` |
| `unverified` | bool | 是否未经核实；由用户提供明确原档整理的一般填 `false`，推测项填 `true` |
| `superseded_by` | null/string | 有效记忆填 `null`；若历史中已被后续事实推翻，写 `"作废 YYYY-MM-DD HH:MM：原因"`（记账式冲销，不删原记录） |
| `pin` | bool | 是否钉住永不衰减；**全库 `true` 总数严禁超过 17（建议 8–12 条）** |
| `audience` | string | 可见性受众标签（详见第 3 节隔离铁律：`owner` / `self` / `public`） |

> **切勿手动修改 `day_memory`**：`runtime/astrbot/data/day_memory/events/*.jsonl` 仅用于自动记录**最近 48 小时**滚动流水，到期会自动清理，**绝不要把历史旧记忆写进 `day_memory`**。

### 2.3 每日手记（`runtime/astrbot/data/memory/handnote.json`，可选）
如用户有最近一天的总结想衔接，可写入单对象 JSON：
```json
{"date": "2026-12-03", "most": "搬进新家第一天", "felt": "期待又安心", "tomorrow": "整理书桌和画一幅画", "ts": "22:00"}
```

### 2.4 家庭生活沙箱目录（`./home/`）
角色的所有长文与创作文件必须严格存放于 `./home/` 沙箱内（严禁写到系统盘或仓库代码目录）：
- **日记原件**：`./home/diary/YYYY-MM-DD.txt`（UTF-8 纯文本，每篇一日）
- **私人抽屉（长文/旧聊天/设定归档）**：`./home/drawer/`（支持 `.md` / `.txt`，建议按主题建子文件如 `legacy_chat_summary.md`、`world_setting.md`）
- **书信与手账**：`./home/letters/letters.md`、`./home/letters/daybook.md`
- **水彩画册**：`./home/album/`（图片 + `album.jsonl`）
- **画画参考素材库**：`./home/materials/`（图片 + `materials.jsonl`，每条须含 `material_id`, `title`, `filename`, `note`, `vision_summary`, `audience`, `ts`）
- **创作草稿区**：`./home/workspace/`

---

## 3. `audience` 可见性隔离铁律

为防止主人的私密聊天、旧日记或设定在群聊中意外泄密，所有迁移内容必须严格区分可见受众：

| `audience` 值 | 含义 | 允许读取的场景 |
| :--- | :--- | :--- |
| **`owner`**（默认推荐） | 主人私密记忆 / 约定 / 偏好 | 仅限主人私聊与角色自主时间；**严禁在任何公开群聊中带出** |
| **`self`** | 角色自己的日记感想、私密手记、私人素材 | 仅限角色自主思考与主人私聊 |
| **`public`** | 明确可对外公开的群内通用梗或公开素材 | 仅限用户明确授权可公开分享的条目（如 `materials.jsonl` 中的公开参考图） |

- `memories.jsonl` 与 `./home/diary/`、`./home/drawer/` 在框架底层默认受私密访问边界保护；批量迁移旧私人记录时，`audience` 一律默认标为 **`"owner"`** 或 **`"self"`**，除非用户显式指定某条可公开。

---

## 4. 写入后必做的 4 项自动校验（DSH 自检清单）

完成批量写入后，DSH 必须自动执行脚本校验并向用户汇报结果：
1. **JSONL 逐行解析校验**：确认 `memories.jsonl` 每一非空行均为合法 JSON，且 `text` 非空、`len(text) <= 200`、`len(tags) <= 60`、`kind in {"rule","fact","lesson","event","state"}`。
2. **容量与钉住数校验**：确认总条数 `<= 600`，且 `pin == true` 的条数 `<= 17`（建议 `<= 12`）。
3. **沙箱路径与编码校验**：确认写入的长文原件全部位于 `./home/diary/` 或 `./home/drawer/` 内，UTF-8 无乱码，且未改动 `config/settings.default.json` 或任何插件源码。
4. **识海同步提示**：完成后提示用户在 `living-pet` 网页控制台（`http://127.0.0.1:13120/`）的 **「三层记忆与识海 → 识海星图 (WebGL)」** 中点击 **「重新投影识海」**，即可直观验收导入的全部星点。
