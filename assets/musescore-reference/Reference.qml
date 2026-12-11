import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import MuseApi.Controls
import "Connection.js" as Connection

ExtensionBlank {
    id: root
    implicitWidth: 590
    implicitHeight: 720

    property string scoreName: ""
    property int scoreCount: 0
    property int bar: 0
    property int page: 0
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
                done(request.status === 200 ? payload : null, payload.error || "")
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
        outline = null
        calibrating = false
        loading = true
        message = ""
        post("/reference", {}, (result, error) => {
            if (revision !== documentRequest)
                return
            loading = false
            message = error
            if (!result || !result.pages)
                return
            reference = result
            const match = currentBox()
            showPage(match ? match[2] : 0)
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
            reference = result
            calibrating = false
            const match = currentBox()
            showPage(match ? match[2] : 0)
        })
    }

    function showPage(number) {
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
            message = error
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
        const nextBar = score ? selectedMeasure(score) : 0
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
                outline = null
                loading = false
            }
        } else if (nextBar !== bar && !calibrating) {
            bar = nextBar
            const match = currentBox()
            if (match && match[2] !== page)
                showPage(match[2])
            else
                showOutline()
        }
    }

    function currentBox() {
        if (!reference || !bar)
            return null
        return reference.anchors[bar] ||
            reference.boxes.find(item => item[0] <= bar && bar <= item[1]) || null
    }

    function barLabel() {
        const label = reference.labels?.[bar - 1] ?? (reference.first + bar - 1)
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
                    text: "‹"
                    visible: root.reference !== null
                    enabled: root.page > 0 && !root.picking
                    onClicked: root.showPage(root.page - 1)
                    Accessible.name: "上一页"
                }
                Label {
                    text: root.reference ? (root.page + 1) + " / " + root.reference.pages : ""
                    color: "#252925"
                }
                Button {
                    text: "›"
                    visible: root.reference !== null
                    enabled: root.reference && root.page + 1 < root.reference.pages && !root.picking
                    onClicked: root.showPage(root.page + 1)
                    Accessible.name: "下一页"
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
                        !root.bar ? "在 MuseScore 谱面点选一个音符或休止。" :
                        root.barLabel() +
                        (root.currentBox() ? "" : " · 待校准"))
                }
                Button {
                    visible: root.reference !== null
                    enabled: root.bar > 0 && root.preview !== null && !root.picking
                    text: root.calibrating ? "取消" : "校准小节"
                    onClicked: root.calibrating = !root.calibrating
                }
            }

            Flickable {
                id: paper
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: width
                contentHeight: image.height
                boundsBehavior: Flickable.StopAtBounds
                interactive: !root.calibrating
                clip: true

                Image {
                    id: image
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
            }
        }
    }
}
