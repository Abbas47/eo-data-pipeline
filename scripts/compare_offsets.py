"""Compare both Earth Search forms of one scene, and measure the cost of offset mistakes.

python3 scripts/compare_offsets.py data/indore --output summary.json
"""
import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

SCL = {2: "dark", 4: "vegetation", 5: "bare", 6: "water", 7: "unclassified"}
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("folder", type=Path)
p.add_argument("--output", type=Path, required=True)
a = p.parse_args()
new, old = a.folder/"sentinel-2-c1-l2a", a.folder/"sentinel-2-l2a"


def index(r, n):
    good = (r >= 0) & (n >= 0) & (r+n > 0)
    return np.where(good, (n-r)/np.where(good, n+r, 1), np.nan)


files = [rasterio.open(f) for f in (new/"red.tif", new/"nir.tif", new/"scl.tif", old/"red.tif", old/"nir.tif", old/"scl.tif")]
size = files[0].width
cases = ("correct", "older_form", "offset_ignored", "offset_applied_twice")
total = {c: {k: np.zeros(4) for k in SCL} for c in cases}  # valid, sum, abs error, compared
scl_count = np.zeros(12, int)
dn = {"pixels": 0, "exactly_1000_apart": 0, "new_below_1000": 0, "older_zero_where_new_below_or_at_1000": 0}
form = {"scl_differs": 0, "mask_differs": 0, "largest_ndvi_difference": 0.0}
for y in range(0, size, 1000):
    h = min(1000, size-y)
    def band(f, step=1):
        return f.read(1, window=Window(0, y//step, size//step, h//step))
    r, n = band(files[0]).astype(float), band(files[1]).astype(float)
    ro, no = band(files[3]).astype(float), band(files[4]).astype(float)
    s, so = (band(files[i], 2) for i in (2, 5))
    scl_count += np.bincount(s.ravel(), minlength=12)
    form["scl_differs"] += int((s != so).sum())
    s = s.repeat(2, 0).repeat(2, 1)
    for x, xo in ((r, ro), (n, no)):
        seen = x > 0
        dn["pixels"] += int(seen.sum())
        dn["exactly_1000_apart"] += int((seen & (x-xo == 1000)).sum())
        dn["new_below_1000"] += int((seen & (x < 1000)).sum())
        dn["older_zero_where_new_below_or_at_1000"] += int((seen & (x <= 1000) & (xo == 0)).sum())
    seen, seen_old = (r > 0) & (n > 0), (ro > 0) & (no > 0)
    values = {"correct": np.where(seen, index(r-1000, n-1000), np.nan),
              "older_form": np.where(seen_old, index(ro, no), np.nan),
              "offset_ignored": np.where(seen, index(r, n), np.nan),
              "offset_applied_twice": np.where(seen_old, index(ro-1000, no-1000), np.nan)}
    truth = values["correct"]
    clear = np.isin(s, list(SCL))
    form["mask_differs"] += int((clear & (np.isfinite(truth) != np.isfinite(values["older_form"]))).sum())
    both = clear & np.isfinite(truth) & np.isfinite(values["older_form"])
    form["largest_ndvi_difference"] = max(form["largest_ndvi_difference"], float(np.abs(truth-values["older_form"])[both].max()))
    for c, v in values.items():
        for k in SCL:
            here = (s == k) & np.isfinite(v)
            pair = here & np.isfinite(truth)
            total[c][k] += here.sum(), v[here].sum(), np.abs(v-truth)[pair].sum(), pair.sum()


def summary(t):
    return {"valid_pixels": int(t[0]), "mean_ndvi": round(t[1]/t[0], 4) if t[0] else None,
            "mean_absolute_error": round(t[2]/t[3], 4) if t[3] else None}


result = {"stored_numbers": dn, "two_forms": form, "scl_percent": {str(i): round(100*c/scl_count.sum(), 3) for i, c in enumerate(scl_count)},
          "cases": {c: {"all": summary(sum(t.values())), **{SCL[k]: summary(v) for k, v in t.items()}} for c, t in total.items()}}
a.output.write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=1))
