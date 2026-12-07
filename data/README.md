# Historical weather and district boundaries

## District GeoJSON

The pilot uses the WGS84 DataMeet Census 2011 district layer. Its fields are `ST_NM` and `DISTRICT`. Attribute the DataMeet Community Maps Project, and include the license when redistributing this layer. [DataMeet district files and attribution](https://github.com/datameet/maps/tree/b3fbbde595310b397a55d718e0958ce249a4fa1f/Districts) · [CC BY 2.5 India](https://creativecommons.org/licenses/by/2.5/in/)

From the repository root, fetch the reference edition and convert it with the project's Python environment:

```powershell
git clone --filter=blob:none --no-checkout https://github.com/datameet/maps.git data/raw/datameet-maps
git -C data/raw/datameet-maps sparse-checkout set Districts
git -C data/raw/datameet-maps checkout --detach b3fbbde595310b397a55d718e0958ce249a4fa1f
.\.venv\Scripts\python.exe scripts/prepare_boundaries.py data/raw/datameet-maps/Districts/Census_2011/2011_Dist.shp
```

For a different boundary edition, place a WGS84 GeoJSON FeatureCollection at `data/reference/districts.geojson` or change the file path and property names in `configs/data.yaml`. Record the edition and license in your report. The historical edition predates districts such as Vijayanagara and state changes such as the creation of Telangana. Configuration aliases normalize names but keep the original polygons. Use a newer open edition for current districts and states.

## IMD files

The default study uses 2000–2025. The IMD Pune catalogue text still lists 2024, and its annual download endpoint served a complete 2025 binary file that the adapter could open. Use `--end-year` to change the cutoff. Cite the dataset and its requested Pai et al. reference when using the data in a report. The project keeps IMD files local. [IMD Pune rainfall binary catalogue](https://www.imdpune.gov.in/cmpg/Griddata/Rainfall_25_Bin.html) · [IMD Pune NetCDF catalogue](https://www.imdpune.gov.in/cmpg/Griddata/Rainfall_25_NetCDF.html)

Run `python -m monsoon data --download` with the project's Python to fetch missing years through imdlib. It reuses local files. Rainfall is mandatory, while the pipeline logs missing temperature data and proceeds with the available variables. Add `--rain-only` to skip temperature. If a year fails, download it from the IMD gridded data archive and place it in the appropriate folder. Rerun with `--download` to retrieve other missing years or omit the flag to run offline. [IMD Pune archive](https://www.imdpune.gov.in/lrfindex.php) · [imdlib usage](https://imdlib.readthedocs.io/en/stable/Usage.html)

| Variable | Manual binary destination | Manual NetCDF destination |
| --- | --- | --- |
| Rainfall | `data/raw/rain/<year>.grd` | `data/raw/rain/<year>.nc` |
| Maximum temperature | `data/raw/tmax/<year>.GRD` | `data/raw/tmax/<year>.nc` |
| Minimum temperature | `data/raw/tmin/<year>.GRD` | `data/raw/tmin/<year>.nc` |

Binary filenames are case-sensitive on Linux. NetCDF needs a daily calendar for the full year, one-dimensional latitude and longitude coordinates, and rainfall in mm per day or temperature in degrees Celsius. Configure variable and coordinate aliases in `configs/data.yaml` as needed. If multiple files exist for a variable and year, the loader prefers NetCDF.

The raw cache, locally supplied reference data, run products and generated quality reports are excluded by Git. Use the manifest's SHA-256 hashes to verify the inputs when reproducing a run.
