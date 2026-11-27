"""Import a flattened five-layer designer SVG into floor-plan JSON v1."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from xml.etree import ElementTree as ET

SVG = "{http://www.w3.org/2000/svg}"
LAYERS = ("units", "labels", "desks", "corridors", "common")
TOKEN = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
MAX_BYTES = 8 * 1024 * 1024


class ImportErrorDetail(ValueError):
    """Invalid SVG, floor format or catalog."""


def number(s, location):
    if s is None or not TOKEN.fullmatch(s.strip()):
        raise ImportErrorDetail(f"{location} 需要不带单位的数值，收到 {s!r}")
    value = float(s)
    if not math.isfinite(value):
        raise ImportErrorDetail(f"{location} 超出有限数值范围")
    return value


def numbers(s, location):
    return [number(item, location) for item in re.split(r"\s*,\s*|\s+", s.strip())]


def code(value, location):
    if not isinstance(value, str) or not value or value.strip() != value or re.search(r"\s", value):
        raise ImportErrorDetail(f"{location} 必须是非空且不含空白的字符串")
    return value


def catalog_ids(items):
    if not isinstance(items, list):
        raise ImportErrorDetail("系统空间清单应为 JSON 字符串数组")
    result = set()
    for item in items:
        item = code(item, "系统空间编号")
        if item in result:
            raise ImportErrorDetail(f"系统清单重复编号 {item}")
        result.add(item)
    return result


def point(x, y, left, top, location):
    out = [x - left, y - top]
    if not all(math.isfinite(v) for v in out):
        raise ImportErrorDetail(f"{location} 坐标溢出")
    return out


def polygon(shape, left, top, location):
    if shape.tag == SVG + "rect":
        if any(number(shape.get(k, "0"), location) != 0 for k in ("rx", "ry")):
            raise ImportErrorDetail(f"{location} 为圆角矩形，请先展开为多边形")
        x, y = [number(shape.get(k, "0"), location) for k in ("x", "y")]
        w, h = [number(shape.get(k), location) for k in ("width", "height")]
        if min(w, h) <= 0:
            raise ImportErrorDetail(f"{location} 宽高须为正")
        raw = [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]
    elif shape.tag == SVG + "polygon":
        v = numbers(shape.get("points", ""), location)
        if len(v) < 6 or len(v) % 2:
            raise ImportErrorDetail(f"{location} 至少需要三个完整坐标对")
        raw = list(zip(v[::2], v[1::2]))
        if raw[0] == raw[-1]:
            raw.pop()
    else:
        raise ImportErrorDetail(f"{location} 只接受 polygon 或直角 rect")
    out = [point(x, y, left, top, location) for x, y in raw]
    if len(set(raw)) != len(raw) or len(raw) < 3:
        raise ImportErrorDetail(f"{location} 顶点重复或不足")
    # Compute area relative to the first vertex to reduce loss of precision.
    a, b = out[0]
    area2 = sum((x-a)*(v-b) - (u-a)*(y-b) for (x,y),(u,v) in zip(out, out[1:]))
    if not math.isfinite(area2) or area2 == 0:
        raise ImportErrorDetail(f"{location} 面积为零或超出范围")
    return out


def import_floor(svg_text, known_units):
    """known_units contains the authorized, active unit codes for this site/floor."""
    if len(svg_text.encode("utf-8")) > MAX_BYTES:
        raise ImportErrorDetail("SVG 超过 8 MiB")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b|<\?xml-stylesheet\b", svg_text, re.I):
        raise ImportErrorDetail("请移除 DTD、实体声明或外部样式表")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise ImportErrorDetail(f"SVG XML 无法解析：{exc}") from exc
    if root.tag != SVG + "svg":
        raise ImportErrorDetail("根元素须是 SVG 命名空间中的 svg")
    box = numbers(root.get("viewBox", ""), "svg/viewBox")
    if len(box) != 4 or min(box[2:]) <= 0:
        raise ImportErrorDetail("viewBox 应为 minX minY width height，宽高须为正")
    left, top, width, height = box
    seen = set()
    for el in root.iter():
        ident = el.get("id")
        if ident is not None:
            code(ident, "SVG id")
            if ident in seen:
                raise ImportErrorDetail(f"SVG 出现重复 id {ident}")
            seen.add(ident)
        if "transform" in el.attrib or el.tag == SVG + "style" or "style" in el.attrib:
            raise ImportErrorDetail(f"{ident or el.tag} 含 transform 或样式，请先展开几何并移除 CSS")
    groups = {}
    for el in root:
        if el.tag in {SVG+"title", SVG+"desc", SVG+"metadata"}:
            continue
        layer = el.get("id")
        if el.tag != SVG+"g" or layer not in LAYERS:
            raise ImportErrorDetail(f"画布中有未约定的图层或图元 {layer or el.tag}")
        groups[layer] = el
    absent = [layer for layer in LAYERS if layer not in groups]
    if absent:
        raise ImportErrorDetail("缺少图层 " + ", ".join(absent))
    result = {"schemaVersion": 1, "canvas": {"width": width, "height": height,
              "unit": "svg-user-unit", "origin": "top-left", "sourceOrigin": [left, top]}}
    unit_ids = set()
    label_ids = set()
    for layer in LAYERS:
        result[layer] = entries = []
        for el in groups[layer]:
            ident = code(el.get("id"), f"{layer} 图元 id")
            where = f"{layer}/{ident}"
            if len(el):
                raise ImportErrorDetail(f"{where} 含嵌套图元，请展开为单一对象")
            item = {"id": ident}
            if layer in ("units", "corridors", "common"):
                item["polygon"] = polygon(el, left, top, where)
                if layer == "units":
                    if ident not in known_units:
                        raise ImportErrorDetail(f"{where}：系统中不存在空间单元 {ident}")
                    unit_ids.add(ident)
            elif layer == "labels" and el.tag == SVG+"text":
                ref = el.get("data-unit") or ident.removeprefix("label-")
                if ref not in unit_ids or ref in label_ids:
                    raise ImportErrorDetail(f"{where} 关联房间 {ref} 不在本图或房名重复")
                label_ids.add(ref)
                item.update(unitId=ref, text=(el.text or "").strip())
                if not item["text"]:
                    raise ImportErrorDetail(f"{where} 房名为空")
                if any(k in el.attrib for k in ("dx", "dy", "rotate", "textLength")):
                    raise ImportErrorDetail(f"{where} 请直接给出房名锚点 x、y")
                item["position"] = point(number(el.get("x"), where), number(el.get("y"), where), left, top, where)
                anchor = el.get("text-anchor", groups[layer].get("text-anchor", root.get("text-anchor", "start")))
                if anchor not in ("start","middle","end"):
                    raise ImportErrorDetail(f"{where} 无效的 text-anchor")
                item["anchor"] = anchor
            elif layer == "desks" and el.tag == SVG+"circle":
                item["position"] = point(number(el.get("cx"), where), number(el.get("cy"), where), left, top, where)
                if "data-unit" in el.attrib:
                    ref = el.get("data-unit")
                    if ref not in unit_ids:
                        raise ImportErrorDetail(f"{where} 关联房间 {ref} 不在本图")
                    item["unitId"] = ref
            else:
                raise ImportErrorDetail(f"{where} 不支持图元 {el.tag.rsplit('}',1)[-1]}")
            entries.append(item)
    if not unit_ids:
        raise ImportErrorDetail("units 至少需要一个空间单元")
    if unit_ids != label_ids:
        raise ImportErrorDetail("下列空间缺少房名：" + ", ".join(sorted(unit_ids-label_ids)))
    return result


def write_json(path, data):
    # Rename only after validation and serialization have completed.
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.out.resolve() in {args.svg.resolve(), args.catalog.resolve()}:
            raise ImportErrorDetail("输出文件不能覆盖输入 SVG 或系统清单")
        if args.svg.stat().st_size > MAX_BYTES:
            raise ImportErrorDetail("SVG 超过 8 MiB")
        ids = catalog_ids(json.loads(args.catalog.read_text(encoding="utf-8-sig")))
        write_json(args.out, import_floor(args.svg.read_text(encoding="utf-8-sig"), ids))
    except (OSError, ValueError) as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
