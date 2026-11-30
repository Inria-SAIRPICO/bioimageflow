"""Cellpose-SAM segmentation wrapper."""

from pathlib import Path
from typing import Annotated, Any, Literal

from bioimageflow_core import (
    Arguments,
    Category,
    Connectable,
    EnvironmentSpec,
    GUIMeta,
    ImageSpec,
    IOModel,
    Layout,
    ProcessingTool,
    RowConsumption,
    Semantic,
    Template,
)

from ._arrays import finite_float, object_count, validate_image
from ._cellpose import (
    CellposeSamplingInputs,
    cellpose_layout,
    prepare_cellpose,
    restore_cellpose_labels,
)
from ._tiff import read_image, write_scalar_tiff


cellpose_sam_env = EnvironmentSpec(
    name="segmentation-cellpose-sam",
    dependencies={
        "python": "3.12",
        "pip": [
            "cellpose==4.2.1.1",
            "imageio==2.37.3",
            "numpy==2.5.0",
            "packaging==26.2",
            "tifffile==2026.6.1",
        ],
    },
)


class CellposeSAM(ProcessingTool):
    """Segment cells or nuclei with Cellpose-SAM models."""

    row_consumption = RowConsumption.MAPPED
    display_name = "Cellpose-SAM"
    documentation = (
        "Segment cells or nuclei in 2D or 3D using Cellpose-SAM and write a label mask."
    )
    category = Category.SEGMENTATION
    tags = ["segmentation", "cellpose", "sam", "deep learning"]
    environment = cellpose_sam_env

    def __init__(self) -> None:
        super().__init__()
        self._model_cache_key: str | None = None
        self._cached_model: Any | None = None

    def clear_model_cache(self) -> None:
        """Release the cached Cellpose-SAM model held by this tool instance."""
        self._cached_model = None
        self._model_cache_key = None

    def _get_model(self, pretrained_model: str) -> Any:
        """Return the selected model, replacing a different cached model."""
        if self._cached_model is None or self._model_cache_key != pretrained_model:
            from cellpose import models  # type: ignore

            # Reuse weights across mapped rows, but release the previous model
            # before loading a different selection into this tool instance.
            self.clear_model_cache()
            model = models.CellposeModel(pretrained_model=pretrained_model)
            self._cached_model = model
            self._model_cache_key = pretrained_model
        return self._cached_model

    class Inputs(CellposeSamplingInputs):
        input_image: Annotated[
            Path,
            ImageSpec(
                semantics={Semantic.INTENSITY},
                layouts={
                    Layout.PLANAR,
                    Layout.PLANAR_CHANNEL,
                    Layout.VOLUMETRIC,
                    Layout.VOLUMETRIC_CHANNEL,
                },
            ),
            GUIMeta(
                display_name="Input image",
                description="2D or 3D intensity image. Enable do_3D for volumes.",
                connectable=Connectable.BY_DEFAULT,
            ),
        ]
        pretrained_model: Annotated[
            str,
            GUIMeta(
                display_name="Pretrained model",
                description="Cellpose-SAM built-in model name or checkpoint path.",
            ),
        ] = "cpsam_v2"
        diameter: Annotated[
            float,
            GUIMeta(
                description="Approximate object diameter in native XY pixels. Zero uses the runtime default.",
                min=0.0,
                max=500.0,
                step=0.5,
            ),
        ] = 0.0
        do_3D: Annotated[
            bool,
            GUIMeta(
                display_name="3D segmentation",
                description="Segment a ZYX volume, optionally with channels first or last.",
                group="general",
            ),
        ] = False
        anisotropy: Annotated[
            float,
            GUIMeta(
                display_name="Z anisotropy",
                description="Native Z spacing divided by native XY spacing, unless metadata-derived anisotropy is enabled.",
                min=0.01,
                step=0.1,
                group="advanced",
            ),
        ] = 1.0
        channel_axis: Annotated[
            Literal["first", "last"],
            GUIMeta(
                display_name="Channel axis",
                description="Channel axis for CYX/YXC (2D) or CZYX/ZYXC (3D) images.",
            ),
        ] = "last"
        flow_threshold: Annotated[float, GUIMeta(min=0.0, max=1.0, step=0.05)] = 0.4
        cellprob_threshold: Annotated[float, GUIMeta(min=-6.0, max=6.0, step=0.5)] = 0.0

    class Outputs(IOModel):
        mask: Annotated[
            Path,
            ImageSpec(
                semantics={Semantic.LABEL}, layouts={Layout.PLANAR, Layout.VOLUMETRIC}
            ),
            GUIMeta(display_name="Segmentation mask"),
        ] = Template("{input_image.stem}_cellpose_sam_mask.tif")
        cell_count: Annotated[int, GUIMeta(display_name="Object count")]

    def process_row(self, arguments: Arguments, *, context: Any = None) -> Any:
        image, metadata = read_image(arguments.input_image)
        image = validate_image(image, name="input_image", dimensions=(2, 3, 4))
        pretrained_model = str(arguments.pretrained_model).strip()
        if not pretrained_model:
            raise ValueError("pretrained_model must not be empty.")
        do_3D = getattr(arguments, "do_3D", False)
        channel_axis, z_axis, expected_shape = cellpose_layout(
            image, do_3D=do_3D, channel_axis=str(arguments.channel_axis)
        )
        spatial_axes = "ZYX" if do_3D else "YX"
        axes = spatial_axes
        if channel_axis is not None:
            axes = f"C{axes}" if channel_axis == 0 else f"{axes}C"
        image, factor, settings = prepare_cellpose(
            image,
            arguments,
            axes=axes,
            metadata=metadata,
            channel_axis=channel_axis,
            do_3D=do_3D,
        )
        flow_threshold = finite_float(arguments.flow_threshold, name="flow_threshold")
        cellprob_threshold = finite_float(
            arguments.cellprob_threshold,
            name="cellprob_threshold",
        )
        if not 0.0 <= flow_threshold <= 1.0:
            raise ValueError("flow_threshold must be between 0 and 1.")
        if not -6.0 <= cellprob_threshold <= 6.0:
            raise ValueError("cellprob_threshold must be between -6 and 6.")
        model = self._get_model(pretrained_model)
        result = model.eval(
            image,
            channel_axis=channel_axis,
            z_axis=z_axis,
            do_3D=do_3D,
            flow_threshold=flow_threshold,
            cellprob_threshold=cellprob_threshold,
            **settings,
        )
        masks = result[0] if isinstance(result, tuple) else result
        labels = restore_cellpose_labels(
            masks,
            spatial_shape=expected_shape,
            factor=factor,
            name="Cellpose-SAM mask",
        )
        mask_path = write_scalar_tiff(
            arguments.mask,
            labels,
            spatial_axes,
            calibration=metadata.calibration if metadata is not None else {},
        )
        return self.Outputs(mask=mask_path, cell_count=object_count(labels))
