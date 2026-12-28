"""Check a pipeline result against a separate whole-array calculation.

This does not use the package. It loads each band completely with rasterio, so it also
shows what the simple approach costs. Bands must be on the native 10 m grid.
Give the raw integer offset, such as -1000, yourself.
"""
import argparse
import json
import resource
import sys
import time

import numpy as np
import rasterio
import zarr

p = argparse.ArgumentParser(description=__doc__)
for name in ("red", "nir", "scl"):
    p.add_argument(f"--{name}", required=True)
p.add_argument("--add-offset", type=float, required=True)
p.add_argument("--dtype", choices=["float64", "float32"], default="float64")
p.add_argument("--result", help="Output directory of eo_pipeline to compare with")
a = p.parse_args()

start = time.perf_counter()
red, nir, scl = (rasterio.open(x).read(1) for x in (a.red, a.nir, a.scl))
scl = scl.repeat(2, axis=0).repeat(2, axis=1)
r, n = (x.astype(a.dtype) + np.array(a.add_offset, a.dtype) for x in (red, nir))
use = (red > 0) & (nir > 0) & np.isin(scl, [2, 4, 5, 6, 7]) & (r >= 0) & (n >= 0) & (r+n > 0)
expected = np.where(use, (n-r)/np.where(use, n+r, np.array(1, a.dtype)), np.array(np.nan, a.dtype))
out = {"seconds": round(time.perf_counter()-start, 1), "pixels_used": int(use.sum()),
       "mean_ndvi": float(np.nanmean(expected))}
if sys.platform.startswith("linux"):
    out["peak_process_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
if a.result:
    del red, nir, scl, r, n
    for name, got in (("cog", rasterio.open(f"{a.result}/ndvi.tif").read(1)),
                      ("zarr", zarr.open(f"{a.result}/ndvi.zarr", mode="r")["ndvi"][:])):
        out[name] = {"mask_differences": int((np.isfinite(got) != use).sum()),
                     "largest_ndvi_difference": float(np.nanmax(np.abs(got-expected)))}
        del got
print(json.dumps(out, indent=2))
