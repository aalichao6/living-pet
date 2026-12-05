# living-pet

> **Give your AI pet a continuous life, not just a chat window.**  
> 一个基于 AstrBot 生态的「单仓库全能力」AI 电子宠物陪伴框架——集成三层记忆、识海星图、自主时间、2D/3D 房间与衣柜、水彩画笔与素材库，以及清爽现代的深浅双色可视化管理控制台。

[![Code License: AGPL-3.0-or-later](https://img.shields.io/badge/Code_License-AGPL--3.0--or--later-blue.svg)](./LICENSE)
[![Assets: Non-Commercial](https://img.shields.io/badge/Art_Assets-Non--Commercial_Only-orange.svg)](./ASSETS_LICENSE.md)
[![AstrBot: 4.29.1](https://img.shields.io/badge/AstrBot-4.29.1-green.svg)](https://github.com/AstrBotDevs/AstrBot)

> [!TIP]
> **【新手小白必读 · 零代码中文上手指南】**  
> 不会编程？直接看这篇保姆级中文教程：👉 **[《使用说明书.md》](./使用说明书.md)**（手把手教你一键打开网页后台、填免费画画/高缓存省钱 API 密钥、捏人格、安全开自主时间与一键备份存档）。  
> 如果手里有大量旧聊天记录或设定集想一次性迁移，详见说明书里的 **「让 DSH 自动帮你批量注入记忆」** 一节与架构规范锚点 **[`docs/MEMORY_SPEC.md`](./docs/MEMORY_SPEC.md)**。

> [!IMPORTANT]
> **【美术形象与版权声明 · 致谢原作者】**  
> 本仓库实行**「代码与美术分离授权」**：源代码遵循 [`AGPL-3.0-or-later`](./LICENSE)，但仓库内的**角色立绘、三视图、服装贴图（含小黄花卫衣套等）、2D 动画及音效不属于代码开源许可范围**（部分源自 [dsh-pet](https://github.com/PC2005-cloud/dsh-pet) 遵循 `CC BY-NC-SA 4.0`，其余角色美术形象非本仓代码作者原创，仅获准作非商业陪伴与技术演示展示）。**衷心感谢 `PC2005-cloud (dsh-pet)`、相关原画师与权利人，以及 `Poly Haven (Greg Zaal)` 等创作者的优秀作品！** **严禁将美术素材单独提取、二改转售或用于任何商业牟利与违规用途**。框架支持在前端一键上传替换为你自己的角色形象。详见 [`ASSETS_LICENSE.md`](./ASSETS_LICENSE.md)。

> [!WARNING]
> **【防账单爆炸安全提示 · 账单自负免责】**  
> 本框架开箱默认处于 **「休眠安全档（Safe Mode）」**（后台自主时间 `own_time` 与心跳 `heartbeat` 默认关闭，零后台 Token 消耗）。自主时间每轮会携带完整前缀底稿，开启前请务必配置**支持 Prefix Cache（前缀缓存）的低成本模型**并设定每日费用熔断上限；API 消耗账单、账号风控与 AI 生成内容均由使用者自行承担责任。详见 [`DISCLAIMER.md`](./DISCLAIMER.md)。

---

## 一、核心能力体系（单仓库开箱集成）

- **三层记忆与识海星图**：长期记忆（衰减/钉住/手记）+ 48 小时当天工作记忆（临时视图零污染注入）+ 历史对话筛子 + WebGL 识海三维星图。
- **连续自主生活（`own_time`）**：基于 24 小时权威状态机与稳定前缀底稿缓存优化，让她拥有自己的白天——看内容、画水彩、写日记、收抽屉、整理房间、自己去衣柜换衣服。
- **2D/3D 房间与衣柜系统**：内置海底窗景大平层房间、双服装衣柜（默认女仆装 + 小黄花卫衣套 + 支持上传自定义新衣与 `.glb` 模型）及 Electron 桌面伴侣壳。
- **0 元/低成本水彩画笔与素材库**：中文口语起意生图、参考素材库写生、VLM 自动看图复盘防失忆、画册归档。
- **受限家庭生活沙箱（`./home/`）**：日记、私人抽屉、书信、画册、素材库与工作区全部收敛于仓库内单一沙箱目录，句柄级防目录穿越，严禁触碰系统盘与用户私人文件。
- **深浅双色可视化管理控制台**：一站式配置全套 36 个插件开关、API 密钥、人格编辑、记忆管理、一键存档备份/恢复、衣柜换装、画册浏览、实时缓存命中率账单与「一键急停」。

---

## 二、仓库目录结构

```text
living-pet/
├── config/                 # 全局配置 Schema、安全默认配置、通用人格与工具手册模板
├── core/                   # 统一配置中心、路径安全沙箱、预算熔断器、AstrBot 4.29.1 六项补丁
├── plugins/                # 全部 36 个能力插件 + 共享底座模块
├── room/                   # 2D/3D 房间引擎、衣柜系统与非商业展示资产
├── home_template/          # 首次启动自动初始化的家庭生活沙箱模板（日记/抽屉/信件/画册/素材库）
├── web-console/            # 清爽现代的深浅双色可视化管理前后端（127.0.0.1:13120，零额外打包依赖）
├── docs/                   # 面向 DSH / AI 助手的记忆存储与批量注入规范锚点（MEMORY_SPEC.md）
├── desktop/                # Electron 桌面伴侣外壳与启动守护器
├── 使用说明书.md           # 零编程基础普通用户中文操作指南（含 DSH 批量导入旧记忆模板）
└── scripts/                # 一键初始化、补丁管理、热重载与提交前隐私红线门禁
```

---

## 三、实施进度路线图

- [x] 全量能力盘点、开源协议合规审查与架构定稿
- [x] **阶段 ①（已完成）**：双轨开源协议、AstrBot 4.29.1 核心补丁化提取、提交前隐私红线门禁
- [x] **阶段 ②（已完成）**：单仓库目录搭建、全部 36 个插件与房间源码零触碰脱敏集成、`home_template/` 初始化
- [x] **阶段 ③（已完成）**：统一配置中心、预算硬熔断、文件安全沙箱加固与空白环境（Clean Room）全链路验证
- [x] **阶段 ④（已完成）**：深浅双色可视化前端管理控制台开发、36 插件全量接管、一键备份恢复与端到端隔离验收

---

## 四、快速上手（5 分钟跑通）

> 零基础用户请优先阅读完整中文教程：**[《使用说明书.md》](./使用说明书.md)**，Windows 可直接双击根目录 [`start-console.bat`](./start-console.bat) 一键进入网页控制台。

```bash
# 1. 初始化安全默认配置与 ./home/ 沙箱目录
python scripts/bootstrap.py

# 2. 启动可视化管理控制台（默认仅监听 http://127.0.0.1:13120/）
python scripts/start.py --open

# 可选：同时拉起 AstrBot 与控制台
python scripts/start.py --with-astrbot --open
```

> 首次打开控制台时，系统处于 **休眠安全档（Safe Mode）**：`own_time` 与 `heartbeat` 均默认关闭。请先在「全局配置与密钥」中填写身份信息与模型密钥，在「总览与费用防护」通过前缀缓存预检并设定每日费用上限后再按需开启自主时间。

### 进阶：如果你有大量旧文件 / 聊天记录，让 DSH 自动批量注入记忆

切勿把几万字旧记录直接贴进人格设定！可直接复制下面指令发给你的 **DSH**（或点击网页控制台「记忆管理 / 人格管理」里的 **「一键复制 DSH 导入指令」** 按钮），DSH 会自动读取 [`docs/MEMORY_SPEC.md`](./docs/MEMORY_SPEC.md) 规范完成先备份、四分流拆解（人格补充 / Pin 永久记忆 / 带 `audience` 的条状记忆 / 抽屉日记归档）与自动校验：

```text
请先完整阅读 living-pet 仓库内的 docs/MEMORY_SPEC.md，严格按规范把我的旧文件/聊天记录批量迁移进 living-pet：
- living-pet 仓库路径：<替换成你的 living-pet 路径>
- 旧文件/聊天记录路径：<替换成你的旧文件或文件夹路径>
要求：先备份现有数据到 runtime/backups/；去重提炼为 ① 人格设定补充（800~2000字）、② Pin 核心永久记忆（建议 8~12 条，绝不超 17 条）、③ 带正确 audience 标签（私密默认 owner/self）的 ≤200 字条状记忆、④ 放入 ./home/drawer/ 或 ./home/diary/ 的长文原件；写入后自动逐行校验 JSONL 格式并汇报结果。
```

完整保姆版提示词与验收步骤见 **[《使用说明书.md》](./使用说明书.md)** 进阶一节。

---

## 五、致谢（Acknowledgments）与许可证索引

衷心感谢所有让 `living-pet` 成为可能的开源作者、第三方插件/模块开发者与美术创作者：

- **底层框架与第三方插件/模块原作者**：
  - [AstrBot (`AstrBotDevs/AstrBot`)](https://github.com/AstrBotDevs/AstrBot) 团队及社区插件生态贡献者
  - 3D 房间建模与菜园引擎上游作者：特别致谢 **[`sh2234113/feiyu-room-template`](https://github.com/sh2234113/feiyu-room-template)** 作者 `sh2234113`（本项目 3D 房间的建模与场景底座参考了该项目），以及 `Derpyu520`、`qq-bridge / QSH contributors`（MIT）
  - 自主刷 B 站功能参考来源：特别致谢 **`dsh-bili-scroll`** 插件作者（[`c1overzz/dsh-bili-scroll`](https://github.com/c1overzz/dsh-bili-scroll)），本项目 `plugins/bili/` 的刷 B 站与阅读筛选能力参照该插件修改
  - 听觉插件音频特征推理组件（PANNs / `torchlibrosa`）作者：`Qiuqiang Kong` 等（[audioset_tagging_cnn](https://github.com/qiuqiangkong/audioset_tagging_cnn)，MIT / CC BY 4.0）
  - 相关桌宠与陪伴生态启发：`PC2005-cloud`（[dsh-pet](https://github.com/PC2005-cloud/dsh-pet)）、`ckz`（`dsh-world`）及 `Minecraft / Numen` 伴侣联动生态开发者
- **核心开源库、桥接生态与工具作者**：`Three.js`（`mrdoob` 等）、`aiocqhttp`、`aiohttp`、`Playwright`、`faster-whisper`（`SYSTRAN`）、`PyAudioWPatch`（`s0d3s`）、`FFmpeg`、`Pillow`、`Electron`，以及 `SnowLuma`（仓库作者目前实际使用的 QQ 桥接协议端，独立部署不随仓分发）、`NapCatQQ`、`Lagrange.Core`、`LLOneBot` 等 OneBot v11 协议端开发者
- **美术与视觉素材创作者**：`PC2005-cloud (dsh-pet)`、扩展服装与立绘的各位原画师与权利人、`Poly Haven (Greg Zaal)` 及 `Tetiaroa Society`

### 许可证与声明文件
- **源代码许可证**：[`LICENSE`](./LICENSE) (`AGPL-3.0-or-later`)
- **美术与媒体资产声明与致谢**：[`ASSETS_LICENSE.md`](./ASSETS_LICENSE.md) (`CC BY-NC-SA 4.0` & Non-Commercial Notice)
- **第三方开源软件、插件与素材完整致谢**：[`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md)
- **风险与免责声明**：[`DISCLAIMER.md`](./DISCLAIMER.md)
