---
name: part-score-review
description: 把一份或多份 PDF 分谱转为同乐器的 MuseScore 工程，先按原稿自检，再用 MuseScore「原谱对照」插件逐行核对、直接编辑并记录每份分谱的审阅状态。也适用于校对通过后同音替换乐器或谱号。
---

# 分谱审阅

- 先读[安装与审阅流程](references/workflow.md)，配置或复用本机的 MuseScore 和「原谱对照」插件。macOS 首次安装用 `scripts/setup_macos.sh`，它在独立 Python 环境安装 PyMuPDF，并注册本机按需渲染服务。首次启用扩展在 MuseScore 插件管理中完成。
- 只转换用户指定的 PDF，保持原乐器和原记谱。已有工程时先确认配对，否则从 [Audiveris-Bandscore 原仓库的 Skill](https://github.com/hibikiwtnb/audiveris-bandscore/blob/bandscore/skill/SKILL.md) 的 Step 0 开始。本机生成 MusicXML，再用 MuseScore 保存为 `.mscz`。
- 交给用户前，对照原稿自检小节对齐、音高、时值、临时记号、连线、倚音、长休止、反复和速度。优先在能留出翻页时间的休止处分页。用 MuseScore 重开验证，报告仍存疑的小节。
- 把一批 PDF 和工程写到同一个清单里。尽可能附上经核对的原谱小节坐标及原谱编号，用 `native_review.py prepare` 准备插件里的逐行对照。打开第一份工程，请用户在「插件 → 原谱对照」中开始审阅。
- 在 MuseScore 拖选一段可连续对照跨行、跨页的原谱，用「上一段」「下一段」等长移动。直接在当前工程修改和保存。编辑后更新谱面、复核，再点「审阅通过」，用「下一待审」继续。需要向 AI 交接时，用 `native_review.py status` 查看该批次的状态，并按用户给出的具体小节处理。
- 如果需要同音替换乐器或谱号，等原乐器工程通过后另存副本，用 MuseScore 原生功能完成。运行 `review.py check` 核对实音、八度、发声位置、时值和延音。调整实音或八度需要用户授权。
