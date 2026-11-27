# -*- coding: utf-8 -*-
"""
pscad_auto: Robust Python automation toolkit for PSCAD 4.6 (mhrc.automation) and v5+ (mhi.pscad).
"""

from .metrics import (
    calc_rlc_metrics,
    calc_trv_metrics,
    calibrate_moa_params,
    export_channels_csv,
    parse_pscad_outputs,
)
from .runner import PSCADRunner, RunResult
from .schematic import validate_wires, wire_abs, wire_xml

__all__ = [
    "PSCADRunner",
    "RunResult",
    "parse_pscad_outputs",
    "export_channels_csv",
    "calc_rlc_metrics",
    "calc_trv_metrics",
    "calibrate_moa_params",
    "wire_xml",
    "wire_abs",
    "validate_wires",
]

__version__ = "0.3.0"
