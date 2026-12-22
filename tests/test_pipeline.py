import numpy as np
import rasterio
import xarray as xr
from eo_pipeline.pipeline import ndvi, demo, process


def test_ndvi_quality_zero_and_offset():
    r = np.array([[1., 1., 0., 1.]])
    n = np.array([[3., 3., 0., 3.]])
    q = np.array([[4, 9, 4, 4]])
    result, keep = ndvi(r, n, q, np.array([[True, True, True, False]]), scale=1)
    np.testing.assert_allclose(result[0, 0], .5)
    assert keep.sum() == 1
    assert np.isnan(result[0, 1:]).all()
    shifted, _ = ndvi(r, n, q, np.ones_like(q, dtype=bool), scale=1, offset=1)
    np.testing.assert_allclose(shifted[0, 0], 1/3)


def test_cog_zarr_roundtrip_and_cloud_mask(tmp_path):
    report = demo(tmp_path)
    with rasterio.open(tmp_path / "ndvi.tif") as src:
        a = src.read(1)
        assert src.crs.to_epsg() == 32643
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert np.isnan(a[90, 100])
        assert np.isnan(a[:5]).all()
    ds = xr.open_zarr(tmp_path / "ndvi.zarr", consolidated=False, chunks=None)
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
                     tmp_path / "warped", crs="EPSG:3857", resolution=20, synthetic=True)
    with rasterio.open(tmp_path / "warped" / "ndvi.tif") as dst:
        assert dst.crs.to_epsg() == 3857
        assert dst.transform.a == 20
        assert 0 < report["valid_fraction"] < 1
