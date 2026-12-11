# 安装与审阅流程

## 首次安装

当前安装器面向 macOS，已测试 MuseScore Studio 4.7.1。准备可以启动的 MuseScore、Python 3 和 Swift 命令行工具。缺少 Swift 工具时运行 `xcode-select --install`，在系统窗口完成安装。缺少 MuseScore 或 Python 时先安装所需版本，再继续。

在完整 Skill 目录运行：

```bash
bash scripts/setup_macos.sh
```

脚本在当前用户的应用支持目录配置独立 Python 环境，安装 PyMuPDF、编译 PDF 文件选择器并注册按需启动的本机渲染服务。重开 MuseScore，进入「插件 → 管理插件」启用「原谱对照」。

## 准备一批分谱

将用户指定的每份原 PDF 及其同乐器工程放入一个清单。路径相对清单文件。已有 Audiveris 或原稿坐标时先检查小节边界，再填 `sourceBoxes`。

```json
{
  "pairs": [
    {
      "pdf": "圆号1.pdf",
      "score": "圆号1.mscz",
      "name": "圆号 1",
      "sourceBoxes": [{"start": 1, "end": 1, "page": 0, "rect": [0.15, 0.2, 0.16, 0.05]}]
    }
  ]
}
```

`start` 和 `end` 使用从 1 开始的工程小节顺序，包含首尾。连续空小节可共用一个范围。`page` 从 0 开始。`rect` 是相对整页的左、上、宽、高。截段若带弱起或非连续编号，可用 `measureLabels` 为每个工程小节提供原谱编号或简短文字。

```bash
"$HOME/Library/Application Support/PartScoreReview/python/bin/python" \
  scripts/native_review.py prepare --manifest "分谱配对.json"
```

可用 `--musescore` 指定命令行可执行文件。处理同一批次时复用同一个清单路径。预览按实际小节范围配对，工程换行与原谱不同时，同一组可能显示多条工程谱行。

## 在 MuseScore 中审阅

1. 打开本批的任一工程，运行「插件 → 原谱对照」。在分谱菜单切换，查看已通过的份数。逐行视图在同一个滚动区显示原谱和对应的工程谱面。
2. 在正在编辑的工程上点选音符，浮窗跟随小节。也可以点击浮窗中的小节，定位到当前工程。查看其他分谱时，点「打开工程」进入 MuseScore 主窗口编辑。
3. 在主窗口保存修改后点「更新谱面」复核。审阅通过会记到所见的工程预览版本；检测到当前谱面有变化时，会先更新供你复核。点「审阅通过」确认，再点「下一待审」。
4. 切换到「整页」可以翻阅整个原 PDF。通过「选择 PDF」打开未配对的原稿后，可逐小节框选校准。原稿有已确认的坐标时，对照按小节自动定位。

如果需要读取该批次的进度：

```bash
"$HOME/Library/Application Support/PartScoreReview/python/bin/python" \
  scripts/native_review.py status --manifest "分谱配对.json"
```

## 同音替补

校对通过后，保留原工程并另存副本。用 MuseScore 的「谱表／声部属性 → 替换乐器」或换谱号。 [MuseScore 原生替换乐器](https://handbook.musescore.org/notation/instruments-staves-and-systems/staff-part-properties)

```bash
python3 scripts/review.py check "圆号1-已校对.mscz" "圆号1-中音萨克斯.mscz"
```
