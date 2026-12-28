"""Read reflectance scale and offset for a Sentinel-2 L2A product. Never guess them.

reflectance = DN * scale + offset

Since processing baseline 04.00 (25 January 2022) ESA adds 1000 to the stored
numbers, so offset is -0.1. Some archives remove it again before they publish.
"""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

BANDS = {"red": "B04", "nir": "B08"}
BAND_ID = {"B04": "3", "B08": "7"}  # ESA numbering, used when the file has no band list


def _texts(root, name):
    return [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == name]


def _from_xml(path):
    root = ET.parse(path).getroot()
    quant = _texts(root, "BOA_QUANTIFICATION_VALUE")
    baseline = _texts(root, "PROCESSING_BASELINE")
    if not quant or not baseline:
        raise ValueError(f"{path} is not Sentinel-2 L2A product metadata (MTD_MSIL2A.xml)")
    scale = 1/float(quant[0].text)
    offsets = {e.get("band_id"): float(e.text) for e in _texts(root, "BOA_ADD_OFFSET")}
    ids = dict(BAND_ID)
    for e in _texts(root, "Spectral_Information"):
        name = e.get("physicalBand", "")
        ids[name if len(name) == 3 else name.replace("B", "B0")] = e.get("bandId")
    result = {}
    for key, band in BANDS.items():
        if ids[band] in offsets:
            offset = offsets[ids[band]]*scale
        elif float(baseline[0].text) < 4:
            offset = 0.0
        else:
            raise ValueError(f"Baseline {baseline[0].text} needs BOA_ADD_OFFSET for {band}, but {path} has none")
        result[key] = {"scale": scale, "offset": offset}
    product = _texts(root, "PRODUCT_URI")
    return result, {"product": product[0].text if product else None, "baseline": baseline[0].text,
                    "rule": "BOA_ADD_OFFSET in ESA product metadata"}


def _from_stac(path):
    item = json.loads(Path(path).read_text())
    if not isinstance(item, dict) or "assets" not in item:
        raise ValueError(f"{path} is not a STAC item")
    properties = item.get("properties", {})
    # Earth Search's older collection removes the offset but still declares -0.1.
    applied = properties.get("earthsearch:boa_offset_applied") is True
    result = {}
    for key in BANDS:
        asset = item["assets"].get(key, {})
        declared = (asset.get("raster:bands") or asset.get("bands") or [{}])[0]
        scale = declared.get("scale", declared.get("raster:scale"))
        offset = declared.get("offset", declared.get("raster:offset"))
        if scale is None or (offset is None and not applied):
            raise ValueError(f"{path} does not declare scale and offset for '{key}'")
        result[key] = {"scale": float(scale), "offset": 0.0 if applied else float(offset)}
    return result, {"product": properties.get("s2:product_uri") or item.get("id"),
                    "baseline": properties.get("s2:processing_baseline"),
                    "rule": "offset already removed by the archive (earthsearch:boa_offset_applied)"
                            if applied else "raster:bands in the STAC item"}


def read_calibration(path):
    """Return ({"red": {scale, offset}, "nir": {...}}, provenance) from XML or a STAC item."""
    path = Path(path)
    result, source = (_from_stac if path.suffix.lower() == ".json" else _from_xml)(path)
    return result, {"file": path.name, **source}
