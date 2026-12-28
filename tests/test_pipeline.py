import json
import numpy as np
import pytest
import rasterio
import xarray as xr
from eo_pipeline.metadata import read_calibration
from eo_pipeline.pipeline import ndvi, demo, process


def test_ndvi_quality_zero_and_offset():
    r = np.array([[1., 1., 0., 1.]])
    n = np.array([[3., 3., 0., 3.]])
    q = np.array([[4, 9, 4, 4]])
    result, keep, _ = ndvi(r, n, q, np.array([[True, True, True, False]]), scale=(1, 1))
    np.testing.assert_allclose(result[0, 0], .5)
    assert keep.sum() == 1
    assert np.isnan(result[0, 1:]).all()
    shifted, _, _ = ndvi(r, n, q, np.ones_like(q, dtype=bool), scale=(1, 1), offset=(1, 1))
    np.testing.assert_allclose(shifted[0, 0], 1/3)


def test_negative_reflectance_is_masked_not_reported_as_ndvi():
    red, nir = np.array([[900, 1300]]), np.array([[1300, 2700]])
    result, keep, negative = ndvi(red, nir, np.full((1, 2), 4), np.ones((1, 2), bool), offset=(-.1, -.1))
    assert keep.tolist() == [[False, True]] and negative.tolist() == [[True, False]]
    np.testing.assert_allclose(result[0, 1], (.17-.03)/(.17+.03), rtol=1e-5)
    # A stored value of exactly 1000 is zero reflectance, which is not negative.
    zero, keep, _ = ndvi(np.array([[1000]]), np.array([[2000]]), np.array([[4]]),
                         np.array([[True]]), offset=(-.1, -.1))
    assert keep.all() and zero[0, 0] == 1


XML = """<n1:P xmlns:n1="x"><PRODUCT_URI>P.SAFE</PRODUCT_URI><PROCESSING_BASELINE>{b}</PROCESSING_BASELINE>
<BOA_QUANTIFICATION_VALUE unit="none">10000</BOA_QUANTIFICATION_VALUE>{o}</n1:P>"""
OFFSETS = "".join(f'<BOA_ADD_OFFSET band_id="{i}">-1000</BOA_ADD_OFFSET>' for i in range(13))


def test_esa_metadata_offset_follows_the_processing_baseline(tmp_path):
    path = tmp_path / "MTD_MSIL2A.xml"
    path.write_text(XML.format(b="05.13", o=OFFSETS))
    bands, source = read_calibration(path)
    assert bands["red"] == bands["nir"] == {"scale": 0.0001, "offset": -0.1}
    assert source["baseline"] == "05.13"
    path.write_text(XML.format(b="03.01", o=""))
    assert read_calibration(path)[0]["red"]["offset"] == 0
    path.write_text(XML.format(b="05.13", o=""))
    with pytest.raises(ValueError, match="needs BOA_ADD_OFFSET"):
        read_calibration(path)


def test_stac_item_that_declares_an_offset_already_removed(tmp_path):
    band = {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}
    item = {"id": "x", "properties": {}, "assets": {"red": band, "nir": band}}
    path = tmp_path / "item.json"
    path.write_text(json.dumps(item))
    assert read_calibration(path)[0]["nir"]["offset"] == -0.1
    item["properties"]["earthsearch:boa_offset_applied"] = True
    path.write_text(json.dumps(item))
    assert read_calibration(path)[0]["nir"]["offset"] == 0
    item["assets"]["nir"] = {}
    path.write_text(json.dumps(item))
    with pytest.raises(ValueError, match="does not declare"):
        read_calibration(path)


def test_unknown_offset_stops_and_double_correction_warns(tmp_path):
    demo(tmp_path / "source")
    bands = [tmp_path / "source" / "inputs" / f"{n}.tif" for n in ("red", "nir", "scl")]
    with pytest.raises(ValueError, match="offset is unknown"):
        process(*bands, tmp_path / "a")
    assert not (tmp_path / "a").exists()
    report = process(*bands, tmp_path / "b", scale=0.0001, offset=-0.11)
    assert report["masked_negative_reflectance"] > 0
    assert "applied twice" in report["warnings"][0]
    assert -1 <= report["min_ndvi"] <= report["max_ndvi"] <= 1
    with rasterio.open(bands[0], "r+") as red:
        red.scales, red.offsets = (0.0001,), (-0.1,)
    report = process(*bands, tmp_path / "c", scale=0.0001, offset=0)
    assert "stored in the red file differ" in report["warnings"][0]


def test_cog_zarr_roundtrip_and_cloud_mask(tmp_path):
    report = demo(tmp_path)
    with rasterio.open(tmp_path / "ndvi.tif") as src:
        a = src.read(1)
        assert src.crs.to_epsg() == 32643
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert np.isnan(a[90, 100])
        assert np.isnan(a[:5]).all()
    ds = xr.open_zarr(tmp_path / "ndvi.zarr", chunks=None)
    np.testing.assert_allclose(ds.ndvi.values, a, equal_nan=True)
    assert ds.sizes == {"y": 192, "x": 256}
    assert report["valid_pixels"] == int(np.isfinite(a).sum())
    assert report["synthetic"]


def test_reprojection_and_coarser_scl_align(tmp_path):
    demo(tmp_path / "source")
    inputs = tmp_path / "source" / "inputs"
    with rasterio.open(inputs / "scl.tif") as src:
        coarse = src.read(1, out_shape=(96, 128), resampling=rasterio.enums.Resampling.nearest)
        profile = src.profile.copy()
        profile.update(height=96, width=128, transform=src.transform*rasterio.Affine.scale(2))
    with rasterio.open(tmp_path / "coarse-scl.tif", "w", **profile) as dst:
        dst.write(coarse, 1)
    report = process(inputs / "red.tif", inputs / "nir.tif", tmp_path / "coarse-scl.tif",
                     tmp_path / "warped", crs="EPSG:3857", resolution=20, scale=0.0001, offset=0, synthetic=True)
    with rasterio.open(tmp_path / "warped" / "ndvi.tif") as dst:
        assert dst.crs.to_epsg() == 3857
        assert dst.transform.a == 20
        assert 0 < report["valid_fraction"] < 1


def test_window_size_does_not_change_the_result(tmp_path):
    demo(tmp_path / "source")
    bands = [tmp_path / "source" / "inputs" / f"{n}.tif" for n in ("red", "nir", "scl")]
    images = []
    for size in (50, 1024):
        process(*bands, tmp_path / str(size), scale=0.0001, offset=0, tile_size=size, crs="EPSG:3857")
        with rasterio.open(tmp_path / str(size) / "ndvi.tif") as src:
            images.append(src.read(1))
    np.testing.assert_allclose(*images, atol=1e-6, equal_nan=True)
