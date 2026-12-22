# Windowed EO data pipeline

[![Tests](https://github.com/Abbas47/eo-data-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/Abbas47/eo-data-pipeline/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**A working Python pipeline for existing Sentinel-2 L2A bands: quality masking, grid alignment, NDVI, COG and Zarr export.** The included example is synthetic. No real-scene accuracy or onboard deployment is claimed.

![Synthetic NDVI demonstration](examples/synthetic/preview.png)

## Why this project

Satellite imagery workflows must preserve georeferencing and quality information without loading complete scenes into memory. This implementation reads bounded windows through GDAL virtual warped rasters, aligns continuous bands with bilinear resampling and categorical SCL with nearest-neighbour resampling, and exports interoperable products.

```mermaid
flowchart LR
  A[Existing L2A red / NIR / SCL] --> B[Warp to common grid]
  B --> C[Windowed reads]
  C --> D[SCL + nodata mask]
  D --> E[Reflectance scaling and NDVI]
  E --> F[COG + Zarr + QA report]
```

## Run in five minutes

Python 3.11 or 3.12 recommended. From this project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m eo_pipeline demo --output demo-output
python -m pytest -q
```

The demo creates deterministic red, NIR and classification rasters in UTM coordinates, including an artificial cloud and a nodata strip. These coordinates do not represent observed imagery. Inspect `report.json`, `preview.png`, `ndvi.tif` and `ndvi.zarr`.

## Use real data

Supply matching Sentinel-2 L2A B04 (red), B08 (NIR) and SCL files from the same acquisition. Rasterio/GDAL-supported GeoTIFF or JPEG2000 inputs are accepted. Obtain products from the [Copernicus Data Space](https://dataspace.copernicus.eu/); retain acquisition IDs, processing baseline and licensing in your case-study notes.

```bash
python -m eo_pipeline run \
  --red data/B04.tif --nir data/B08.tif --scl data/SCL.tif \
  --crs EPSG:32643 --resolution 10 \
  --scale 0.0001 --offset 0 --output run-output
```

**Check the product's quantification factor and radiometric offset.** `--offset` is in reflectance units, applied AFTER scaling. Some delivered products have already applied/harmonised offsets. The defaults are not a substitute for reading metadata. `--resolution` uses target CRS units; use a projected metre CRS for metre resolutions. The output extent follows the red band; missing coverage in other bands is masked.

Excluded SCL classes: 0, 1, 3, 8, 9, 10, 11. This is a documented default, not a universal optimal cloud mask. NDVI is not clipped to hide out-of-range reflectance effects. Pixels with near-zero denominator are masked.

## Engineering decisions

- Window size is configurable; 256 pixels is the default. Final preview reads at most 600×600 pixels.
- COG uses tiled DEFLATE compression and average overviews. Tests verify the GDAL COG layout tag.
- Zarr v2 stores dimension coordinates and a spatial-reference variable. Tests reopen it with xarray and compare every NDVI value against the GeoTIFF.
- QA records valid fraction, NDVI summary statistics, transforms through output georeferencing, runtime and Python allocation peak. Python memory is **not** total GDAL/process memory.
- Existing successful outputs are not silently replaced. A failed run can leave partial files; use a new directory after correcting inputs.

## Evidence and limitations

The committed `examples/synthetic/report.json` records an actual execution on generated data. It validates pipeline operation, not real-scene scientific quality. This code does **not** perform raw sensor calibration, atmospheric correction or orthorectification; those operations precede its L2A inputs. Tests cover cloud masking, nodata, zero denominators, offsets, coordinate reference and output round-trips.

Before presenting a real case study: process one public acquisition, visually compare the mask to the source bands, verify metadata/offsets, record the exact product identifier, and explain remaining cloud or shadow errors.

Docker configuration and GitHub Actions are included. See [development and provenance](DEVELOPMENT.md). Code: MIT; external imagery retains its source licence.

## Verification

3 automated tests passed locally on CPython 3.12 using the installable package.
The workflow above runs tests and the synthetic demo on Python 3.11 and 3.12.
Check the badge or Actions tab for the current remote result. All committed example
outputs use synthetic inputs; their scope and limitations are documented above.
