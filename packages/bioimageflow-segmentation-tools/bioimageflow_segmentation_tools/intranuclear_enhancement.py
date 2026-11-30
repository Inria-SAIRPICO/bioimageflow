"""Noise-normalized XY enhancement and nuclear boundary maps."""

from pathlib import Path
from typing import Annotated, Any, Literal

from bioimageflow_core import (
    Arguments,
    Category,
    Connectable,
    GENERAL_ENV,
    GUIMeta,
    IOModel,
    ImageSpec,
    Layout,
    ProcessingTool,
    RowConsumption,
    Semantic,
    Template,
)

from ._arrays import validate_image, validate_labels
from ._tiff import read_volume, registered_volume, write_volume


def _features(
    image: Any, nuclei: Any, spacing: tuple[float, ...], method: str
) -> tuple[Any, Any, Any]:
    """Measure XY responses and noise independently within each nucleus and slice."""
    import numpy as np
    from scipy import ndimage as ndi
    from skimage.morphology import disk, white_tophat

    gaussian_filter: Any = ndi.gaussian_filter
    scales_um = (0.17, 0.26, 0.35)
    border_um = 0.25
    if not np.isclose(spacing[1], spacing[2]):
        raise ValueError("This implementation requires equal X and Y spacing")
    sy = spacing[1]
    score = np.zeros(image.shape, np.float32)
    gate = np.zeros(image.shape, bool)
    depth = np.zeros(image.shape, np.float32)
    pad = max(12, int(np.ceil(max(scales_um) / sy * 4)))
    footprint = disk(max(2, round(0.85 / sy)))
    for z in range(image.shape[0]):
        plane = nuclei[z]
        for label in np.unique(plane):
            if label == 0:
                continue
            yy, xx = np.nonzero(plane == label)
            if len(yy) < 30:
                continue
            y0, y1 = max(0, yy.min() - pad), min(image.shape[1], yy.max() + pad + 1)
            x0, x1 = max(0, xx.min() - pad), min(image.shape[2], xx.max() + pad + 1)
            roi = np.s_[y0:y1, x0:x1]
            region = ndi.binary_fill_holes(plane[roi] == label)
            distance: Any = ndi.distance_transform_edt(region, sampling=(sy, sy))
            inside = distance > border_um
            if inside.sum() < 30:
                continue
            raw = image[z][roi].astype(np.float32)
            residual = raw - gaussian_filter(raw, 0.8)
            values = residual[inside]
            noise = max(
                float(1.4826 * np.median(np.abs(values - np.median(values)))), 1.0
            )
            if method == "tophat":
                smoothed = gaussian_filter(raw, 0.65)
                response = np.asarray(white_tophat(smoothed, footprint=footprint)) / noise
            else:
                response = np.zeros(raw.shape, np.float32)
                for scale_um in scales_um:
                    sigma = scale_um / sy
                    hxx = gaussian_filter(raw, sigma, order=(0, 2)) * sigma**2
                    hyy = gaussian_filter(raw, sigma, order=(2, 0)) * sigma**2
                    hxy = gaussian_filter(raw, sigma, order=(1, 1)) * sigma**2
                    delta = np.sqrt((hxx - hyy) ** 2 + 4 * hxy * hxy)
                    e1, e2 = (hxx + hyy - delta) / 2, (hxx + hyy + delta) / 2
                    large = np.where(np.abs(e1) >= np.abs(e2), e1, e2)
                    small = np.where(np.abs(e1) >= np.abs(e2), e2, e1)
                    ratio = np.abs(small) / (np.abs(large) + 1e-6)
                    score = (
                        np.maximum(-large, 0)
                        * np.exp(-0.5 * (ratio / 0.5) ** 2)
                        / noise
                    )
                    response = np.maximum(response, score)
            score[z][roi] = np.maximum(score[z][roi], response * inside)
            gate[z][roi] |= inside
            depth[z][roi] = np.maximum(depth[z][roi], distance)
        if z % 10 == 0:
            print(f"Classical features: slice {z}/{image.shape[0] - 1}", flush=True)
    return score, gate, depth


class EnhanceIntranuclearVolume(ProcessingTool):
    display_name = "Intranuclear enhancement"
    documentation = "Enhance thin bright intranuclear structures using noise-normalized white top-hat or multiscale Hessian filtering. Computes a filled nuclear interior and physical boundary distance. No learned weights or annotation coordinates."
    category = Category.SEGMENTATION
    environment = GENERAL_ENV
    row_consumption = RowConsumption.MAPPED
    tags = ["3d", "intranuclear", "classical"]

    class Inputs(IOModel):
        input_image: Annotated[
            Path,
            ImageSpec(semantics={Semantic.INTENSITY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Filament channel (ZYX)",
                connectable=Connectable.BY_DEFAULT,
            ),
        ]
        nuclei: Annotated[
            Path,
            ImageSpec(semantics={Semantic.LABEL}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="3D nucleus labels", connectable=Connectable.BY_DEFAULT
            ),
        ]
        method: Annotated[
            Literal["tophat", "ridge"],
            GUIMeta(display_name="Enhancement method", connectable=Connectable.NEVER),
        ] = "tophat"

    class Outputs(IOModel):
        score: Annotated[
            Path,
            ImageSpec(semantics={Semantic.FEATURE}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Noise-normalized response",
                connectable=Connectable.BY_DEFAULT,
            ),
        ] = Template("{input_image.stem}_enhancement.ome.tif")
        interior: Annotated[
            Path,
            ImageSpec(semantics={Semantic.BINARY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Nuclear interior", connectable=Connectable.BY_DEFAULT
            ),
        ] = Template("{input_image.stem}_nuclear_interior.ome.tif")
        distance: Annotated[
            Path,
            ImageSpec(semantics={Semantic.FEATURE}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Distance from nucleus boundary (µm)",
                connectable=Connectable.BY_DEFAULT,
            ),
        ] = Template("{input_image.stem}_nuclear_distance.ome.tif")

    def process_row(self, arguments: Arguments, *, context: Any = None) -> Any:
        import numpy as np

        method = arguments.method
        if method not in {"tophat", "ridge"}:
            raise ValueError("method must be 'tophat' or 'ridge'.")
        image, spacing = read_volume(arguments.input_image)
        image = validate_image(image, name="input_image", dimensions=(3,))
        nuclei = validate_labels(
            registered_volume(arguments.nuclei, image.shape, spacing),
            dimensions=(3,),
        )
        score, interior, distance = _features(image, nuclei, spacing, method)
        return self.Outputs(
            score=write_volume(arguments.score, score, spacing),
            interior=write_volume(
                arguments.interior, interior.astype(np.uint8), spacing
            ),
            distance=write_volume(arguments.distance, distance, spacing),
        )
