# -*- coding: utf-8 -*-
"""
Example: Batch parameter sweep with pscad-auto.
Replace `SRC_PSCX` with your local .pscx path before running.
"""

from pscad_auto import PSCADRunner, calc_rlc_metrics


def main():
    src_pscx = r"D:\path\to\your\rlc_circuit.pscx"
    sweep_cases = [
        {"name": "sweep_L1mH", "by_name": {"L_main": {"L": "0.001 [H]"}}},
        {"name": "sweep_L5mH", "by_name": {"L_main": {"L": "0.005 [H]"}}},
        {"name": "sweep_L10mH", "by_name": {"L_main": {"L": "0.010 [H]"}}},
    ]

    with PSCADRunner(silence=True, kill_stale=False) as runner:
        results = runner.parameter_sweep(
            src_pscx=src_pscx,
            sweep_cases=sweep_cases,
            settings={"time_step": "1", "sample_step": "2", "time_duration": "0.1"},
            metric_fn=lambda ch: calc_rlc_metrics(ch, i_key="I_main", t_start=0.02),
            archive_dir="./results/sweep_demo",
            summary_json_path="./results/sweep_summary.json",
        )
        for r in results:
            print(r.name, "success=", r.success, "metrics=", r.metrics, "errors=", r.errors)


if __name__ == "__main__":
    main()
