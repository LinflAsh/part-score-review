import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import MuseApi.Controls
import "Connection.js" as Connection

ExtensionBlank {
    id: root
    implicitWidth: 690
    implicitHeight: 720

    property string scoreName: ""
    property int scoreCount: 0
    property int bar: 0
    property int page: 0
    property int line: 0
    property bool pairedView: true
    property bool pinnedPart: false
    property var paired: null
    property var reference: null
    property var preview: null
    property var outline: null
    property var dragRect: null
    property bool calibrating: false
    property bool loading: false
    property bool picking: false
    property bool reportedHighlight: false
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
            try {
                const payload = JSON.parse(request.responseText)
                const success = request.status === 200
                done(success ? payload : null, payload.error || "")
            } catch (error) {
                done(null, "无法读取 PDF 预览。")
            }
        }
        request.open("POST", "http://127.0.0.1:" + Connection.port + path)
        request.setRequestHeader("Content-Type", "application/json")
        request.setRequestHeader("Authorization", "Bearer " + Connection.token)
        request.send(JSON.stringify(data))
    }

    function loadReference() {
        const revision = ++documentRequest
        ++pageRequest
        reference = null
        preview = null
        paired = null
        outline = null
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
        picking = true
        message = ""
        post("/pick", {}, (result, error) => {
            picking = false
            message = error
            if (!result || result.cancelled)
                return
            ++documentRequest
            calibrating = false
            present(result)
        })
    }

    function present(result, notice = "") {
        reference = result
        const match = currentBox()
        const matchLine = lineForBar()
        if (aligned)
            showLine(matchLine >= 0 ? matchLine : 0, notice)
        else
            showPage(match ? match[2] : 0, notice)
    }

    function lineForBar() {
        return lines.findIndex(range => range[0] <= bar && bar <= range[1])
    }

    function showLine(number, notice = "") {
        if (!aligned || number < 0 || number >= lines.length)
            return
        const revision = ++pageRequest
        line = number
        paired = null
        loading = true
        message = ""
        post("/line", {line: number}, (result, error) => {
            if (revision !== pageRequest)
                return
            paired = result
            loading = false
            message = error || notice
            paper.contentY = 0
        })
    }

    function switchPart(index) {
        const next = parts[index]
        if (!next)
            return
        pinnedPart = true
        scoreName = next.name
        scoreCount = next.count
        bar = matchingScore ? selectedMeasure(api.engraving.curScore) : 0
        loadReference()
    }

    function nextPending() {
        const current = parts.findIndex(item => item.name === scoreName && item.count === scoreCount)
        const ordered = parts.slice(current + 1).concat(parts.slice(0, current))
        const next = ordered.find(item => !item.approved)
        if (next)
            switchPart(parts.indexOf(next))
    }

    function review(passed) {
        post("/review", {passed: passed}, (result, error) => {
            message = error
            if (result)
                reference = result
        })
    }

    function goToBar(index) {
        if (!matchingScore)
            return
        const score = api.engraving.curScore
        let measure = score?.firstMeasure
        for (let step = 1; measure && step < index; step++)
            measure = measure.nextMeasure
        if (measure) {
            const start = measure.firstSegment?.tick
            const end = measure.nextMeasure?.firstSegment?.tick ?? (measure.lastSegment?.tick + 1)
            if (Number.isInteger(start) && Number.isInteger(end))
                score.selection.selectRange(start, end, 0, score.nstaves)
            score.showElementInScore(measure, 0)
            bar = index
            if (!aligned)
                showOutline()
        }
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
        if (!matchingScore)
            return
        const revision = documentRequest
        const version = reference.version
        loading = true
        post("/capture-path", {}, (request, error) => {
            if (revision !== documentRequest)
                return
            const score = api.engraving.curScore
            if (!request || !matchingScore || !score || !api.engraving.writeScore(score, request.file, "pdf")) {
                loading = false
                message = error || "MuseScore 无法导出当前谱面。请切回分页视图后重试。"
                return
            }
            const boxes = geometry(score)
            post("/capture", {ticket: request.ticket, boxes: boxes}, (result, problem) => {
                if (revision !== documentRequest)
                    return
                loading = false
                message = problem
                if (!result)
                    return
                if (approveWhenCurrent && version === result.version) {
                    reference = result
                    review(true)
                } else {
                    present(result, approveWhenCurrent ? "工程预览已更新，请复核后确认通过。" : "")
                }
            })
        })
    }

    function showPage(number, notice = "") {
        if (!reference || number < 0 || number >= reference.pages)
            return
        const revision = ++pageRequest
        page = number
        preview = null
        outline = null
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

    function selectedMeasure(score) {
        const selection = score.selection
        const item = selection.isRange ? selection.startSegment : selection.elements[0]
        const selected = containingMeasure(item)
        if (!selected || !selected.firstSegment)
            return 0
        const tick = selected.firstSegment.tick
        let measure = score.firstMeasure
        for (let index = 1; measure && index <= score.nmeasures; index++) {
            if (measure.firstSegment && measure.firstSegment.tick === tick)
                return index
            measure = measure.nextMeasure
        }
        return 0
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
        const nextBar = score ? selectedMeasure(score) : 0
        if (matchingScore)
            pinnedPart = false
        if (nextName !== scoreName || nextCount !== scoreCount) {
            scoreName = nextName
            scoreCount = nextCount
            bar = nextBar
            if (scoreCount) {
                loadReference()
            } else {
                ++documentRequest
                ++pageRequest
                reference = null
                preview = null
                paired = null
                parts = []
                outline = null
                loading = false
            }
        } else if (nextBar !== bar && !calibrating) {
            bar = nextBar
            const match = currentBox()
            const matchLine = lineForBar()
            if (aligned && matchLine >= 0 && matchLine !== line)
                showLine(matchLine)
            else if (!aligned && match && match[2] !== page)
                showPage(match[2])
            else if (!aligned)
                showOutline()
        }
    }

    function currentBox() {
        if (!reference || !bar)
            return null
        return reference.anchors[bar] ||
            reference.boxes.find(item => item[0] <= bar && bar <= item[1]) || null
    }

    function barLabel(index = bar) {
        const label = reference.labels?.[index - 1] ?? (reference.first + index - 1)
        return typeof label === "number" ? "第 " + label + " 小节" : label
    }

    function showOutline() {
        const match = currentBox()
        outline = preview && match && match[2] === page ? match.slice(3) : null
        if (outline) {
            if (!reportedHighlight) {
                reportedHighlight = true
                api.log.info("原谱对照已显示小节高亮")
            }
            Qt.callLater(centerOutline)
        }
    }

    function centerOutline() {
        if (!outline)
            return
        paper.contentY = Math.max(0, Math.min(paper.contentHeight - paper.height,
            (outline[1] + outline[3] / 2) * image.height - paper.height / 2))
    }

    function saveAnchor(rect) {
        calibrating = false
        dragRect = null
        const revision = documentRequest
        post("/anchor", {bar: bar, page: page, rect: rect}, (result, error) => {
            if (revision !== documentRequest)
                return
            message = error
            if (result)
                reference = result
            showOutline()
        })
    }

    Component.onCompleted: api.log.info("原谱对照浮窗已打开")

    Timer {
        interval: 240
        repeat: true
        running: root.visible
        triggeredOnStart: true
        onTriggered: root.refreshSelection()
    }

    Rectangle {
        anchors.fill: parent
        color: "#f0f0ed"

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.margins: 8
                visible: root.parts.length > 0
                ComboBox {
                    Layout.fillWidth: true
                    textRole: "display"
                    model: root.parts.map(part => ({
                        display: (part.approved ? "✓ " : "") + part.label
                    }))
                    currentIndex: root.parts.findIndex(part => part.name === root.scoreName && part.count === root.scoreCount)
                    enabled: root.parts.length > 1 && !root.loading && !root.picking
                    onActivated: index => root.switchPart(index)
                    Accessible.name: "分谱"
                }
                Label {
                    text: root.parts.filter(part => part.approved).length + " / " + root.parts.length + " 已通过"
                    color: "#252925"
                }
                Button {
                    text: "下一待审"
                    enabled: root.parts.some(part => !part.approved && part.name !== root.scoreName) && !root.loading
                    visible: root.parts.length > 1
                    onClicked: root.nextPending()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.margins: 8
                Button {
                    text: root.reference ? "更换 PDF" : "选择 PDF"
                    enabled: root.scoreCount > 0 && !root.loading && !root.picking
                    onClicked: root.choosePdf()
                }
                Label {
                    Layout.fillWidth: true
                    text: root.reference ? root.reference.file : ""
                    elide: Text.ElideMiddle
                    color: "#252925"
                }
                Button {
                    text: "打开工程"
                    visible: Boolean(root.reference?.editable) && !root.matchingScore
                    onClicked: root.post("/open", {}, (result, error) => { root.message = error })
                }
                Button {
                    text: "更新谱面"
                    visible: root.matchingScore && root.reference !== null
                    enabled: !root.loading && !root.picking
                    onClicked: root.refreshPreview()
                }
                Button {
                    text: root.reference?.approved ? "✓ 已通过" : "审阅通过"
                    visible: Boolean(root.reference?.version)
                    enabled: !root.loading && !root.picking
                    onClicked: {
                        if (root.reference.approved || !root.matchingScore)
                            root.review(!root.reference.approved)
                        else
                            root.refreshPreview(true)
                    }
                    Accessible.name: root.reference?.approved ? "恢复待审" : "审阅通过"
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 8
                Layout.rightMargin: 8
                Button {
                    text: root.aligned ? "整页" : "逐行"
                    visible: root.lines.length > 0
                    enabled: !root.picking && !root.calibrating
                    onClicked: {
                        root.pairedView = !root.pairedView
                        if (root.aligned)
                            root.showLine(Math.max(0, root.lineForBar()))
                        else
                            root.showPage(root.currentBox()?.[2] ?? 0)
                    }
                }
                Button {
                    text: "‹"
                    visible: root.reference !== null
                    enabled: (root.aligned ? root.line > 0 : root.page > 0) && !root.picking
                    onClicked: root.aligned ? root.showLine(root.line - 1) : root.showPage(root.page - 1)
                    Accessible.name: root.aligned ? "上一行" : "上一页"
                }
                Label {
                    text: !root.reference ? "" : root.aligned ?
                        (root.line + 1) + " / " + root.lines.length + " 行" :
                        (root.page + 1) + " / " + root.reference.pages + " 页"
                    color: "#252925"
                }
                Button {
                    text: "›"
                    visible: root.reference !== null
                    enabled: root.reference && !root.picking &&
                        (root.aligned ? root.line + 1 < root.lines.length : root.page + 1 < root.reference.pages)
                    onClicked: root.aligned ? root.showLine(root.line + 1) : root.showPage(root.page + 1)
                    Accessible.name: root.aligned ? "下一行" : "下一页"
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 8
                Layout.bottomMargin: 8
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#252925"
                    text: root.message || (root.picking ? "在系统窗口选择 PDF。" :
                        root.loading ? "正在载入原谱…" :
                        root.calibrating ? "在原谱上拖框，绑定当前小节。" :
                        !root.scoreCount ? "在 MuseScore 打开一份工程。" :
                        !root.reference ? "选择这份工程的原始 PDF。" :
                        root.aligned && root.lines[root.line] ?
                        root.barLabel(root.lines[root.line][0]) + " – " + root.barLabel(root.lines[root.line][1]) :
                        !root.bar ? "在 MuseScore 谱面点选一个音符或休止。" :
                        root.barLabel() +
                        (root.currentBox() ? "" : " · 待校准"))
                }
                Button {
                    visible: root.reference !== null && !root.aligned
                    enabled: root.bar > 0 && root.preview !== null && !root.picking
                    text: root.calibrating ? "取消" : "校准小节"
                    onClicked: {
                        root.pairedView = false
                        root.calibrating = !root.calibrating
                    }
                }
            }

            Flickable {
                id: paper
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: width
                contentHeight: root.aligned ? rows.height : image.height
                boundsBehavior: Flickable.StopAtBounds
                interactive: !root.calibrating
                clip: true

                Image {
                    id: image
                    visible: !root.aligned
                    width: paper.width
                    height: root.preview ? width * root.preview.ratio : 0
                    source: root.preview ? root.preview.image : ""
                    cache: false

                    Rectangle {
                        readonly property var frame: root.dragRect || root.outline
                        visible: frame !== null
                        x: frame ? image.width * frame[0] : 0
                        y: frame ? image.height * frame[1] : 0
                        width: frame ? image.width * frame[2] : 0
                        height: frame ? image.height * frame[3] : 0
                        color: "#33289458"
                        border.color: "#278256"
                        border.width: 2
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
                    visible: root.aligned && Boolean(root.paired)
                    width: paper.width
                    spacing: 4
                    readonly property real spanUnit: root.paired ?
                        Math.max(root.paired.source.span, ...root.paired.score.map(strip => strip.span)) : 1
                    Label { text: "原谱"; leftPadding: 10; color: "#252925" }
                    ComparisonStrip {
                        width: content ? rows.width * content.span / rows.spanUnit : rows.width
                        content: root.paired?.source ?? null
                    }
                    Label { text: "MuseScore"; leftPadding: 10; color: "#252925" }
                    Repeater {
                        model: root.paired?.score ?? []
                        ComparisonStrip { width: rows.width * content.span / rows.spanUnit; content: modelData }
                    }
                }
            }
        }
    }

    component ComparisonStrip: Image {
        id: strip
        property var content: null
        height: content ? width * content.ratio : 0
        source: content?.image ?? ""
        cache: false
        readonly property var selected: content?.boxes.find(box => box[0] <= root.bar && root.bar <= box[1])
        Rectangle {
            visible: Boolean(strip.selected)
            x: strip.selected ? strip.selected[2] * strip.width : 0
            y: strip.selected ? strip.selected[3] * strip.height : 0
            width: strip.selected ? strip.selected[4] * strip.width : 0
            height: strip.selected ? strip.selected[5] * strip.height : 0
            color: "#33289458"
            border.color: "#278256"
            border.width: 2
        }
        MouseArea {
            anchors.fill: parent
            enabled: root.matchingScore
            onClicked: mouse => {
                const x = mouse.x / width
                const box = strip.content?.boxes.find(item => item[2] <= x && x <= item[2] + item[4])
                if (box)
                    root.goToBar(box[0])
            }
        }
    }
}
