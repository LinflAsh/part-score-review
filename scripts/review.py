#!/usr/bin/env python3
"""Build a self-contained score comparison page and validate its return notes."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import secrets
import subprocess
import sys
import tempfile
import time
import webbrowser
import xml.etree.ElementTree as ET
from zipfile import ZipFile

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "review.html"
DPI = 360  # MuseScore .mpos units are 12 times the requested image DPI.
PAGE_PAYLOAD = "SCORE_REVIEW_DATA_PLACEHOLDER"
HANDOFF_PAYLOAD = '<script type="application/json" id="handoff">null</script>'
MAX_SUBMISSION = 4 * 1024 * 1024
DURATION = {
    "long": 16, "breve": 8, "whole": 4, "half": 2, "quarter": 1,
    "eighth": Fraction(1, 2), "16th": Fraction(1, 4),
    "32nd": Fraction(1, 8), "64th": Fraction(1, 16),
    "128th": Fraction(1, 32), "256th": Fraction(1, 64),
}
GRACE = {"acciaccatura", "appoggiatura", "grace4", "grace8", "grace16",
         "grace32", "grace8after", "grace16after", "grace32after", "graceafter"}

class ReviewError(Exception):
    pass


def digest(path):
    result = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def musescore_path(explicit):
    chosen = explicit or os.environ.get("MUSESCORE_BIN")
    if chosen:
        return chosen
    found = next((path for name in ("mscore", "musescore4", "MuseScore4", "musescore")
                  if (path := shutil.which(name))), None)
    if found:
        return found
    guesses = [
        Path("/Applications/MuseScore 4.app/Contents/MacOS/mscore"),
        Path("/Applications/MuseScore Studio.app/Contents/MacOS/mscore"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "MuseScore 4/bin/MuseScore4.exe",
    ]
    available = next((path for path in guesses if path.is_file()), None)
    if available is None:
        raise ReviewError("找不到 MuseScore 4。请通过 --musescore 指定实际可执行文件。")
    return str(available)


def export(binary, jobs, folder):
    plan = folder / "jobs.json"
    plan.write_text(json.dumps([{"in": str(src), "out": [str(o) for o in outs]}
                                for src, outs in jobs]), encoding="utf-8")
    env = os.environ.copy()
    if sys.platform.startswith("linux"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run([binary, "-r", str(DPI), "-j", str(plan)],
                            env=env, capture_output=True, timeout=300)
    missing = [p.name for _, outs in jobs for p in outs if not p.is_file() or not p.stat().st_size]
    if result.returncode or missing:
        diagnostic = (result.stderr or result.stdout).decode(errors="replace").strip()[-1800:]
        raise ReviewError(f"MuseScore 未生成完整预览。缺少 {', '.join(missing) or '无'}。\n{diagnostic}")


def native(path):
    if Path(path).suffix.lower() == ".mscx":
        root = ET.parse(path).getroot()
    else:
        with ZipFile(path) as archive:
            root_name = next((key for key in archive.namelist()
                              if "/" not in key and key.endswith(".mscx")), None)
            if root_name is None:
                raise ReviewError(f"{Path(path).name} 缺少 MuseScore 乐谱。")
            root = ET.fromstring(archive.read(root_name))
    score = root.find("Score")
    if score is None or score.find("Staff") is None:
        raise ReviewError(f"无法读取 {Path(path).name} 的主谱表。")
    return score


def read_pages(path, pixels):
    try:
        import fitz
    except ImportError as exc:
        raise ReviewError("生成审阅页需要 PyMuPDF。请在项目虚拟环境安装 pip install PyMuPDF。") from exc
    with fitz.open(path) as doc:
        if doc.needs_pass or not len(doc):
            raise ReviewError(f"PDF 无法读取或已加密。{Path(path).name}")
        return [
            {"width": p.rect.width, "height": p.rect.height,
             "image": "data:image/png;base64," + base64.b64encode(
                 p.get_pixmap(matrix=fitz.Matrix(min(3, pixels/p.rect.width), min(3, pixels/p.rect.width)),
                              colorspace=fitz.csGRAY, alpha=False).tobytes("png")).decode("ascii")}
            for p in doc
        ]


def score_positions(score, mpos, pages):
    groups = []
    number = 0
    for measure in score.find("Staff").findall("Measure"):
        count = measure.findtext("multiMeasureRest")
        if count is not None and groups:
            groups[-1][1] = number + int(count) - 1
        elif count is None:
            number += 1
            if not groups or number > groups[-1][1]:
                groups.append([number, number])
    elements = ET.parse(mpos).findall("elements/element")
    if len(elements) != len(groups):
        return number, []
    result = []
    scale = DPI * 12 / 72
    for (start, end), element in zip(groups, elements):
        idx = int(element.get("page"))
        page = pages[idx]
        width, height = page["width"]*scale, page["height"]*scale
        x, y, w, h = [float(element.get(key)) for key in ("x", "y", "sx", "sy")]
        if not (0 <= x <= width and 0 <= y <= height):
            return number, []
        result.append({"start": start, "end": end, "page": idx,
                       "rect": [x/width, y/height, min(w/width, 1-x/width), min(h/height, 1-y/height)]})
    return number, result


def valid_box(item, pages, measures):
    x, y, w, h = [float(v) for v in item["rect"]]
    return (0 <= int(item["page"]) < len(pages)
            and 1 <= int(item["start"]) <= int(item["end"]) <= measures
            and 0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1-x+0.00001 and 0 < h <= 1-y+0.00001)


def first_measure_number(score):
    bars = [bar for bar in score.find("Staff").findall("Measure") if bar.find("multiMeasureRest") is None]
    if not bars:
        return 1
    offset = int(bars[0].findtext("noOffset", "0"))
    if offset <= 0 or any(bar.findtext("irregular") == "1" for bar in bars):
        return 1
    if any(int(bar.findtext("noOffset", "0")) for bar in bars[1:]):
        return 1
    if any(node.findtext("subtype") == "section" for node in score.findall(".//LayoutBreak")):
        return 1
    return offset + 1


def first_playback_times(layout):
    times = {}
    for event in layout.findall("events/event"):
        times.setdefault(event.get("elid"), int(event.get("position")) / 1000)
    return times


def playback_data(mpos, spos, mp3, pages, boxes):
    measures = ET.parse(mpos)
    measure_times = first_playback_times(measures)
    bar_starts = {box["start"]: measure_times[element.get("id")]
                  for box, element in zip(boxes, measures.findall("elements/element"))
                  if element.get("id") in measure_times}
    segments = ET.parse(spos)
    segment_times = first_playback_times(segments)
    scale = DPI * 12 / 72
    points = [[] for _ in pages]
    for element in segments.findall("elements/element"):
        time = segment_times.get(element.get("id"))
        if time is None:
            continue
        index = int(element.get("page"))
        page = pages[index]
        x = float(element.get("x")) + float(element.get("sx")) / 2
        y = float(element.get("y"))
        points[index].append([round(x / (page["width"] * scale), 5),
                              round(y / (page["height"] * scale), 5), time])
    return {"src": "data:audio/mpeg;base64," + base64.b64encode(mp3.read_bytes()).decode("ascii"),
            "bars": bar_starts, "points": points}


def manifest_pairs(path):
    manifest = Path(path).expanduser().resolve()
    return [{**row, "pdf": manifest.parent / row["pdf"], "score": manifest.parent / row["score"]}
            for row in json.loads(manifest.read_text(encoding="utf-8"))["pairs"]]


def part_identity(source_hash, name):
    return sha256(f"{source_hash}\n{name}".encode("utf-8")).hexdigest()


def editable_scores(manifest):
    if not manifest:
        return {}
    scores = {}
    for row in manifest_pairs(manifest):
        pdf = row["pdf"]
        score = row["score"].resolve(strict=True)
        if score.suffix.lower() not in (".mscz", ".mscx") or not score.is_file():
            raise ReviewError(f"编辑路径须指向本地 MuseScore 工程。{score}")
        part = part_identity(digest(pdf), row.get("name") or pdf.stem)
        scores[part] = (digest(score), score)
    return scores


def open_score(path):
    if sys.platform == "darwin":
        binary = Path(musescore_path(None)).resolve()
        app = next((parent for parent in binary.parents if parent.suffix == ".app"), None)
        command = ["open", "-a", str(app), str(path)] if app else ["open", str(path)]
        subprocess.run(command, check=True, capture_output=True, timeout=5)
    else:
        subprocess.Popen([musescore_path(None), str(path)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def make(args):
    out = Path(args.output).expanduser().resolve()
    if out.suffix.lower() not in (".html", ".htm"):
        raise ReviewError("审阅页输出须使用 .html 后缀。")
    if out.exists():
        raise ReviewError("输出文件已存在。请另存新版本，便于找回旧审阅位置。")
    rows = [{"pdf": p, "score": s} for p, s in args.pair]
    if args.manifest:
        rows.extend(manifest_pairs(args.manifest))
    if not rows:
        raise ReviewError("请提供至少一组 --pair 原稿.pdf 对应声部.mscz。")
    binary = musescore_path(args.musescore)
    model = {"schema": "part-score-review/project@1", "title": args.title or "分谱审阅", "parts": []}
    with tempfile.TemporaryDirectory(prefix="part-score-review-") as staging:
        staging = Path(staging)
        jobs = []
        audio_jobs = []
        for index, row in enumerate(rows, 1):
            pdf, score = (Path(row[key]).expanduser().resolve(strict=True) for key in ("pdf", "score"))
            if pdf.suffix.lower() != ".pdf" or score.suffix.lower() not in (".mscx", ".mscz"):
                raise ReviewError(f"第 {index} 组需要原 PDF 与 .mscz 或 .mscx 工程。")
            row.update(pdf=pdf, score=score, native=native(score))
            row["preview"] = staging / f"part-{index}.pdf"
            row["mpos"] = staging / f"part-{index}.mpos"
            exports = [row["preview"], row["mpos"]]
            if args.audio:
                row["spos"] = staging / f"part-{index}.spos"
                row["mp3"] = staging / f"part-{index}.mp3"
                exports.append(row["spos"])
                audio_jobs.append((score, [row["mp3"]]))
            jobs.append((score, exports))
        export(binary, jobs, staging)
        if audio_jobs:
            export(binary, audio_jobs, staging)
        for row in rows:
            original = read_pages(row["pdf"], args.width)
            engraving = read_pages(row["preview"], args.width)
            count, positions = score_positions(row["native"], row["mpos"], engraving)
            given = [box for box in row.get("sourceBoxes", []) if valid_box(box, original, count)]
            original_hash, score_hash = digest(row["pdf"]), digest(row["score"])
            part_name = row.get("name") or row["pdf"].stem
            part_id = part_identity(original_hash, part_name)
            if any(item["id"] == part_id for item in model["parts"]):
                raise ReviewError("同一原 PDF 有重复声部名称。请用 manifest 区分名称。")
            part = {"id": part_id, "name": part_name, "sourceFile": row["pdf"].name,
                "scoreFile": row["score"].name, "sourceSha256": original_hash, "scoreSha256": score_hash,
                "measureCount": count, "firstMeasure": first_measure_number(row["native"]),
                "source": {"pages": original, "boxes": given},
                "score": {"pages": engraving, "boxes": positions}}
            if args.audio:
                if not positions:
                    raise ReviewError(f"{part_name} 的小节坐标与工程不一致，无法制作点谱试听。")
                part["audio"] = playback_data(row["mpos"], row["spos"], row["mp3"], engraving, positions)
            model["parts"].append(part)
    text = json.dumps(model, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as written:
        written.write(TEMPLATE.read_text(encoding="utf-8").replace(PAGE_PAYLOAD, text, 1))
    print(out)
    if not args.no_open and not webbrowser.open(out.as_uri()):
        print("浏览器未自动打开，请双击以上 HTML 文件。", file=sys.stderr)
    return 0


def inspect_issues(args):
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if data.get("schema") != "part-score-review/notes@1" or not isinstance(data.get("parts"), list):
        raise ReviewError("这不是本 Skill 导出的审阅意见。")
    pair_hashes = {(digest(pdf), digest(score)) for pdf, score in args.pair}
    for p in data["parts"]:
        if (p["sourceSha256"], p["scoreSha256"]) not in pair_hashes:
            raise ReviewError(f"{p['name']} 对不上提供的 PDF 或 MuseScore 版本。请打开正确版本复核。")
    print(f"# {data['title']}")
    for p in data["parts"]:
        reviewed = " · 已审" if p.get("reviewedSha256") == p["scoreSha256"] else ""
        print(f"\n## {p['name']} · {p['scoreFile']} · {p['scoreSha256'][:10]}{reviewed}")
        for issue in p["issues"]:
            measure = issue["measure"]
            first = p.get("firstMeasure", 1)
            loc = f"第 {measure + first - 1} 小节" if measure else "小节待定位"
            if measure and first != 1:
                loc += f"（该分谱内第 {measure} 小节）"
            page = f"{'原 PDF' if issue['side']=='source' else 'MuseScore'} 第 {issue['page']+1} 页"
            older = "，来自旧稿" if issue.get("scoreSha256") != p["scoreSha256"] else ""
            print(f"- [{issue['id']}] ({issue.get('state','open')}) {loc} {issue.get('beat','')} · {page}{older} · {issue['detail']}")
    return 0


def review_page(path):
    page = Path(path).read_text(encoding="utf-8")
    if HANDOFF_PAYLOAD not in page or PAGE_PAYLOAD in page:
        raise ReviewError("请先用当前版本的 make --no-open 生成审阅页。")
    return page


def submission_path(path):
    output = Path(path).resolve()
    if output.exists() or output.suffix.lower() != ".json":
        raise ReviewError("接收结果需要一个尚不存在的 .json 路径。")
    output.parent.mkdir(parents=True, exist_ok=True)
    return output


def write_once(output, data):
    temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False)
    staging = Path(temp.name)
    try:
        with temp:
            json.dump(data, temp, ensure_ascii=False, indent=2)
        os.link(staging, output)
    finally:
        staging.unlink()


def advance(args):
    session = Path(args.session).resolve(strict=True)
    review_page(args.html)
    output = submission_path(args.output)
    change = {"html": str(Path(args.html).resolve()), "output": str(output)}
    if args.edit_manifest:
        editable_scores(args.edit_manifest)
        change["editManifest"] = str(Path(args.edit_manifest).expanduser().resolve())
    write_once(session / "next.json", change)
    print(f"新版已交给当前审阅页，等待提交：{output}", flush=True)
    return 0


def finish(args):
    write_once(Path(args.session).resolve(strict=True) / "complete.json", {})
    return 0


def receive(args):
    page = review_page(args.html)
    output = submission_path(args.output)
    editors = editable_scores(args.edit_manifest)
    session = Path(args.session).resolve() if args.session else None
    if session:
        session.mkdir()
    queued = session / "next.json" if session else None
    completion = session / "complete.json" if session else None
    route = "/" + secrets.token_urlsafe(24)
    previous = json.loads(Path(args.previous).read_text(encoding="utf-8")) if args.previous else None
    revision = 1
    submitted = False

    class ReviewHandler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != host or self.path not in (route, route + "/status"):
                self.send_error(404)
                return
            if self.path.endswith("/status"):
                document = json.dumps({"revision": revision, "complete": bool(submitted and completion and completion.exists())}).encode("utf-8")
                content_type = "application/json"
            else:
                latest = json.loads(output.read_text(encoding="utf-8")) if submitted else previous
                payload = json.dumps({"route": route, "previous": latest, "revision": revision,
                                      "editable": {part: sha for part, (sha, _) in editors.items()},
                                      "follow": bool(session), "waiting": submitted}, ensure_ascii=False).replace("<", "\\u003c")
                document = page.replace(HANDOFF_PAYLOAD, HANDOFF_PAYLOAD.replace(">null<", f">{payload}<"), 1).encode("utf-8")
                content_type = "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(document)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(document)

        def do_POST(self):
            nonlocal submitted
            if (self.path not in (route, route + "/open-score") or
                    self.headers.get("Host") != host or self.headers.get("Origin") != origin):
                self.send_error(403)
                return
            if self.path.endswith("/open-score"):
                self.open_editor()
                return
            if submitted or (session and self.headers.get("X-Review-Revision") != str(revision)):
                self.send_error(409)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_SUBMISSION or self.headers.get_content_type() != "application/json":
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or data.get("schema") != "part-score-review/notes@1" or not isinstance(data.get("parts"), list):
                    raise ValueError
            except (ValueError, TimeoutError):
                self.send_error(400)
                return
            try:
                write_once(output, data)
            except OSError:
                self.send_error(500)
                return
            submitted = True
            self.send_response(204)
            self.end_headers()
            print(f"已收到提交：{output}", flush=True)

        def open_editor(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 512 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict) or not isinstance(request.get("part"), str):
                    raise ValueError
            except (ValueError, TimeoutError):
                self.send_error(400)
                return
            entry = editors.get(request["part"])
            if entry is None or request.get("score") != entry[0]:
                self.send_error(404)
                return
            path = entry[1]
            if not path.is_file() or path.is_symlink():
                self.send_error(404)
                return
            try:
                open_score(path)
            except (OSError, ReviewError, subprocess.SubprocessError):
                self.send_error(500)
                return
            self.send_response(204)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), ReviewHandler) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = f"http://{host}"
        url = origin + route
        print(f"等待网页提交：{url}", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        deadline = time.monotonic() + args.timeout
        while session or not submitted:
            if submitted and queued and queued.exists():
                change = json.loads(queued.read_text(encoding="utf-8"))
                next_page = review_page(change["html"])
                next_output = submission_path(change["output"])
                previous = json.loads(output.read_text(encoding="utf-8"))
                if "editManifest" in change:
                    editors = editable_scores(change["editManifest"])
                queued.unlink()
                page, output = next_page, next_output
                revision += 1
                submitted = False
                deadline = time.monotonic() + args.timeout
                print(f"已更新当前审阅页，等待第 {revision} 轮提交。", flush=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print("等待审阅超时。", file=sys.stderr)
                return 2
            server.timeout = min(1, remaining)
            was_submitted = submitted
            server.handle_request()
            if submitted and not was_submitted:
                deadline = time.monotonic() + args.timeout
    print(output, flush=True)
    return 0


def note_grid(staff):
    bars = []
    meter = None
    for measure in staff.findall("Measure"):
        if measure.find("multiMeasureRest") is not None:
            continue
        ts = measure.find("voice/TimeSig")
        if ts is not None and ts.findtext("sigN") and ts.findtext("sigD"):
            meter = (int(ts.findtext("sigN")), int(ts.findtext("sigD")))
        notes = Counter()
        for voice in measure.findall("voice"):
            offset = Fraction()
            ratios = []
            grace_index = 0
            for entry in voice:
                if entry.tag == "location":
                    offset += Fraction(entry.findtext("fractions", "0")) * 4
                elif entry.tag == "Tuplet":
                    ratios.append(Fraction(int(entry.findtext("normalNotes")), int(entry.findtext("actualNotes"))))
                elif entry.tag == "endTuplet" and ratios:
                    ratios.pop()
                elif entry.tag in ("Chord", "Rest"):
                    kind = entry.findtext("durationType")
                    grace = next((child.tag for child in entry if child.tag in GRACE), None)
                    if grace:
                        length = Fraction()
                        grace_index += 1
                    elif kind == "measure":
                        fallback = str(Fraction(*meter)) if meter else "1"
                        length = Fraction(entry.findtext("duration", fallback)) * 4
                    else:
                        if kind not in DURATION:
                            raise ReviewError(f"暂无法自动核对时值类型 {kind}。")
                        dots = int(entry.findtext("dots", "0"))
                        length = DURATION[kind] * Fraction(2**(dots+1)-1, 2**dots)
                        for ratio in ratios:
                            length *= ratio
                    for note in entry.findall("Note"):
                        ties = tuple(sorted(part.tag for span in note.findall("Spanner[@type='Tie']")
                                            for part in span if part.tag in ("prev", "next")))
                        notes[(offset, length, note.findtext("pitch"), note.findtext("play") == "0",
                               grace, grace_index if grace else 0, ties)] += 1
                    if not grace:
                        grace_index = 0
                    offset += length
        length = measure.get("len") or (str(Fraction(*meter)) if meter else None)
        # Some lower staves inherit meter/signature and repeat data from the first staff.
        bars.append((Fraction(length) if length else None, meter,
                     measure.find("startRepeat") is not None,
                     measure.findtext("endRepeat"), notes))
    return bars


def compare(args):
    staff_a = native(args.before).findall("Staff")
    staff_b = native(args.after).findall("Staff")
    if len(staff_a) != len(staff_b):
        raise ReviewError(f"谱表数量发生变化。{len(staff_a)} → {len(staff_b)}")
    differences = []
    total = 0
    for idx, (a, b) in enumerate(zip(staff_a, staff_b), 1):
        old, new = note_grid(a), note_grid(b)
        total += len(old)
        if len(old) != len(new):
            differences.append(f"谱表 {idx} 的小节数 {len(old)} → {len(new)}")
        for measure, (left, right) in enumerate(zip(old, new), 1):
            if left != right:
                differences.append(f"谱表 {idx} 第 {measure} 小节")
    if differences:
        print("实音或时间结构存在差异。" + "、".join(differences[:40]))
        if len(differences) > 40:
            print(f"另有 {len(differences)-40} 处。")
        return 2
    print(f"通过。{len(staff_a)} 条谱表，{total} 个谱表小节的实音、发声位置、时值、倚音顺序与延音一致。")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cli = parser.add_subparsers(dest="operation", required=True)
    creator = cli.add_parser("make", help="生成并打开离线审阅页")
    creator.add_argument("--pair", nargs=2, action="append", default=[], metavar=("PDF", "MSCZ"))
    creator.add_argument("--manifest")
    creator.add_argument("--output", "-o", required=True)
    creator.add_argument("--title")
    creator.add_argument("--musescore")
    creator.add_argument("--audio", action="store_true", help="用 MuseScore 音频为右侧谱面添加点选试听")
    creator.add_argument("--no-open", action="store_true")
    creator.add_argument("--width", type=int, default=1500, choices=range(800, 2401),
                         metavar="800–2400")
    creator.set_defaults(run=make)
    receiver = cli.add_parser("receive", help="打开本地审阅页并等待提交")
    receiver.add_argument("html")
    receiver.add_argument("--output", "-o", required=True)
    receiver.add_argument("--previous", help="自动加载上一轮提交")
    receiver.add_argument("--edit-manifest", help="允许从网页打开清单中的 MuseScore 工程")
    receiver.add_argument("--session", help="开启持续审阅，用一个新目录交换修订版本")
    receiver.add_argument("--timeout", type=int, default=1800)
    receiver.add_argument("--no-open", action="store_true")
    receiver.set_defaults(run=receive)
    updater = cli.add_parser("advance", help="将新版送到已打开的审阅页")
    updater.add_argument("session")
    updater.add_argument("html")
    updater.add_argument("--output", "-o", required=True)
    updater.add_argument("--edit-manifest", help="更新网页里可打开的 MuseScore 工程清单")
    updater.set_defaults(run=advance)
    done = cli.add_parser("finish", help="在当前审阅页显示审阅完成")
    done.add_argument("session")
    done.set_defaults(run=finish)
    notes = cli.add_parser("issues", help="确认标注引用的 PDF 和工程版本")
    notes.add_argument("file")
    notes.add_argument("--pair", nargs=2, action="append", required=True, metavar=("PDF", "MSCZ"))
    notes.set_defaults(run=inspect_issues)
    checker = cli.add_parser("check", help="比较换乐器前后的实音与时间结构")
    checker.add_argument("before")
    checker.add_argument("after")
    checker.set_defaults(run=compare)
    args = parser.parse_args()
    try:
        return args.run(args)
    except (ReviewError, OSError, ValueError, KeyError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
