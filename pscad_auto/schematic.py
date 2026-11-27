# -*- coding: utf-8 -*-
"""
PSCAD schematic helpers: cumulative-offset WireOrthogonal generation and geometry validation.
"""

import os
import xml.etree.ElementTree as ET
from typing import Iterable, List, Optional, Tuple, Union


Point = Tuple[int, int]


def _check_segments(abs_pts: List[Point], wire_label: str, origin: Point, grid: int = 0) -> List[str]:
    """Validate grid alignment, orthogonality, non-zero segment length, and absence of fold-backs."""
    errors: List[str] = []
    if grid and grid > 0:
        for ax, ay in abs_pts:
            if ax % grid != 0 or ay % grid != 0:
                errors.append(f"{wire_label}: vertex ({ax},{ay}) is not aligned to {grid}px grid")

    prev_dir: Optional[Point] = None
    for seg_i, ((ax, ay), (bx, by)) in enumerate(zip(abs_pts, abs_pts[1:])):
        dx, dy = bx - ax, by - ay
        if dx == 0 and dy == 0:
            errors.append(f"{wire_label}: zero-length segment {seg_i} at ({ax},{ay})")
            continue
        if dx != 0 and dy != 0:
            errors.append(
                f"{wire_label}: non-orthogonal segment {seg_i} ({ax},{ay})->({bx},{by}); "
                f"remember <vertex> uses cumulative offsets from ({origin[0]},{origin[1]})"
            )
            prev_dir = None
            continue
        cur_dir = (1 if dx > 0 else -1 if dx < 0 else 0, 1 if dy > 0 else -1 if dy < 0 else 0)
        if prev_dir is not None and (prev_dir[0] * cur_dir[0] < 0 or prev_dir[1] * cur_dir[1] < 0):
            errors.append(f"{wire_label}: 180-deg fold-back at segment {seg_i} in {abs_pts}")
        prev_dir = cur_dir
    return errors


def wire_xml(
    x: int,
    y: int,
    verts: Iterable[Point],
    wire_id: Union[int, str] = "1",
    w: int = 0,
    h: int = 0,
    o: int = 0,
) -> str:
    """Emit a <Wire classid="WireOrthogonal"> XML snippet.

    IMPORTANT: Each ``(dx, dy)`` in ``verts`` MUST be a **cumulative offset** relative
    to the wire origin ``(x, y)``, NOT an incremental delta from the previous vertex.
    The initial ``(0, 0)`` vertex is emitted automatically.
    """
    lines = [
        f'        <Wire classid="WireOrthogonal" name="" id="{wire_id}" '
        f'x="{x}" y="{y}" w="{w}" h="{h}" orient="{o}" layer="">',
        '          <vertex x="0" y="0" />',
    ]
    for dx, dy in verts:
        lines.append(f'          <vertex x="{dx}" y="{dy}" />')
    lines.append("        </Wire>")
    return "\n".join(lines) + "\n"


def wire_abs(
    points: List[Point],
    wire_id: Union[int, str] = "1",
    w: int = 0,
    h: int = 0,
    o: int = 0,
) -> str:
    """Emit a <Wire classid="WireOrthogonal"> from absolute canvas coordinates.

    Validates at build time that ``points`` has >= 2 vertices, strictly orthogonal
    non-zero segments, and no 180-degree fold-backs, then converts points to
    cumulative offsets relative to ``points[0]``.
    """
    if len(points) < 2:
        raise ValueError(f"wire_abs requires at least 2 points, got {len(points)}")
    pts = [(int(px), int(py)) for px, py in points]
    errs = _check_segments(pts, f"Wire {wire_id}", pts[0], grid=0)
    if errs:
        raise ValueError("; ".join(errs))
    x0, y0 = pts[0]
    return wire_xml(x0, y0, [(px - x0, py - y0) for px, py in pts[1:]], wire_id=wire_id, w=w, h=h, o=o)


def validate_wires(xml_source: Union[str, os.PathLike, ET.Element], grid: int = 18) -> List[str]:
    """Validate all WireOrthogonal elements in a PSCAD project XML string, Element, or .pscx file.

    Checks:
      1. Each WireOrthogonal has >= 2 vertices and starts at (0, 0).
      2. Consecutive segments are strictly orthogonal (only x or only y changes) and non-zero.
      3. No 180-degree collinear fold-backs exist.
      4. When ``grid > 0``, all absolute vertex coordinates align to multiples of ``grid``.
    """
    if isinstance(xml_source, ET.Element):
        root = xml_source
    elif isinstance(xml_source, os.PathLike) or (isinstance(xml_source, str) and "<" not in xml_source):
        root = ET.parse(os.fspath(xml_source)).getroot()
    else:
        root = ET.fromstring(xml_source)

    errors: List[str] = []
    for idx, wire_el in enumerate(root.findall(".//Wire")):
        if wire_el.attrib.get("classid") != "WireOrthogonal":
            continue
        wid = wire_el.attrib.get("id", f"#{idx}")
        label = f"Wire {wid}"
        try:
            x0 = int(wire_el.attrib.get("x", "0"))
            y0 = int(wire_el.attrib.get("y", "0"))
            rel_pts = [(int(v.attrib["x"]), int(v.attrib["y"])) for v in wire_el.findall("vertex")]
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"{label}: invalid integer coordinates ({exc})")
            continue

        if len(rel_pts) < 2:
            errors.append(f"{label} at ({x0},{y0}): needs >=2 vertices, got {len(rel_pts)}")
            continue
        if rel_pts[0] != (0, 0):
            errors.append(f"{label} at ({x0},{y0}): first vertex must be (0,0), got {rel_pts[0]}")

        abs_pts = [(x0 + rx, y0 + ry) for rx, ry in rel_pts]
        errors.extend(_check_segments(abs_pts, label, (x0, y0), grid=grid))
    return errors
