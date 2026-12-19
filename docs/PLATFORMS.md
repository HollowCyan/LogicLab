# 平台支持

> 结论：**Windows 10/11 x64 为唯一实机验证平台**；Linux / macOS 仅保证源码可构建、CI 可跑测试，**未在真实机器上运行验证**。

## 支持矩阵

| 平台 | 状态 | 依据 | 说明 |
|---|---|---|---|
| Windows 10/11 x64 | ✅ 实机验证 | 开发机日常使用 + 发布包自检 | 免安装绿色包、图标、VS 版本资源齐全 |
| Linux x64 | ⚠️ 仅 CI 构建验证 | CI 中 `cmake` 构建 `.so` + pytest | 未做 GUI 实机运行验证 |
| macOS (Intel/Apple Silicon) | ⚠️ 仅 CI 构建验证 | CI 中 `cmake` 构建 `.dylib` + pytest | 未实机运行，Qt 部署细节未验证 |

## 各平台依赖

| 项 | Windows | Linux | macOS |
|---|---|---|---|
| Python | 3.10+（3.13 验证） | 3.10+ | 3.10+ |
| Qt 绑定 | PySide6 6.6+（6.12 验证） | 同左 | 同左 |
| C++ 编译器 | MinGW-w64（`C:\mingw64\bin`） | g++ / clang++ | clang++（Xcode CLT） |
| 构建系统 | CMake 3.20+ | CMake 3.20+ | CMake 3.20+ |
| 生成器 | `MinGW Makefiles` | `Unix Makefiles` / `Ninja` | `Unix Makefiles` / `Xcode` |
| 内核产物 | `build/logiclab_core.dll` | `build/liblogiclab_core.so` | `build/liblogiclab_core.dylib` |
| 无头测试 | `QT_QPA_PLATFORM=offscreen` | `QT_QPA_PLATFORM=offscreen` | `QT_QPA_PLATFORM=offscreen` |

## 各平台命令

### Windows（PowerShell）

```powershell
$env:PATH = "C:\mingw64\bin;$env:PATH"
& "C:\Program Files\CMake\bin\cmake.exe" -S . -B build -G "MinGW Makefiles" -DCMAKE_BUILD_TYPE=Release
& "C:\Program Files\CMake\bin\cmake.exe" --build build
$env:PYTHONPATH = "src"
$env:QT_QPA_PLATFORM = "offscreen"
py -m pytest -q
```

### Linux

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
export PYTHONPATH=src QT_QPA_PLATFORM=offscreen
python -m pytest -q
# 运行 GUI 还需系统库：libgl1、libxkbcommon-x11-0、libegl1 等 Qt 运行依赖
```

### macOS

```bash
xcode-select --install           # 如未安装命令行工具
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
export PYTHONPATH=src QT_QPA_PLATFORM=offscreen
python -m pytest -q
```

## 未验证项（明确声明）

- Linux / macOS 下的 GUI 启动、字体与中文字形渲染、高 DPI 缩放；
- macOS 代码签名与公证（未做）；
- 打包：PyInstaller 流程仅针对 Windows 绿色包验证，其他平台未出包；
- 内核在非 x86_64 架构（ARM64）下未构建验证（`/arch:AVX2` 与 `-mavx2` 仅 x86）。
