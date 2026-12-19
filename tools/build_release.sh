#!/usr/bin/env bash
# LogicLab 发布构建脚本（Linux / macOS 对应 tools/build_release.ps1）
#
# 用法：
#   ./tools/build_release.sh
#   ./tools/build_release.sh --skip-tests
#   ./tools/build_release.sh --skip-package
#   ./tools/build_release.sh --clean
#
# 流程：构建内核 -> pytest -> 自检 -> PyInstaller(onedir) -> 复制文档/打赏图/安装脚本
#       -> 打包 zip + sha256 -> 运行 dist 产物 --selftest 校验退出码
set -eu
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

SKIP_TESTS=0
SKIP_PACKAGE=0
CLEAN=0
for arg in "$@"; do
    case "$arg" in
        --skip-tests) SKIP_TESTS=1 ;;
        --skip-package) SKIP_PACKAGE=1 ;;
        --clean) CLEAN=1 ;;
        -h|--help)
            grep '^#' "$0" | sed 's/^# \{0,1\}//' | head -12
            exit 0
            ;;
        *) echo "[错误] 未知参数: $arg"; exit 2 ;;
    esac
done

PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "[错误] 未找到 Python 3"
    exit 1
fi

step() { echo ""; echo "=== $* ==="; }

VERSION="$("$PY" - <<'EOF'
import re, pathlib
text = pathlib.Path("src/logiclab/version.py").read_text(encoding="utf-8")
print(re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1))
EOF
)"
echo "LogicLab $VERSION 发布构建"
echo "平台: $(uname -s) $(uname -m)"

if [ "$CLEAN" -eq 1 ]; then
    step "清理 build/ 与 dist/"
    rm -rf build dist
fi

step "1/5 构建 C++ 内核"
"$PY" tools/build_core.py

step "2/5 检查依赖"
"$PY" -c "import PySide6, pytest; print('PySide6', PySide6.__version__, '| pytest', pytest.__version__)"

if [ "$SKIP_TESTS" -eq 0 ]; then
    step "3/5 测试与自检"
    PYTHONPATH=src QT_QPA_PLATFORM=offscreen "$PY" -m pytest -q
    PYTHONPATH=src QT_QPA_PLATFORM=offscreen "$PY" -m logiclab --selftest
else
    echo "跳过测试（--skip-tests）"
fi

if [ "$SKIP_PACKAGE" -eq 0 ]; then
    step "4/5 PyInstaller 打包（onedir）"
    "$PY" -m PyInstaller --noconfirm --clean LogicLab.spec
    DIST="dist/LogicLab"
    [ -x "$DIST/LogicLab" ] || { echo "[错误] 未生成 dist/LogicLab/LogicLab"; exit 1; }

    for doc in README.md LICENSE CHANGELOG.md; do
        [ -f "$doc" ] && cp -f "$doc" "$DIST/$doc"
    done
    if [ -d assets/donate ]; then
        mkdir -p "$DIST/assets/donate"
        cp -f assets/donate/* "$DIST/assets/donate/" 2>/dev/null || true
    fi
    for f in installer/install.ps1 installer/uninstall.ps1 installer/README.md; do
        [ -f "$f" ] && cp -f "$f" "$DIST/"
    done

    step "5/5 产物自检 + 打包"
    if ! "$DIST/LogicLab" --selftest; then
        echo "[错误] 打包后的 LogicLab --selftest 失败"
        exit 1
    fi
    echo "[OK] 打包产物自检通过"

    OS_TAG="$(uname -s | tr '[:upper:]' '[:lower:]')-$(uname -m)"
    ZIP="dist/LogicLab-$VERSION-$OS_TAG.zip"
    rm -f "$ZIP"
    ( cd dist && zip -qr "$(basename "$ZIP")" LogicLab )
    if command -v sha256sum >/dev/null 2>&1; then
        HASH="$(sha256sum "$ZIP" | cut -d' ' -f1)"
    else
        HASH="$(shasum -a 256 "$ZIP" | cut -d' ' -f1)"
    fi
    echo "$HASH  $(basename "$ZIP")" > "$ZIP.sha256"
    echo ""
    echo "发布包: $ZIP"
    echo "SHA256: $HASH"
    echo "校验文件: $ZIP.sha256"
else
    echo "跳过打包（--skip-package）"
fi

echo ""
echo "LogicLab $VERSION 发布构建完成。"
