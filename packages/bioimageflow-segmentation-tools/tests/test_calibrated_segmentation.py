"""Calibrated inference and classical candidate checks without downloaded models."""

from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from bioimageflow_core import Arguments
from bioimageflow_segmentation_tools import (
    Cellpose3,
    CellposeSAM,
    GroupIntranuclearCandidates,
    EnhanceIntranuclearVolume,
    FilterIntranuclearShapes,
)
from bioimageflow_segmentation_tools._tiff import read_volume, write_volume

pytestmark = pytest.mark.package_tools


@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM])
def test_cellpose_prepares_each_channel_and_restores_native_calibration(
    tmp_path, monkeypatch, tool_class
):
    source = tmp_path / "cells.ome.tif"
    shape = (3, 4, 6)
    native = np.zeros((2, *shape), np.uint16)
    native[0, 1:] = np.arange(48).reshape(2, 4, 6) + 100
    native[1, 1:] = np.arange(48).reshape(2, 4, 6) * 7 + 230
    native[1, 0] = 200
    tifffile.imwrite(
        source,
        native,
        photometric="minisblack",
        metadata={
            "axes": "CZYX",
            "PhysicalSizeZ": 0.5,
            "PhysicalSizeX": 0.2,
            "PhysicalSizeY": 200.0,
            "PhysicalSizeYUnit": "nm",
        },
    )
    mask = np.arange(18, dtype=np.uint32).reshape(3, 2, 3)
    calls = []

    def evaluate(image, **kwargs):
        calls.append((image, kwargs))
        return (mask, None, None, None)

    tool = tool_class()
    monkeypatch.setattr(tool, "_get_model", lambda _: SimpleNamespace(eval=evaluate))
    settings = dict(
        input_image=source,
        mask=tmp_path / "labels.tif",
        do_3D=True,
        channel_axis="first",
        xy_downsample=2,
        anisotropy_from_metadata=True,
        diameter=40.0,
        normalization="global_percentiles",
        percentile_low=1.0,
        percentile_high=99.9,
        min_size=12,
        flow3D_smooth=1,
        resample=False,
        model_type="nuclei",
        pretrained_model="cpsam_v2",
        channel=0,
        nuclear_channel=0,
        cellprob_threshold=-1.0,
        flow_threshold=0.4,
    )
    result = tool.process_row(Arguments(**settings))
    image, kwargs = calls[0]
    pooled = native.reshape(2, 3, 2, 2, 3, 2).mean(axis=(3, 5)).astype(np.float32)
    for expected, actual in zip(pooled, image, strict=True):
        low, high = np.percentile(expected, [1.0, 99.9])
        np.testing.assert_array_equal(
            actual, np.clip((expected - low) / max(high - low, 1), 0, 1).astype(np.float32)
        )
        assert np.all(actual[0] == 0)
    assert kwargs["normalize"] is False
    assert kwargs["resample"] is False
    assert kwargs["min_size"] == 12
    assert kwargs["flow3D_smooth"] == 1
    assert kwargs["cellprob_threshold"] == -1
    assert kwargs["diameter"] == 20.0
    assert kwargs["anisotropy"] == 1.25
    assert kwargs["channel_axis"] == 0
    assert kwargs["z_axis"] == 1
    assert ("channels" in kwargs) == (tool_class is Cellpose3)
    labels, spacing = read_volume(result.mask)
    assert labels.dtype == np.uint32
    assert spacing == (0.5, 0.2, 0.2)
    np.testing.assert_array_equal(labels, mask.repeat(2, axis=1).repeat(2, axis=2))
    settings.update(normalization="disabled", flow3D_smooth=2)
    tool.process_row(Arguments(**settings))
    np.testing.assert_array_equal(calls[1][0], pooled)
    assert calls[1][1]["flow3D_smooth"] == 2

    settings.update(xy_downsample=4)
    with pytest.raises(ValueError, match="divide evenly"):
        tool.process_row(Arguments(**settings))
    settings.update(xy_downsample=2, percentile_high=float("inf"))
    with pytest.raises(ValueError, match="percentile_high must be finite"):
        tool.process_row(Arguments(**settings))


def test_cellpose_constant_volume_and_missing_spacing(tmp_path, monkeypatch):
    source = tmp_path / "constant.tif"
    image = np.full((4, 6, 8), 22, np.uint16)
    tifffile.imwrite(source, image, photometric="minisblack", metadata={"axes": "ZYX"})

    def evaluate(prepared, **kwargs):
        assert not prepared.any()
        assert not kwargs["normalize"]
        return prepared, None, None, None

    tool = Cellpose3()
    monkeypatch.setattr(tool, "_get_model", lambda _: SimpleNamespace(eval=evaluate))
    settings = dict(
        input_image=source,
        mask=tmp_path / "labels.tif",
        do_3D=True,
        channel_axis="last",
        diameter=0.0,
        normalization="global_percentiles",
        model_type="nuclei",
        channel=0,
        nuclear_channel=0,
        cellprob_threshold=0.0,
        flow_threshold=0.4,
    )
    assert tool.process_row(Arguments(**settings)).cell_count == 0
    with pytest.raises(ValueError, match="Calibrated OME-TIFF"):
        tool.process_row(Arguments(**settings, anisotropy_from_metadata=True))


def test_classical_steps_preserve_grid_and_keep_only_supported_foreground(tmp_path):
    shape = (4, 42, 48)
    spacing = (0.5, 0.25, 0.25)
    nuclei = np.zeros(shape, np.uint16)
    nuclei[:, 1:41, 1:47] = 3
    nuclei[1, 12, 11] = 0  # A hole inside the filled nuclear interior.
    raw = np.zeros(shape, np.uint16)
    raw[:2, 12, 7:17] = 200
    raw[3, 31, 31:42] = 200  # Similar shape with no adjacent-slice support.
    raw[1, 25:28, 21:24] = 200  # Compact feature in one slice.
    names = (
        "raw",
        "nuclei",
        "score",
        "interior",
        "distance",
        "slice_mask",
        "mask",
        "groups",
    )
    paths = {name: tmp_path / f"{name}.ome.tif" for name in names}
    write_volume(paths["raw"], raw, spacing)
    write_volume(paths["nuclei"], nuclei, spacing)
    EnhanceIntranuclearVolume().process_row(
        Arguments(
            input_image=paths["raw"],
            nuclei=paths["nuclei"],
            method="tophat",
            score=paths["score"],
            interior=paths["interior"],
            distance=paths["distance"],
        )
    )
    assert tifffile.imread(paths["interior"])[1, 12, 11]
    FilterIntranuclearShapes().process_row(
        Arguments(
            score=paths["score"],
            interior=paths["interior"],
            distance=paths["distance"],
            mask=paths["slice_mask"],
            low=2.0,
            high=5.0,
            border_um=0.25,
            min_pixels=4,
            min_length_um=1.5,
            min_elongation=3.5,
        )
    )
    selected = tifffile.imread(paths["slice_mask"]) > 0
    assert selected[3].any()
    assert not selected[1, 25:28, 21:24].any()
    result = GroupIntranuclearCandidates().process_row(
        Arguments(
            input_image=paths["raw"],
            nuclei=paths["nuclei"],
            candidates=paths["slice_mask"],
            mask=paths["mask"],
            labels=paths["groups"],
            min_slices=2,
            link_xy_um=0.5,
            table=tmp_path / "measurements.csv",
            preview=tmp_path / "preview.png",
        )
    )
    assert result.candidate_count == 1
    mask, output_spacing = read_volume(result.mask)
    assert output_spacing == spacing
    selected[3] = False
    np.testing.assert_array_equal(mask > 0, selected)
    np.testing.assert_array_equal(mask > 0, tifffile.imread(result.labels) > 0)
    assert result.foreground_voxels == int(selected.sum())
    assert result.preview.is_file()
    assert len(result.table.read_text().splitlines()) == 2
