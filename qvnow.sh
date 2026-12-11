#!/bin/sh
# 打印 PROGRESS.md 的 NOW 块（≤15 行）：给 system prompt 粘贴用，永远是最新
F="${1:-$(dirname "$0")/PROGRESS.md}"
awk '/^## NOW/{f=1;next} f&&/^## /{exit} f' "$F" | grep -v '^>' | sed '/^[[:space:]]*$/d' | head -15
