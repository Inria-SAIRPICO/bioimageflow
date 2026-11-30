"""Per-slice hysteresis and physical measurements of component shape."""

from pathlib import Path
from typing import Annotated, Any, cast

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

from ._arrays import finite_float, integer_parameter, validate_image
from ._tiff import read_volume, registered_volume, write_volume


def _select_shapes(
    scores: Any,
    gate: Any,
    spacing: tuple[float, ...],
    *,
    low: float,
    high: float,
    min_pixels: int,
    min_length_um: float,
    min_elongation: float,
) -> Any:
    """Grow 8-connected seeds and measure each XY component in physical coordinates."""
    import numpy as np
    from scipy import ndimage as ndi

    connectivity = np.ones((3, 3))
    result = np.zeros(scores.shape, bool)
    for z in range(scores.shape[0]):
        weak = (scores[z] >= low) & gate[z]
        strong = (scores[z] >= high) & gate[z]
        connected = ndi.binary_propagation(strong, mask=weak, structure=connectivity)
        labels, _ = cast(tuple[Any, int], ndi.label(connected, structure=connectivity))
        for label, sl in enumerate(ndi.find_objects(labels), 1):
            if sl is None:
                continue
            local = labels[sl] == label
            yy, xx = np.nonzero(local)
            if len(yy) < min_pixels:
                continue
            covariance = np.cov(np.array([yy * spacing[1], xx * spacing[2]]))
            ev = np.maximum(np.linalg.eigvalsh(covariance), 1e-8)
            elongation = np.sqrt(ev[1] / ev[0])
            length = 4 * np.sqrt(ev[1])
            if elongation >= min_elongation and length >= min_length_um:
                result[z][sl] |= local
    return result


class FilterIntranuclearShapes(ProcessingTool):
    display_name = "Hysteresis and filament shape"
    documentation = "Exclude a physical nuclear rim, grow strong seeds into connected weaker responses, and reject candidates below XY extent and elongation thresholds. Z support is handled by the next tool."
    category = Category.SEGMENTATION
    environment = GENERAL_ENV
    row_consumption = RowConsumption.MAPPED
    tags = ["3d", "intranuclear", "classical"]

    class Inputs(IOModel):
        score: Annotated[
            Path,
            ImageSpec(semantics={Semantic.FEATURE}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Enhancement response", connectable=Connectable.BY_DEFAULT
            ),
        ]
        interior: Annotated[
            Path,
            ImageSpec(semantics={Semantic.BINARY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Nuclear interior", connectable=Connectable.BY_DEFAULT
            ),
        ]
        distance: Annotated[
            Path,
            ImageSpec(semantics={Semantic.FEATURE}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Boundary distance (µm)",
                connectable=Connectable.BY_DEFAULT,
            ),
        ]
        low: Annotated[
            float,
            GUIMeta(
                display_name="Low threshold",
                min=0.001,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 2.0
        high: Annotated[
            float,
            GUIMeta(
                display_name="High threshold",
                min=0.001,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 5.0
        border_um: Annotated[
            float,
            GUIMeta(
                display_name="Exclude nuclear rim (µm)",
                min=0,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 2.4
        min_pixels: Annotated[
            int,
            GUIMeta(
                display_name="Minimum pixels",
                min=2,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 6
        min_length_um: Annotated[
            float,
            GUIMeta(
                display_name="Minimum XY extent (µm)",
                description="Four times the major covariance standard deviation.",
                min=0,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 2.0
        min_elongation: Annotated[
            float,
            GUIMeta(
                display_name="Minimum elongation",
                description="Ratio of principal-axis standard deviations.",
                min=1,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 3.5

    class Outputs(IOModel):
        mask: Annotated[
            Path,
            ImageSpec(semantics={Semantic.BINARY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Per-slice filament candidates",
                connectable=Connectable.BY_DEFAULT,
            ),
        ] = Template("{score.stem}_shape_filtered.ome.tif")

    def process_row(self, arguments: Arguments, *, context: Any = None) -> Any:
        import numpy as np

        low = finite_float(arguments.low, name="low")
        high = finite_float(arguments.high, name="high")
        border = finite_float(arguments.border_um, name="border_um")
        length = finite_float(arguments.min_length_um, name="min_length_um")
        elongation = finite_float(arguments.min_elongation, name="min_elongation")
        minimum_pixels = integer_parameter(
            arguments.min_pixels, name="min_pixels", minimum=2
        )
        if not 0 < low <= high:
            raise ValueError("Require 0 < low <= high.")
        if border < 0 or length < 0 or elongation < 1:
            raise ValueError(
                "Require non-negative border and extent, and elongation >= 1."
            )
        score, spacing = read_volume(arguments.score)
        score = validate_image(score, name="score", dimensions=(3,))
        gate = registered_volume(arguments.interior, score.shape, spacing) > 0
        depth = validate_image(
            registered_volume(arguments.distance, score.shape, spacing),
            name="distance",
            dimensions=(3,),
        )
        if border > 0:
            gate &= depth > border
        mask = _select_shapes(
            score,
            gate,
            spacing,
            low=low,
            high=high,
            min_pixels=minimum_pixels,
            min_length_um=length,
            min_elongation=elongation,
        )
        return self.Outputs(
            mask=write_volume(arguments.mask, mask.astype(np.uint8), spacing)
        )
