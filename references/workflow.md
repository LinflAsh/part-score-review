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

1. 打开本批的工程，在「插件 → 原谱对照」里用分谱菜单切换。预览其他分谱时，先点「打开工程」再编辑或确认通过。
2. 在工程中拖选连续小节。绿色标记会跟随选区，逐行视图连续展示涉及的原谱行和工程谱，跨页时保留原稿页码。范围按选区触及的小节计算，终点恰在下一小节开头时不包含该小节。多小节休止共用一个印刷框。
3. 悬停小节可在两边看到琥珀色定位框。点击可返回工程选中对应小节，按住 Shift 点击可扩展选区。逐行视图在适宽时可直接在同一条谱行上拖选。选中多个小节后，用「上一段」「下一段」按同样长度移动，遇到曲首或曲尾自动缩短。
4. 用左右箭头浏览相邻行或页，用「回到选区」恢复跟随。点加减号放大或缩小，点百分比适宽。若密集排版的记号贴近裁图边界，切到「整页」复核。整页按页显示高亮，跨页选区用箭头翻页，或返回「逐行」连续查看。
5. 单选小节后在「整页」点「校准小节」重新框选，校准会同步至逐行视图，覆盖该印刷框原有坐标并恢复待审。只选了 PDF 的新工程需要先「更新谱面」并校准，逐行对照仅显示有坐标的位置。
6. 保存修改，点「更新谱面」复核。点「审阅通过」会从当前工程重新导出画面核对版本。若有变化，先看新预览再确认。通过状态应用于整份分谱，点「✓ 已通过」可撤销。点「下一待审」继续。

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
