# 参与 LogicLab 开发

感谢参与！本文件说明本地开发环境、构建、测试与提交规范。

## 1. 开发环境

| 项 | 要求 |
|---|---|
| 操作系统 | Windows 10/11 x64（主要目标；Linux/macOS 见 docs/PLATFORMS.md） |
| Python | 3.10+（本仓库在 3.13 上验证） |
| 依赖 | PySide6（唯一运行时依赖，禁止引入其他第三方库） |
| 测试 | pytest（开发依赖） |
| 代码风格 | ruff（配置见 pyproject.toml，line-length=120） |
| C++ 构建 | CMake 3.20+；Windows 使用 MinGW-w64（默认在 `C:\mingw64\bin`） |
| 打包 | PyInstaller（仅发布负责人使用，见 docs/RELEASE.md） |

## 2. 获取代码并安装

```powershell
cd path\to\logiclab
py -m pip install -r requirements.txt
```

## 3. 构建 C++ 内核

内核以 C ABI 动态库形式提供（`build/logiclab_core.dll`），Python 侧通过 `ctypes` 调用。

```powershell
$env:PATH = "C:\mingw64\bin;$env:PATH"
& "C:\Program Files\CMake\bin\cmake.exe" -S . -B build -G "MinGW Makefiles" -DCMAKE_BUILD_TYPE=Release
& "C:\Program Files\CMake\bin\cmake.exe" --build build
```

产物：`build/logiclab_core.dll`（Linux/macOS 为 `.so`/`.dylib`）。

## 4. 运行程序

```powershell
$env:PYTHONPATH = "src"
py -m logiclab
```

无界面自检（CI 与发布闸门共用）：

```powershell
$env:PYTHONPATH = "src"
py -m logiclab --selftest
```

## 5. 跑测试

```powershell
$env:PYTHONPATH = "src"
$env:QT_QPA_PLATFORM = "offscreen"     # 无头环境必须
py -m pytest -q
py -m pytest -q tests/test_core_engine.py   # 单独跑内核 ABI 测试
```

测试分层：

| 文件 | 覆盖 |
|---|---|
| tests/test_core_engine.py | C++ 内核 ABI：门真值、4 值 X 传播、三态 Z、DFF tick、组合环检测 |
| tests/test_version.py | version.py 与 pyproject/CMake/version_info/CHANGELOG 一致 |
| tests/test_verilog.py | Verilog 导出的模块头、端口、真实连线 |
| tests/test_packaging.py | LogicLab.spec 引用的路径、图标、打赏二维码 |
| tests/test_synthesis.py | 真值表综合（Quine–McCluskey）与内核往返 |

## 6. 代码规范

```powershell
py -m ruff check src tests --no-cache
py -m ruff format --check src tests
```

- 界面文案一律中文，源码注释中文优先。
- 只允许 PySide6 + 标准库；新增第三方依赖会被拒绝。
- 内核与 Python 的 ABI 以 `core/logiclab_core.h` 为准，改动签名必须同步 `ui/sim_bridge.py` 与 `tests/test_core_engine.py`。

## 7. 提交规范

采用 Conventional Commits，正文中文：

```
feat(ui): 增加真值表 CSV 导出
fix(core): 修正 DFF 上升沿判定
docs: 更新平台支持说明
test: 补齐三态门用例
```

- 一个提交只做一件事；不提交 `build/`、`dist/`、`__pycache__` 等产物。
- 不在提交里混入格式化无关文件的改动。

## 8. PR 检查单

- [ ] `py -m pytest -q` 全绿（含 `QT_QPA_PLATFORM=offscreen`）
- [ ] `py -m ruff check src tests --no-cache` 无告警
- [ ] `py -m logiclab --selftest` 通过
- [ ] 版本号若变更，五处同步（version.py / pyproject.toml / CMakeLists.txt / assets/version_info.txt / CHANGELOG.md）
- [ ] 新增功能有对应测试，修复有回归用例
- [ ] UI 文案为中文；未引入新依赖
- [ ] 不包含 dist/、build/、日志、备份等产物
- [ ] 文档（README/docs）与实现一致，无未实现功能描述

安全问题请勿开公开 PR，见 SECURITY.md。
