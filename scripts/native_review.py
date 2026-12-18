#!/usr/bin/env python3
"""Render local PDFs for the MuseScore reference panel."""
from __future__ import annotations

import argparse
import ctypes
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import plistlib
import secrets
import selectors
import shutil
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile
import unicodedata

import fitz

from native_lines import aligned_row, artwork_hash, line_ranges, measure_boxes, page_image, snapshot, source_boxes
from review import ReviewError, digest, first_measure_number, manifest_pairs, musescore_path, native, open_score, valid_box


EXTENSION = Path(__file__).resolve().parents[1] / "assets" / "musescore-reference"
PLUGIN = "part-score-reference"
LABEL = "local.part-score-reference"
ROOT = Path.home() / "Library" / "Application Support" / "MuseScore" / "MuseScore4"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False)
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def identity(name, count):
    if not isinstance(name, str) or not name or len(name) > 500:
        raise ValueError("请先打开 MuseScore 工程。")
    if type(count) is not int or not 1 <= count <= 50000:
        raise ValueError("当前工程没有可对照的小节。")
    return sha256(f"{unicodedata.normalize('NFC', name)}\n{count}".encode()).hexdigest()


def fingerprint(path):
    info = Path(path).stat()
    return [info.st_size, info.st_mtime_ns]


def pdf_document(path):
    doc = fitz.open(path)
    if doc.needs_pass or not doc.page_count:
        doc.close()
        raise ValueError("请先在本地解锁 PDF，或选择含有页面的 PDF。")
    return doc


def new_reference(path, name):
    with pdf_document(path) as doc:
        return {"pdf": str(path), "file": name, "stamp": fingerprint(path), "pages": doc.page_count,
                "first": 1, "boxes": [], "anchors": {}}


def synopsis(entry):
    return {"file": entry["file"], "pages": entry["pages"], "first": entry["first"],
            "boxes": source_boxes(entry), "anchors": entry["anchors"], "labels": entry.get("labels"),
            "lines": line_ranges(entry), "editable": bool(entry.get("score")),
            "version": entry.get("version"), "approved": approved(entry)}


def approved(entry):
    version = entry.get("version")
    return bool(version and entry.get("approved") == version)


def render_page(entry, number):
    if type(number) is not int or not 0 <= number < entry["pages"]:
        raise ValueError("PDF 页码超出范围。")
    with pdf_document(entry["pdf"]) as doc:
        return page_image(doc[number])


def cache_pdf(path, cache):
    with pdf_document(path):
        target = cache / (digest(path) + ".pdf")
    if not target.exists():
        with NamedTemporaryFile(dir=cache, delete=False) as stream:
            staging = Path(stream.name)
        try:
            shutil.copyfile(path, staging)
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
    return target


def pick_pdf(picker, cache):
    result = subprocess.run([str(picker), str(cache)], capture_output=True, timeout=300)
    if result.returncode == 2:
        return None
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace") or "系统文件选择器无法打开 PDF。")
    selected = json.loads(result.stdout)
    path = Path(selected["copy"]).resolve(strict=True)
    if path.parent != cache.resolve() or path.suffix != ".pdf":
        raise ValueError("系统文件选择器未返回 PDF。")
    try:
        return cache_pdf(path, cache), selected["name"]
    finally:
        path.unlink(missing_ok=True)


def seed(state, path, binary=None):
    cache = state.parent / "pdfs"
    cache.mkdir(exist_ok=True, parents=True)
    catalog = read_json(state, {})
    pairs = manifest_pairs(path)
    batch = str(path.resolve())
    paths = {str(row["score"].resolve()) for row in pairs}
    for row in pairs:
        score = native(row["score"])
        count = sum(bar.find("multiMeasureRest") is None for bar in score.find("Staff").findall("Measure"))
        score_name = row["score"].stem
        key = identity(score_name, count)
        previous = catalog.get(key, {})
        source = cache_pdf(row["pdf"], cache)
        entry = new_reference(source, row["pdf"].name)
        if previous.get("pdf") == str(source):
            entry["anchors"] = previous.get("anchors", {})
        entry["first"] = first_measure_number(score)
        labels = row.get("measureLabels")
        if labels is not None:
            if (not isinstance(labels, list) or len(labels) != count or
                    any(type(label) is not int and not (isinstance(label, str) and 0 < len(label) <= 40)
                        for label in labels)):
                raise ValueError("原谱小节号须与工程的小节数一致。")
            entry["labels"] = labels
        entry["boxes"] = [[box["start"], box["end"], box["page"], *box["rect"]]
                          for box in row.get("sourceBoxes", []) if valid_box(box, range(entry["pages"]), count)]
        entry.update(name=score_name, count=count, label=row.get("name") or score_name,
                     score=str(row["score"].resolve()), batch=batch)
        if binary:
            stamp = digest(row["score"])
            if previous.get("scoreStamp") == stamp and previous.get("version"):
                entry.update(scoreBoxes=previous["scoreBoxes"], version=previous["version"])
            else:
                entry["scoreBoxes"], entry["version"] = snapshot(row["score"], state.parent / "engraved" / key, binary)
            entry["scoreStamp"] = stamp
            if previous.get("pdf") == str(source) and previous.get("version") == entry["version"]:
                entry["approved"] = previous.get("approved")
        catalog[key] = entry
    for key in tuple(catalog):
        if catalog[key].get("batch") == batch and catalog[key].get("score") not in paths:
            catalog[key].pop("batch")
    write_json(state, catalog)


def serve(config, state, activated, picker):
    authorization = ("Bearer " + config["token"]).encode()
    address = ("127.0.0.1", config["port"])
    cache = state.parent / "pdfs"
    cache.mkdir(exist_ok=True, parents=True)
    captures = state.parent / "captures"
    captures.mkdir(exist_ok=True)
    pending_captures = {}
    verified = {}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass

        def reply(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if (self.headers.get("Host") != f"{address[0]}:{address[1]}" or
                    not compare_digest(self.headers.get("Authorization", "").encode(), authorization)):
                self.reply(403, {"error": "请从 MuseScore 原谱对照打开。"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4 * 1024 * 1024 or self.headers.get_content_type() != "application/json":
                    raise ValueError("请求内容无效。")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("请求内容无效。")
                result = self.handle_request(data)
                self.reply(200, result)
            except (ValueError, TypeError, KeyError, OSError, RuntimeError, ReviewError, subprocess.SubprocessError) as error:
                self.reply(400, {"error": str(error)})

        def handle_request(self, data):
            count = data["count"]
            key = identity(data["name"], count)
            catalog = read_json(state, {})
            entry = catalog.get(key)
            target = state.parent / "engraved" / key

            def result():
                current = synopsis(entry)
                members = ([other for other in catalog.values() if other.get("batch") == entry["batch"]]
                           if entry.get("batch") else [entry])
                current["parts"] = [
                    {"name": item.get("name", data["name"]), "count": item.get("count", count),
                     "label": item.get("label", data["name"]), "approved": approved(item)}
                    for item in members
                ]
                return current

            if self.path == "/pick":
                selection = pick_pdf(picker, cache)
                if selection is None:
                    return {"cancelled": True}
                path, name = selection
                if entry is None or entry["pdf"] != str(path):
                    preserved = {k: entry[k] for k in ("name", "count", "label", "score", "batch",
                                 "scoreStamp", "scoreBoxes", "version") if entry and k in entry}
                    entry = {**new_reference(path, name), **preserved}
                    catalog[key] = entry
                    write_json(state, catalog)
                elif entry["file"] != name:
                    entry["file"] = name
                    write_json(state, catalog)
                return result()
            if self.path == "/reference":
                if (entry is None or "file" not in entry or not Path(entry["pdf"]).is_file() or
                        entry["stamp"] != fingerprint(entry["pdf"])):
                    return {}
                return result()
            if entry is None or entry["stamp"] != fingerprint(entry["pdf"]):
                raise ValueError("PDF 已移动或修改，请重新选择。")
            if self.path == "/page":
                return render_page(entry, data["page"])
            if self.path == "/line":
                return aligned_row(entry, target, data["line"], catalog.values())
            if self.path == "/open":
                if not entry.get("score"):
                    raise ValueError("这份谱还没有关联工程路径。")
                open_score(Path(entry["score"]))
                return {}
            if self.path == "/capture-path":
                previous = pending_captures.get(key)
                if previous:
                    (captures / (previous + ".pdf")).unlink(missing_ok=True)
                ticket = secrets.token_urlsafe(20)
                pending_captures[key] = ticket
                verified.pop(key, None)
                return {"ticket": ticket, "file": str(captures / (ticket + ".pdf"))}
            if self.path == "/capture":
                ticket = pending_captures.pop(key, None)
                if not ticket or data.get("ticket") != ticket:
                    raise ValueError("导出请求已过期，请再试一次。")
                path = captures / (ticket + ".pdf")
                try:
                    with pdf_document(path) as pdf:
                        boxes = measure_boxes(data["boxes"], len(pdf), count)
                    version = artwork_hash(path)
                    target.mkdir(parents=True, exist_ok=True)
                    path.replace(target / (version + ".pdf"))
                    if version != entry.get("version"):
                        entry.pop("scoreStamp", None)
                    entry.update(scoreBoxes=boxes, version=version)
                    write_json(state, catalog)
                    verified[key] = (ticket, version, entry["pdf"])
                    return result()
                finally:
                    path.unlink(missing_ok=True)
            if self.path == "/review":
                if not entry.get("version") or not isinstance(data.get("passed"), bool):
                    raise ValueError("请先载入工程谱面，再记录审阅结果。")
                if data.get("version") != entry["version"]:
                    raise ValueError("谱面已变更，请更新谱面后再确认。")
                if data["passed"] and verified.pop(key, None) != (data.get("ticket"), data["version"], entry["pdf"]):
                    raise ValueError("请打开对应工程，更新谱面后再确认。")
                entry["approved"] = entry["version"] if data["passed"] else None
                write_json(state, catalog)
                return result()
            if self.path == "/anchor":
                bar, page, rect = data["bar"], data["page"], data["rect"]
                if type(bar) is not int or type(page) is not int or not isinstance(rect, list):
                    raise ValueError("请选择一个小节后再框选。")
                if not valid_box({"start": bar, "end": bar, "page": page, "rect": rect},
                                 range(entry["pages"]), count):
                    raise ValueError("请在原谱页内框选小节。")
                # One physical multi-measure rest has a single calibration.
                first, last = next(((a, b) for a, b, *_ in entry["boxes"] if a <= bar <= b), (bar, bar))
                entry["anchors"] = {k: v for k, v in entry["anchors"].items() if not first <= int(k) <= last}
                entry["anchors"][str(bar)] = [bar, bar, page, *rect]
                verified.pop(key, None)
                entry.pop("approved", None)
                write_json(state, catalog)
                return result()
            raise ValueError("未知操作。")

    with HTTPServer(address, Handler, bind_and_activate=not activated) as server:
        if not activated:
            server.serve_forever()
            return
        server.socket.close()
        server.socket = activation_socket()
        with selectors.DefaultSelector() as waiting:
            waiting.register(server, selectors.EVENT_READ)
            while waiting.select(45):
                server.handle_request()


def activation_socket():
    libc = ctypes.CDLL(None, use_errno=True)
    descriptors = ctypes.POINTER(ctypes.c_int)()
    count = ctypes.c_size_t()
    result = libc.launch_activate_socket(b"Reference", ctypes.byref(descriptors), ctypes.byref(count))
    if result or count.value != 1:
        raise OSError(result, "无法打开原谱对照的本机端口。")
    number = descriptors[0]
    libc.free(descriptors)
    return socket.socket(fileno=number)


def install(manifest, musescore=None):
    if sys.platform != "darwin":
        raise SystemExit("当前安装器支持 macOS。")
    extension = ROOT / "extensions" / PLUGIN
    local = ROOT / PLUGIN
    settings, state = local / "bridge.json", local / "references.json"
    local.mkdir(parents=True, exist_ok=True)
    picker = local / "pick-pdf"
    subprocess.run(["xcrun", "swiftc", str(EXTENSION / "PDFPicker.swift"), "-o", str(picker)], check=True)
    for filename in ("native_review.py", "native_lines.py", "review.py"):
        shutil.copyfile(Path(__file__).with_name(filename), local / filename)
    config = read_json(settings, None)
    if config is None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            config = {"port": free.getsockname()[1], "token": secrets.token_urlsafe(32)}
        write_json(settings, config)
    if manifest:
        seed(state, manifest, musescore_path(musescore))
    shutil.copytree(EXTENSION, extension, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.swift"))
    connection = extension / "Connection.js"
    connection.write_text(
        ".pragma library\nvar port = " + str(config["port"]) +
        ";\nvar token = " + json.dumps(config["token"]) + ";\n", encoding="utf-8")
    connection.chmod(0o600)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    AGENT.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-B", str(local / "native_review.py"), "serve",
                             "--config", str(settings), "--state", str(state),
                             "--picker", str(picker), "--socket"],
        "Sockets": {"Reference": {"SockNodeName": "127.0.0.1", "SockFamily": "IPv4",
                                  "SockServiceName": str(config["port"])}},
        "StandardErrorPath": str(local / "errors.log"),
    }))
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    if subprocess.run(["launchctl", "print", target], capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", target], check=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(AGENT)], check=True)
    print(extension)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("install")
    setup.add_argument("--manifest", type=Path)
    setup.add_argument("--musescore")
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--manifest", required=True, type=Path)
    prepare.add_argument("--musescore")
    status = sub.add_parser("status")
    status.add_argument("--manifest", required=True, type=Path)
    server = sub.add_parser("serve")
    server.add_argument("--config", required=True, type=Path)
    server.add_argument("--state", required=True, type=Path)
    server.add_argument("--picker", required=True, type=Path)
    server.add_argument("--socket", action="store_true")
    args = cli.parse_args()
    if args.command == "install":
        install(args.manifest, args.musescore)
    elif args.command == "prepare":
        seed(ROOT / PLUGIN / "references.json", args.manifest, musescore_path(args.musescore))
    elif args.command == "status":
        catalog = read_json(ROOT / PLUGIN / "references.json", {})
        for part in catalog.values():
            if part.get("batch") == str(args.manifest.resolve()):
                print(("已通过" if approved(part) else "待审") + "\t" + part["label"])
    else:
        serve(read_json(args.config, None), args.state, args.socket, args.picker)


if __name__ == "__main__":
    main()
