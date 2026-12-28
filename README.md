# Windowed EO data pipeline

[![Tests](https://github.com/Abbas47/eo-data-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/Abbas47/eo-data-pipeline/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Turns Sentinel-2 L2A bands into cloud-masked NDVI as COG and Zarr. It processes a full tile in 0.18 GB
of memory and reads the reflectance offset from the product metadata.**

![Indore scene: true colour, masked NDVI and the effect of offset mistakes](examples/indore/figure.png)

## Result on a real scene

One full tile (120 million pixels) over Indore and Ujjain, India, 29 November 2026:

| | |
|---|---|
| Agreement with a separate whole-array calculation | same mask, NDVI within 0.00000015 |
| Peak memory | 0.18 GB, against 3.2 GB for whole arrays in 32-bit floats |
| Time, 2 CPU cores | 21 to 23 s, including COG and Zarr output |
| Vegetation NDVI if the offset is ignored | 0.46 instead of 0.72 |

The whole-array calculation takes only 5 s but writes no files: the gain here is memory, not speed.
Cirrus shadows are not masked in this scene. [Full case study, method and limits](examples/indore/README.md).

## Why the offset matters

Since January 2022, ESA stores Sentinel-2 L2A values with 1000 added. Some archives subtract it again,
and one of them still declares the offset afterwards. A wrong choice gives a map that looks normal and
is wrong. This pipeline reads the offset from ESA's `MTD_MSIL2A.xml` or a STAC item. If it cannot find
it, it stops.

```mermaid
flowchart LR
  A[L2A red / NIR / SCL] --> C[Windowed reads on one grid]
  M[Product metadata] --> E
  C --> D[Cloud and nodata mask]
  D --> E[Reflectance and NDVI]
  E --> F[COG + Zarr + report]
```

## Quick start

Python 3.11 or 3.12:

```bash
git clone https://github.com/Abbas47/eo-data-pipeline.git
cd eo-data-pipeline
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
```

Run it on your own scene. GeoTIFF and JPEG2000 bands work:

```bash
python -m eo_pipeline run \
  --red B04.tif --nir B08.tif --scl SCL.tif \
  --metadata MTD_MSIL2A.xml --output run-output/scene
```

- `--metadata` takes `MTD_MSIL2A.xml` or a STAC item (`.json`). Without it, give both `--scale` and `--offset`.
- `--crs EPSG:4326` and `--resolution` change the output grid. The extent follows the red band.
- `--tile-size` sets the window and Zarr chunk size, 1024 pixels by default.

No data at hand? `python -m eo_pipeline demo` runs on [generated bands](examples/synthetic/README.md).

## Design decisions

- **One grid.** Red and NIR use bilinear resampling, the classification uses nearest neighbour. A band
  already on the target grid is read directly, which is much faster than warping it.
- **Masks.** SCL classes 0, 1, 3, 8, 9, 10 and 11 are removed: no data, saturated, cloud shadow, cloud,
  cirrus and snow. This is a default, not the best mask for every scene.
- **Negative reflectance is masked and counted.** NDVI has no meaning there.
- **Warnings.** The run warns if the offset looks applied twice, or if the scale and offset stored in the
  GeoTIFF differ from those used.
- **Report.** `report.json` records the calibration and its source, pixel counts, NDVI statistics, time and
  peak memory of the whole process (Linux only).
- **Outputs are never overwritten.** A failed run can leave partial files; use a new directory.

## Limits

- Input must already be L2A surface reflectance. There is no atmospheric correction or orthorectification.
- The mask is only as good as ESA's scene classification.
- The pipeline cannot tell whether bands and metadata belong to the same scene, only whether their
  scale and offset disagree.
- Checked on one real scene. No field measurements.
- NDVI is the only index.

See [development and provenance](DEVELOPMENT.md). Code: MIT. Sentinel-2 data: contains modified
Copernicus Sentinel data 2026.
