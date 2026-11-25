# -*- coding: utf-8 -*-
"""
Output parsing, waveform KPI calculation, and component parameter helpers for PSCAD.
"""

import glob
import os
import re
from typing import Dict

import numpy as np


def parse_pscad_outputs(out_dir: str) -> Dict[str, np.ndarray]:
    """Parse PSCAD .inf and multi-part *_01.out, *_02.out files into {channel_name: ndarray}."""
    inf_files = sorted(glob.glob(os.path.join(out_dir, "*.inf")))
    out_files = sorted(glob.glob(os.path.join(out_dir, "*.out")))
    if not inf_files or not out_files:
        return {}

    cols = ["Time"]
    with open(inf_files[0], "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            m = re.search(r'Desc="([^"]+)"', line)
            if m:
                cols.append(m.group(1))

    arrs = []
    for o in out_files:
        arr = np.loadtxt(o, skiprows=1)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        arrs.append(arr)

    data = np.hstack([arrs[0]] + [a[:, 1:] for a in arrs[1:]]) if len(arrs) > 1 else arrs[0]
    return {cols[i]: data[:, i] for i in range(min(len(cols), data.shape[1]))}


def export_channels_csv(channels: Dict[str, np.ndarray], csv_path: str) -> None:
    """Export parsed channel dictionary to a CSV file."""
    if not channels:
        return
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    keys = list(channels.keys())
    mat = np.column_stack([channels[k] for k in keys])
    np.savetxt(csv_path, mat, delimiter=",", header=",".join(keys), comments="", fmt="%.6f")


def calc_rlc_metrics(
    channels: Dict[str, np.ndarray],
    i_key: str = "I",
    t_start: float = 0.0,
) -> Dict[str, float]:
    """Compute peak current, half/full-cycle damping, oscillation frequency, and max di/dt."""
    t = channels["Time"]
    y = channels[i_key]
    mask = t >= t_start
    tt, yy = t[mask], y[mask]
    if len(tt) < 3:
        return {
            "i_peak_kA": 0.0,
            "damping_half": 0.0,
            "damping_full": 0.0,
            "freq_Hz": float("nan"),
            "di_dt_max_A_us": 0.0,
        }

    max_abs = float(np.max(np.abs(yy)))
    pks = [
        (tt[i], yy[i])
        for i in range(1, len(yy) - 1)
        if (
            (yy[i] > yy[i - 1] and yy[i] >= yy[i + 1])
            or (yy[i] < yy[i - 1] and yy[i] <= yy[i + 1])
        )
        and abs(yy[i]) > 0.02 * max_abs
    ]
    pos = [p for p in pks if p[1] > 0]
    neg = [p for p in pks if p[1] < 0]
    freq = 1.0 / (pos[1][0] - pos[0][0]) if len(pos) > 1 else float("nan")
    return {
        "i_peak_kA": float(pos[0][1]) if pos else max_abs,
        "damping_half": float(abs(neg[0][1] / pos[0][1])) if pos and neg else 0.0,
        "damping_full": float(pos[1][1] / pos[0][1]) if len(pos) > 1 else 0.0,
        "freq_Hz": float(freq),
        "di_dt_max_A_us": float(np.max(np.abs(np.gradient(yy * 1e3, tt))) / 1e6),
    }


def calc_trv_metrics(
    channels: Dict[str, np.ndarray],
    u_key: str = "U",
    t_start: float = 0.0,
) -> Dict[str, float]:
    """Compute final voltage, peak magnitude, and 10%-90% rise time (polarity-agnostic)."""
    t = channels["Time"]
    u = channels[u_key]
    mask = t >= t_start
    tt, uu = t[mask], u[mask]
    if len(tt) == 0:
        return {"u_final_kV": 0.0, "u_peak_kV": 0.0, "t_rise_10_90_ms": 0.0}

    uf = float(uu[-1])
    if abs(uf) < 1e-12:
        t_rise_ms = 0.0
    else:
        sign = -1.0 if uf < 0 else 1.0
        uu_norm = uu * sign
        uf_norm = uf * sign
        t10 = tt[int(np.argmax(uu_norm >= 0.1 * uf_norm))]
        t90 = tt[int(np.argmax(uu_norm >= 0.9 * uf_norm))]
        t_rise_ms = float((t90 - t10) * 1e3)

    return {
        "u_final_kV": uf,
        "u_peak_kV": float(np.max(np.abs(uu))),
        "t_rise_10_90_ms": t_rise_ms,
    }


def calibrate_moa_params(u_1ma_kv: float, u_500a_kv: float, name: str = "MOA") -> Dict[str, str]:
    """Generate master:arrester parameter dict calibrated to 1 mA DC reference and 500 A residual voltage."""
    vscal = u_500a_kv / 1.800
    y1 = u_1ma_kv / vscal
    return {
        "Name": name,
        "VSCAL": f"{vscal:.2f}",
        "ISCAL": "1.0",
        "ENAB": "1",
        "Cnfg": "0",
        "X1": "1.0e-6",
        "Y1": f"{y1:.4f}",
        "X2": "0.01",
        "Y2": "1.600",
        "X3": "0.1",
        "Y3": "1.700",
        "X4": "0.2",
        "Y4": "1.739",
        "X5": "0.5",
        "Y5": "1.800",
        "X6": "0.65",
        "Y6": "1.815",
        "X7": "1.11",
        "Y7": "1.853",
        "X8": "1.5",
        "Y8": "1.881",
        "X9": "2.0",
        "Y9": "1.910",
        "X10": "2.8",
        "Y10": "1.948",
        "X11": "200.0",
        "Y11": "3.200",
    }
