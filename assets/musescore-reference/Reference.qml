import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import MuseApi.Controls
import "Connection.js" as Connection

ExtensionBlank {
    id: root
    implicitWidth: 760
    implicitHeight: 800

    property string scoreName: ""
    property int scoreCount: 0
    property int bar: 0
    property int hoverBar: 0
    property int hoverEnd: 0
    property int lastBar: 0
    property string selectionKey: ""
    property int stepSize: 0
    readonly property int lengthSelected: bar > 0 ? Math.max(1, lastBar - bar + 1) : 0
    property var rowList: []
    property real zoom: 1
    property bool saving: false
    readonly property bool busy: loading || picking || saving
    property int page: 0
    property int line: 0
    property bool pairedView: true
    property bool pinnedPart: false
    property var paired: null
    property var reference: null
    property var preview: null
    property var frames: []
    readonly property var outline: frames.length ? frames[0] : null
    property var dragRect: null
    property bool calibrating: false
    property bool loading: false
    property bool picking: false
    property string message: ""
    property int documentRequest: 0
    property int pageRequest: 0
    readonly property var lines: reference?.lines || []
    property var parts: []
    readonly property bool aligned: pairedView && lines.length > 0 && !calibrating
    property string nativeName: ""
    property int nativeCount: 0
    readonly property bool matchingScore: nativeCount > 0 && nativeName === scoreName && nativeCount === scoreCount

    onReferenceChanged: {
        if (reference?.parts)
            parts = reference.parts
    }

    function post(path, data, done) {
        const request = new XMLHttpRequest()
        data.name = scoreName
        data.count = scoreCount
        request.onreadystatechange = function() {
            if (request.readyState !== XMLHttpRequest.DONE)
                return
            if (!request.status) {
                done(null, "PDF 服务没有响应。")
                return
            }
            let payload
            try {
                payload = JSON.parse(request.responseText)
            } catch (error) {
                done(null, "无法读取 PDF 预览。")
                return
            }
            done(request.status === 200 ? payload : null, payload.error || "")
        }
        request.open("POST", "http://127.0.0.1:" + Connection.port + path)
        request.setRequestHeader("Content-Type", "application/json")
        request.setRequestHeader("Authorization", "Bearer " + Connection.token)
        request.send(JSON.stringify(data))
    }

    function loadReference() {
        const revision = ++documentRequest
        ++pageRequest
        saving = false
        hoverBar = 0
        rowList = []
        reference = null
        preview = null
        paired = null
        frames = []
        calibrating = false
        loading = true
        message = ""
        post("/reference", {}, (result, error) => {
            if (revision !== documentRequest)
                return
            loading = false
            message = error
            if (!result || !result.pages) {
                parts = []
                return
            }
            present(result)
        })
    }

    function choosePdf() {
        const revision = documentRequest
        picking = true
        message = ""
        post("/pick", {}, (result, error) => {
            picking = false
            if (revision !== documentRequest) return
            message = error
            if (!result || result.cancelled)
                return
            ++documentRequest
            calibrating = false
            present(result)
        })
    }

    function present(result, notice = "", preserve = false) {
        const oldLine = line
        const sameRows = rowList.length && rowList.join() === selectedLines().join()
        reference = result
        if (preserve && aligned && !sameRows && lines[oldLine])
            showLine(oldLine, notice)
        else if (preserve && !aligned && page < reference.pages)
            showPage(page, notice)
        else
            follow(notice, true)
    }

    function selectedLines() {
        const list = []
        for (let i = 0; i < lines.length; ++i)
            if (lines[i][0] <= lastBar && lines[i][1] >= bar)
                list.push(i)
        return list
    }

    function follow(notice = "", force = false) {
        if (!reference)
            return
        if (aligned) {
            const indices = selectedLines()
            if (!indices.length && bar) {
                pairedView = false
                showPage(currentBox()?.[2] ?? 0, "选区没有逐行坐标，可在整页校准。")
                return
            }
            const wanted = indices.length ? indices : [0]
            if (force || wanted.join() !== rowList.join())
                showLine(wanted[0], notice, wanted)
            else
                centerSelection()
        } else {
            const next = currentBox()?.[2] ?? (force ? 0 : page)
            if (force || next !== page || !preview)
                showPage(next, notice)
            else
                showOutline()
        }
    }

    function showLine(number, notice = "", indices = null) {
        if (!aligned || number < 0 || number >= lines.length)
            return
        const revision = ++pageRequest
        hoverBar = 0
        rowList = []
        line = number
        paired = null
        loading = true
        message = ""
        paper.contentY = 0
        paper.contentX = 0
        post("/line", {line: number}, (result, error) => {
            if (revision !== pageRequest)
                return
            paired = result
            loading = false
            message = error || notice
            if (result) {
                rowList = indices || [number]
                Qt.callLater(centerSelection)
            }
        })
    }

    function centerSelection() {
        if (!paired || !aligned || !bar)
            return
        const box = paired.source.boxes.find(b => b[0] <= lastBar && b[1] >= bar)
        if (!box)
            return
        const scale = paired.source.span / spanFor(paired)
        const targetX = (box[2] + box[4] / 2) * scale * paper.contentWidth
        paper.contentX = Math.max(0, Math.min(paper.contentWidth - paper.width, targetX - paper.width * .35))
        paper.contentY = 0
    }

    function spanFor(row) {
        return Math.max(row.source.span, ...row.score.map(strip => strip.span))
    }

    function switchPart(index) {
        const next = parts[index]
        if (!next)
            return
        selectionKey = ""
        pinnedPart = true
        scoreName = next.name
        scoreCount = next.count
        setRange(matchingScore ? selectedRange(api.engraving.curScore) : [0, 0])
        loadReference()
    }

    function nextPending() {
        const current = parts.findIndex(item => item.name === scoreName && item.count === scoreCount)
        const ordered = parts.slice(current + 1).concat(parts.slice(0, current))
        const next = ordered.find(item => !item.approved)
        if (next)
            switchPart(parts.indexOf(next))
    }

    function review(passed, ticket = "") {
        const revision = documentRequest
        if (passed && (!matchingScore || !ticket)) {
            message = "请先打开对应工程再确认。"
            return
        }
        saving = true
        post("/review", {passed: passed, ticket: ticket, version: reference.version}, (result, error) => {
            if (revision !== documentRequest)
                return
            saving = false
            message = error
            if (result)
                reference = result
        })
    }

    function selectBars(first, last) {
        const score = api.engraving.curScore
        if (!matchingScore || !score || first < 1 || last > scoreCount || first > last
                || score.scoreName !== scoreName || score.nmeasures !== scoreCount)
            return
        let startMeasure = score.firstMeasure
        for (let i = 1; startMeasure && i < first; ++i)
            startMeasure = startMeasure.nextMeasure
        let endMeasure = startMeasure
        for (let i = first; endMeasure && i < last; ++i)
            endMeasure = endMeasure.nextMeasure
        const start = startMeasure?.firstSegment?.tick
        const end = endMeasure?.nextMeasure?.firstSegment?.tick ?? (score.lastSegment?.tick + 1)
        if (!Number.isInteger(start) || !Number.isInteger(end)
                || score.selection.selectRange(start, end, 0, score.nstaves) === false) {
            message = "无法定位该段，请在工程里选取。"
            return
        }
        selectionKey = ""
        score.showElementInScore(startMeasure, 0)
        setRange([first, last])
        stepSize = last - first + 1
        follow()
    }

    function stepSelection(direction) {
        const size = stepSize || lengthSelected
        if (direction > 0)
            selectBars(lastBar + 1, Math.min(scoreCount, lastBar + size))
        else
            selectBars(Math.max(1, bar - size), bar - 1)
        stepSize = size
    }

    function geometry(score) {
        const starts = new Map()
        let ordinal = 1
        for (let measure = score.firstMeasure; measure; measure = measure.nextMeasure) {
            if (measure.firstSegment)
                starts.set(measure.firstSegment.tick, ordinal)
            ordinal++
        }
        const boxes = []
        for (let i = 0; i < score.pages.length; i++) {
            const page = score.pages[i]
            for (let j = 0; j < page.systems.length; j++) {
                const system = page.systems[j]
                const last = system.lastMeasure?.firstSegment?.tick
                for (let item = system.firstMeasure; item?.firstSegment && item.firstSegment.tick <= last;
                     item = item.nextMeasureMM) {
                    const start = starts.get(item.firstSegment.tick)
                    const bounds = item.bbox, pos = item.pagePos
                    const x = Math.max(0, (pos.x + bounds.x) / page.bbox.width)
                    const y = Math.max(0, (pos.y + bounds.y) / page.bbox.height)
                    if (!start || (boxes.length && start <= boxes[boxes.length - 1][0]))
                        continue
                    boxes.push([start, start, i, x, y, Math.min(1-x, bounds.width / page.bbox.width),
                                Math.min(1-y, bounds.height / page.bbox.height)])
                }
            }
        }
        for (let i = 0; i < boxes.length; i++)
            boxes[i][1] = (boxes[i+1]?.[0] ?? score.nmeasures + 1) - 1
        return boxes
    }

    function refreshPreview(approveWhenCurrent = false) {
        if (!matchingScore || busy)
            return
        const revision = documentRequest
        const version = reference.version
        saving = true
        message = ""
        post("/capture-path", {}, (request, error) => {
            if (revision !== documentRequest)
                return
            const score = api.engraving.curScore
            if (!request || !matchingScore || !score || score.scoreName !== scoreName
                    || score.nmeasures !== scoreCount || !api.engraving.writeScore(score, request.file, "pdf")) {
                saving = false
                message = error || "MuseScore 无法导出当前谱面。请切回分页视图后重试。"
                return
            }
            const boxes = geometry(score)
            post("/capture", {ticket: request.ticket, boxes: boxes}, (result, problem) => {
                if (revision !== documentRequest)
                    return
                saving = false
                message = problem
                if (!result)
                    return
                if (approveWhenCurrent && version === result.version) {
                    reference = result
                    review(true, request.ticket)
                } else {
                    present(result, approveWhenCurrent ? "工程预览已更新，请复核后确认通过。" : "", true)
                }
            })
        })
    }

    function showPage(number, notice = "") {
        if (!reference || number < 0 || number >= reference.pages)
            return
        const revision = ++pageRequest
        hoverBar = 0
        rowList = []
        page = number
        preview = null
        frames = []
        dragRect = null
        paper.contentY = 0
        loading = true
        message = ""
        post("/page", {page: number}, (result, error) => {
            if (revision !== pageRequest)
                return
            loading = false
            message = error || notice
            preview = result
            showOutline()
        })
    }

    function containingMeasure(item) {
        while (item && item.type !== api.engraving.Element.MEASURE)
            item = item.parent
        return item
    }

    // MuseScore ranges are half-open. A null endSegment means through the last bar.
    function selectedRange(score) {
        const selection = score.selection
        const range = selection.isRange
        const item = range ? selection.startSegment : selection.elements[0]
        const start = range ? item?.tick : containingMeasure(item)?.firstSegment?.tick
        if (!Number.isInteger(start))
            return [0, 0]
        const stop = range ? (selection.endSegment?.tick ?? Infinity) : start + 1
        let first = 0, last = 0
        let measure = score.firstMeasure
        for (let i = 1; measure && i <= score.nmeasures; ++i, measure = measure.nextMeasure) {
            const tick = measure.firstSegment?.tick
            if (!Number.isInteger(tick))
                continue
            if (tick >= stop)
                break
            if (tick <= start)
                first = i
            last = i
            if (!range && tick === start)
                break
        }
        return first ? [first, last] : [0, 0]
    }

    function setRange(bounds) {
        stepSize = 0
        bar = bounds[0]
        lastBar = bounds[1]
    }

    function refreshSelection() {
        if (picking)
            return
        const score = api.engraving.curScore
        const nextName = score ? score.scoreName : ""
        const nextCount = score ? score.nmeasures : 0
        nativeName = nextName
        nativeCount = nextCount
        if (pinnedPart && !matchingScore)
            return
        if (matchingScore) {
            pinnedPart = false
            if (calibrating || saving)
                return
            // Avoid walking hundreds of measures on every idle timer tick.
            const selection = score.selection
            const key = selection.isRange ? "r" + selection.startSegment?.tick + "/" + selection.endSegment?.tick
                    : "m" + containingMeasure(selection.elements[0])?.firstSegment?.tick
            if (key === selectionKey)
                return
            selectionKey = key
        } else {
            selectionKey = ""
        }
        const bounds = score ? selectedRange(score) : [0, 0]
        if (nextName !== scoreName || nextCount !== scoreCount) {
            scoreName = nextName
            scoreCount = nextCount
            setRange(bounds)
            if (scoreCount) {
                loadReference()
            } else {
                ++documentRequest
                ++pageRequest
                hoverBar = 0
                rowList = []
                saving = false
                reference = null
                preview = null
                paired = null
                parts = []
                frames = []
                loading = false
            }
        } else if (!calibrating && !saving && (bounds[0] !== bar || bounds[1] !== lastBar)) {
            setRange(bounds)
            message = ""
            if (bar)
                follow()
            else if (!aligned)
                showOutline()
            else if (rowList.length > 1)
                showLine(line)
        }
    }

    function currentBox() {
        return !reference || !bar ? null : reference.boxes.find(b => b[0] <= lastBar && b[1] >= bar)
    }

    function overlaps(box) {
        return bar > 0 && box[0] <= lastBar && box[1] >= bar
    }

    function rangeText(first, last) {
        if (!reference || !first) return ""
        const a = reference.labels?.[first - 1] ?? (reference.first + first - 1)
        const b = reference.labels?.[last - 1] ?? (reference.first + last - 1)
        if (first === last) return barLabel(first)
        return typeof a === "number" && typeof b === "number" ? "第 " + a + "–" + b + " 小节"
                : barLabel(first) + " – " + barLabel(last)
    }

    function barLabel(index = bar) {
        const label = reference.labels?.[index - 1] ?? (reference.first + index - 1)
        return typeof label === "number" ? "第 " + label + " 小节" : label
    }

    function combineFrames(boxes, offset) {
        const result = []
        for (const box of boxes) {
            const [x, y, w, h] = box.slice(offset)
            const prev = result[result.length - 1]
            if (prev && Math.abs(prev[0] + prev[2] - x) < .004
                    && Math.abs(prev[1] - y) < .005 && Math.abs(prev[3] - h) < .005)
                prev[2] = x + w - prev[0]
            else
                result.push([x, y, w, h])
        }
        return result
    }

    function showOutline() {
        frames = preview && reference && bar ?
            combineFrames(reference.boxes.filter(b => b[2] === page && overlaps(b)), 3) : []
        if (outline)
            Qt.callLater(centerOutline)
    }

    function centerOutline() {
        if (!outline)
            return
        const top = Math.min(...frames.map(f => f[1])) * image.height
        const bottom = Math.max(...frames.map(f => f[1] + f[3])) * image.height
        const center = Math.min((top + bottom) / 2, top + paper.height / 2 - 32)
        paper.contentY = Math.max(0, Math.min(paper.contentHeight - paper.height, center - paper.height / 2))
        paper.contentX = Math.max(0, Math.min(paper.contentWidth - paper.width,
                (outline[0] + outline[2] / 2) * image.width - paper.width / 2))
    }

    function saveAnchor(rect) {
        calibrating = false
        dragRect = null
        const revision = documentRequest
        saving = true
        post("/anchor", {bar: bar, page: page, rect: rect}, (result, error) => {
            if (revision !== documentRequest)
                return
            saving = false
            message = error
            if (result)
                reference = result
            showOutline()
        })
    }

    Component.onCompleted: api.log.info("原谱对照浮窗已打开")

    Timer {
        interval: 155
        repeat: true
        running: root.visible
        triggeredOnStart: true
        onTriggered: root.refreshSelection()
    }

    readonly property int lastLine: rowList.length ? rowList[rowList.length - 1] : line
    readonly property bool inSelection: bar > 0 && (aligned ?
        selectedLines().join() === rowList.join() : frames.length > 0)
    readonly property int passedCount: parts.filter(part => part.approved).length
    readonly property bool ready: reference !== null && !busy && !calibrating

    function changeZoom(level) {
        zoom = Math.max(1, Math.min(2.5, level))
        Qt.callLater(aligned ? centerSelection : centerOutline)
    }

    function pickMeasure(box, modifiers) {
        if (!box || !matchingScore)
            return
        if ((modifiers & Qt.ShiftModifier) && bar)
            selectBars(Math.min(bar, box[0]), Math.max(bar, box[1]))
        else
            selectBars(box[0], box[1])
    }

    component ActionButton: AbstractButton {
        id: action
        property bool primary: false
        property bool active: false
        property string hint: ""
        hoverEnabled: true
        padding: 9
        implicitHeight: 29
        implicitWidth: Math.max(30, buttonText.implicitWidth + padding * 2)
        opacity: enabled ? 1 : .46
        Accessible.name: hint || text
        ToolTip.visible: hovered && hint.length > 0
        ToolTip.delay: 550
        ToolTip.text: hint
        background: Rectangle {
            radius: 6
            border.width: action.visualFocus ? 2 : 1
            border.color: action.visualFocus ? "#25867a" : action.primary ? "#116958"
                          : action.active ? "#acd8c9" : "#d9e0e1"
            color: action.primary ? (action.hovered ? "#0a594b" : "#126c5a")
                   : action.down ? "#c6e7df" : action.active ? "#ddf2eb"
                   : action.hovered ? "#eef4f3" : "#ffffff"
        }
        contentItem: Text {
            id: buttonText
            text: action.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.pixelSize: 13
            font.weight: Font.Medium
            color: action.primary ? "white" : action.active ? "#0e6856" : "#26383b"
        }
    }

    component Caption: Text {
        font.pixelSize: 13
        color: "#455b61"
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }

    Rectangle {
        anchors.fill: parent
        color: "#edf1f2"
        ColumnLayout {
            anchors.fill: parent
            spacing: 0
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: header.implicitHeight + 22
                color: "#ffffff"
                ColumnLayout {
                    id: header
                    anchors.fill: parent
                    anchors.margins: 11
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        visible: root.parts.length > 0
                        spacing: 9
                        ComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 95
                            textRole: "display"
                            model: root.parts.map(p => ({display: (p.approved ? "✓  " : "") + p.label}))
                            currentIndex: root.parts.findIndex(p => p.name === root.scoreName && p.count === root.scoreCount)
                            enabled: root.parts.length > 1 && root.ready
                            onActivated: index => root.switchPart(index)
                            Accessible.name: "分谱"
                        }
                        Caption { text: root.passedCount + " / " + root.parts.length + " 已通过" }
                        ActionButton {
                            text: "下一待审"
                            enabled: root.parts.some(p => !p.approved && (p.name !== root.scoreName || p.count !== root.scoreCount)) && root.ready
                            visible: root.parts.length > 1
                            onClicked: root.nextPending()
                        }
                        ActionButton {
                            text: "打开工程"
                            visible: Boolean(root.reference?.editable) && !root.matchingScore
                            primary: true
                            enabled: root.ready
                            hint: "打开对应工程后可定位和审阅"
                            onClicked: root.post("/open", {}, (result, error) => { root.message = error })
                        }
                        ActionButton {
                            text: "更新谱面"
                            visible: root.matchingScore && root.reference !== null
                            enabled: root.ready
                            hint: "从当前工程重新生成对照"
                            onClicked: root.refreshPreview()
                        }
                        ActionButton {
                            text: root.reference?.approved ? "✓ 已通过" : "审阅通过"
                            visible: Boolean(root.reference?.version) && root.matchingScore
                            enabled: root.ready
                            primary: !root.reference?.approved
                            active: Boolean(root.reference?.approved)
                            hint: root.reference?.approved ? "恢复待审" : "核验当前谱面并确认整份分谱通过"
                            onClicked: root.reference.approved ? root.review(false) : root.refreshPreview(true)
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 5
                        ActionButton {
                            text: root.reference ? "更换 PDF" : "选择 PDF"
                            enabled: root.scoreCount > 0 && !root.busy && !root.calibrating
                            onClicked: root.choosePdf()
                        }
                        Caption {
                            Layout.fillWidth: true
                            elide: Text.ElideMiddle
                            text: root.reference?.file ?? ""
                        }
                        ActionButton {
                            text: root.calibrating ? "取消" : "校准小节"
                            visible: !!root.reference && !root.aligned && root.matchingScore && root.lengthSelected === 1
                            enabled: !!root.preview && !root.busy
                            active: root.calibrating
                            onClicked: { root.pairedView = false; root.calibrating = !root.calibrating }
                        }
                        ActionButton {
                            text: "逐行"
                            active: root.aligned
                            visible: root.lines.length > 0
                            enabled: root.ready
                            onClicked: { root.pairedView = true; root.follow("", true) }
                        }
                        ActionButton {
                            text: "整页"
                            active: !root.aligned
                            visible: root.lines.length > 0
                            enabled: root.ready
                            onClicked: {
                                const sourcePage = root.paired?.source?.page ?? 0
                                root.pairedView = false
                                root.showPage(root.currentBox()?.[2] ?? sourcePage)
                            }
                        }
                        ActionButton {
                            text: "‹"
                            hint: root.aligned ? "上一行" : "上一页"
                            visible: !!root.reference
                            enabled: root.ready && (root.aligned ? root.line > 0 : root.page > 0)
                            onClicked: root.aligned ? root.showLine(root.line - 1) : root.showPage(root.page - 1)
                        }
                        Caption {
                            visible: !!root.reference
                            text: root.aligned ? (root.line + 1) + (root.lastLine === root.line ? "" : "–" + (root.lastLine + 1))
                                  + " / " + root.lines.length + " 行" : (root.page + 1) + " / " + (root.reference?.pages ?? 0) + " 页"
                        }
                        ActionButton {
                            text: "›"
                            hint: root.aligned ? "下一行" : "下一页"
                            visible: !!root.reference
                            enabled: root.ready && (root.aligned ? root.lastLine + 1 < root.lines.length : root.page + 1 < root.reference.pages)
                            onClicked: root.aligned ? root.showLine(root.lastLine + 1) : root.showPage(root.page + 1)
                        }
                        ActionButton {
                            text: "−"; hint: "缩小"; visible: !!root.reference
                            enabled: root.zoom > 1 && !root.calibrating
                            onClicked: root.changeZoom(root.zoom - .25)
                        }
                        ActionButton {
                            text: Math.round(root.zoom * 100) + "%"; hint: "恢复适宽"; visible: !!root.reference
                            enabled: !root.calibrating
                            onClicked: root.changeZoom(1)
                        }
                        ActionButton {
                            text: "＋"; hint: "放大"; visible: !!root.reference
                            enabled: root.zoom < 2.5 && !root.calibrating
                            onClicked: root.changeZoom(root.zoom + .25)
                        }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                height: 2
                color: "#dce7e4"
                Rectangle {
                    width: root.parts.length ? parent.width * root.passedCount / root.parts.length : 0
                    height: parent.height
                    color: "#19816d"
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 14
                Layout.rightMargin: 12
                Layout.preferredHeight: 45
                spacing: 6
                Caption {
                    Layout.fillWidth: true
                    color: "#173d39"
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    text: !root.scoreCount ? "请在 MuseScore 打开工程" :
                          !root.reference ? (root.loading ? "正在读取分谱…" : "选择与工程对应的原谱 PDF") :
                          root.calibrating ? "在原谱上框选" + root.barLabel() :
                          root.bar ? root.rangeText(root.bar, root.lastBar) +
                          (root.lengthSelected > 1 ? "   ·   选中 " + root.lengthSelected + " 小节" : "") +
                          (!root.currentBox() ? "   ·   待校准" : "") :
                          !root.matchingScore ? "正在预览其他分谱" : "在工程里点选音符，或拖选一段"
                }
                Caption {
                    visible: root.aligned && root.hoverBar > 0 && root.width > 620
                    color: "#925317"
                    text: root.rangeText(root.hoverBar, root.hoverEnd)
                    Layout.rightMargin: 6
                }
                ActionButton {
                    text: "回到选区"
                    visible: root.bar > 0 && !root.inSelection && !!root.currentBox() && root.ready
                    onClicked: root.follow("", true)
                }
                ActionButton {
                    text: "‹  上一段"
                    hint: "向前选择同样多的小节"
                    visible: root.matchingScore && (root.lengthSelected > 1 || root.stepSize > 1) && !!root.reference
                    enabled: root.ready && root.bar > 1
                    onClicked: root.stepSelection(-1)
                }
                ActionButton {
                    text: "下一段  ›"
                    hint: "向后选择同样多的小节"
                    visible: root.matchingScore && (root.lengthSelected > 1 || root.stepSize > 1) && !!root.reference
                    enabled: root.ready && root.lastBar < root.scoreCount
                    onClicked: root.stepSelection(1)
                }
            }
            Caption {
                Layout.fillWidth: true
                Layout.leftMargin: 14
                Layout.rightMargin: 14
                Layout.bottomMargin: 8
                visible: text.length > 0
                wrapMode: Text.WordWrap
                color: "#8a4e11"
                text: root.message || (root.picking ? "请在系统窗口选择 PDF" :
                      root.saving ? "正在核验谱面…" :
                      root.loading ? "正在载入对照…" : "")
            }
            Flickable {
                id: paper
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: width * root.zoom
                contentHeight: root.aligned ? rows.height * rows.scale + 6 : image.height
                boundsBehavior: Flickable.StopAtBounds
                interactive: !root.calibrating
                clip: true
                ScrollBar.vertical: ScrollBar {}
                ScrollBar.horizontal: ScrollBar {}
                Image {
                    id: image
                    visible: !root.aligned
                    width: paper.contentWidth
                    height: root.preview ? width * root.preview.ratio : 0
                    source: root.preview?.image ?? ""
                    cache: false
                    Repeater {
                        model: root.dragRect ? [root.dragRect] : root.frames
                        Highlight { frame: modelData }
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: !root.calibrating && root.matchingScore && root.ready
                        onClicked: mouse => {
                            const x = mouse.x / width, y = mouse.y / height
                            const box = root.reference.boxes.find(b => b[2] === root.page && b[3] <= x &&
                                x <= b[3]+b[5] && b[4] <= y && y <= b[4]+b[6])
                            root.pickMeasure(box, mouse.modifiers)
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: root.calibrating
                        cursorShape: Qt.CrossCursor
                        property real startX: 0
                        property real startY: 0

                        function coordinate(position, extent) {
                            return Math.min(1, Math.max(0, position / extent))
                        }

                        onPressed: mouse => {
                            startX = coordinate(mouse.x, width)
                            startY = coordinate(mouse.y, height)
                            root.dragRect = [startX, startY, 0, 0]
                        }
                        onPositionChanged: mouse => {
                            if (!pressed)
                                return
                            const x = coordinate(mouse.x, width)
                            const y = coordinate(mouse.y, height)
                            root.dragRect = [Math.min(startX, x), Math.min(startY, y),
                                             Math.abs(startX - x), Math.abs(startY - y)]
                        }
                        onCanceled: root.dragRect = null
                        onReleased: {
                            const rect = root.dragRect
                            if (rect && rect[2] > .003 && rect[3] > .003)
                                root.saveAnchor(rect)
                            else
                                root.dragRect = null
                        }
                    }
                }
                Column {
                    id: rows
                    visible: root.aligned
                    // Keep two adjacent source lines together when they almost fit.
                    scale: root.zoom === 1 && root.rowList.length === 2 && height > 0 ?
                           Math.max(.76, Math.min(1, (paper.height - 6) / height)) : 1
                    transformOrigin: Item.Top
                    x: 10
                    width: paper.contentWidth - 20
                    spacing: 10
                    Repeater {
                        model: root.rowList
                        delegate: RowPair {
                            rowNumber: modelData
                            width: rows.width
                        }
                    }
                }
            }
            Caption {
                visible: root.matchingScore && !!root.reference && !root.calibrating
                Layout.leftMargin: 14
                Layout.fillWidth: true
                Layout.preferredHeight: 28
                font.pixelSize: 12
                text: root.aligned ? "悬停对照   ·   拖选或 Shift + 点击扩展选区   ·   保存后点「更新谱面」"
                                  : "点击定位   ·   Shift + 点击扩展选区   ·   选中单个小节可校准"
            }
        }
    }

    component RowPair: Rectangle {
        id: pair
        property int rowNumber: -1
        property var extra: null
        property string problem: ""
        readonly property var row: rowNumber === root.line ? root.paired : extra
        readonly property real unit: row ? root.spanFor(row) : 1
        readonly property var bounds: root.lines[rowNumber]
        readonly property bool nearby: y < paper.contentY + paper.height + 400 && y + height > paper.contentY - 400
        height: row ? contents.implicitHeight + 12 : 280
        radius: 8
        color: "white"
        // Fetch extra rows only as they approach the viewport.
        Timer {
            interval: 60
            running: pair.nearby && pair.rowNumber >= 0 && !pair.row && !pair.problem && pair.rowNumber !== root.line
            onTriggered: {
                const rev = root.pageRequest
                root.post("/line", {line: pair.rowNumber}, (result, error) => {
                    if (rev !== root.pageRequest) return
                    pair.extra = result
                    pair.problem = error
                })
            }
        }
        Caption {
            anchors.centerIn: parent
            visible: !pair.row
            text: pair.problem || "正在载入谱行…"
        }
        Column {
            id: contents
            visible: !!pair.row
            width: parent.width
            spacing: 1
            Caption {
                leftPadding: 11
                height: 28
                color: "#136856"
                font.weight: Font.DemiBold
                text: pair.row && pair.bounds ? "原谱    " + root.rangeText(pair.bounds[0], pair.bounds[1])
                    + "    ·    第 " + (pair.row.source.page + 1) + " 页" : ""
            }
            ComparisonStrip {
                content: pair.row?.source ?? null
                width: content ? contents.width * content.span / pair.unit : 0
            }
            Rectangle { width: parent.width; height: 1; color: "#e5ebeb" }
            Caption {
                leftPadding: 11
                height: 25
                color: "#3b5d89"
                font.weight: Font.DemiBold
                text: "MuseScore"
            }
            Repeater {
                model: pair.row?.score ?? []
                ComparisonStrip {
                    content: modelData
                    width: contents.width * content.span / pair.unit
                }
            }
        }
    }

    component Highlight: Rectangle {
        property var frame
        x: parent.width * frame[0]
        y: parent.height * frame[1]
        width: parent.width * frame[2]
        height: parent.height * frame[3]
        color: "#292ace94"
        border.color: "#158367"
        border.width: 1
        radius: 2
    }

    component ComparisonStrip: Image {
        id: strip
        property var content: null
        height: content ? width * content.ratio : 0
        source: content?.image ?? ""
        cache: false
        Repeater {
            model: strip.content ? root.combineFrames(strip.content.boxes.filter(b =>
                stripMouse.dragging ? b[0] <= stripMouse.toBar && b[1] >= stripMouse.fromBar : root.overlaps(b)), 2) : []
            Highlight { frame: modelData }
        }
        readonly property var hoverBox: root.hoverBar && content ?
            content.boxes.find(b => b[0] <= root.hoverEnd && b[1] >= root.hoverBar) : null
        Highlight {
            visible: !!strip.hoverBox
            frame: strip.hoverBox ? strip.hoverBox.slice(2) : [0, 0, 0, 0]
            color: "#37ffbb47"
            border.color: "#b3650d"
            border.width: 2
        }
        MouseArea {
            id: stripMouse
            anchors.fill: parent
            enabled: root.ready
            hoverEnabled: true
            acceptedButtons: root.matchingScore ? Qt.LeftButton : Qt.NoButton
            cursorShape: root.matchingScore ? Qt.PointingHandCursor : Qt.ArrowCursor
            property var anchorBox: null
            property var endBox: null
            readonly property bool dragging: pressed && !!anchorBox && !!endBox && anchorBox[0] !== endBox[0]
            readonly property int fromBar: dragging ? Math.min(anchorBox[0], endBox[0]) : 0
            readonly property int toBar: dragging ? Math.max(anchorBox[1], endBox[1]) : 0
            preventStealing: root.zoom === 1

            function hit(x) {
                return strip.content?.boxes.find(b => b[2] <= x / width && x / width <= b[2] + b[4])
            }
            onPressed: mouse => {
                anchorBox = hit(mouse.x)
                endBox = anchorBox
            }
            onPositionChanged: mouse => {
                const hovered = hit(mouse.x)
                if (pressed)
                    endBox = hovered || endBox
                root.hoverBar = hovered?.[0] ?? 0
                root.hoverEnd = hovered?.[1] ?? 0
            }
            onExited: root.hoverBar = 0
            onReleased: mouse => {
                const target = hit(mouse.x) || endBox
                if (anchorBox && target && anchorBox[0] !== target[0])
                    root.selectBars(Math.min(anchorBox[0], target[0]), Math.max(anchorBox[1], target[1]))
                else
                    root.pickMeasure(target, mouse.modifiers)
            }
        }
    }
}
