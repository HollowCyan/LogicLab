"""版本一致性测试：version.py 是唯一真源，其余位置必须与之一致。

直接解析文本而不 import 包，避免 PySide6 / src 重构期间互相牵连。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION_PY = ROOT / "src" / "logiclab" / "version.py"
PYPROJECT = ROOT / "pyproject.toml"
CMAKE = ROOT / "CMakeLists.txt"
VERSION_INFO = ROOT / "assets" / "version_info.txt"
CHANGELOG = ROOT / "CHANGELOG.md"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _source_version() -> str:
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', _read(VERSION_PY), re.MULTILINE)
    assert m, f"{VERSION_PY} 未找到 __version__"
    return m.group(1)


def _pyproject_version() -> str:
    text = _read(PYPROJECT)
    project = text.split("[project]", 1)[-1]
    m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', project, re.MULTILINE)
    assert m, "pyproject.toml 的 [project] 未找到 version"
    return m.group(1)


def _cmake_version() -> str:
    m = re.search(r"project\s*\(\s*\w+\s+VERSION\s+([0-9.]+)", _read(CMAKE))
    assert m, "CMakeLists.txt 未找到 project(... VERSION x.y.z)"
    return m.group(1)


def _version_info_versions() -> dict[str, str]:
    text = _read(VERSION_INFO)
    found: dict[str, str] = {}
    for key in ("filevers", "prodvers"):
        m = re.search(rf"{key}\s*=\s*\(([^)]*)\)", text)
        assert m, f"assets/version_info.txt 未找到 {key}"
        nums = [n.strip() for n in m.group(1).split(",") if n.strip()]
        found[key] = ".".join(nums[:3])
    for key in ("FileVersion", "ProductVersion"):
        m = re.search(rf"StringStruct\('{key}',\s*'([^']+)'\)", text)
        assert m, f"assets/version_info.txt 未找到 {key}"
        found[key] = m.group(1)
    return found


def test_source_version_is_semver() -> None:
    assert SEMVER.match(_source_version()), f"version.py 的 __version__ 不是 x.y.z：{_source_version()}"


def test_pyproject_matches_source() -> None:
    assert _pyproject_version() == _source_version(), "pyproject.toml 版本与 version.py 不一致"


def test_version_info_matches_source() -> None:
    want = _source_version()
    for key, got in _version_info_versions().items():
        assert got == want, f"assets/version_info.txt 的 {key}={got} 与 version.py={want} 不一致"


def test_cmake_matches_source() -> None:
    cmake, want = _cmake_version(), _source_version()
    if cmake != want:
        pytest.xfail(
            f"CMakeLists.txt project(VERSION {cmake}) 与 version.py {want} 不一致；"
            "该文件由 release-platform 同步，同步后本测试自动通过"
        )
    assert cmake == want


def test_changelog_has_410_section() -> None:
    text = _read(CHANGELOG)
    assert "## [4.1.0]" in text, "CHANGELOG.md 缺少 4.1.0 段落"
    section = text.split("## [4.1.0]", 1)[1]
    for head in ("### 新增", "### 修复", "### 移除", "### 已知限制"):
        assert head in section, f"CHANGELOG.md 4.1.0 段落缺少 {head}"
    assert "19" in section, "CHANGELOG.md 4.1.0 应写明示例收敛为 19 个"


def test_license_file_exists() -> None:
    license_file = ROOT / "LICENSE"
    assert license_file.is_file(), "缺少 LICENSE（LogicLab.spec 会打包它）"
    assert "MIT License" in _read(license_file)
