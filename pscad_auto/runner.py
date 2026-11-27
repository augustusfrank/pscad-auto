# -*- coding: utf-8 -*-
"""
PSCAD 4.6 (mhrc.automation) and v5+ (mhi.pscad) automation runner.
"""

import glob
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .metrics import parse_pscad_outputs
from .schematic import validate_wires

logger = logging.getLogger("pscad_auto")


def _is_ascii(text: str) -> bool:
    try:
        text.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _default_ascii_workdir() -> str:
    """Return an ASCII-safe staging directory, avoiding non-ASCII Windows user profiles."""
    tmp_candidate = os.path.join(tempfile.gettempdir(), "pscad_auto_work")
    if _is_ascii(tmp_candidate):
        return tmp_candidate
    drive = os.path.splitdrive(os.path.abspath(os.getcwd()))[0] or "C:"
    return os.path.join(drive + os.sep, "pscad_auto_work")


@dataclass
class RunResult:
    name: str
    success: bool
    status_code: Optional[int] = None
    elapsed_s: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    channels: Dict[str, np.ndarray] = field(default_factory=dict)
    metrics: Dict[str, Any] = field(default_factory=dict)
    out_dir: str = ""
    raw_log: str = ""


class PSCADRunner:
    """
    Robust PSCAD automation runner supporting single-case runs, SimulationSet batches,
    and parameter sweeps with automatic ASCII-path staging.
    """

    def __init__(
        self,
        ascii_workdir: Optional[str] = None,
        user_libs: Optional[List[str]] = None,
        silence: bool = True,
        minimize: bool = True,
        kill_stale: bool = False,
    ):
        resolved = os.path.abspath(ascii_workdir or _default_ascii_workdir())
        if not _is_ascii(resolved):
            raise ValueError(
                f"ascii_workdir must be an ASCII-only path for PSCAD/GFortran compatibility: {resolved}"
            )
        self.ascii_workdir = resolved
        self.user_libs = [os.path.abspath(p) for p in (user_libs or [])]
        self.silence = silence
        self.minimize = minimize
        self.kill_stale = kill_stale
        self._pscad = None
        self._api_ver = None
        os.makedirs(self.ascii_workdir, exist_ok=True)

    def __enter__(self):
        if self.kill_stale:
            subprocess.run(
                ["taskkill", "/F", "/IM", "PSCAD.exe"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.5)

        try:
            import mhi.pscad as mhi_pscad

            self._pscad = mhi_pscad.launch(silence=self.silence, minimize=self.minimize)
            self._api_ver = "v5"
        except (ImportError, ValueError):
            import mhrc.automation as al

            self._pscad = al.launch_pscad(minimize=self.minimize, certificate=False)
            self._api_ver = "v4.6"

        if self._pscad is None:
            raise RuntimeError("Failed to launch PSCAD: check license, certificate, or stale processes.")

        for lib_path in self.user_libs:
            if os.path.exists(lib_path):
                self._pscad.load(lib_path)
                lib_subdir = os.path.join(os.path.dirname(lib_path), "lib")
                dst_lib = os.path.join(self.ascii_workdir, "lib")
                if os.path.isdir(lib_subdir):
                    shutil.copytree(lib_subdir, dst_lib, dirs_exist_ok=True)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._pscad is not None:
            try:
                time.sleep(0.5)
                self._pscad.quit()
            except Exception:
                pass
            self._pscad = None

    def stage_project(
        self,
        src_pscx: str,
        case_name: Optional[str] = None,
        settings: Optional[Dict[str, str]] = None,
        comp_updates_by_id: Optional[Dict[str, Dict[str, str]]] = None,
        comp_updates_by_name: Optional[Dict[str, Dict[str, str]]] = None,
        enforce_plot_out: bool = True,
        audit_hv_roff: bool = True,
        audit_wires: bool = True,
        wire_grid: int = 18,
    ) -> Tuple[str, str, List[str]]:
        """
        Stage a .pscx project into the ASCII workdir, apply semantic/ID parameter updates,
        and run static pre-flight checks.
        """
        src_pscx = os.path.abspath(src_pscx)
        if not case_name:
            base = os.path.splitext(os.path.basename(src_pscx))[0]
            case_name = re.sub(r"[^A-Za-z0-9_]", "_", base) or "case_run"
        if not _is_ascii(case_name):
            raise ValueError(f"case_name must be ASCII-only: {case_name}")

        dst_pscx = os.path.join(self.ascii_workdir, f"{case_name}.pscx")
        tree = ET.parse(src_pscx)
        root = tree.getroot()
        root.attrib["name"] = case_name
        pre_warnings: List[str] = []

        for pl in root.findall("./paramlist"):
            if pl.attrib.get("name") == "Settings":
                for p in pl.findall("param"):
                    k = p.attrib.get("name")
                    if enforce_plot_out and k == "PlotType":
                        p.attrib["value"] = "1"
                    elif settings and k in settings:
                        p.attrib["value"] = str(settings[k])

        matched_ids = set()
        matched_names = set()
        has_high_r = False

        for el in root.iter("User"):
            defn = el.attrib.get("defn", "")
            el_id = el.attrib.get("id", "")
            if defn.endswith(":Main"):
                el.attrib["defn"] = f"{case_name}:Main"

            comp_name = ""
            params = el.findall(".//param")
            for p in params:
                if p.attrib.get("name") in ("NAME", "Name") and p.attrib.get("value"):
                    comp_name = p.attrib.get("value")
                if defn == "master:resistor" and p.attrib.get("name") == "R":
                    val = p.attrib.get("value", "")
                    if "Mohm" in val or "e6" in val.lower():
                        has_high_r = True

            if comp_updates_by_id and el_id in comp_updates_by_id:
                matched_ids.add(el_id)
                for p in params:
                    pn = p.attrib.get("name")
                    if pn in comp_updates_by_id[el_id]:
                        p.attrib["value"] = str(comp_updates_by_id[el_id][pn])

            if comp_updates_by_name and comp_name in comp_updates_by_name:
                matched_names.add(comp_name)
                for p in params:
                    pn = p.attrib.get("name")
                    if pn in comp_updates_by_name[comp_name]:
                        p.attrib["value"] = str(comp_updates_by_name[comp_name][pn])

        if comp_updates_by_id:
            for missing_id in set(comp_updates_by_id.keys()) - matched_ids:
                pre_warnings.append(f"[stage_project] Component id '{missing_id}' not found in {src_pscx}")
        if comp_updates_by_name:
            for missing_name in set(comp_updates_by_name.keys()) - matched_names:
                pre_warnings.append(f"[stage_project] Component name '{missing_name}' not found in {src_pscx}")

        if audit_hv_roff and has_high_r:
            for el in root.iter("User"):
                if el.attrib.get("defn") == "master:breaker1":
                    bname, roff_val = "", ""
                    for p in el.findall(".//param"):
                        if p.attrib.get("name") == "NAME":
                            bname = p.attrib.get("value", "")
                        elif p.attrib.get("name") == "ROFF":
                            roff_val = p.attrib.get("value", "")
                    if "1.E6" in roff_val.upper() or "1E6" in roff_val.upper():
                        pre_warnings.append(
                            f"[audit_hv_roff] Megaohm resistor detected; breaker '{bname}' has ROFF={roff_val}, "
                            "which may cause divider sag. Consider >= 1.E9 [ohm]."
                        )

        if audit_wires:
            for wire_err in validate_wires(root, grid=wire_grid):
                pre_warnings.append(f"[audit_wires] {wire_err}")

        tree.write(dst_pscx, encoding="utf-8", xml_declaration=False)
        return dst_pscx, case_name, pre_warnings

    def build_and_run(
        self,
        staged_pscx: str,
        case_name: str,
        archive_dir: Optional[str] = None,
        metric_fn: Optional[Callable[[Dict[str, np.ndarray]], Dict[str, Any]]] = None,
    ) -> RunResult:
        """Build first to catch schematic/Fortran errors, then run and extract waveforms/metrics."""
        t0 = time.time()
        res = RunResult(name=case_name, success=False)
        self._pscad.load(staged_pscx)
        loaded_names = [p["name"] for p in self._pscad.list_projects()]
        if case_name not in loaded_names:
            res.errors.append(f"Project '{case_name}' failed to load (check ASCII path and XML structure).")
            return res

        proj = self._pscad.project(case_name)
        proj.build()
        for m in proj.messages() or []:
            s = str(m)
            if "status='error'" in s:
                res.errors.append(m.text if hasattr(m, "text") else s)
            elif "status='warning'" in s:
                res.warnings.append(m.text if hasattr(m, "text") else s)
        if res.errors:
            res.elapsed_s = time.time() - t0
            return res

        proj.run()
        out_txt = proj.get_output_text() or ""
        res.raw_log = out_txt
        m_code = re.search(r"Status code\s*=\s*(\d+)", out_txt)
        res.status_code = int(m_code.group(1)) if m_code else None
        if res.status_code != 0:
            res.errors.append(f"EMTDC exited abnormally (Status code = {res.status_code})")
            res.elapsed_s = time.time() - t0
            return res

        gf_dirs = glob.glob(os.path.join(self.ascii_workdir, f"{case_name}.gf*"))
        if gf_dirs:
            res.out_dir = gf_dirs[0]
            res.channels = parse_pscad_outputs(gf_dirs[0])
            if metric_fn and res.channels:
                res.metrics = metric_fn(res.channels)
            if archive_dir:
                os.makedirs(archive_dir, exist_ok=True)
                for f in glob.glob(os.path.join(gf_dirs[0], "*.out")) + glob.glob(
                    os.path.join(gf_dirs[0], "*.inf")
                ):
                    shutil.copy2(f, archive_dir)
        res.success = True
        res.elapsed_s = time.time() - t0
        return res

    def run_simulation_set(self, set_name: str, case_names: List[str]) -> Dict[str, Dict[str, np.ndarray]]:
        """Run multiple loaded projects via PSCAD's native SimulationSet."""
        ws = self._pscad.workspace() if hasattr(self._pscad, "workspace") else self._pscad
        existing = ws.list_simulation_sets() if hasattr(ws, "list_simulation_sets") else []
        if set_name not in existing and hasattr(ws, "create_simulation_set"):
            ws.create_simulation_set(set_name)
        sim_set = ws.simulation_set(set_name)
        current_tasks = sim_set.list_tasks() if hasattr(sim_set, "list_tasks") else []
        to_add = [c for c in case_names if c not in current_tasks]
        if to_add:
            sim_set.add_tasks(*to_add)
        sim_set.run()

        outputs: Dict[str, Dict[str, np.ndarray]] = {}
        for cname in case_names:
            gf_dirs = glob.glob(os.path.join(self.ascii_workdir, f"{cname}.gf*"))
            if gf_dirs:
                outputs[cname] = parse_pscad_outputs(gf_dirs[0])
        return outputs

    def parameter_sweep(
        self,
        src_pscx: str,
        sweep_cases: List[Dict[str, Any]],
        settings: Optional[Dict[str, str]] = None,
        metric_fn: Optional[Callable[[Dict[str, np.ndarray]], Dict[str, Any]]] = None,
        archive_dir: Optional[str] = None,
        summary_json_path: Optional[str] = None,
    ) -> List[RunResult]:
        """
        Execute a structured parameter sweep.
        Each item in sweep_cases: {"name": "case1", "by_id": {...}, "by_name": {...}}
        """
        results: List[RunResult] = []
        summary_rows: List[Dict[str, Any]] = []
        for item in sweep_cases:
            cname = item["name"]
            staged, cname, warns = self.stage_project(
                src_pscx,
                case_name=cname,
                settings=settings,
                comp_updates_by_id=item.get("by_id"),
                comp_updates_by_name=item.get("by_name"),
            )
            case_archive = os.path.join(archive_dir, cname) if archive_dir else None
            res = self.build_and_run(
                staged,
                cname,
                archive_dir=case_archive,
                metric_fn=metric_fn,
            )
            res.warnings.extend(warns)
            results.append(res)
            summary_rows.append(
                {
                    "name": cname,
                    "success": res.success,
                    "status_code": res.status_code,
                    "elapsed_s": round(res.elapsed_s, 2),
                    "metrics": res.metrics,
                    "errors": res.errors,
                }
            )
        if summary_json_path:
            os.makedirs(os.path.dirname(os.path.abspath(summary_json_path)), exist_ok=True)
            with open(summary_json_path, "w", encoding="utf-8") as f:
                json.dump(summary_rows, f, ensure_ascii=False, indent=2)
        return results

    def generate_workspace(self, ws_name: str, case_names: List[str]) -> str:
        """Generate a .pswx workspace file in ascii_workdir for inspection in PSCAD GUI."""
        ws_path = os.path.join(self.ascii_workdir, f"{ws_name}.pswx")
        proj_entries = []
        for lib_path in self.user_libs:
            rel = os.path.relpath(lib_path, self.ascii_workdir)
            lname = os.path.splitext(os.path.basename(lib_path))[0]
            proj_entries.append(f'    <project name="{lname}" filepath="{rel}" />')
        for cname in case_names:
            proj_entries.append(f'    <project name="{cname}" filepath="{cname}.pscx" />')
        xml_str = (
            f'<Untitled name="{ws_name}">\n'
            '  <paramlist name="options">\n'
            '    <param name="display_project_file_name" value="false" />\n'
            '    <param name="waveform_overwrite" value="1" />\n'
            '  </paramlist>\n'
            '  <environments><environment name="general"><paramlist name="system" /></environment></environments>\n'
            '  <projects>\n' + "\n".join(proj_entries) + "\n  </projects>\n"
            '  <simulations /><powerflow />\n</Untitled>\n'
        )
        with open(ws_path, "w", encoding="utf-8") as f:
            f.write(xml_str)
        return ws_path
