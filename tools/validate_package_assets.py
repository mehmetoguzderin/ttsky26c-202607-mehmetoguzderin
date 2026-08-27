#!/usr/bin/env python3
"""Validate Tiny Tapeout layout conversion and rendered PNG assets."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import klayout.db as pya
from PIL import Image


def load_layout(path: Path, expected_top: str) -> tuple[pya.Layout, pya.Cell]:
    layout = pya.Layout()
    layout.read(str(path))
    top_cells = layout.top_cells()
    top_names = [cell.name for cell in top_cells]
    if top_names != [expected_top]:
        raise RuntimeError(f"{path.name} has unexpected top cells: {top_names}")
    return layout, top_cells[0]


def layout_summary(layout: pya.Layout, top: pya.Cell) -> dict[str, object]:
    layers: list[list[object]] = []
    for layer_index in layout.layer_indices():
        region = pya.Region(top.begin_shapes_rec(layer_index))
        region.merge()
        if not region.is_empty():
            info = layout.get_info(layer_index)
            box = region.bbox()
            layers.append([
                info.layer,
                info.datatype,
                region.size(),
                [box.left, box.bottom, box.right, box.top],
                region.area(),
            ])
    return {
        "dbu": layout.dbu,
        "top": top.name,
        "bbox": [top.bbox().left, top.bbox().bottom, top.bbox().right, top.bbox().top],
        "layers": sorted(layers),
    }


def validate_png(path: Path) -> dict[str, int | str | list[list[int]]]:
    with Image.open(path) as image:
        if image.format != "PNG":
            raise RuntimeError(f"render has format {image.format!r}, not PNG")
        image.verify()
    with Image.open(path) as image:
        image.load()
        width, height = image.size
        if width <= 0 or height <= 0:
            raise RuntimeError(f"render has invalid dimensions: {image.size}")
        extrema = [list(channel) for channel in image.convert("RGBA").getextrema()]
        if not any(low != high for low, high in extrema):
            raise RuntimeError("render is a uniform blank image")
        return {
            "format": image.format or "", "width": width, "height": height,
            "extrema": extrema,
        }


def main() -> int:
    if len(sys.argv) != 5:
        raise RuntimeError("usage: validate_package_assets.py GDS OAS PNG TOP")
    gds, oas, png = (Path(argument) for argument in sys.argv[1:4])
    top = sys.argv[4]
    gds_layout, gds_top = load_layout(gds, top)
    oas_layout, oas_top = load_layout(oas, top)
    if oas_layout.property("TT_PDK") != "sky130A":
        raise RuntimeError(f"OAS TT_PDK property is {oas_layout.property('TT_PDK')!r}, not 'sky130A'")
    # The support tool deliberately adds this one OAS layout property.  Remove
    # only that verified metadata in memory so every other property is compared.
    oas_layout.set_property("TT_PDK", None)
    flags = (
        pya.LayoutDiff.BoxesAsPolygons
        | pya.LayoutDiff.IgnoreDuplicates
        | pya.LayoutDiff.NoTextOrientation
    )
    if not pya.LayoutDiff().compare(gds_top, oas_top, flags, 0):
        raise RuntimeError("GDS and OAS semantic cell hierarchies or geometry differ")
    gds_summary = layout_summary(gds_layout, gds_top)
    oas_summary = layout_summary(oas_layout, oas_top)
    if gds_summary != oas_summary:
        raise RuntimeError(
            "GDS and OAS top/layer structure differs: "
            f"gds={gds_summary!r}, oas={oas_summary!r}"
        )
    print(json.dumps({"layout": gds_summary, "png": validate_png(png)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
