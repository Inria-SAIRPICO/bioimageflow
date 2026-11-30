"""Cellpose3 - fast cell/nuclei segmentation using Cellpose v3."""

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

from ._arrays import finite_float, integer_parameter, object_count, validate_image
from ._cellpose import (
    CellposeSamplingInputs,
    cellpose_layout,
    prepare_cellpose,
    restore_cellpose_labels,
)
from ._tiff import read_image, write_scalar_tiff


cellpose_v3_env = EnvironmentSpec(
    name="segmentation-cellpose-v3",
    dependencies={
        "python": "3.12",
        "pip": [
            "cellpose==3.1.1.1",
            "imageio==2.37.3",
            "numpy==2.0.2",
            "packaging==26.2",
            "tifffile==2026.3.3",
        ],
    },
)


class Cellpose3(ProcessingTool):
    """Segment cells or nuclei using the faster pre-SAM Cellpose v3 models."""

    row_consumption = RowConsumption.MAPPED
    display_name = "Cellpose 3"
    documentation = (
        "Segment cells or nuclei using Cellpose v3 pretrained models such as "
        "'cyto3' and 'nuclei' in 2D or 3D. Produces a labeled mask image."
    )
    category = Category.SEGMENTATION
    tags = ["segmentation", "cellpose", "cellpose3", "deep learning"]
    environment = cellpose_v3_env

    def __init__(self) -> None:
        super().__init__()
        self._model_cache_key: str | None = None
        self._cached_model: Any | None = None

    def clear_model_cache(self) -> None:
        """Release the cached Cellpose model held by this tool instance."""
        self._cached_model = None
        self._model_cache_key = None

    def _get_model(self, model_type: str) -> Any:
        """Return the model for *model_type*, replacing a different cached model."""
        if self._cached_model is None or self._model_cache_key != model_type:
            from cellpose import models  # type: ignore

            self.clear_model_cache()
            model = models.Cellpose(model_type=model_type)
            self._cached_model = model
            self._model_cache_key = model_type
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
                description="2D or 3D intensity image, optionally with channels. Enable do_3D for volumes.",
                connectable=Connectable.BY_DEFAULT,
            ),
        ]
        diameter: Annotated[
            float,
            GUIMeta(
                display_name="Object diameter",
                description=(
                    "Approximate object diameter in native XY pixels. Set to 0 for "
                    "2D size estimation or the model default diameter in 3D."
                ),
                min=0.0,
                max=500.0,
                step=0.5,
                group="general",
            ),
        ] = 0.0
        model_type: Annotated[
            str,
            GUIMeta(
                display_name="Model",
                description="Cellpose v3 pretrained model name, for example 'cyto3' or 'nuclei'.",
                group="general",
            ),
        ] = "cyto3"
        channel: Annotated[
            int,
            GUIMeta(
                display_name="Segmentation channel",
                description=(
                    "Cellpose channel selector: 0 means grayscale/current image; "
                    "1 red, 2 green, 3 blue for RGB-like inputs."
                ),
                min=0,
                max=3,
                step=1,
                group="channels",
            ),
        ] = 0
        nuclear_channel: Annotated[
            int,
            GUIMeta(
                display_name="Nuclear channel",
                description=(
                    "Optional nuclear channel selector for cytoplasm models. "
                    "Use 0 when no nuclear channel should be supplied."
                ),
                min=0,
                max=3,
                step=1,
                group="channels",
            ),
        ] = 0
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
                group="channels",
            ),
        ] = "last"
        flow_threshold: Annotated[
            float,
            GUIMeta(
                display_name="Flow threshold",
                description=(
                    "Maximum allowed flow reconstruction error. Increase to keep "
                    "more ROIs; decrease to reject more ill-shaped ROIs. Used only in 2D."
                ),
                min=0.0,
                max=1.0,
                step=0.05,
                group="advanced",
            ),
        ] = 0.4
        cellprob_threshold: Annotated[
            float,
            GUIMeta(
                display_name="Cell probability threshold",
                description=(
                    "Threshold for Cellpose's cell-probability output. Lower values "
                    "usually return more ROIs; higher values return fewer ROIs."
                ),
                min=-6.0,
                max=6.0,
                step=0.5,
                group="advanced",
            ),
        ] = 0.0

    class Outputs(IOModel):
        mask: Annotated[
            Path,
            ImageSpec(
                semantics={Semantic.LABEL},
                layouts={Layout.PLANAR, Layout.VOLUMETRIC},
            ),
            GUIMeta(
                display_name="Segmentation mask",
                description="Label image where each detected object has a unique integer ID.",
            ),
        ] = Template("{input_image.stem}_cellpose3_mask.tif")
        cell_count: Annotated[
            int,
            GUIMeta(
                display_name="Object count",
                description="Number of non-background labels detected in the mask.",
            ),
        ]

    def process_row(self, arguments: Arguments, *, context: Any = None) -> Any:
        image, metadata = read_image(arguments.input_image)
        image = validate_image(image, name="input_image", dimensions=(2, 3, 4))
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
        model_type = str(arguments.model_type).strip()
        if not model_type:
            raise ValueError("model_type must not be empty.")
        channel = integer_parameter(arguments.channel, name="channel")
        nuclear_channel = integer_parameter(
            arguments.nuclear_channel,
            name="nuclear_channel",
        )
        if channel > 3 or nuclear_channel > 3:
            raise ValueError("channel and nuclear_channel must be between 0 and 3.")
        if channel_axis is None and (channel != 0 or nuclear_channel != 0):
            raise ValueError(
                "Grayscale input requires channel=0 and nuclear_channel=0."
            )
        if channel_axis is not None:
            channel_count = image.shape[channel_axis]
            # Cellpose selectors reserve 0 for grayscale/unused and use 1-based
            # channel numbers, unlike NumPy's zero-based channel-axis indices.
            for selector_name, selector in (
                ("channel", channel),
                ("nuclear_channel", nuclear_channel),
            ):
                if selector > channel_count:
                    raise ValueError(
                        f"{selector_name}={selector} is out of range for "
                        f"{channel_count} channels."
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

        print(f"Performing Cellpose v3 segmentation (model={model_type})...")
        # Model construction is cached per selection, so mapped rows reuse weights
        # while all per-image inference settings are passed on each evaluation.
        model = self._get_model(model_type)
        masks, _, _, _ = model.eval(
            image,
            channels=[channel, nuclear_channel],
            channel_axis=channel_axis,
            z_axis=z_axis,
            do_3D=do_3D,
            flow_threshold=flow_threshold,
            cellprob_threshold=cellprob_threshold,
            **settings,
        )
        labels = restore_cellpose_labels(
            masks,
            spatial_shape=expected_shape,
            factor=factor,
            name="Cellpose 3 mask",
        )
        mask_path = write_scalar_tiff(
            arguments.mask,
            labels,
            spatial_axes,
            calibration=metadata.calibration if metadata is not None else {},
        )
        return self.Outputs(mask=mask_path, cell_count=object_count(labels))
