"""Convert the DataMeet Census 2011 WGS84 district layer to GeoJSON."""

import argparse
import json
from pathlib import Path

import shapefile
from shapely.geometry import mapping, shape
from shapely.geometry.multipolygon import MultiPolygon
from shapely.geometry.polygon import orient


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shapefile", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/reference/districts.geojson"))
    args = parser.parse_args()
    features = []
    with shapefile.Reader(str(args.shapefile)) as source:
        for row in source.iterShapeRecords():
            geometry = shape(row.shape.__geo_interface__)
            if geometry.geom_type == "Polygon":
                geometry = orient(geometry, sign=1)
            elif geometry.geom_type == "MultiPolygon":
                geometry = MultiPolygon([orient(part, sign=1) for part in geometry.geoms])
            features.append(
                {
                    "type": "Feature",
                    "geometry": mapping(geometry),
                    "properties": row.record.as_dict(),
                }
            )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Converted {len(features)} district features into {args.output}")


if __name__ == "__main__":
    main()
