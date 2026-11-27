import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from floor_import import ImportErrorDetail, catalog_ids, import_floor

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
SVG = (EX / "floor.svg").read_text(encoding="utf-8")
CAT = catalog_ids(json.loads((EX / "units.json").read_text()))


class FloorTests(unittest.TestCase):
    def test_golden_file_and_all_layers(self):
        floor = import_floor(SVG, CAT)
        self.assertEqual(floor, json.loads((EX / "floor.json").read_text(encoding="utf-8")))
        self.assertEqual([len(floor[k]) for k in ("units","labels","desks","corridors","common")], [2,2,2,1,1])
        self.assertEqual(floor["canvas"], {"width":800,"height":600,"unit":"svg-user-unit","origin":"top-left","sourceOrigin":[100,50]})
        self.assertEqual(floor["units"][0]["polygon"], [[40,40],[280,40],[280,240],[40,240]])
        self.assertEqual(floor["units"][1]["polygon"], [[300,40],[560,40],[560,240],[300,240]])
        self.assertEqual(floor["labels"][0], {"id":"label-A01","unitId":"A01","text":"虚构东室","position":[160,140],"anchor":"middle"})
        self.assertEqual(floor["desks"][0]["position"], [90,90])
        self.assertEqual(floor["corridors"][0]["polygon"][0], [40,260])
        self.assertEqual(floor["common"][0]["polygon"][0], [40,335])

    def test_unknown_system_unit_reports_code(self):
        with self.assertRaisesRegex(ImportErrorDetail, "系统中不存在空间单元 A02"):
            import_floor(SVG, {"A01"})

    def test_layer_id_and_shape_errors(self):
        cases = [
            ('id="desks"', 'id="workstations"', "未约定"),
            ('<g id="units"', '<g transform="translate(2 3)" id="units"', "transform"),
            ('id="desk-02"', 'id="desk-01"', "重复 id"),
            ('id="label-A02"', 'id="label-A10"', "A10"),
            ('data-unit="A01"', 'data-unit="X01"', "X01"),
            ('id="label-A02"', 'id="label-A02" data-unit="A01"', "房名重复"),
            ('虚构东室</text>', '</text>', "房名为空"),
            ('cx="190"', 'cx="10px"', "不带单位"),
            ('width="260"', 'width="260" rx="8"', "圆角"),
            ('140,385 350,385 350,535 140,535', '0,0 1,1 2', "坐标对"),
            ('140,385 350,385 350,535 140,535', '0,0 1,1 2,2', "面积"),
            ('viewBox="100 50 800 600"', 'viewBox="0 0 0 80"', "viewBox"),
            ('cx="190"', 'cx="1e999"', "有限"),
        ]
        for old,new,error in cases:
            with self.subTest(old=old, new=new), self.assertRaisesRegex(ImportErrorDetail,error):
                import_floor(SVG.replace(old,new), CAT)

    def test_empty_display_layers_and_missing_layer(self):
        import re
        svg = re.sub(r'<g id="desks".*?</g>', '<g id="desks"/>', SVG, flags=re.S)
        self.assertEqual(import_floor(svg, CAT)["desks"], [])
        with self.assertRaisesRegex(ImportErrorDetail, "缺少图层 desks"):
            import_floor(svg.replace('<g id="desks"/>', ''), CAT)

    def test_catalog_and_xml_contract(self):
        for bad in ({"A01":1}, [None], ["A01","A01"], [" A01"]):
            with self.subTest(bad=bad), self.assertRaises(ImportErrorDetail):
                catalog_ids(bad)
        for bad in ("<broken", "<!DOCTYPE svg>" + SVG):
            with self.subTest(bad=bad[:16]), self.assertRaises(ImportErrorDetail):
                import_floor(bad, CAT)

    def test_decimal_and_negative_origin(self):
        floor = import_floor(SVG.replace('100 50 800 600','-10.5,-2.5,800,600'), CAT)
        self.assertEqual(floor["units"][0]["polygon"][0], [150.5,92.5])

    def test_cli_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "result.json"
            cat = Path(d) / "catalog.json"
            base = [sys.executable,str(ROOT/"floor_import.py"),str(EX/"floor.svg"),"--catalog",str(cat),"--out"]
            cat.write_text('["A01","A02"]')
            subprocess.run(base + [str(out)], check=True)
            before = out.read_bytes()
            self.assertEqual(before, (EX/"floor.json").read_bytes())
            cat.write_text('["A01"]')
            result = subprocess.run(base + [str(out)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("units/A02", result.stderr)
            self.assertEqual(before, out.read_bytes())
            result = subprocess.run(base + [str(cat)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(cat.read_text(), '["A01"]')


if __name__ == "__main__":
    unittest.main()
