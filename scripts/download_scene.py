"""Download the files for one Sentinel-2 scene from Earth Search, and verify them.

Needs only Python 3.8 or later. Interrupted downloads continue when it is run again.

  python3 scripts/download_scene.py --output data/indore

The default is one scene over Indore and Ujjain, India (tile 43QEF, 29 November 2026),
in both forms that Earth Search publishes; about 1 GB.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

API = "https://earth-search.aws.element84.com/v1/collections/{}/items/{}"
ITEMS = ["sentinel-2-c1-l2a/S2C_T43QEF_20261129T053940_L2A", "sentinel-2-l2a/S2C_43QEF_20261129_0_L2A"]
ASSETS = ["red", "nir", "scl", "preview", "product_metadata"]


def fetch(url, path, size=None):
    part = path.with_name(path.name+".part")
    done = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={done}-"} if done else {})
    with urllib.request.urlopen(request, timeout=60) as reply:
        if done and reply.status != 206:  # the server sent the whole file again
            done = 0
        with open(part, "ab" if done else "wb") as out:
            while True:
                block = reply.read(1 << 20)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if size:
                    print(f"\r  {path.name:24}{done/1e6:7.0f} of {size/1e6:.0f} MB", end="", flush=True)
    os.replace(part, path)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--items", nargs="+", default=ITEMS, metavar="COLLECTION/ID")
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(a.output).free < 2e9:
        sys.exit("Less than 2 GB of free disk space. Free some space first.")
    for name in a.items:
        collection, item_id = name.split("/")
        folder = a.output / collection
        folder.mkdir(exist_ok=True)
        with urllib.request.urlopen(API.format(collection, item_id), timeout=60) as reply:
            item = json.load(reply)
        (folder / "item.json").write_text(json.dumps(item, indent=2))
        print(name)
        for key in ASSETS:
            asset = item["assets"].get(key)
            if not asset or not asset["href"].startswith("https://"):
                continue
            path = folder / (key+Path(asset["href"]).suffix)
            # "1220" marks a SHA-256 in the multihash format used by STAC.
            expected = asset.get("file:checksum", "")
            expected = expected[4:] if expected.startswith("1220") else None
            if not (path.exists() and (expected is None or sha256(path) == expected)):
                fetch(asset["href"], path, asset.get("file:size"))
                if expected and sha256(path) != expected:
                    path.unlink()
                    sys.exit(f"\n{path.name} is damaged and was removed. Run the same command again.")
            print(f"\r  {path.name:24}{path.stat().st_size/1e6:7.1f} MB  {'checksum verified' if expected else 'no checksum published'}   ")
    print("Finished:", a.output.resolve())


if __name__ == "__main__":
    main()
