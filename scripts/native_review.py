#!/usr/bin/env python3
"""Render local PDFs for the MuseScore reference panel."""
from __future__ import annotations

import argparse
import base64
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

from review import digest, first_measure_number, manifest_pairs, native, valid_box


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
            "boxes": entry["boxes"], "anchors": entry["anchors"], "labels": entry.get("labels")}


def render_page(entry, number):
    if type(number) is not int or not 0 <= number < entry["pages"]:
        raise ValueError("PDF 页码超出范围。")
    with pdf_document(entry["pdf"]) as doc:
        page = doc[number]
        ratio = page.rect.height / page.rect.width
        scale = min(3, 1800 / max(page.rect.width, page.rect.height))
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
        data = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
    return {"ratio": ratio, "image": "data:image/png;base64," + data}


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


def seed(state, path):
    cache = state.parent / "pdfs"
    cache.mkdir(exist_ok=True, parents=True)
    catalog = read_json(state, {})
    for row in manifest_pairs(path):
        score = native(row["score"])
        count = sum(bar.find("multiMeasureRest") is None for bar in score.find("Staff").findall("Measure"))
        key = identity(row["score"].stem, count)
        if key in catalog and "file" in catalog[key]:
            continue
        entry = new_reference(cache_pdf(row["pdf"], cache), row["pdf"].name)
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
        catalog[key] = entry
    write_json(state, catalog)


def serve(config, state, activated, picker):
    authorization = ("Bearer " + config["token"]).encode()
    address = ("127.0.0.1", config["port"])
    catalog = read_json(state, {})
    cache = state.parent / "pdfs"
    cache.mkdir(exist_ok=True, parents=True)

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
                if not 0 < size <= 16000 or self.headers.get_content_type() != "application/json":
                    raise ValueError("请求内容无效。")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("请求内容无效。")
                result = self.handle_request(data)
                self.reply(200, result)
            except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
                self.reply(400, {"error": str(error)})

        def handle_request(self, data):
            count = data["count"]
            key = identity(data["name"], count)
            entry = catalog.get(key)
            if self.path == "/pick":
                selection = pick_pdf(picker, cache)
                if selection is None:
                    return {"cancelled": True}
                path, name = selection
                if entry is None or entry["pdf"] != str(path):
                    entry = new_reference(path, name)
                    catalog[key] = entry
                    write_json(state, catalog)
                elif entry["file"] != name:
                    entry["file"] = name
                    write_json(state, catalog)
                return synopsis(entry)
            if self.path == "/reference":
                if (entry is None or "file" not in entry or not Path(entry["pdf"]).is_file() or
                        entry["stamp"] != fingerprint(entry["pdf"])):
                    return {}
                return synopsis(entry)
            if entry is None or entry["stamp"] != fingerprint(entry["pdf"]):
                raise ValueError("PDF 已移动或修改，请重新选择。")
            if self.path == "/page":
                return render_page(entry, data["page"])
            if self.path == "/anchor":
                bar, page, rect = data["bar"], data["page"], data["rect"]
                if type(bar) is not int or type(page) is not int or not isinstance(rect, list):
                    raise ValueError("请选择一个小节后再框选。")
                if not valid_box({"start": bar, "end": bar, "page": page, "rect": rect},
                                 range(entry["pages"]), count):
                    raise ValueError("请在原谱页内框选小节。")
                entry["anchors"][str(bar)] = [bar, bar, page, *rect]
                write_json(state, catalog)
                return synopsis(entry)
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


def install(manifest):
    if sys.platform != "darwin":
        raise SystemExit("当前安装器支持 macOS。")
    extension = ROOT / "extensions" / PLUGIN
    local = ROOT / PLUGIN
    settings, state = local / "bridge.json", local / "references.json"
    local.mkdir(parents=True, exist_ok=True)
    picker = local / "pick-pdf"
    subprocess.run(["xcrun", "swiftc", str(EXTENSION / "PDFPicker.swift"), "-o", str(picker)], check=True)
    for filename in ("native_review.py", "review.py"):
        shutil.copyfile(Path(__file__).with_name(filename), local / filename)
    config = read_json(settings, None)
    if config is None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            config = {"port": free.getsockname()[1], "token": secrets.token_urlsafe(32)}
        write_json(settings, config)
    if manifest:
        seed(state, manifest)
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
    server = sub.add_parser("serve")
    server.add_argument("--config", required=True, type=Path)
    server.add_argument("--state", required=True, type=Path)
    server.add_argument("--picker", required=True, type=Path)
    server.add_argument("--socket", action="store_true")
    args = cli.parse_args()
    if args.command == "install":
        install(args.manifest)
    else:
        serve(read_json(args.config, None), args.state, args.socket, args.picker)


if __name__ == "__main__":
    main()
