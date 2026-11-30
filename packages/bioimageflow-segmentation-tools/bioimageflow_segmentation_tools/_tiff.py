"""OME-TIFF spatial calibration and scalar image I/O for segmentation workers."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any
from xml.etree import ElementTree


@dataclass(frozen=True)
class TiffMetadata:
    axes: str
    calibration: dict[str, tuple[float, str]]


_MICROMETRES = {
    "µm": 1.0,
    "μm": 1.0,
    "um": 1.0,
    "micrometre": 1.0,
    "micrometer": 1.0,
    "nm": 0.001,
    "mm": 1000.0,
    "m": 1_000_000.0,
}


def read_image(path: Path | str) -> tuple[Any, TiffMetadata | None]:
    path = Path(path)
    if path.suffix.lower() not in {".tif", ".tiff"}:
        import imageio.v3 as iio

        return iio.imread(path), None
    import tifffile

    with tifffile.TiffFile(path) as tif:
        series = tif.series[0]
        calibration = {}
        if tif.ome_metadata:
            pixels = ElementTree.fromstring(tif.ome_metadata).find(".//{*}Pixels")
            if pixels is not None:
                for axis in "XYZ":
                    key = f"PhysicalSize{axis}"
                    if key in pixels.attrib:
                        size = float(pixels.attrib[key])
                        if not isfinite(size) or size <= 0:
                            raise ValueError(
                                f"Physical {axis} size must be finite and positive."
                            )
                        calibration[axis] = (
                            size,
                            pixels.attrib.get(f"{key}Unit", "µm"),
                        )
        return series.asarray(), TiffMetadata(series.axes, calibration)


def physical_spacing(metadata: TiffMetadata | None, axes: str) -> tuple[float, ...]:
    """Return finite positive voxel sizes in micrometres, in the requested order."""
    if metadata is None or not all(axis in metadata.calibration for axis in axes):
        raise ValueError(f"Calibrated OME-TIFF with physical {axes} sizes is required.")
    spacing = []
    for axis in axes:
        size, unit = metadata.calibration[axis]
        if unit not in _MICROMETRES:
            raise ValueError(f"Unsupported physical {axis} size unit {unit!r}.")
        spacing.append(size * _MICROMETRES[unit])
    return tuple(spacing)


def write_scalar_tiff(
    path: Path | str,
    data: Any,
    axes: str,
    *,
    calibration: dict[str, tuple[float, str]],
) -> Path:
    import tifffile

    path = Path(path)
    if path.suffix.lower() not in {".tif", ".tiff"}:
        raise ValueError(
            "Scalar segmentation images must use a .tif or .tiff destination."
        )
    metadata: dict[str, Any] = {"axes": axes}
    for axis, (size, unit) in calibration.items():
        if axis in axes:
            metadata[f"PhysicalSize{axis}"] = size
            metadata[f"PhysicalSize{axis}Unit"] = unit
    path.parent.mkdir(parents=True, exist_ok=True)
    ome = bool(calibration) or path.name.lower().endswith((".ome.tif", ".ome.tiff"))
    tifffile.imwrite(
        path,
        data,
        ome=ome,
        metadata=metadata,
        photometric="minisblack",
        compression="deflate",
    )
    return path


def read_volume(path: Path | str) -> tuple[Any, tuple[float, ...]]:
    image, metadata = read_image(path)
    if metadata is None or metadata.axes != "ZYX":
        raise ValueError(f"{path} must be an explicitly declared ZYX OME-TIFF volume.")
    return image, physical_spacing(metadata, "ZYX")


def registered_volume(
    path: Path | str,
    shape: tuple[int, ...],
    spacing: tuple[float, ...],
) -> Any:
    import numpy as np

    image, actual = read_volume(path)
    if image.shape != shape or not np.allclose(actual, spacing, rtol=1e-5, atol=0):
        raise ValueError(f"{path} must have the same registered ZYX shape and spacing.")
    return image


def write_volume(path: Path | str, data: Any, spacing: tuple[float, ...]) -> Path:
    return write_scalar_tiff(
        path,
        data,
        "ZYX",
        calibration={
            axis: (size, "µm") for axis, size in zip("ZYX", spacing, strict=True)
        },
    )
