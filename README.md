# 分谱审阅 Skill

把一份或多份 PDF 转成 MuseScore 分谱。AI 按原谱自检，团员在 MuseScore 的「原谱对照」插件里逐行校对、编辑并确认通过。

## 开始使用

把完整目录交给能访问本机文件的 AI，提供待转换的 PDF，以及已有工程的路径。可以直接说：

> 用分谱审阅 Skill 处理这几份 PDF。先对照原稿自检，再把所有分谱加进 MuseScore 的「原谱对照」。

首次安装和批量配对步骤见[安装与审阅流程](references/workflow.md)。PDF 识别使用 [Audiveris-Bandscore 的工作流](https://github.com/hibikiwtnb/audiveris-bandscore)。

## 在 MuseScore 中审阅

- 在同一滚动区域逐行比较。同一组的原谱与工程谱面覆盖相同的小节范围，换行不同时由多条工程谱行承接。
- 从分谱菜单切换，或点「下一待审」。可以直接打开对应工程，在 MuseScore 主窗口改谱。
- 保存后点「更新谱面」核对。点「审阅通过」保存这份谱的进度，改动后再次复核。

需要换乐器的分谱，先校对原工程，再让 MuseScore 替换乐器或谱号。用 Skill 检查转换前后的实音、八度和时值。
