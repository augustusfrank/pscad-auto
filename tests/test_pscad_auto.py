# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from pscad_auto import (
    PSCADRunner,
    calc_rlc_metrics,
    calc_trv_metrics,
    calibrate_moa_params,
    export_channels_csv,
    parse_pscad_outputs,
    validate_wires,
    wire_abs,
    wire_xml,
)


SAMPLE_PSCX = """<project name="orig_proj">
  <paramlist name="Settings">
    <param name="PlotType" value="0" />
    <param name="time_step" value="5" />
  </paramlist>
  <definitions>
    <Definition name="Main">
      <schematic>
        <User classid="UserCmp" name="orig_proj:Main" defn="orig_proj:Main" id="10" />
        <User classid="UserCmp" name="master:resistor" defn="master:resistor" id="101">
          <paramlist><param name="NAME" value="R_div" /><param name="R" value="1.0 [Mohm]" /></paramlist>
        </User>
        <User classid="UserCmp" name="master:breaker1" defn="master:breaker1" id="102">
          <paramlist><param name="NAME" value="SW_main" /><param name="ROFF" value="1.E6 [ohm]" /></paramlist>
        </User>
      </schematic>
    </Definition>
  </definitions>
</project>
"""


class TestPSCADAuto(unittest.TestCase):
    def test_rejects_non_ascii_workdir(self):
        with self.assertRaises(ValueError):
            PSCADRunner(ascii_workdir=os.path.join(tempfile.gettempdir(), "中文目录"))

    def test_stage_project_updates_and_audits(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, "中文源目录")
            work_dir = os.path.join(tmp, "ascii_work")
            os.makedirs(src_dir, exist_ok=True)
            src_pscx = os.path.join(src_dir, "测试工程.pscx")
            with open(src_pscx, "w", encoding="utf-8") as f:
                f.write(SAMPLE_PSCX)

            runner = PSCADRunner(ascii_workdir=work_dir)
            dst, cname, warns = runner.stage_project(
                src_pscx,
                case_name="staged_case",
                settings={"time_step": "2"},
                comp_updates_by_name={"R_div": {"R": "2.0 [Mohm]"}, "MissingComp": {"X": "1"}},
                comp_updates_by_id={"102": {"ROFF": "1.E6 [ohm]"}},
            )
            self.assertEqual(cname, "staged_case")
            self.assertTrue(os.path.exists(dst))
            self.assertTrue(any("audit_hv_roff" in w for w in warns))
            self.assertTrue(any("MissingComp" in w for w in warns))

            root = ET.parse(dst).getroot()
            self.assertEqual(root.attrib["name"], "staged_case")
            params = {p.attrib["name"]: p.attrib["value"] for p in root.findall("./paramlist/param")}
            self.assertEqual(params["PlotType"], "1")
            self.assertEqual(params["time_step"], "2")

            main_el = [el for el in root.iter("User") if el.attrib.get("id") == "10"][0]
            self.assertEqual(main_el.attrib["defn"], "staged_case:Main")

            r_el = [el for el in root.iter("User") if el.attrib.get("id") == "101"][0]
            r_val = [p.attrib["value"] for p in r_el.findall(".//param") if p.attrib["name"] == "R"][0]
            self.assertEqual(r_val, "2.0 [Mohm]")

    def test_parse_multi_out_and_export_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            inf_path = os.path.join(tmp, "demo.inf")
            out1 = os.path.join(tmp, "demo_01.out")
            out2 = os.path.join(tmp, "demo_02.out")
            with open(inf_path, "w", encoding="utf-8") as f:
                f.write('PGB(1) Desc="I_main"\nPGB(2) Desc="U_cap"\n')
            np.savetxt(out1, np.array([[0.0, 1.0], [0.1, 2.0]]), header="Time I_main", comments="")
            np.savetxt(out2, np.array([[0.0, 10.0], [0.1, 20.0]]), header="Time U_cap", comments="")

            ch = parse_pscad_outputs(tmp)
            self.assertEqual(set(ch.keys()), {"Time", "I_main", "U_cap"})
            np.testing.assert_allclose(ch["U_cap"], [10.0, 20.0])

            csv_path = os.path.join(tmp, "sub", "out.csv")
            export_channels_csv(ch, csv_path)
            self.assertTrue(os.path.exists(csv_path))

    def test_calc_rlc_metrics(self):
        t = np.linspace(0.0, 0.02, 20001)
        f0 = 1000.0
        alpha = 50.0
        i = 10.0 * np.exp(-alpha * t) * np.sin(2.0 * np.pi * f0 * t)
        kpi = calc_rlc_metrics({"Time": t, "I": i}, i_key="I", t_start=0.0)
        self.assertAlmostEqual(kpi["freq_Hz"], 1000.0, delta=5.0)
        self.assertGreater(kpi["i_peak_kA"], 9.5)
        self.assertLess(kpi["damping_full"], 1.0)

    def test_calc_trv_metrics_positive_and_negative(self):
        t = np.linspace(0.0, 0.01, 1001)
        u_pos = 100.0 * (1.0 - np.exp(-t / 0.001))
        u_neg = -u_pos
        kpi_pos = calc_trv_metrics({"Time": t, "U": u_pos}, u_key="U", t_start=0.0)
        kpi_neg = calc_trv_metrics({"Time": t, "U": u_neg}, u_key="U", t_start=0.0)
        self.assertAlmostEqual(kpi_pos["t_rise_10_90_ms"], kpi_neg["t_rise_10_90_ms"], places=4)
        self.assertAlmostEqual(kpi_neg["u_peak_kV"], kpi_pos["u_peak_kV"], places=4)

    def test_calibrate_moa_params_and_generate_workspace(self):
        moa = calibrate_moa_params(u_1ma_kv=200.0, u_500a_kv=280.0, name="MOA_test")
        self.assertEqual(moa["Name"], "MOA_test")
        self.assertAlmostEqual(float(moa["VSCAL"]), 280.0 / 1.8, places=1)

        with tempfile.TemporaryDirectory() as tmp:
            runner = PSCADRunner(ascii_workdir=tmp)
            ws_path = runner.generate_workspace("test_ws", ["case_a", "case_b"])
            self.assertTrue(os.path.exists(ws_path))
            with open(ws_path, encoding="utf-8") as f:
                content = f.read()
            self.assertIn('name="case_a"', content)
            self.assertIn('name="case_b"', content)

    def test_wire_abs_and_validate_wires(self):
        good_xml = "<project>" + wire_abs([(720, 288), (720, 216), (792, 216)], wire_id="10") + "</project>"
        self.assertEqual(validate_wires(good_xml, grid=18), [])
        root = ET.fromstring(good_xml)
        verts = [(int(v.attrib["x"]), int(v.attrib["y"])) for v in root.findall(".//vertex")]
        self.assertEqual(verts, [(0, 0), (0, -72), (72, -72)])

        with self.assertRaises(ValueError):
            wire_abs([(720, 288), (720, 216), (792, 288)])
        with self.assertRaises(ValueError):
            wire_abs([(0, 0), (36, 0), (18, 0)])
        with self.assertRaises(ValueError):
            wire_abs([(0, 0), (0, 0)])

        bad_corner = "<project>" + wire_xml(720, 288, [(0, -72), (72, 0)], wire_id="11") + "</project>"
        errs_corner = validate_wires(bad_corner, grid=18)
        self.assertTrue(any("non-orthogonal" in e for e in errs_corner), errs_corner)

        bad_grid = "<project>" + wire_xml(100, 100, [(18, 0)], wire_id="12") + "</project>"
        errs_grid = validate_wires(bad_grid, grid=18)
        self.assertTrue(any("not aligned" in e for e in errs_grid), errs_grid)

        bad_fold = "<project>" + wire_xml(0, 0, [(36, 0), (18, 0)], wire_id="13") + "</project>"
        errs_fold = validate_wires(bad_fold, grid=18)
        self.assertTrue(any("180-deg fold-back" in e for e in errs_fold), errs_fold)

    def test_stage_project_audits_bad_wires(self):
        bad_pscx = SAMPLE_PSCX.replace(
            "</schematic>",
            wire_xml(720, 288, [(0, -72), (72, 0)], wire_id="99") + "      </schematic>",
        )
        with tempfile.TemporaryDirectory() as tmp:
            src_pscx = os.path.join(tmp, "bad_wire.pscx")
            work_dir = os.path.join(tmp, "work")
            with open(src_pscx, "w", encoding="utf-8") as f:
                f.write(bad_pscx)
            runner = PSCADRunner(ascii_workdir=work_dir)
            _, _, warns = runner.stage_project(src_pscx, case_name="wire_audit")
            self.assertTrue(any("[audit_wires]" in w and "non-orthogonal" in w for w in warns), warns)


if __name__ == "__main__":
    unittest.main()
