"""Turn the public domain country outlines of Natural Earth into the map of the Analysis page.

Run it only to change the map: ``python scripts/build_world_map.py countries.geojson``.
The file is ``ne_110m_admin_0_countries.geojson`` from
https://github.com/nvkelso/natural-earth-vector. The app never fetches a map.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src/investment_signals/web/world_map.json"
WIDTH, HEIGHT = 860, 410
_SCALE, _MIDDLE_X, _MIDDLE_Y = 157.0, 430.0, 222.0
# The Equal Earth projection, so a country has its right share of the area.
_A1, _A2, _A3, _A4 = 1.340264, -0.081106, 0.000893, 0.003796
_NAMES = ("NAME", "NAME_LONG", "NAME_EN", "ADMIN", "ISO_A2_EH", "ISO_A3_EH")
_ALSO = {
    "USA": ["United States"],
    "GBR": ["UK", "Great Britain"],
    "NLD": ["The Netherlands", "Holland"],
    "KOR": ["Korea"],
}


def _point(longitude: float, latitude: float) -> tuple[int, int]:
    t = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(latitude)))
    x = (
        2
        * math.sqrt(3)
        * math.radians(longitude)
        * math.cos(t)
        / (3 * (9 * _A4 * t**8 + 7 * _A3 * t**6 + 3 * _A2 * t**2 + _A1))
    )
    y = _A4 * t**9 + _A3 * t**7 + _A2 * t**3 + _A1 * t
    # Tenths of a unit as whole numbers keep the file small.
    return round((_MIDDLE_X + x * _SCALE) * 10), round((_MIDDLE_Y - y * _SCALE) * 10)


def _path(polygons: list[list[list[list[float]]]]) -> str:
    parts = []
    for polygon in polygons:
        for ring in polygon:
            points = [_point(*place[:2]) for place in ring]
            kept = [p for index, p in enumerate(points) if index == 0 or p != points[index - 1]]
            if len(kept) > 3:
                parts.append("M" + "L".join(f"{x} {y}" for x, y in kept[:-1]) + "Z")
    return "".join(parts)


def main() -> None:
    rows = []
    for feature in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["features"]:
        facts, shape = feature["properties"], feature["geometry"]
        code = facts["ADM0_A3"]
        if code == "ATA":
            continue
        polygons = shape["coordinates"]
        if shape["type"] == "Polygon":
            polygons = [polygons]
        if code == "FRA":
            # French Guiana would look like an investment in South America.
            away = [item for item in polygons if item[0][0][0] < -40]
            polygons = [item for item in polygons if item[0][0][0] >= -40]
            rows.append({"names": ["French Guiana"], "path": _path(away)})
        names = [facts[key] for key in _NAMES if facts[key] and facts[key] != "-99"]
        rows.append(
            {"names": list(dict.fromkeys(names + _ALSO.get(code, []))), "path": _path(polygons)}
        )
    rows.sort(key=lambda row: row["names"][0])
    payload = {
        "source": "Natural Earth, 1:110m countries, public domain",
        "width": WIDTH,
        "height": HEIGHT,
        "countries": rows,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
