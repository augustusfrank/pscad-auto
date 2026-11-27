# pscad-auto

一个面向 **PSCAD / EMTDC**（Windows 环境）的稳健 Python 自动化仿真工具包，针对工程实战中常见的路径编码、静默编译失败、外部用户库链接、高阻回路参数误配及多文件波形解析等痛点进行了封装。

> **兼容性说明**：已在 **PSCAD 4.6.2 (`mhrc.automation`) + GFortran 4.2.1** 环境下完成多工况实战验证；**PSCAD v5+ (`mhi.pscad`)** 分支为基于官方接口的实验性兼容，使用前请按本机版本测试验证。

---

## 核心特性

1. **双版本 API 自适应**：优先调用 `mhi.pscad`（v5+），未安装或未激活时自动回退至 `mhrc.automation`（v4.6）。
2. **非 ASCII / 中文路径透明隔离 (`stage_project`)**：自动将 `.pscx` 工程及外部用户库 `lib/` 映射至纯英文暂存目录（默认自动选择 ASCII 安全的临时路径），并重写 `:Main` 引用，彻底规避 `load()` 静默失败与 GFortran 编译中断。
3. **先 Build 拦截再 Run (`build_and_run`)**：强制先执行 `proj.build()` 并检查 `proj.messages()` 中的 `status='error'`，再执行 `proj.run()` 并校验 `Status code = 0`。
4. **语义化改参 + 静态预检**：支持按元件 `NAME`/`Name` 或 XML `id` 修改参数；自动开启 `PlotType=1` 确保输出 `.out`；自动扫描兆欧级电阻并预警 `master:breaker1` 默认 `ROFF = 1.E6 [ohm]` 导致的分压失真；`stage_project(..., audit_wires=True)` 自动校验 `WireOrthogonal` 几何正交性、18 px 网格对齐与无 180° 回折。
5. **原理图连线辅助 (`wire_abs` / `validate_wires`)**：用画布绝对坐标生成 `WireOrthogonal`，自动换算为相对导线起点的累计 `<vertex>` 偏移量，从源头杜绝转角写错或回折断路。
6. **批量扫频与多文件解析**：提供 `parameter_sweep()`、`run_simulation_set()`、`generate_workspace()`（生成 `.pswx` 供 GUI 复核）、`parse_pscad_outputs()`（自动拼接 `*_01.out`, `*_02.out` 与 `.inf` 通道名）及常用瞬态指标计算。

---

## 安装

```bash
git clone https://github.com/augustusfrank/pscad-auto.git
cd pscad-auto
pip install -e .
```

> 运行实际仿真需要本机已安装并授权 PSCAD（4.6+ 需 `mhrc.automation`，v5+ 需 `mhi.pscad`）。离线 XML 预处理、`.out`/`.inf` 解析与波形指标计算仅依赖 `numpy`。

---

## 快速上手

```python
from pscad_auto import PSCADRunner, export_channels_csv

with PSCADRunner(
    ascii_workdir=r"C:\pscad_work",
    user_libs=[r"C:\PSCAD_Libs\CustomArc\CustomArc.pslx"],
    silence=True,
    kill_stale=False,  # 设为 True 将强制结束残留 PSCAD.exe 进程，请谨慎使用
) as runner:
    staged, case_name, warns = runner.stage_project(
        r"D:\我的仿真项目\example_circuit.pscx",
        case_name="case_01",
        settings={"time_step": "5", "sample_step": "10", "time_duration": "0.5"},
        comp_updates_by_name={"SW1": {"ROFF": "1.E9 [ohm]"}},
    )
    for w in warns:
        print(w)

    res = runner.build_and_run(staged, case_name, archive_dir=r"D:\我的仿真项目\results\case_01")
    if res.success:
        export_channels_csv(res.channels, r"D:\我的仿真项目\results\case_01.csv")
        print("Channels:", list(res.channels.keys()))
    else:
        print("Errors:", res.errors)
```

更多参数扫频示例见 [examples/basic_sweep.py](examples/basic_sweep.py)。

---

## 离线单元测试

无需 PSCAD 授权即可运行离线单测（覆盖路径校验、XML 改参、`ROFF` 预检、`WireOrthogonal` 几何构建与正交校验、多文件 `.out`/`.inf` 解析、极性无关 TRV/RLC 指标计算与 MOA 曲线标定）：

```bash
python -m unittest discover -s tests -v
```

---

## AI Agent Skill

仓库在 `skills/pscad-automation/SKILL.md` 附带了标准化操作规范（Skill），可直接配合支持 Agent Skills 的编码助手使用。
