"""Volumetric adapter contracts, independent of model downloads and hardware."""

from pathlib import Path
import sys
import types
from typing import Any

import imageio.v3 as iio
import numpy as np
import pytest

from bioimageflow_core import Arguments
from bioimageflow.validation import serialize_input_schema, serialize_output_schema
from bioimageflow_segmentation_tools import Cellpose3, CellposeSAM, StarDistSegmenter

pytestmark = pytest.mark.package_tools


def cellpose_arguments(tmp_path: Path, **overrides: Any) -> Arguments:
    return Arguments(**{
        "input_image": tmp_path / "input.tif",
        "mask": tmp_path / "mask.tif",
        "model_type": "cyto3",
        "pretrained_model": "cpsam_v2",
        "diameter": 15.0,
        "channel": 0,
        "nuclear_channel": 0,
        "channel_axis": "last",
        "do_3D": True,
        "anisotropy": 2.5,
        "flow_threshold": 0.4,
        "cellprob_threshold": 0.0,
        **overrides,
    })


@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM])
@pytest.mark.parametrize(
    "shape,channel_axis,expected_channel_axis,expected_z_axis,spatial_shape",
    [
        ((3, 7, 8), "last", None, 0, (3, 7, 8)),
        ((4, 7, 8), "first", None, 0, (4, 7, 8)),
        ((2, 3, 7, 8), "first", 0, 1, (3, 7, 8)),
        ((4, 7, 8, 2), "last", 3, 0, (4, 7, 8)),
        ((7, 8), "last", None, None, (7, 8)),
        ((2, 7, 8), "first", 0, None, (7, 8)),
        ((7, 8, 3), "last", 2, None, (7, 8)),
    ],
)
def test_cellpose_preserves_spatial_axes_and_object_ids(
    tmp_path, monkeypatch, tool_class, shape, channel_axis,
    expected_channel_axis, expected_z_axis, spatial_shape,
):
    calls = []
    labels = np.zeros(spatial_shape, dtype=np.uint32)
    labels[..., 1:3, 1:3] = 7
    labels[..., 4:6, 5:7] = 91

    class FakeCellpose:
        def __init__(self, **kwargs):
            pass

        def eval(self, image, **kwargs):
            calls.append(kwargs)
            np.testing.assert_array_equal(image, source)
            return (labels, None, None, None) if tool_class is Cellpose3 else (labels,)

    models = types.SimpleNamespace(Cellpose=FakeCellpose, CellposeModel=FakeCellpose)
    monkeypatch.setitem(sys.modules, "cellpose", types.SimpleNamespace(models=models))
    source = np.arange(np.prod(shape), dtype=np.float32).reshape(shape)
    args = cellpose_arguments(
        tmp_path, channel_axis=channel_axis, do_3D=len(spatial_shape) == 3,
        channel=2 if tool_class is Cellpose3 and expected_channel_axis is not None else 0,
    )
    iio.imwrite(args.input_image, source, photometric="minisblack")
    tool = tool_class()
    result = tool.process_row(args)
    assert result.cell_count == 2
    np.testing.assert_array_equal(iio.imread(result.mask), labels)
    assert iio.imread(result.mask).dtype == np.uint32
    assert calls[0]["do_3D"] is args.do_3D
    assert calls[0]["channel_axis"] == expected_channel_axis
    assert calls[0]["z_axis"] == expected_z_axis
    assert calls[0]["anisotropy"] == 2.5
    if tool_class is Cellpose3:
        assert calls[0]["channels"] == [args.channel, 0]


@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM])
@pytest.mark.parametrize(
    "shape,overrides,message",
    [
        ((7, 8), {}, "requires ZYX"),
        ((2, 3, 7, 8), {"do_3D": False}, "requires YX"),
        ((5, 3, 7, 8), {"channel_axis": "first"}, "one to four channels"),
        ((3, 7, 8), {"anisotropy": 0}, "greater than zero"),
        ((3, 7, 8), {"anisotropy": -1}, "greater than zero"),
        ((3, 7, 8), {"anisotropy": float("nan")}, "must be finite"),
        ((3, 7, 8), {"do_3D": "false"}, "must be a boolean"),
    ],
)
def test_cellpose_refuses_invalid_volume_settings_before_model_acquisition(
    tmp_path, monkeypatch, tool_class, shape, overrides, message,
):
    args = cellpose_arguments(tmp_path, **overrides)
    iio.imwrite(args.input_image, np.zeros(shape, dtype=np.float32), photometric="minisblack")
    tool = tool_class()
    monkeypatch.setattr(tool, "_get_model", lambda _: pytest.fail("model acquired"))
    with pytest.raises(ValueError, match=message):
        tool.process_row(args)
    assert not args.mask.exists()


@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM])
def test_cellpose_refuses_flat_masks_for_volumes(tmp_path, monkeypatch, tool_class):
    args = cellpose_arguments(tmp_path)
    iio.imwrite(args.input_image, np.zeros((3, 7, 8)), photometric="minisblack")
    model = types.SimpleNamespace(eval=lambda *a, **kw: (np.zeros((7, 8)), None, None, None))
    tool = tool_class()
    monkeypatch.setattr(tool, "_get_model", lambda _: model)
    with pytest.raises(ValueError, match="must be 3D"):
        tool.process_row(args)
    assert not args.mask.exists()


@pytest.mark.parametrize("channel_axis", ["first", "last", "grayscale"])
def test_stardist_3d_selects_volume_channels_and_normalizes_all_spatial_axes(
    tmp_path, monkeypatch, channel_axis,
):
    calls = {}
    selected = np.arange(3 * 7 * 8, dtype=np.float32).reshape(3, 7, 8)
    source = selected
    if channel_axis != "grayscale":
        source = np.stack([np.zeros_like(selected), selected], axis=0 if channel_axis == "first" else -1)

    def normalize(image, low, high, axis):
        np.testing.assert_array_equal(image, selected)
        calls["normalize"] = (low, high, axis)
        return image + 1

    class FakeStarDist3D:
        @classmethod
        def from_pretrained(cls, name):
            calls["model"] = name
            return cls()

        def predict_instances(self, image, **kwargs):
            np.testing.assert_array_equal(image, selected + 1)
            calls["predict"] = kwargs
            labels = np.zeros((3, 7, 8), dtype=np.uint32)
            labels[:, 1:3, 1:3] = 7
            labels[:, 4:6, 5:7] = 91
            return labels, {}

    monkeypatch.setitem(sys.modules, "csbdeep", types.ModuleType("csbdeep"))
    monkeypatch.setitem(sys.modules, "csbdeep.utils", types.SimpleNamespace(normalize=normalize))
    monkeypatch.setitem(sys.modules, "stardist", types.ModuleType("stardist"))
    monkeypatch.setitem(sys.modules, "stardist.models", types.SimpleNamespace(StarDist3D=FakeStarDist3D))
    input_path = tmp_path / "input.tif"
    iio.imwrite(input_path, source, photometric="minisblack")
    result = StarDistSegmenter().process_row(Arguments(
        input_image=input_path, mask=tmp_path / "mask.tif", model_name="3D_demo",
        channel=0 if channel_axis == "grayscale" else 1,
        channel_axis="last" if channel_axis == "grayscale" else channel_axis,
        normalize_low=1.0, normalize_high=99.8, prob_thresh=0.5, nms_thresh=0.3,
    ))
    assert calls == {
        "model": "3D_demo", "normalize": (1.0, 99.8, (0, 1, 2)),
        "predict": {"prob_thresh": 0.5, "nms_thresh": 0.3},
    }
    labels = iio.imread(result.mask)
    assert labels.shape == (3, 7, 8)
    assert labels.dtype == np.uint32
    assert set(np.unique(labels)) == {0, 7, 91}
    assert result.object_count == 2


def test_stardist_cache_switches_between_2d_and_3d(monkeypatch):
    created = []

    def factory(dimension):
        def load(name):
            created.append((dimension, name))
            return object()
        return types.SimpleNamespace(from_pretrained=load)

    monkeypatch.setitem(sys.modules, "stardist", types.ModuleType("stardist"))
    monkeypatch.setitem(sys.modules, "stardist.models", types.SimpleNamespace(
        StarDist2D=factory(2), StarDist3D=factory(3),
    ))
    tool = StarDistSegmenter()
    first = tool._get_model("2D_versatile_fluo")
    second = tool._get_model("3D_demo")
    assert second is not first
    assert tool._get_model("3D_demo") is second
    tool._get_model("2D_versatile_fluo")
    assert created == [(2, "2D_versatile_fluo"), (3, "3D_demo"), (2, "2D_versatile_fluo")]


@pytest.mark.parametrize("shape,model,channel,message", [
    ((7, 8), "3D_demo", 0, "requires a 3D image"),
    ((2, 3, 7, 8), "2D_versatile_fluo", 0, "requires a 2D image"),
    ((3, 7, 8), "3D_demo", 1, "requires channel=0"),
    ((3, 7, 8, 2), "3D_demo", 2, "out of range"),
])
def test_stardist_refuses_model_dimension_and_channel_mismatches(shape, model, channel, message):
    with pytest.raises(ValueError, match=message):
        StarDistSegmenter._prepare_image(np.zeros(shape), model, channel, "last")


@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM, StarDistSegmenter])
def test_model_schemas_accept_volumetric_images_and_emit_volumetric_labels(tool_class):
    inputs = serialize_input_schema(tool_class)
    outputs = serialize_output_schema(tool_class)
    assert {"ZYX", "CZYX"} <= set(inputs["input_image"]["image_spec"]["layouts"])
    assert set(outputs["mask"]["image_spec"]["layouts"]) == {"YX", "ZYX"}
    if tool_class in (Cellpose3, CellposeSAM):
        assert inputs["do_3D"]["default"] is False
        assert inputs["anisotropy"]["default"] == 1.0


@pytest.mark.complete
@pytest.mark.model_runtime
@pytest.mark.wetlands
@pytest.mark.parametrize("tool_class", [Cellpose3, CellposeSAM, StarDistSegmenter],
                         ids=["cellpose3", "cellpose-sam", "stardist"])
def test_real_models_return_volume_masks(tmp_path, complete_wetlands_config, tool_class):
    from bioimageflow import Workflow

    z, y, x = np.ogrid[:16, :32, :32]
    image = (((z - 8) / 4) ** 2 + ((y - 16) / 8) ** 2 + ((x - 16) / 8) ** 2 <= 1).astype(np.float32)
    input_path = tmp_path / "volume.tif"
    iio.imwrite(input_path, image, photometric="minisblack")
    settings = {"model_name": "3D_demo"} if tool_class is StarDistSegmenter else {
        "do_3D": True, "diameter": 16.0, "anisotropy": 2.0,
        "xy_downsample": 2, "normalization": "global_percentiles",
        "flow3D_smooth": 1.0, "min_size": 4, "resample": False,
    }
    with Workflow(
        storage_path=tmp_path / "results", engine="wetlands",
        wetlands_config=complete_wetlands_config,
    ) as workflow:
        node = tool_class()(input_image=input_path, **settings)
        result = workflow.compute(node)
    labels = iio.imread(Path(result.iloc[0]["mask"]))
    assert labels.shape == image.shape
    assert labels.dtype == np.uint32
    count_field = "object_count" if tool_class is StarDistSegmenter else "cell_count"
    assert result.iloc[0][count_field] == np.count_nonzero(np.unique(labels) > 0)
