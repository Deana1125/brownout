"""Map the decoders to SKY130 standard cells with Yosys and record cell area.

Builds a minimal functional liberty file (areas and logic functions only) from
the PDK's per-cell JSON, so no timing is claimed.
"""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--hd", type=Path, required=True, help="skywater-pdk-libs-sky130_fd_sc_hd checkout")
a = ap.parse_args()
GATES = """inv_1 buf_1 nand2_1 nand3_1 nand4_1 nor2_1 nor3_1 nor4_1 and2_0 and3_1 and4_1 or2_1 or3_1 or4_1
xor2_1 xnor2_1 a21oi_1 o21ai_0 a22oi_1 o22ai_1 a211oi_1 o211ai_1 a21o_1 o21a_1 mux2_1 and2b_1 or2b_1 maj3_1""".split()


def cell(name: str) -> str | None:
    base = re.sub(r"_\d+$", "", name)
    f = a.hd / f"cells/{base}/sky130_fd_sc_hd__{name}__tt_025C_1v80.lib.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    pins = []
    for k, v in d.items():
        m = re.match(r"pin[ ,\"(]+(\w+)", k)
        if m:
            fn = f' function : "{v["function"]}";' if "function" in v else ""
            pins.append(f'    pin({m[1]}) {{ direction : {v["direction"]};{fn} }}')
    return f"  cell({name}) {{ area : {d['area']};\n" + "\n".join(pins) + "\n  }"


cells = [c for c in map(cell, GATES) if c]
assert len(cells) > 20, "PDK cell files not found"
dff = json.loads((a.hd / "cells/dfxtp/sky130_fd_sc_hd__dfxtp_1__tt_025C_1v80.lib.json").read_text())["area"]
dffr = json.loads((a.hd / "cells/dfrtp/sky130_fd_sc_hd__dfrtp_1__tt_025C_1v80.lib.json").read_text())["area"]
cells.append(f'''  cell(dfxtp_1) {{ area : {dff}; ff(IQ,IQN) {{ clocked_on : "CLK"; next_state : "D"; }}
    pin(CLK) {{ direction : input; clock : true; }} pin(D) {{ direction : input; }} pin(Q) {{ direction : output; function : "IQ"; }} }}
  cell(dfrtp_1) {{ area : {dffr}; ff(IQ,IQN) {{ clocked_on : "CLK"; next_state : "D"; clear : "!RESET_B"; }}
    pin(CLK) {{ direction : input; clock : true; }} pin(D) {{ direction : input; }} pin(RESET_B) {{ direction : input; }} pin(Q) {{ direction : output; function : "IQ"; }} }}''')

result = {}
with tempfile.TemporaryDirectory() as tmp:
    lib = Path(tmp) / "hd.lib"
    lib.write_text("library(hd) {\n" + "\n".join(cells) + "\n}\n")
    for top in (2, 4, 8):
        script = (f"read_liberty -lib {lib}; read_verilog -sv rtl/secded_72_64.sv rtl/weight_guard.sv; chparam -set TOP {top} weight_guard; "
                  f"synth -flatten -top weight_guard; dfflibmap -liberty {lib}; abc -liberty {lib}; clean; "
                  f"check -assert; stat -liberty {lib}")
        out = subprocess.run(["yosys", "-p", script], capture_output=True, text=True)
        if out.returncode:
            raise SystemExit(out.stdout[-1500:] + out.stderr[-1500:])
        out = out.stdout
        tail = out[out.rindex("Printing statistics"):]
        cells_n = int(re.search(r"Number of cells:\s+(\d+)", tail)[1])
        area = float(re.search(r"Chip area.*?:\s+([\d.]+)", tail)[1])
        ffs = sum(int(n) for n in re.findall(r"df\w+_1\s+(\d+)", tail))
        ff_area = sum(int(n) * (dffr if "rtp" in k else dff) for k, n in re.findall(r"(df\w+_1)\s+(\d+)", tail))
        result[f"top{top}"] = {"decoders": top // 2, "cells": cells_n, "area_um2": round(area, 1), "flops": ffs,
                               "logic_area_um2": round(area - ff_area, 1)}
        print(top, result[f"top{top}"])
Path("results/synth.json").write_text(json.dumps(
    {"kind": "Yosys synthesis area, SKY130 HD cells, no place and route, no timing", "line_bits": 256, **result}, indent=1))
