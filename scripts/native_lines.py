"""Measure-based crops for the native review panel."""
from __future__ import annotations

import base64
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz

from review import ReviewError, export, native, score_positions


def page_image(page, rect=None):
    rect = fitz.Rect(rect) if rect is not None else page.rect
    scale = min(3, 1800 / max(rect.width, rect.height))
    matrix = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=matrix, clip=rect, colorspace=fitz.csGRAY, alpha=False)
    return {"ratio": rect.height / rect.width,
            "image": "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")}


def artwork_hash(path):
    result = sha256()
    with fitz.open(path) as document:
        for page in document:
            bitmap = page.get_pixmap(colorspace=fitz.csGRAY, alpha=False)
            result.update(f"{bitmap.width}x{bitmap.height}:".encode())
            result.update(bitmap.samples)
    return result.hexdigest()


def measure_boxes(boxes, pages, count):
    if not isinstance(boxes, list):
        raise ValueError("缺少工程小节坐标。")
    last = 0
    for box in boxes:
        if not isinstance(box, list) or len(box) != 7:
            raise ValueError("小节坐标格式无效。")
        start, end, page, x, y, width, height = box
        if (any(type(value) is not int for value in (start, end, page)) or
                start != last + 1 or not start <= end <= count or not 0 <= page < pages or
                not all(type(value) in (int, float) and isfinite(value) for value in box[3:]) or
                not (0 <= x < 1 and 0 <= y < 1 and 0 < width <= 1.00001-x and 0 < height <= 1.00001-y)):
            raise ValueError("工程的小节范围或页面坐标发生变化，无法更新对照。")
        last = end
    if last != count:
        raise ValueError("没有取得全部工程小节的坐标。")
    return boxes


def snapshot(score, directory, binary):
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as staging:
        staging = Path(staging)
        pdf, mpos = staging / "score.pdf", staging / "score.mpos"
        export(binary, [(score, [pdf, mpos])], staging)
        with fitz.open(pdf) as doc:
            count, boxes = score_positions(native(score), mpos, [
                {"width": page.rect.width, "height": page.rect.height} for page in doc])
            if not boxes:
                raise ReviewError(f"无法取得 {score.name} 的逐行坐标。")
            boxes = measure_boxes([[row["start"], row["end"], row["page"], *row["rect"]]
                                   for row in boxes], len(doc), count)
        version = artwork_hash(pdf)
        pdf.replace(directory / (version + ".pdf"))
    return boxes, version


def systems(boxes):
    """Start each line when the measure sequence wraps back to the left."""
    lines = []
    for box in sorted(boxes, key=lambda item: item[0]):
        if (not lines or box[2] != lines[-1][-1][2] or box[0] != lines[-1][-1][1] + 1
                or box[3] <= lines[-1][-1][3] + .001):
            lines.append([])
        lines[-1].append(box)
    return lines


def line_ranges(entry):
    if not entry.get("version") or not entry.get("scoreBoxes"):
        return []
    return [[row[0][0], row[-1][1]] for row in original_systems(entry)]


def source_boxes(entry):
    """A calibration replaces the printed box, including a shared multi-rest."""
    boxes = {b[0]: b for b in entry.get("boxes", [])}
    for anchor in entry.get("anchors", {}).values():
        start, end = next(((a, b) for a, b, *_ in boxes.values() if a <= anchor[0] <= b),
                          (anchor[0], anchor[1]))
        boxes[start] = [start, end, *anchor[2:]]
    return sorted(boxes.values())


def original_systems(entry):
    return systems(source_boxes(entry))


def quiet_edge(page, x0, x1, low, high, preferred):
    """Favour whitespace near the desired boundary on dense vector scores."""
    marks = [(a, b) for _, (left, a, right, b) in page.get_bboxlog()
             if right > x0 and left < x1 and b >= low and a <= high and b - a < 48]
    if not marks or high - low < 1:
        return preferred
    def cost(y):
        return sum(a - .4 <= y <= b + .4 for a, b in marks), abs(y - preferred)
    return min(range(int(low) + 1, int(high) + 1), key=cost)


def crop(document, boxes, nearby=(), padding=(26, 25), overlap=8, engraved=False):
    page = document[boxes[0][2]]
    width, height = page.rect.width, page.rect.height
    x0 = max(0, min(b[3] for b in boxes) * width - 8)
    x1 = min(width, max(b[3] + b[5] for b in boxes) * width + 6)
    top = min(b[4] for b in boxes)
    bottom = max(b[4] + b[6] for b in boxes)
    y0 = max(0, top * height - padding[0])
    y1 = min(height, bottom * height + padding[1])
    for b in nearby:
        if b[2] != boxes[0][2]:
            continue
        if b[4] + b[6] <= top:
            y0 = max(y0, (top + b[4] + b[6]) * height / 2 - overlap)
        if b[4] >= bottom:
            y1 = min(y1, (bottom + b[4]) * height / 2 + overlap)
    if engraved:
        # Search only within the padding. Never move inside a measure box.
        y0 = quiet_edge(page, x0, x1, y0, max(y0, top * height - 14),
                        max(y0, top * height - 22))
        y1 = quiet_edge(page, x0, x1, min(y1, bottom * height + 14), y1,
                        min(y1, bottom * height + 19))
    result = page_image(page, (x0, y0, x1, y1))
    result["page"] = boxes[0][2]
    result["span"] = (x1 - x0) / width
    result["boxes"] = [[a, b, (x*width-x0)/(x1-x0), (y*height-y0)/(y1-y0),
                        w*width/(x1-x0), h*height/(y1-y0)] for a,b,_,x,y,w,h in boxes]
    return result


def aligned_row(entry, directory, index, siblings=()):
    rows = original_systems(entry)
    if type(index) is not int or not 0 <= index < len(rows) or not entry.get("version"):
        raise ValueError("找不到这一行的对照。")
    source = rows[index]
    start, end = source[0][0], source[-1][1]
    matching = [[b for b in line if b[0] <= end and b[1] >= start]
                for line in systems(entry["scoreBoxes"])]
    nearby = [box for sibling in siblings if sibling.get("pdf") == entry["pdf"]
              for box in source_boxes(sibling)]
    with (fitz.open(entry["pdf"]) as original,
          fitz.open(directory / (entry["version"] + ".pdf")) as score):
        return {"source": crop(original, source, nearby, padding=(19, 22), overlap=7),
                "score": [crop(score, line, entry["scoreBoxes"], engraved=True) for line in matching if line]}
