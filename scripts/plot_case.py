"""Draw the Indore case figure from the scene preview, a pipeline run and compare_offsets.py."""
import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio


def draw(preview, ndvi, offsets):
    with rasterio.open(preview) as ds:
        colour = np.moveaxis(ds.read(), 0, -1)
    with rasterio.open(ndvi) as ds:
        image = ds.read(1, out_shape=(686, 686))
    cases = json.load(open(offsets))["cases"]
    fig, (a, b, c) = plt.subplots(1, 3, figsize=(7.1, 2.75), layout="constrained", width_ratios=[1, 1.17, 1.05])
    a.imshow(np.clip(colour*1.7, 0, 255).astype("uint8"))  # brightened
    a.set_title("Thin cirrus and dark bands")
    a.set_xlabel("Tile 43QEF, 110 km wide")
    b.set_facecolor("0.72")
    shown = b.imshow(image, cmap="YlGn", vmin=0, vmax=0.9, interpolation="nearest")
    b.set_title("Cirrus masked, dark bands left")
    b.set_xlabel("Grey: masked")
    bar = fig.colorbar(shown, ax=b, label="NDVI", extend="both", shrink=0.8, ticks=[0, .3, .6, .9])
    bar.outline.set_visible(False)
    for ax in (a, b):
        ax.set(xticks=[], yticks=[])
        ax.spines[:].set_visible(False)
    classes = ["vegetation", "bare", "water"]
    styles = (("correct", "Offset from metadata", "o", "#1B4F72", "#1B4F72"),
              ("offset_ignored", "Offset ignored", "D", "#D55E00", "#D55E00"),
              ("offset_applied_twice", "Offset applied twice", "s", "#6B6B6B", "white"))
    for key, label, marker, edge, face in styles:
        c.scatter([cases[key][k]["mean_ndvi"] for k in classes], range(3), marker=marker, s=34,
                  edgecolor=edge, facecolor=face, linewidth=1.2, label=label, zorder=3)
    c.set_yticks(range(3), ["Vegetation", "Not\nvegetated", "Water"])
    c.set(xlim=(-.12, 1), ylim=(2.4, -.4), xlabel="Mean NDVI", xticks=[0, .2, .4, .6, .8, 1])
    c.grid(axis="x", color="0.9", linewidth=.6)
    c.set_axisbelow(True)
    c.set_title("A wrong offset moves every class")
    c.legend(loc="upper center", bbox_to_anchor=(.42, -.24), frameon=False, handletextpad=.3, borderpad=0)
    return fig


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("preview", "ndvi", "offsets", "output"):
        p.add_argument(f"--{name}", required=True)
    args = p.parse_args()
    plt.rcParams.update({"font.size": 8, "axes.titlesize": 8.5, "axes.spines.top": False, "axes.spines.right": False,
                         "xtick.labelsize": 7, "ytick.labelsize": 7.5, "legend.fontsize": 7.5})
    draw(args.preview, args.ndvi, args.offsets).savefig(args.output, dpi=250)
