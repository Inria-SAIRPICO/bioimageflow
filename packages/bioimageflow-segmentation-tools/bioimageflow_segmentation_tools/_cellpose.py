"""Explicit spatial/channel layout validation for both Cellpose runtimes."""

from typing import Annotated, Any, Literal

from bioimageflow_core import Arguments, GUIMeta, IOModel

from ._arrays import finite_float, integer_parameter, validate_labels
from ._tiff import TiffMetadata, physical_spacing


def cellpose_layout(
    image: Any, *, do_3D: bool, channel_axis: str
) -> tuple[int | None, int | None, tuple[int, ...]]:
    """Resolve YX/CYX/YXC or ZYX/CZYX/ZYXC without guessing short axes."""
    if not isinstance(do_3D, bool):
        raise ValueError("do_3D must be a boolean.")
    if channel_axis not in {"first", "last"}:
        raise ValueError("channel_axis must be 'first' or 'last'.")
    spatial_ndim = 3 if do_3D else 2
    if image.ndim not in {spatial_ndim, spatial_ndim + 1}:
        layouts = "ZYX, CZYX, or ZYXC" if do_3D else "YX, CYX, or YXC"
        raise ValueError(f"do_3D={do_3D} requires {layouts} input; got {image.shape}.")
    axis = None
    if image.ndim == spatial_ndim + 1:
        axis = 0 if channel_axis == "first" else image.ndim - 1
        if not 1 <= image.shape[axis] <= 4:
            raise ValueError(
                "Cellpose input must have one to four channels on the declared "
                f"channel axis; got shape {image.shape}."
            )
    # A short Z dimension is still spatial: only the explicit channel layout
    # removes a dimension from the expected output mask shape.
    spatial_shape = tuple(size for i, size in enumerate(image.shape) if i != axis)
    if any(size < 1 for size in spatial_shape):
        raise ValueError("Cellpose spatial axes must not be empty.")
    # Z follows C for CZYX inputs and is first for both ZYX and ZYXC inputs.
    z_axis = (1 if axis == 0 else 0) if do_3D else None
    return axis, z_axis, spatial_shape


def cellpose_anisotropy(value: Any) -> float:
    """Validate the ratio of Z voxel spacing to XY pixel spacing."""
    anisotropy = finite_float(value, name="anisotropy")
    if anisotropy <= 0:
        raise ValueError("anisotropy must be greater than zero.")
    return anisotropy


class CellposeSamplingInputs(IOModel):
    """Shared preprocessing and inference settings for the pinned runtimes."""

    xy_downsample: Annotated[
        int,
        GUIMeta(
            display_name="XY mean-pooling factor",
            description="Reduce X and Y by an integer factor before inference. Both sizes must divide evenly.",
            min=1,
            step=1,
            group="advanced",
        ),
    ] = 1
    anisotropy_from_metadata: Annotated[
        bool,
        GUIMeta(
            display_name="Use physical spacing for anisotropy",
            description="Derive Z/XY spacing from calibrated OME-TIFF in 3D. Requires equal X and Y spacing.",
            group="advanced",
        ),
    ] = False
    normalization: Annotated[
        Literal["runtime", "disabled", "global_percentiles"],
        GUIMeta(
            display_name="Normalization",
            description="Use Cellpose normalization, disable it, or normalize each channel across its entire spatial grid after pooling.",
            group="advanced",
        ),
    ] = "runtime"
    percentile_low: Annotated[
        float,
        GUIMeta(
            display_name="Lower normalization percentile",
            min=0,
            max=100,
            step=0.1,
            group="advanced",
        ),
    ] = 1.0
    percentile_high: Annotated[
        float,
        GUIMeta(
            display_name="Upper normalization percentile",
            min=0,
            max=100,
            step=0.1,
            group="advanced",
        ),
    ] = 99.9
    clip_normalized: Annotated[
        bool,
        GUIMeta(
            display_name="Clip percentile-normalized intensities",
            description="Clamp global percentile-normalized values to 0–1.",
            group="advanced",
        ),
    ] = True
    min_size: Annotated[
        int,
        GUIMeta(
            display_name="Minimum inference object size",
            description="Minimum object size in pixels (2D) or voxels (3D) on the pooled input grid.",
            min=-1,
            step=1,
            group="advanced",
        ),
    ] = 15
    flow3D_smooth: Annotated[
        float,
        GUIMeta(
            display_name="3D flow smoothing",
            description="Gaussian sigma in the runtime's flow-grid coordinates. Used only in 3D.",
            min=0,
            step=0.1,
            group="advanced",
        ),
    ] = 0.0
    resample: Annotated[
        bool,
        GUIMeta(
            display_name="Cellpose runtime resampling",
            description="Run mask dynamics at the runtime's input resolution. Output labels always return to the native grid.",
            group="advanced",
        ),
    ] = True


def prepare_cellpose(
    image: Any,
    arguments: Arguments,
    *,
    axes: str,
    metadata: TiffMetadata | None,
    channel_axis: int | None,
    do_3D: bool,
) -> tuple[Any, int, dict[str, Any]]:
    """Prepare the inference grid and settings without changing model identity."""
    import numpy as np

    factor = integer_parameter(
        getattr(arguments, "xy_downsample", 1),
        name="xy_downsample",
        minimum=1,
    )
    anisotropy = cellpose_anisotropy(getattr(arguments, "anisotropy", 1.0))
    if do_3D and getattr(arguments, "anisotropy_from_metadata", False):
        z, y, x = physical_spacing(metadata, "ZYX")
        if not np.isclose(x, y):
            raise ValueError(
                "Metadata-derived anisotropy requires equal X and Y spacing."
            )
        anisotropy = z / x
    if metadata is not None and metadata.axes.replace("S", "C") != axes:
        # OME axes are authoritative. Ordinary TIFFs may have unknown axes.
        if metadata.calibration or all(axis in "TCZYXS" for axis in metadata.axes):
            raise ValueError(
                f"Expected image axes {axes}; TIFF declares {metadata.axes}."
            )

    diameter = finite_float(arguments.diameter, name="diameter")
    if diameter < 0:
        raise ValueError("diameter must be greater than or equal to zero.")
    normalization = getattr(arguments, "normalization", "runtime")
    if normalization not in {"runtime", "disabled", "global_percentiles"}:
        raise ValueError("Unknown Cellpose normalization mode.")
    low = finite_float(getattr(arguments, "percentile_low", 1.0), name="percentile_low")
    high = finite_float(
        getattr(arguments, "percentile_high", 99.9), name="percentile_high"
    )
    if not 0 <= low < high <= 100:
        raise ValueError("Require 0 <= percentile_low < percentile_high <= 100.")
    smooth = finite_float(
        getattr(arguments, "flow3D_smooth", 0.0), name="flow3D_smooth"
    )
    if smooth < 0:
        raise ValueError("flow3D_smooth must be non-negative.")
    min_size = integer_parameter(
        getattr(arguments, "min_size", 15), name="min_size", minimum=-1
    )
    resample = getattr(arguments, "resample", True)
    clip = getattr(arguments, "clip_normalized", True)
    if not isinstance(clip, bool) or not isinstance(resample, bool):
        raise ValueError("clip_normalized and resample must be booleans.")

    if factor != 1 or normalization == "global_percentiles":
        # Moving C outside the spatial axes makes each channel independent.
        channels = (
            image[None] if channel_axis is None else np.moveaxis(image, channel_axis, 0)
        )
        *leading, ny, nx = channels.shape
        if ny % factor or nx % factor:
            raise ValueError("X and Y sizes must divide evenly by xy_downsample.")
        if factor != 1:
            channels = channels.reshape(
                *leading, ny // factor, factor, nx // factor, factor
            )
            channels = channels.mean(axis=(-3, -1)).astype(np.float32)
        if normalization == "global_percentiles":
            channels = channels.astype(np.float32, copy=True)
            for data in channels:
                lower, upper = np.percentile(data, [low, high])
                scaled = (data - lower) / max(upper - lower, 1.0)
                if clip:
                    np.clip(scaled, 0, 1, out=scaled)
                data[...] = scaled
        image = (
            channels[0]
            if channel_axis is None
            else np.moveaxis(channels, 0, channel_axis)
        )

    return (
        image,
        factor,
        {
            "diameter": diameter / factor if diameter else None,
            "anisotropy": anisotropy / factor if do_3D else anisotropy,
            "normalize": normalization == "runtime",
            "min_size": min_size,
            "flow3D_smooth": smooth,
            "resample": resample,
        },
    )


def restore_cellpose_labels(
    mask: Any,
    *,
    spatial_shape: tuple[int, ...],
    factor: int,
    name: str,
) -> Any:
    import numpy as np

    *leading, ny, nx = spatial_shape
    labels = validate_labels(
        mask,
        name=name,
        dimensions=(len(spatial_shape),),
        expected_shape=(*leading, ny // factor, nx // factor),
    )
    if factor != 1:
        labels = np.repeat(np.repeat(labels, factor, axis=-2), factor, axis=-1)
    return labels
