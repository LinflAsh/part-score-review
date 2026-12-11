#!/bin/bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "原谱对照的此安装器适用于 macOS。" >&2
    exit 1
fi

if ! command -v python3 >/dev/null || ! xcrun --find swiftc >/dev/null 2>&1; then
    echo "请安装 Python 3 和 Swift 命令行工具。Swift 可用 xcode-select --install 安装。" >&2
    exit 1
fi

review_scripts="$(cd "$(dirname "$0")" && pwd)"
review_env="$HOME/Library/Application Support/PartScoreReview/python"
if [[ ! -x "$review_env/bin/python" ]]; then
    python3 -m venv "$review_env"
fi
if ! "$review_env/bin/python" -c 'import pymupdf' >/dev/null 2>&1; then
    "$review_env/bin/python" -m pip install PyMuPDF
fi
"$review_env/bin/python" "$review_scripts/native_review.py" install "$@"
