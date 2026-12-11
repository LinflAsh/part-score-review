#!/usr/bin/env python3
"""MuseScore geometry, export and musical equivalence checks."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

DPI = 360  # MuseScore .mpos units are 12 times the requested image DPI.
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



def manifest_pairs(path):
    manifest = Path(path).expanduser().resolve()
    return [{**row, "pdf": manifest.parent / row["pdf"], "score": manifest.parent / row["score"]}
            for row in json.loads(manifest.read_text(encoding="utf-8"))["pairs"]]



def open_score(path):
    if sys.platform == "darwin":
        binary = Path(musescore_path(None)).resolve()
        app = next((parent for parent in binary.parents if parent.suffix == ".app"), None)
        command = ["open", "-a", str(app), str(path)] if app else ["open", str(path)]
        subprocess.run(command, check=True, capture_output=True, timeout=5)
    else:
        subprocess.Popen([musescore_path(None), str(path)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)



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
    actions = parser.add_subparsers(dest="operation", required=True)
    checker = actions.add_parser("check", help="比较换乐器前后的实音与时间结构")
    checker.add_argument("before")
    checker.add_argument("after")
    try:
        return compare(parser.parse_args())
    except (ReviewError, OSError, ValueError, KeyError, ET.ParseError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
