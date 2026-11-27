---
name: pscad-automation
description: Standard operating procedure and Python toolkit for automating PSCAD 4.6 (mhrc.automation) and PSCAD v5+ (mhi.pscad) EMTDC simulations, batch parameter sweeps, SimulationSet scheduling, user-library linking, and waveform KPI extraction on Windows.
---

# PSCAD Automation Skill (v4.6 / v5+)

Use this skill whenever building, modifying, batch-running, or post-processing PSCAD (`.pscx` / `.pswx` / `.pslx`) simulations via `pscad_auto`.

## 1. Non-Negotiable Environment Rules (Windows + PSCAD / GFortran)
1. **ASCII-Only Execution Path**: Never `load()` or `build()` a `.pscx` inside a path containing non-ASCII characters (`load()` may silently fail or GFortran `make` aborts). Always stage `.pscx` and external `lib\` into a pure ASCII workdir using `PSCADRunner.stage_project()`.
2. **Clean Shutdown**: Wrap runs in `with PSCADRunner(silence=True) as runner:` so `pscad.quit()` runs in `__exit__`. Only enable `kill_stale=True` when no interactive PSCAD GUI session has unsaved work.
3. **Build-Before-Run Diagnostics**: Always call `proj.build()` and inspect `proj.messages()` for `status='error'` before `proj.run()`, then verify `Status code = 0` in `proj.get_output_text()`.
4. **External Libraries**: Load `.pslx` before `.pscx` and mirror each library's `lib\` folder into the ASCII staging directory (`dirs_exist_ok=True`) so `.\lib\$(Compiler)\*.lib` links cleanly.
5. **GUI Reproducibility**: After batch runs, call `runner.generate_workspace(ws_name, case_names)` to emit a `.pswx` workspace in the ASCII workdir for GUI inspection.

## 2. High-Voltage Modeling Checklist
- **Open-State Breaker Resistance (`ROFF`)**: In high-impedance TRV/divider circuits ($R \ge 1\ \text{M}\Omega$), `master:breaker1` default `ROFF = 1.E6 [ohm]` causes severe voltage-divider sag. Set `ROFF = 1.E9 [ohm]` or higher.
- **Breaker Opening Mode (`OPCUR`)**: `0 = Forced (No current-zero check)`, `1 = Current-zero opening` (uses `CLVL` chopping level in kA).
- **Output Generation**: Set `PlotType = 1` in project `Settings` to emit `*_01.out` / `.inf` files.
- **WireOrthogonal Cumulative Vertices**: In PSCAD `.pscx` XML, every `<vertex x="dx" y="dy" />` is a **cumulative offset** from `<Wire x y>`, not a delta from the previous vertex. Use `wire_abs()` when constructing corners and keep `stage_project(..., audit_wires=True)` enabled (or call `validate_wires()`) to catch non-orthogonal segments, off-grid vertices, and 180° fold-backs before build.
- **Floating Delta Grounding**: A Delta transformer winding (`YD=1`) connected only to ungrounded Delta components (`capacitive_load SD=1`) forms an isolated floating island that fails EMTDC triangularization (`ITRIANG` singularity). Use star-grounded shunt elements (`SD=0`) or provide a high-resistance ground reference.
- **Component XML Gotchas**:
  - `master:xy_transfer_function`: Use `Method = 1` for built-in 10-point table (`Method = 0` expects external file and fails with `Status code = 2000` if missing).
  - `master:arrester`: `orient = 0` connects vertically (`NF=(0,-36), NT=(0,0)`); `orient = 1` rotates 90° (`NF=(+36,0), NT=(0,0)`) for across-element clamping. Use `calibrate_moa_params(u_1ma_kv, u_500a_kv)`.
  - `master:tbreakn`: Default `orient = 0` outputs left (`-36, 0`); use `orient = 4` to output right (`+36, 0`).

## 3. Standard Batch & Parameter Sweep Workflow
1. Import `PSCADRunner`, `calc_rlc_metrics`, `calc_trv_metrics`, `export_channels_csv` from `pscad_auto`.
2. For multi-variant studies, prefer `runner.parameter_sweep()` (using semantic `by_name` updates, `metric_fn`, and `archive_dir`) or `runner.run_simulation_set()`.
3. Archive `.out`, `.inf`, `.csv`, and summary `.json` back into the project's results directory, keeping `.gf*` build artifacts only in the ASCII staging folder.
