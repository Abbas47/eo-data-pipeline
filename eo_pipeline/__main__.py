import argparse
import rasterio
from .pipeline import demo, process


def main():
    p = argparse.ArgumentParser(description="Process Sentinel-2 L2A red/NIR/SCL rasters in bounded windows.")
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("demo", help="Run a deterministic SYNTHETIC georeferenced scene")
    d.add_argument("--output", default="demo-output")
    r = sub.add_parser("run")
    for name in ("red", "nir", "scl", "output"):
        r.add_argument(f"--{name}", required=True)
    r.add_argument("--crs", help="Target CRS, e.g. EPSG:32643; defaults to red-band CRS")
    r.add_argument("--resolution", type=float, help="Target pixel size in target CRS units")
    r.add_argument("--metadata", help="MTD_MSIL2A.xml or a STAC item (.json); gives the scale and offset of each band")
    r.add_argument("--scale", type=float, help="Only without --metadata, for example 0.0001")
    r.add_argument("--offset", type=float, help="Only without --metadata; reflectance units, added after scaling")
    r.add_argument("--tile-size", type=int, default=1024, help="Window and Zarr chunk size in pixels")
    r.add_argument("--cache-mb", type=int, default=128, help="Limit of the GDAL block cache")
    a = vars(p.parse_args())
    command = a.pop("command")
    try:
        demo(**a) if command == "demo" else process(**a)
    except (ValueError, FileExistsError, rasterio.errors.RasterioError) as error:
        p.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    main()
