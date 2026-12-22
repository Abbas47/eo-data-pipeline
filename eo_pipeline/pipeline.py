"""No raw-to-L2 claims: inputs are ALREADY atmospherically corrected L2A bands."""
from contextlib import ExitStack
from pathlib import Path
import json
import time
import tracemalloc
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.shutil import copy as rio_copy
from rasterio.vrt import WarpedVRT
from rasterio.warp import calculate_default_transform
from rasterio.windows import Window
import xarray as xr
import zarr

BAD_SCL = (0, 1, 3, 8, 9, 10, 11)


def ndvi(red, nir, scl, valid, scale=0.0001, offset=0):
    r = red.astype("float32") * scale + offset
    n = nir.astype("float32") * scale + offset
    denom = n + r
    keep = valid & ~np.isin(scl, BAD_SCL) & np.isfinite(denom) & (np.abs(denom) > 1e-8)
    result = np.full(r.shape, np.nan, dtype="float32")
    np.divide(n - r, denom, out=result, where=keep)
    return result, keep


def process(red, nir, scl, output, crs=None, resolution=None, scale=0.0001,
            offset=0, tile_size=256, synthetic=False):
    if not 16 <= tile_size <= 2048:
        raise ValueError("tile_size must be between 16 and 2048")
    if resolution is not None and resolution <= 0:
        raise ValueError("resolution must be positive")
    if not np.isfinite(scale) or scale <= 0 or not np.isfinite(offset):
        raise ValueError("scale must be positive and offset finite")
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "report.json").exists() or (out / "ndvi.zarr").exists():
        raise FileExistsError("Choose a fresh output directory; results are never silently replaced")
    started = time.perf_counter()
    tracemalloc.start()
    valid_count = 0
    total = 0.0
    minimum, maximum = np.inf, -np.inf
    with ExitStack() as stack:
        src = [stack.enter_context(rasterio.open(p)) for p in (red, nir, scl)]
        if any(s.crs is None for s in src):
            raise ValueError("Every input needs a CRS")
        target_crs = rasterio.crs.CRS.from_user_input(crs or src[0].crs)
        transform, width, height = calculate_default_transform(
            src[0].crs, target_crs, src[0].width, src[0].height, *src[0].bounds,
            resolution=resolution)
        vrt = [stack.enter_context(WarpedVRT(s, crs=target_crs, transform=transform,
                width=width, height=height, resampling=Resampling.nearest if i == 2 else Resampling.bilinear,
                nodata=0)) for i, s in enumerate(src)]
        profile = dict(driver="GTiff", width=width, height=height, count=1, dtype="float32",
                       crs=target_crs, transform=transform, nodata=np.nan, tiled=True,
                       blockxsize=256, blockysize=256, compress="deflate")
        dst = stack.enter_context(rasterio.open(out / "ndvi-working.tif", "w", **profile))
        # Zarr v2 metadata keeps xarray interoperability explicit.
        group = zarr.open_group(str(out / "ndvi.zarr"), mode="w")
        za = group.create_dataset("ndvi", shape=(height, width), chunks=(tile_size, tile_size),
                                dtype="float32", fill_value=np.nan)
        za.attrs.update({"_ARRAY_DIMENSIONS": ["y", "x"], "grid_mapping": "spatial_ref"})
        for name, values in (("x", transform.c + (np.arange(width) + .5) * transform.a),
                             ("y", transform.f + (np.arange(height) + .5) * transform.e)):
            coord = group.create_dataset(name, data=values, fill_value=None)
            coord.attrs["_ARRAY_DIMENSIONS"] = [name]
        ref = group.create_dataset("spatial_ref", shape=(), dtype="int32", fill_value=None)
        ref[...] = 0
        ref.attrs.update({"_ARRAY_DIMENSIONS": [], "spatial_ref": target_crs.to_wkt(),
                          "GeoTransform": " ".join(map(str, transform.to_gdal()))})
        group.attrs.update({"source_level": "Sentinel-2 L2A", "synthetic": synthetic,
                            "crs": target_crs.to_string(), "scl_excluded": list(BAD_SCL)})
        for y in range(0, height, tile_size):
            for x in range(0, width, tile_size):
                window = Window(x, y, min(tile_size, width-x), min(tile_size, height-y))
                arrays = [v.read(1, window=window, masked=True) for v in vrt]
                valid = ~np.logical_or.reduce([np.ma.getmaskarray(a) for a in arrays])
                result, keep = ndvi(*(a.filled(0) for a in arrays), valid, scale, offset)
                dst.write(result, 1, window=window)
                za[y:y+int(window.height), x:x+int(window.width)] = result
                count = int(keep.sum())
                valid_count += count
                if count:
                    total += float(np.nansum(result, dtype="float64"))
                    minimum = min(minimum, float(np.nanmin(result)))
                    maximum = max(maximum, float(np.nanmax(result)))
        source_info = [{"path": str(p), "crs": s.crs.to_string(), "shape": [s.height, s.width],
                        "nodata": str(s.nodata)} for p, s in zip((red, nir, scl), src)]
    rio_copy(out / "ndvi-working.tif", out / "ndvi.tif", driver="COG", compress="DEFLATE",
             blocksize=256, overview_resampling="average")
    (out / "ndvi-working.tif").unlink()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    report = {"synthetic": synthetic, "input_level": "L2A surface reflectance",
              "operations": ["warp to red-band extent", "SCL masking", "NDVI", "COG and Zarr export"],
              "inputs": source_info, "shape": [height, width], "crs": target_crs.to_string(),
              "valid_pixels": valid_count, "total_pixels": width*height,
              "valid_fraction": valid_count/(width*height), "scale": scale, "offset": offset,
              "mean_ndvi": total/valid_count if valid_count else None,
              "min_ndvi": minimum if valid_count else None, "max_ndvi": maximum if valid_count else None,
              "wall_seconds": time.perf_counter()-started, "peak_python_allocated_bytes": peak,
              "memory_note": "tracemalloc measures Python allocations, not total process/GDAL RSS",
              "limitations": ["Not atmospheric correction, orthorectification, or raw sensor calibration",
                              "SCL is not ground truth; no independent scene validation supplied"]}
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    preview(out)
    return report


def preview(out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with rasterio.open(out / "ndvi.tif") as ds:
        image = ds.read(1, out_shape=(min(ds.height, 600), min(ds.width, 600)))
    fig, ax = plt.subplots(figsize=(7, 5))
    im = ax.imshow(image, cmap="RdYlGn", vmin=-1, vmax=1)
    ax.set_title("NDVI — synthetic demonstration" if json.loads((out/"report.json").read_text())["synthetic"] else "NDVI — input scene")
    ax.set_axis_off()
    fig.colorbar(im, ax=ax, label="NDVI")
    fig.tight_layout()
    fig.savefig(out / "preview.png", dpi=140)
    plt.close(fig)


def demo(output="demo-output"):
    out = Path(output)
    if (out / "report.json").exists():
        raise FileExistsError("Choose a fresh output directory")
    inputs = out / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    y, x = np.mgrid[:192, :256]
    red = (1700 + 700*np.sin(x/25)).astype("uint16")
    nir = (4200 + 1600*np.cos(y/38)).astype("uint16")
    scl = np.full(red.shape, 4, dtype="uint8")
    scl[(x-100)**2 + (y-90)**2 < 25**2] = 9
    red[:5] = 0
    nir[:5] = 0
    for name, a in (("red", red), ("nir", nir), ("scl", scl)):
        with rasterio.open(inputs / f"{name}.tif", "w", driver="GTiff", height=192, width=256,
                count=1, dtype=a.dtype, crs="EPSG:32643", nodata=0,
                transform=rasterio.transform.from_origin(500000, 2500000, 10, 10)) as ds:
            ds.write(a, 1)
    return process(*(inputs / f"{n}.tif" for n in ("red", "nir", "scl")), out, synthetic=True)
