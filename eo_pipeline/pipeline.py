"""No raw-to-L2 claims: inputs are ALREADY atmospherically corrected L2A bands."""
from contextlib import ExitStack
from pathlib import Path
import json
import sys
import threading
import time
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.shutil import copy as rio_copy
from rasterio.vrt import WarpedVRT
from rasterio.warp import calculate_default_transform
from rasterio.windows import Window
import zarr

from .metadata import read_calibration

BAD_SCL = (0, 1, 3, 8, 9, 10, 11)


def ndvi(red, nir, scl, valid, scale=(0.0001, 0.0001), offset=(0, 0)):
    """NDVI for (red, NIR) scale and offset. Returns NDVI, kept pixels, negative-reflectance pixels.

    A reflectance below zero is an artefact of atmospheric correction over dark
    surfaces. NDVI has no meaning there and can leave -1 to 1, so it is masked.
    """
    # Shift the stored numbers first: 1000 then gives exactly 0, not a tiny negative.
    r, n = ((dn.astype("float32") + np.float32(round(o/s, 6))) * np.float32(s)
            for dn, s, o in zip((red, nir), scale, offset))
    clear = valid & ~np.isin(scl, BAD_SCL)
    negative = clear & ((r < 0) | (n < 0))
    denom = n + r
    keep = clear & ~negative & np.isfinite(denom) & (denom > 1e-6)
    result = np.full(r.shape, np.nan, dtype="float32")
    np.divide(n - r, denom, out=result, where=keep)
    return result, keep, negative


class PeakMemory:
    """Highest resident memory of the whole process (GDAL included) while it is active."""

    def __enter__(self):
        self.start = self.peak = self.read()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        if self.start is not None:
            self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        if self.start is not None:
            self.thread.join()
            self.peak = max(self.peak, self.read())

    def watch(self):
        while not self.stop.wait(0.02):
            self.peak = max(self.peak, self.read())

    @staticmethod
    def read():
        if not sys.platform.startswith("linux"):
            return None
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS"):
                return int(line.split()[1])*1024


def calibration(metadata, scale, offset):
    if metadata is not None:
        if scale is not None or offset is not None:
            raise ValueError("Give either metadata, or scale and offset, not both")
        bands, source = read_calibration(metadata)
    elif scale is None or offset is None:
        raise ValueError("The reflectance offset is unknown. Pass --metadata (MTD_MSIL2A.xml or a STAC "
                         "item), or give both --scale and --offset")
    else:
        bands = {k: {"scale": float(scale), "offset": float(offset)} for k in ("red", "nir")}
        source = {"rule": "given by the user"}
    scales, offsets = zip(*((bands[k]["scale"], bands[k]["offset"]) for k in ("red", "nir")))
    if not np.isfinite(scales + offsets).all() or min(scales) <= 0:
        raise ValueError("scale must be positive and offset finite")
    return scales, offsets, {**source, **bands}


def process(red, nir, scl, output, crs=None, resolution=None, scale=None, offset=None,
            metadata=None, tile_size=1024, cache_mb=128, synthetic=False):
    if not 16 <= tile_size <= 2048:
        raise ValueError("tile_size must be between 16 and 2048")
    if resolution is not None and resolution <= 0:
        raise ValueError("resolution must be positive")
    if cache_mb < 1:
        raise ValueError("cache_mb must be positive")
    with rasterio.Env(GDAL_CACHEMAX=cache_mb), PeakMemory() as memory:
        report = _process(red, nir, scl, output, crs, resolution, calibration(metadata, scale, offset),
                          tile_size, synthetic)
    report["memory"] = {"peak_process_bytes": memory.peak, "before_start_bytes": memory.start,
                        "gdal_cache_limit_mb": cache_mb,
                        "note": "Resident memory of the whole process, GDAL included. Linux only."}
    out = Path(output)
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    preview(out)
    return report


def _process(red, nir, scl, output, crs, resolution, calibrated, tile_size, synthetic):
    scale, offset, calibration_info = calibrated
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "report.json").exists() or (out / "ndvi.zarr").exists():
        raise FileExistsError("Choose a fresh output directory; results are never silently replaced")
    started = time.perf_counter()
    valid_count = clear_count = negative_count = 0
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
        # A band already on the target grid is read directly: warping it changes
        # nothing and is many times slower for small windows.
        views = [s if (s.crs, s.transform, s.width, s.height) == (target_crs, transform, width, height)
                 else stack.enter_context(WarpedVRT(
                     s, crs=target_crs, transform=transform, width=width, height=height,
                     resampling=Resampling.nearest if i == 2 else Resampling.bilinear,
                     src_nodata=0, nodata=0)) for i, s in enumerate(src)]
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
                arrays = [v.read(1, window=window) for v in views]
                valid = np.logical_and.reduce([a != 0 for a in arrays])
                result, keep, negative = ndvi(*arrays, valid, scale, offset)
                dst.write(result, 1, window=window)
                za[y:y+int(window.height), x:x+int(window.width)] = result
                count = int(keep.sum())
                valid_count += count
                negative_count += int(negative.sum())
                clear_count += int((valid & ~np.isin(arrays[2], BAD_SCL)).sum())
                if count:
                    total += float(np.nansum(result, dtype="float64"))
                    minimum = min(minimum, float(np.nanmin(result)))
                    maximum = max(maximum, float(np.nanmax(result)))
        source_info = [{"path": str(p), "crs": s.crs.to_string(), "shape": [s.height, s.width],
                        "nodata": str(s.nodata)} for p, s in zip((red, nir, scl), src)]
        # Some archives also store scale and offset inside the GeoTIFF.
        disagree = [name for name, s, used in zip(("red", "nir"), src, zip(scale, offset))
                    if (s.scales[0], s.offsets[0]) != (1, 0)
                    and not np.allclose((s.scales[0], s.offsets[0]), used, atol=1e-9)]
    zarr.consolidate_metadata(str(out / "ndvi.zarr"))
    rio_copy(out / "ndvi-working.tif", out / "ndvi.tif", driver="COG", compress="DEFLATE",
             blocksize=256, overview_resampling="average", predictor="YES", num_threads="ALL_CPUS")
    (out / "ndvi-working.tif").unlink()
    warnings = []
    if disagree:
        warnings.append(f"The scale and offset stored in the {' and '.join(disagree)} file differ from those used.")
    if clear_count and negative_count/clear_count > 0.02:
        warnings.append("More than 2% of clear pixels have negative reflectance. The offset has probably "
                        "been applied twice; check whether your archive already removed it.")
    for warning in warnings:
        print("WARNING:", warning, file=sys.stderr)
    report = {"synthetic": synthetic, "input_level": "L2A surface reflectance",
              "operations": ["warp to red-band extent", "SCL masking", "NDVI", "COG and Zarr export"],
              "inputs": source_info, "shape": [height, width], "crs": target_crs.to_string(),
              "valid_pixels": valid_count, "total_pixels": width*height,
              "valid_fraction": valid_count/(width*height),
              "masked_negative_reflectance": negative_count, "warnings": warnings,
              "calibration": calibration_info,
              "mean_ndvi": total/valid_count if valid_count else None,
              "min_ndvi": minimum if valid_count else None, "max_ndvi": maximum if valid_count else None,
              "wall_seconds": time.perf_counter()-started,
              "limitations": ["Not atmospheric correction, orthorectification, or raw sensor calibration",
                              "SCL is an automatic classification, not ground truth"]}
    return report


def preview(out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with rasterio.open(out / "ndvi.tif") as ds:
        shrink = min(1, 600/max(ds.height, ds.width))
        image = ds.read(1, out_shape=(max(1, round(ds.height*shrink)), max(1, round(ds.width*shrink))))
    fig, ax = plt.subplots(figsize=(7, 5))
    im = ax.imshow(image, cmap="RdYlGn", vmin=-1, vmax=1)
    ax.set_title("NDVI, synthetic demonstration" if json.loads((out/"report.json").read_text())["synthetic"] else "NDVI")
    ax.set(xticks=[], yticks=[], facecolor="0.75", xlabel="Grey: masked or no data")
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
    return process(*(inputs / f"{n}.tif" for n in ("red", "nir", "scl")), out,
                   scale=0.0001, offset=0, synthetic=True)
