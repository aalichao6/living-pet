# 识海文件地图

运行入口是 `sea.html`，生成器是 `starsea.py`。两者已在原目录上线，页面只展示小鲸鲸的记忆；没有记忆写入入口。

| 分类 | 文件或目录 | 用途 |
|---|---|---|
| 页面 | `sea.html` | 浏览器打开；球形、按人、时间、列表四视图 |
| 生成器 | `starsea.py` | 原有生成流程，升级只替换 HTML_TEMPLATE |
| 参考模板 | `viewer-template.html` | 与生成器内嵌模板一致，`__DATA__` 需要由生成器替换；不能直接当成成品页面 |
| 快照 | `latest.json` | 原有生成器维护；本次归档不改写 |
| 回归测试 | `tests/verify_viewer.cjs` | 使用 Playwright 和已安装的 Edge，在临时目录生成测试夹具；不写记忆 |
| 验收记录 | `tests/results/2026-10-30/` | 测试结果、集成验证和最终截图 |
| 发布源码 | `releases/2026-10-30/starsea-optimized-source.zip` | 代码、模板、说明和验收结果；不含记忆库或会话日志 |

设计资料在 `./home/` 和 `识海改造建议.docx`；部署记录已归入原《实施方案.md》《记忆最终方案.md》。

部署前备份在 `./runtime/astrbot/data/starsea\backups\2026-10-30-before-upgrade\`。回退时只需恢复备份中的 `starsea.py` 和 `sea.html`；不要用任何测试夹具覆盖 `latest.json` 或记忆库。

页面的搜索、查看、筛选、关联演示和心流均只影响画面。权重、引用计数、固定、更正、衰减、归档及聊天插件逻辑保持原样。


## GPU 光晕与宇宙背景 2026年10月30日

当前星体、光晕、连线、粒子及宇宙背景使用原生 WebGL2。文字标签和分组标题使用 DOM，点选与布局计算保留在 CPU。背景在显卡纹理中缓存，中央及平面视图降低背景对比，所有普通星都有常驻柔光。

`gpu-renderer.js` 与 `gpu-adapter.js` 是维护源码；运行页面已内嵌它们，无需网络或额外文件加载。无 WebGL2 时会明确退到列表；上下文丢失后可自动恢复。

验收：`tests/results/2026-10-30-gpu/`；专项回归：`tests/verify_gpu.cjs`；源码包：`releases/2026-10-30/starsea-gpu-source.zip`；本次部署前备份：`backups/2026-10-30-before-gpu/`。
