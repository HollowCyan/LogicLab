#!/usr/bin/env bash
# LogicLab 构建脚本（Linux / macOS）：构建 C++ 内核 -> 运行测试 -> 自检
# 用法：./build.sh   （Windows 请用 build.bat）
set -eu
cd "$(dirname "$0")"

PY=python3
if ! command -v "$PY" >/dev/null 2>&1; then
    PY=python
fi
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "[错误] 未找到 Python 3，请先安装 Python 3.10+"
    exit 1
fi

echo "=== 1/3 构建 C++ 内核 ==="
"$PY" tools/build_core.py

echo ""
echo "=== 2/3 运行测试 ==="
PYTHONPATH=src QT_QPA_PLATFORM=offscreen "$PY" -m pytest -q

echo ""
echo "=== 3/3 LogicLab 自检 ==="
PYTHONPATH=src QT_QPA_PLATFORM=offscreen "$PY" -m logiclab --selftest

echo ""
echo "LogicLab 构建完成。运行 ./run.sh 或 PYTHONPATH=src $PY -m logiclab 启动。"
