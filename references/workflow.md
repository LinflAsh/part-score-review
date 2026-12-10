# 本地审阅与修订

安装本 Skill 时保留整个 `part-score-review` 文件夹。也可以把完整目录交给有本机文件和命令访问能力的 AI，让它从 `SKILL.md` 开始工作。

向 AI 发「用分谱审阅 Skill 处理这几份 PDF，先自检，再打开审阅页」。PDF 识别默认遵循作者仓库的 Audiveris-Bandscore 工作流。生成 HTML 需要 MuseScore 4、Python 和 PyMuPDF。电脑有多个 MuseScore 版本时，可通过 `--musescore` 传入可执行文件或设置 `MUSESCORE_BIN`。首次需要 PyMuPDF 时，在项目虚拟环境安装 `python -m pip install PyMuPDF`。没有 MuseScore 或识别引擎时，请用户提供已转换的工程或允许安装所需组件。 [Audiveris-Bandscore 原仓库工作流](https://github.com/hibikiwtnb/audiveris-bandscore/blob/bandscore/skill/SKILL.md)

## 打开审阅

在项目目录运行，脚本和文件路径按实际位置填写。

```bash
python3 part-score-review/scripts/review.py make \
  --pair "圆号1.pdf" "圆号1-v1.mscz" \
  --pair "长号2.pdf" "长号2-v1.mscz" \
  --title "排练替补分谱" --output "分谱审阅-v1.html" --no-open

python3 part-score-review/scripts/review.py receive "分谱审阅-v1.html" \
  --output "分谱审阅-v1-提交.json" --session "本次审阅"
```

只有一组时传一个 `--pair`。如需自定义声部名或提供原稿小节坐标，可改用 `--manifest review-input.json`。路径相对清单文件。`sourceBoxes` 可留空，原谱先手动翻页，「校准原谱」可以关联某个小节。工程侧定位来自 MuseScore 小节坐标。

```json
{
  "pairs": [
    {
      "pdf": "圆号1.pdf",
      "score": "圆号1-v1.mscz",
      "name": "圆号1",
      "sourceBoxes": [{"start": 9, "end": 9, "page": 0, "rect": [0.2, 0.3, 0.1, 0.04]}]
    }
  ]
}
```

`page` 从 0 开始，`rect` 是整页归一化的左、上、宽、高。`start` 和 `end` 是包含首尾的工程小节顺序。连续编号的截段可以在 MuseScore 的首小节属性中设置「小节号加值」和「始终显示」。网页的跳转和意见沿用该编号，回传 JSON 里的 `measure` 仍是从 1 开始的工程顺序，`firstMeasure` 记录起始编号。`make` 默认打开浏览器，终端无桌面时可加 `--no-open`，把输出的 HTML 交给用户双击。这个 HTML 内嵌两侧预览，可断网打开；原 PDF 和工程仍各为独立文件。

需要试听时给 `make` 加 `--audio`。点击右侧谱面可从最接近的播放位置开始。选好小节可按空格播放和暂停。反复段从首次经过的位置起播，合并休止从休止段的开头起播。关闭「点谱试听」即可只定位。每份原生音频和时间索引都随 HTML 在本地打开，复验新版时同样传入 `--audio`。

如果用户想直接改谱，把生成审阅页所用的清单传给 `receive --edit-manifest review-input.json`。用户点「在 MuseScore 编辑」会打开对应的本地工程，保存由 MuseScore 完成。需要复验网页预览时重新导出。如果修订用到新工程路径，`advance` 同样传入新版清单。

### 在 MuseScore 里对照原谱

macOS 上可以用 `python3 scripts/native_review.py install` 安装「原谱对照」扩展。安装需要 Swift 命令行工具及当前 Python 环境的 PyMuPDF。通过系统窗口选择 PDF 后，本机会保存一份用于对照的副本并按需渲染。首次使用时，在 MuseScore 的插件管理中启用扩展。先打开工程，再从插件菜单打开「原谱对照」。

已有原谱小节坐标时，安装命令可加 `--manifest review-input.json` 预先关联。对其他 PDF，先点 MuseScore 的音符或休止，再在浮窗点「校准小节」并框出原稿对应位置。下次选择已校准的小节时，浮窗会自动翻页并高亮。对应关系按工程名称和小节数保存。

## 收回标注和复验

用户直接填「第几小节，哪里不对」，也可框出一块谱面，然后点「提交给 AI」。`receive` 仅监听本机，默认每轮最多等待 30 分钟，可用 `--timeout` 调整秒数。使用尚不存在的目录作为 `--session`，让接收进程在同一地址持续运行。Agent 用进度消息给出链接，然后在当前轮次继续等待命令输出。看到「已收到提交」时读取本地记录。每轮只接受一次提交。若对话已经退出，可以在原对话继续，由 Agent 读取已保存的提交。

```bash
python3 part-score-review/scripts/review.py issues "排练替补分谱-审阅意见.json" \
  --pair "圆号1.pdf" "圆号1-v1.mscz" --pair "长号2.pdf" "长号2-v1.mscz"
```

完成改动后，通过 `make --no-open` 使用同一份 PDF、同一声部名称和新工程生成新版 HTML。另开一个命令执行 `advance`，原浏览器标签页会自动更新并带入旧标注。用户可点「标记已解决」，该意见从默认列表和谱面隐藏，可从「已解决」恢复。每份分谱看完可单独点「本谱 OK」，进度会更新。工程版本变化时仅对应分谱需要重新点 OK。审阅完成时执行 `finish`。

```bash
python3 part-score-review/scripts/review.py advance "本次审阅" "分谱审阅-v2.html" \
  --output "分谱审阅-v2-提交.json"
python3 part-score-review/scripts/review.py finish "本次审阅"
```

只打开离线 HTML 时，也可手动导入和导出意见。`issues` 核验的是提交时的工程版本，旧工程上的选区按其原始版本留存。

## 同音替补

已审核的原乐器工程另存副本，通过 MuseScore 的「谱表／声部属性 → 替换乐器」或原生换谱号操作生成替补分谱。 [MuseScore 原生替换乐器](https://handbook.musescore.org/notation/instruments-staves-and-systems/staff-part-properties)

```bash
python3 part-score-review/scripts/review.py check "圆号1-已校对.mscz" "圆号1-中音萨克斯.mscz"
```

该命令核对 MuseScore 记录的实音和谱面时间结构，可定位差异的小节。原始 PDF 的准确性仍由首轮对照决定。
