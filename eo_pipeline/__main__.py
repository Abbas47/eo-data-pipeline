import argparse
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
    r.add_argument("--scale", type=float, default=0.0001)
    r.add_argument("--offset", type=float, default=0, help="Reflectance offset AFTER scaling. Check product metadata.")
    r.add_argument("--tile-size", type=int, default=256)
    a = vars(p.parse_args())
    command = a.pop("command")
    if command == "demo":
        demo(**a)
    else:
        process(**a)


if __name__ == "__main__":
    main()
