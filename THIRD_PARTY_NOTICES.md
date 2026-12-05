# 第三方开源软件与素材致谢声明（Third-Party Notices）

`living-pet` 构建于优秀的开源社区生态之上。衷心感谢以下所有开源项目维护者、贡献者与美术/材质创作者（包括但不限于 `AstrBotDevs/AstrBot` 团队、`sh2234113 (feiyu-room-template)`、`Derpyu520` / `qq-bridge`、`dsh-bili-scroll` 插件作者、`Three.js` 团队、`Qiuqiang Kong`、`PC2005-cloud (dsh-pet)`、`Greg Zaal (Poly Haven)` 以及所有原画师）的无私付出与分享！

以下列出本项目集成、打补丁适配或引用的第三方组件及其原始许可证声明：

---

## 1. 底层核心框架

### AstrBot (`v4.29.1`)
- **上游仓库**：<https://github.com/AstrBotDevs/AstrBot>
- **许可证**：`GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)`
- **集成方式**：由初始化脚本从官方 PyPI 安装原版 `astrbot==4.29.1`，并按需应用 `core/patches/astrbot-4.29.1/` 下公开的 6 项兼容性补丁（支持 `transient_view` 记忆零污染临时视图、工具循环请求透传、`at_only_groups` 群唤醒补充检查、OneBot 消息发送回执观察者以及 Cron 历史记录乐观锁 CAS 安全追加）。所有补丁与本项目源代码同样以 `AGPL-3.0-or-later` 公开。

---

## 2. 直接包含或改编的 MIT / CC0 开源代码与环境资产

### 2.1 房间建模与菜园引擎底座（上游模板）
- **上游参考仓库**：<https://github.com/sh2234113/feiyu-room-template>（本项目的 3D 房间建模与场景底座参考了该项目）
- **版权声明**：
  - `Copyright (c) 2026 Derpyu520 and qq-bridge / QSH contributors`
  - `Copyright (c) 2026 sh2234113`
- **许可证**：`MIT License`
- **位置**：`room/` 与 `plugins/jingjing_room/`（原始许可证保留于 `room/LICENSE.upstream`）

### 2.2 Three.js
- **上游项目**：<https://github.com/mrdoob/three.js>
- **许可证**：`MIT License`
- **位置**：`room/public/vendor/`（原始许可证保留于 `room/public/vendor/LICENSE-three.txt`）

### 2.3 听觉插件音频特征推理组件（`plugins/listen/` · PANNs / torchlibrosa）
- **上游项目**：<https://github.com/qiuqiangkong/audioset_tagging_cnn> 与 [Zenodo 3987831](https://zenodo.org/records/3987831)
- **作者与版权声明**：`Copyright (c) 2018-2020 Qiuqiang Kong` 等作者（论文 *PANNs: Large-Scale Pretrained Audio Neural Networks for Audio Pattern Recognition*）
- **许可证**：推理结构代码遵循 `MIT License`（保留于 `plugins/listen/THIRD_PARTY_LICENSE.txt`），预训练权重遵循 `CC BY 4.0`（不随仓分发，按需从官方源拉取）

### 2.4 灵感参考与生态致谢（第三方插件、模组与开源工具作者）
`living-pet` 的 36 个插件能力离不开众多第三方插件、模组与开源库作者的贡献，谨此一并致谢：
- **房间建模与交互插件上游作者**：特别感谢 `sh2234113`（[`feiyu-room-template`](https://github.com/sh2234113/feiyu-room-template)，本项目 3D 房间建模参考来源，MIT）、`Derpyu520`、`qq-bridge / QSH contributors`（房间与菜园引擎底座，MIT），以及 `ckz`（`dsh-world` 开源项目参考，MIT）。
- **刷 B 站插件参考作者**：特别感谢 **`dsh-bili-scroll`** 插件作者（[`c1overzz/dsh-bili-scroll`](https://github.com/c1overzz/dsh-bili-scroll)），本项目 `plugins/bili/` 的自主逛 B 站与字幕/内容阅读能力参照该插件修改。
- **语音、听觉与多媒体插件依赖作者**：感谢 `Qiuqiang Kong`（`audioset_tagging_cnn` / `torchlibrosa`）、`SYSTRAN`（`faster-whisper`）、`s0d3s`（`PyAudioWPatch` Windows WASAPI 回环采集）、`FFmpeg`、`Pillow`、`PyAV` 与 `LRCLIB` 等开源社区作者。
- **浏览、实播与协议接入插件依赖作者**：感谢 `AstrBotDevs` 团队及插件生态贡献者、`aiocqhttp`（OneBot v11 SDK）、`Playwright`、`aiohttp`、`httpx`、`openai-python`、`Electron`、`Three.js`（`mrdoob` 等贡献者）以及 `Minecraft / Numen` 伴侣联动生态开发者。
- **OneBot v11 协议端生态作者**：感谢 `SnowLuma`（仓库作者目前实际使用的桥接协议端）以及 `NapCatQQ`、`Lagrange.Core`、`LLOneBot` 等社区维护者为机器人生态提供的标准协议支持。

### 2.5 Poly Haven 环境贴图与材质
- **来源**：Greg Zaal (`Blouberg Sunrise 2`)、`Coast Sand Rocks 02`、`Secluded Beach` (<https://polyhaven.com/>)
- **许可证**：`CC0 1.0 Universal`
- **位置**：`room/public/assets/balcony/`

---

## 3. 非商业署名共享美术素材

### dsh-pet 2D 角色动画与点击音效
- **上游项目**：<https://github.com/PC2005-cloud/dsh-pet>
- **许可证**：素材部分遵循 **`CC BY-NC-SA 4.0`**（代码部分遵循 MIT）
- **说明**：详见根目录 [`ASSETS_LICENSE.md`](./ASSETS_LICENSE.md) 与 `room/public/assets/pet/CREDITS.md`。

---

## 4. 未随本仓库分发的外部独立软件说明

- **OneBot v11 聊天桥接协议端（如 SnowLuma / NapCatQQ / Lagrange.Core / LLOneBot 等）**：
  仓库作者本人日常实际使用的是 **SnowLuma** 作为 QQ 桥接协议端；本仓库通过标准 OneBot v11（`aiocqhttp`）接口解耦接入，**上述协议端均不在本仓库内，也不随本仓库打包或自动分发**。使用者需自行按对应软件的官方渠道、许可证及所接入平台的规定单独部署并配置标准 OneBot v11 接口。
- **Python / Node 运行时依赖包**：
  通过 `pip` / `npm` 从官方包管理源安装（包括但不限于 `aiohttp`、`httpx`、`openai`、`aiocqhttp`、`Pillow`、`PyAV`、`faster-whisper`、`psutil`、`cryptography`、`fastapi`、`vue` 等），各自遵循其上游开源许可证（MIT / Apache-2.0 / BSD-3-Clause / PSFL）。
