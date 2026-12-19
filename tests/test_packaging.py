"""打包配置测试：LogicLab.spec 引用的源路径必须存在，图标/二维码格式合法。

不 exec LogicLab.spec（需要 PyInstaller 注入的 SPECPATH），改用文本解析 + 复刻
其平台推导逻辑，这样本地与 CI 都能跑。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "LogicLab.spec"
PYPROJECT = ROOT / "pyproject.toml"

_ROOT_CHAIN = re.compile(r'(?:str\()?ROOT((?:\s*/\s*"[^"]+")+)')
_QUOTED = re.compile(r'"([^"]+)"')


def _core_name() -> str:
    """与 LogicLab.spec::_core_name / sim_bridge 的平台推导保持一致。"""
    if sys.platform == "win32":
        return "logiclab_core.dll"
    if sys.platform == "darwin":
        return "logiclab_core.dylib"
    return "logiclab_core.so"


def _datas_block() -> str:
    """截取 spec 的 datas 列表 + datas.append 片段（避开 _find_core 的候选探测）。"""
    text = SPEC.read_text(encoding="utf-8")
    chunks: list[str] = []
    if "datas = [" in text:
        chunks.append(text.split("datas = [", 1)[1].split("\n]", 1)[0])
    for line in text.splitlines():
        if "datas.append(" in line:
            chunks.append(line)
    return "\n".join(chunks)


def _spec_root_paths() -> list[Path]:
    """解析 datas 中所有 ROOT / "a" / "b" 形状的源路径。"""
    paths: list[Path] = []
    for chain in _ROOT_CHAIN.findall(_datas_block()):
        parts = _QUOTED.findall(chain)
        if parts:
            paths.append(ROOT.joinpath(*parts))
    return paths


def _core_candidates() -> list[Path]:
    name = _core_name()
    cands = [
        ROOT / "src" / "logiclab" / "_bin" / name,
        ROOT / "build" / name,
        ROOT / "build" / "Release" / name,
        ROOT / "build" / "RelWithDebInfo" / name,
        ROOT / "build" / "Debug" / name,
        ROOT / "build" / "MinSizeRel" / name,
    ]
    if sys.platform != "win32":
        cands += [ROOT / "build" / ("lib" + name), ROOT / "build" / "Release" / ("lib" + name)]
    return cands


def test_spec_exists() -> None:
    assert SPEC.is_file(), "缺少 LogicLab.spec"


def test_spec_datas_sources_exist() -> None:
    paths = _spec_root_paths()
    assert len(paths) >= 3, f"LogicLab.spec 解析到的引用过少：{paths}"
    missing = [p for p in paths if not p.exists()]
    assert not missing, "LogicLab.spec 引用了不存在的路径（待建列表）：\n" + "\n".join(
        f"  - {p.relative_to(ROOT) if p.is_relative_to(ROOT) else p}" for p in missing
    )


def test_kernel_is_platform_aware_and_built() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert "_core_name" in text or "CORE_NAME" in text, "spec 未按平台推导内核库文件名"
    assert "(str(CORE)" in text, "spec 未把定位到的内核动态库加入 datas"
    built = [p for p in _core_candidates() if p.is_file() and p.stat().st_size > 0]
    if not built:
        pytest.skip(f"内核尚未构建（{_core_name()}）：先运行 python tools/build_core.py")
    assert built


def test_spec_bundles_docs() -> None:
    text = SPEC.read_text(encoding="utf-8")
    for name in ("README.md", "LICENSE", "CHANGELOG.md"):
        assert name in text, f"spec 未把 {name} 打进发布包"
        assert (ROOT / name).is_file(), f"缺少 {name}"


def test_spec_icon_and_version_resource() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert '_exe_kwargs["icon"]' in text, "spec 未设置 EXE 图标"
    assert '_exe_kwargs["version"]' in text, "spec 未设置 Windows 版本资源"
    assert "logiclab.ico" in text, "spec 未引用 assets/logiclab.ico"
    assert "version_info.txt" in text, "spec 未引用 assets/version_info.txt"
    assert (ROOT / "assets" / "logiclab.ico").is_file(), "图标文件不存在"
    assert (ROOT / "assets" / "version_info.txt").is_file(), "版本资源文件不存在"


def test_packaged_project_metadata() -> None:
    text = PYPROJECT.read_text(encoding="utf-8")
    assert "[project.scripts]" in text, "pyproject 缺少 [project.scripts]"
    assert 'logiclab = "logiclab.__main__:main"' in text, "缺少 logiclab 命令行入口"
    assert "_bin/*.dll" in text, "缺少包内 _bin/*.dll 数据声明"
    assert 'testpaths = ["tests"]' in text, "pytest 未限定 testpaths"


def test_icons_present() -> None:
    ico = ROOT / "assets" / "logiclab.ico"
    assert ico.is_file(), "缺少 assets/logiclab.ico（exe 图标）"
    assert ico.stat().st_size > 0
    assert ico.read_bytes()[:4] == b"\x00\x00\x01\x00", "assets/logiclab.ico 不是合法 ICO"


def test_donate_qrcode_present() -> None:
    pay = ROOT / "assets" / "donate" / "wechat-pay.png"
    assert pay.is_file(), "缺少 assets/donate/wechat-pay.png（README 打赏区引用）"
    assert pay.stat().st_size > 0
    assert pay.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "assets/donate/wechat-pay.png 不是合法 PNG"


def test_license_shipped() -> None:
    license_file = ROOT / "LICENSE"
    assert license_file.is_file(), "缺少 LICENSE（spec 会打包它）"
    assert "MIT License" in license_file.read_text(encoding="utf-8")
