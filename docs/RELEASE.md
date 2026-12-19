# 发布流程与检查单

发布由**发布负责人**执行。除发布负责人外，其他人不得运行 `tools/build_release.ps1` 或 PyInstaller。

## 0. 前置条件

- 所有功能与修复已合入，`tests/` 全绿；
- 工作区干净（无未提交改动、无 `dist/` 残留）；
- Windows 10/11 x64 + Python 3.10+ + PySide6 + CMake + MinGW-w64 就绪。

## 1. 版本号五处同步

| 位置 | 字段 |
|---|---|
| `src/logiclab/version.py` | `__version__`（唯一真源） |
| `pyproject.toml` | `[project] version` |
| `CMakeLists.txt` | `project(LogicLab VERSION x.y.z ...)` |
| `assets/version_info.txt` | `filevers` / `prodvers` / `FileVersion` / `ProductVersion` |
| `CHANGELOG.md` | 新增 `## [x.y.z] - YYYY-MM-DD` 段落 |

校验命令：

```powershell
$env:PYTHONPATH = "src"
py -m pytest -q tests/test_version.py
```

任一不一致都会使 `tests/test_version.py` 失败，**不要带着失败发版**。

## 2. 构建与测试闸门

```powershell
$env:PATH = "C:\mingw64\bin;$env:PATH"
& "C:\Program Files\CMake\bin\cmake.exe" -S . -B build -G "MinGW Makefiles" -DCMAKE_BUILD_TYPE=Release
& "C:\Program Files\CMake\bin\cmake.exe" --build build
$env:PYTHONPATH = "src"; $env:QT_QPA_PLATFORM = "offscreen"
py -m pytest -q
py -m logiclab --selftest
```

## 3. 一键发布脚本

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_release.ps1
```

脚本顺序（任一环节失败即中止）：

1. 构建 C++ 内核（CMake）；
2. 依赖检查（PySide6 / PyInstaller 版本）；
3. `pytest -q` 全量回归；
4. 源码树 `py -m logiclab --selftest`；
5. PyInstaller 打包（`LogicLab.spec`，one-dir，无控制台）；
6. **打包产物** `dist/LogicLab/LogicLab.exe --selftest`（验证 DLL 与 assets 解析路径）；
7. 压缩为 `LogicLab-<version>-win64.zip` 并生成 `.sha256`。

## 4. 产物校验

```powershell
# 校验和
Get-FileHash .\LogicLab-4.1.0-win64.zip -Algorithm SHA256

# 解压后冒烟
Expand-Archive .\LogicLab-4.1.0-win64.zip -DestinationPath $env:TEMP\ll -Force
& "$env:TEMP\ll\LogicLab\LogicLab.exe" --version     # 应输出 4.1.0
& "$env:TEMP\ll\LogicLab\LogicLab.exe" --selftest    # 应全部通过
```

人工确认：

- [ ] 窗口标题、帮助 → 关于 显示正确版本；
- [ ] 19 个示例可打开并一键自检通过；
- [ ] 内核 DLL 在包内（`LogicLab/_internal/build/logiclab_core.dll` 或等价位）；
- [ ] 图标与 exe 属性中的版本资源正确；
- [ ] 断网环境可启动（无网络依赖）。

## 5. 归档与公告

- 上传 `zip` 与 `sha256` 到 Release 页面，附 CHANGELOG 摘录；
- 在仓库打 tag `v<x.y.z>`（由发布负责人操作，其他人不做 git 操作）；
- 更新 README 的「下载/安装/卸载」与平台支持表。

## 6. 常见失败与回滚

| 现象 | 处理 |
|---|---|
| `test_version.py` 失败 | 回到第 1 步补同步版本号 |
| `--selftest` 在源码树通过、exe 内失败 | 检查 DLL/assets 是否被 spec 打进包，检查 `version.asset_path()` 解析路径 |
| PyInstaller 报缺失模块 | 检查 `LogicLab.spec` 的 excludes 是否误排除，或需补 hiddenimports |
| 杀软误报 | 说明为未签名 PyInstaller 产物，提供 SHA256；不关闭校验 |
| 发布后发现致命缺陷 | 立即下架该 Release，保留 tag 但标注撤回，修复后发 `x.y.(z+1)` |
