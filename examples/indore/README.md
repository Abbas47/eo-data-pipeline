# Case study: one full Sentinel-2 tile over Indore and Ujjain

![True colour, masked NDVI and the effect of offset mistakes](figure.png)

**NDVI depends on an offset that is easy to get wrong.** Left: the scene (brightened). Middle: NDVI
from this pipeline; masked pixels are grey. Right: mean NDVI per land class, over all clear pixels
of that class, with the correct offset and with two common mistakes.

## Data

| | |
|---|---|
| Product | `S2C_MSIL2A_20261129T053201_N0513_R105_T43QEF_20261129T084005.SAFE` |
| Date, tile | 29 November 2026, 43QEF, 10,980 x 10,980 pixels at 10 m |
| Processing baseline | 05.13 |
| Source | [Earth Search](https://earth-search.aws.element84.com/v1), collections `sentinel-2-c1-l2a` and `sentinel-2-l2a` |

Contains modified Copernicus Sentinel data 2026. The bands are not copied into this repository.

## The offset problem

Since processing baseline 04.00, ESA adds 1000 to every stored value. Reflectance is
`(value - 1000) / 10000`. Earth Search publishes this scene twice:

| Collection | Stored values | Offset declared for each band | Right offset |
|---|---|---:|---:|
| `sentinel-2-c1-l2a` | as delivered by ESA | -0.1 | -0.1 |
| `sentinel-2-l2a` | 1000 already subtracted | -0.1 | 0 |

The second collection still declares -0.1. Only the property `earthsearch:boa_offset_applied: true`
shows that it must not be used. The pipeline reads that property. In this scene, all red and NIR
values above 1000 differ by exactly 1000 between the two forms.

| Offset handling | Clear pixels with a value | Mean NDVI | Vegetation | Not vegetated | Water |
|---|---:|---:|---:|---:|---:|
| **Read from metadata** | 104,082,434 | **0.519** | 0.717 | 0.372 | -0.021 |
| Older form, read from metadata | 104,085,401 | 0.519 | 0.717 | 0.372 | -0.029 |
| Ignored (the default in version 0.1) | 104,085,401 | 0.324 | 0.460 | 0.223 | 0.032 |
| Applied twice | 22,288,908 | 0.615 | 0.895 | 0.611 | 0.538 |

- Ignoring the offset lowers vegetation NDVI by 0.26 on average. The map still looks plausible.
- Applying it twice removes 79% of the clear pixels, because their reflectance becomes negative.
  The pipeline prints a warning when this happens.
- The older form stores 1 where the reflectance is zero or negative, so 2,967 pixels, nearly all
  water, get an NDVI that has no meaning. In the newer form the pipeline can see and mask them.

## Is the output right?

`scripts/check_scene.py` computes the same NDVI separately, without this package, from whole arrays
in 64-bit floats. Over 104,082,434 pixels, both the GeoTIFF and the Zarr store have the same mask
and differ by at most 0.00000015.

## Memory and time

One full tile on 2 CPU cores:

| | Peak memory of the process | Time | Writes files |
|---|---:|---:|---|
| **This pipeline, 3 runs** | **0.18 GB** | 21 to 23 s | COG, Zarr, report, preview |
| This pipeline, to latitude and longitude | 0.17 GB | 41 s | same |
| Whole arrays, 32-bit floats | 3.2 GB | 5 s | nothing |
| Whole arrays, 64-bit floats | 5.6 GB | 8 s | nothing |

The gain is memory, not speed. If the tile fits in memory and only the array is needed, loading it
whole is simpler and faster.

## Limits

- **Cirrus shadows stay in.** Dark bands run beside the cirrus streaks and look like their shadows.
  ESA's scene classification marks only 0.023% of the tile as cloud shadow, so NDVI there is not masked.
- **Thin haze may remain near the mask.** Median red reflectance of vegetation is 0.056 within 250 m of
  masked cirrus and 0.047 at 4 to 8 km. Land cover can explain part of this.
- The check proves the calculation, not the reflectance. There are no field measurements here.
- "Not vegetated" is ESA's class name. Its mean NDVI of 0.37 shows that it includes young or sparse crops.
- One scene, one date, one tile.

## Reproduce

About 1 GB of download. The first command needs only Python.

```bash
python3 scripts/download_scene.py --output data/indore
S=data/indore/sentinel-2-c1-l2a
python -m eo_pipeline run --red $S/red.tif --nir $S/nir.tif --scl $S/scl.tif \
  --metadata $S/product_metadata.xml --output run-output/indore
python scripts/check_scene.py --red $S/red.tif --nir $S/nir.tif --scl $S/scl.tif \
  --add-offset -1000 --result run-output/indore
python scripts/compare_offsets.py data/indore --output run-output/offsets.json
python scripts/plot_case.py --preview $S/preview.tif --ndvi run-output/indore/ndvi.tif \
  --offsets run-output/offsets.json --output run-output/figure.png
```

The check needs about 6 GB of memory; add `--dtype float32` for about 3 GB.
Results: [`report.json`](report.json), [`offsets.json`](offsets.json).
