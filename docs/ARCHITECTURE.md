# LogicLab 架构说明（4.1.0）

## 1. 总览

```
┌─────────────────────────────────────────────────────────────┐
│ PySide6 UI 层                                                │
│  MainWindow ── Canvas(QGraphicsView/Scene) ── GateItem/WireItem│
│      │                │                                      │
│      │                └── schedule_sim()（60ms 防抖）          │
│      ├── commands.py（QUndoStack：放置/删除/移动/连线/改值）      │
│      ├── project.py（*.logiclab JSON v3，原子写）                │
│      └── 对话框：真值表综合 / 教程 / 波形 / 诊断                  │
├─────────────────────────────────────────────────────────────┤
│ Python 服务层                                                 │
│  sim_bridge.py（ctypes：SimBridge / SimulationSession）         │
│  synthesis.py（Quine–McCluskey 最简 SOP、生成电路）              │
│  verilog_io.py / vcd_export.py / formal_verify.py              │
│  examples.py / tutorial.py（内容与参考模型）                     │
│  selfcheck.py（无界面自检，CI/诊断复用）                          │
├─────────────────────────────────────────────────────────────┤
│ C++ 内核 core/logiclab_core.dll（C ABI，4 值逻辑 0/1/X/Z）        │
│  门表 + 信号表 + 扁平输入数组 + 拓扑序 + 时序状态                   │
└─────────────────────────────────────────────────────────────┘
```

设计原则：

1. **内核不依赖 UI**：C ABI 可被任何语言调用；`selfcheck.py`/CI 直接走 ABI。
2. **UI 不直接碰内核内存**：全部经 `sim_bridge`，便于替换后端。
3. **内容与引擎解耦**：示例用纯 dict 描述电路，测试用 Python 参考模型验证，避免“内核自证”。
4. **导出有 golden test**：Verilog/VCD 是产品契约，不靠肉眼检查。
5. **只保留能跑的模块**：`ai_assistant`、`collaboration`、`plugin_system`、`fpga_export` 四个占位模块与 45 个不可仿真占位元件已从主包移除（归档在 `extras/`），示例库从 50 个假条目收敛为 19 个可自检示例。

## 2. C++ 内核

- `Circuit` 持有：`gate_type / gate_in_ofs / gate_in_cnt / gate_out_sig`、扁平 `in_signals`、`sig_value / next_value / prev_sig`、`topo_order`、`is_seq`、`gate_valid`。
- 4 值：`SIG_0=0, SIG_1=1, SIG_X=2, SIG_Z=3`。组合门语义与 M1/M3 回归测试一致；三态门使能 0 → Z。
- **拓扑**：信号 → 源门数组（O(S)），建图 O(V+E)。**进入时序门的边不参与拓扑**，从而允许 DFF 反馈（计数器、LFSR）；仅组合环在 `ll_compile` 报错。
- **时钟**：`G_CLOCK` 编译后初值 0，每次 `ll_tick` 翻转（多时钟同步）。
- **tick 顺序**：prev 快照 → 时钟翻转 → 组合按拓扑求值 → 时序采样（DFF/JK 用时钟信号 prev/cur 判断上升沿；SR 为电平锁存）→ 提交 next → 从受影响拓扑位次重算组合 → 记录波形（如需）。
- **初值**：时序 Q=0；未接输入 X；三态 Z。
- 锁：`Circuit::mtx` 保护公开调用；批量 tick 在单次加锁内完成。
- 性能：`ll_snapshot` 一次拷贝全部信号；桥接层用它替代“每门一次 ctypes 调用”。

### C ABI（`core/logiclab_core.h`）

| 函数 | 作用 |
|---|---|
| `ll_create / ll_destroy` | 实例生命周期 |
| `ll_alloc(c, gates, signals)` | 分配表 |
| `ll_set_gate(c, id, type, ins, n, out_sig)` | 建门（out_sig 约定等于 gate 下标） |
| `ll_compile(c)` | 拓扑/合法性检查 |
| `ll_set_signal / ll_set_input_batch` | 单点/批量置信号 |
| `ll_evaluate(c)` | 组合求值 |
| `ll_tick(c, count)` | 多拍仿真 |
| `ll_reset(c)` | 复位信号与时序状态 |
| `ll_get_signal / ll_get_gate_out` | 单点读（测试用） |
| `ll_snapshot(c, out, cap)` | 批量快照 |
| `ll_signal_count(c)` | 信号数 |
| `ll_last_error(c)` | 错误串 |
| `ll_version()` | 版本号 |

不变量：`out_sig == gate_index`（由 `sim_bridge` 保证），因此 `snapshot[gi]` 就是门输出；`_read()` 不再逐门调用。

## 3. Python 桥（`ui/sim_bridge.py`）

- DLL 搜索顺序：`$LOGICLAB_CORE` → 包内 `_bin/` → PyInstaller `_MEIPASS`/`_internal`/exe 目录 → 仓库 `build/`、`build/Release/`。失败时 UI 仍可编辑，并给出构建提示。
- `SimulationSession`：
  - `ensure(gates, wires)`：结构指纹不变时复用已编译电路，只重新 `evaluate`（切换输入 0/1 不重建）。
  - `evaluate()` / `tick(count)`：批量置输入 → 求值 → 一次快照读取。
  - `in_sig`：每个输入引脚的实际电平（供数码管等使用）。
- `SimBridge.run_vectors(gates, wires, vectors)`：真值表/等价性检查用；一次建内核，循环批量置输入 + evaluate + snapshot。

## 4. 数据流

编辑操作 → `QUndoCommand` → 场景变化 → `Canvas.schedule_sim()`（60ms 单次定时器）→
`SimulationSession.ensure(...)` → `evaluate()`（或时钟 `tick`）→ `MainWindow._apply_sim_result()`
→ 更新门输出文本、引脚/连线颜色、波形轨道、状态栏。

文件：`project.save_to_file()` 收集门/线/视图，写入 tmp 后 `os.replace`，并保留 `.bak`；读取兼容 v1/v2/v3。

## 5. 综合与导出

- `synthesis.py`：真值表 → 质蕴含项 → 必要项 + 确定性覆盖 → SOP；全 0/全 1、无关项、XOR/XNOR 识别；>8 输入回退规范 SOP。`build_circuit()` 输出与示例库相同的 dict 格式，可直接回填画布。
- `verilog_io.py`：结构化网表（primitive / assign / always），确定性命名；CLOCK 导出为 `clk` 输入；DFF/JK 用 `always @(posedge clk)`；TRI/MUX 用条件赋值；SEG7 跳过并注释。`export_verilog_with_testbench()` 生成自检 TB。
- `vcd_export.py`：标准 VCD（`$var wire 1` + 时间戳），变量标识超过 26 个后自动扩展，可被 GTKWave 读取。
- `formal_verify.py`：等价性检查基于真值表比对（输入/输出按空间位置排序），返回反例。
- 时序报告：单位延迟模型（NOT 1 / AND·OR 2 / XOR 3 / MUX 2 / DFF 1），明确标注“估算”。

## 6. 打包与发布

- `LogicLab.spec`：one-dir、`console=False`、图标、VS 版本资源、DLL 与 assets；排除 QtWebEngine 等未用模块。
- `tools/build_release.ps1`：内核 → 依赖检查 → pytest → `--selftest` → PyInstaller → 打包 exe `--selftest` → zip + SHA256。
- 运行时资源：`version.asset_path()` 依次查找 `_MEIPASS/assets`、`_MEIPASS/logiclab/assets`、包内 `assets/`、仓库 `assets/`。
- `--selftest` 无界面：直接调用 `selfcheck.run_selftest()`，CI 与打包脚本共用同一套断言。

## 7. 测试策略

只保留真实存在的测试文件（截至 4.1.0）：

| 层 | 测试 | 说明 |
|---|---|---|
| 内核 | `tests/test_core_engine.py` | ctypes 直连 DLL：与/或/非/与非/或非/异或/同或全真值表、4 值 X 传播、三态 Z、常数门、DFF tick、CLOCK 翻转、DFF 反馈、组合环 `ll_compile == -1`、`ll_version()` |
| 版本 | `tests/test_version.py` | `version.py` 与 pyproject / CMakeLists / `assets/version_info.txt` / CHANGELOG 一致 |
| 导出 | `tests/test_verilog.py` | 模块头、端口声明、内部 wire、真实门实例连线，禁止出现悬空 `1'b0` |
| 打包 | `tests/test_packaging.py` | `LogicLab.spec` 全部 datas 源存在、ICO/PNG 魔数、pyproject 打包与 pytest 配置 |
| 综合 | `tests/test_synthesis.py` | 随机真值表往返、退化表、无关项、>8 输入回退 |
| 示例/内核/全流程 | `logiclab --selftest` | 无界面发行闸门（CI 与打包脚本共用） |

约定：内核缺失时 `test_core_engine.py` 整体 skip 并提示先构建；不写依赖真实窗口的 UI 测试，需要界面时统一 `QT_QPA_PLATFORM=offscreen`。

## 8. 已知限制

- 门级/单位延迟模型，非真实器件时序。
- 界面中文单语；Windows 为主目标，Linux/macOS 仅保证构建与测试。
- 数字电路仿真不覆盖模拟/混合信号。
