"""Generate simplified, attributed district layers for the offline dashboard map."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from shapely.geometry import mapping

from monsoon.config import load_config
from monsoon.data.aggregation import load_catalog
from monsoon.prediction.data import region_key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/data.yaml"))
    parser.add_argument("--output", type=Path, default=Path("frontend/public/maps"))
    parser.add_argument("--states", nargs="+", default=["all"])
    args = parser.parse_args()
    config = load_config(args.config, Path.cwd())
    catalog = load_catalog(config.paths.boundaries, config.paths.district_names, config.boundaries)
    features = defaultdict(list)
    for district in catalog.select(args.states):
        # Approximate boundaries for display. Preserve geometry used in the data pipeline.
        geometry = district.geometry.simplify(0.025, preserve_topology=True)
        features[region_key(district.state)].append(
            {
                "type": "Feature",
                "properties": {"id": district.id, "name": district.name},
                "geometry": mapping(geometry),
            }
        )
    args.output.mkdir(parents=True, exist_ok=True)
    for state, districts in features.items():
        payload = {"type": "FeatureCollection", "features": districts}
        (args.output / f"{state}.geojson").write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    district_count = sum(map(len, features.values()))
    print(f"Wrote {district_count} district boundaries across {len(features)} states")


if __name__ == "__main__":
    main()
