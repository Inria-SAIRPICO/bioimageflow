"""Adjacent-slice persistence, geometric grouping, and candidate inspection."""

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

from ._arrays import finite_float, integer_parameter, validate_image, validate_labels
from ._tiff import read_volume, registered_volume, write_volume


class GroupIntranuclearCandidates(ProcessingTool):
    display_name = "3D support and filament candidates"
    documentation = "Require neighboring-slice support, group nearby detections without painting dilation voxels, and export native-grid masks, candidate measurements, and a raw/overlay review for every nucleus. Group counts are geometric candidates, not validated biological counts."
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
            GUIMeta(display_name="3D nuclei", connectable=Connectable.BY_DEFAULT),
        ]
        candidates: Annotated[
            Path,
            ImageSpec(semantics={Semantic.BINARY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Per-slice candidates", connectable=Connectable.BY_DEFAULT
            ),
        ]
        min_slices: Annotated[
            int,
            GUIMeta(
                display_name="Minimum supported slices",
                min=1,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 2
        link_xy_um: Annotated[
            float,
            GUIMeta(
                display_name="XY linking radius (µm)",
                min=0,
                connectable=Connectable.NOT_BY_DEFAULT,
            ),
        ] = 0.5

    class Outputs(IOModel):
        mask: Annotated[
            Path,
            ImageSpec(semantics={Semantic.BINARY}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="Final filament mask", connectable=Connectable.BY_DEFAULT
            ),
        ] = Template("{input_image.stem}_filaments.ome.tif")
        labels: Annotated[
            Path,
            ImageSpec(semantics={Semantic.LABEL}, layouts={Layout.VOLUMETRIC}),
            GUIMeta(
                display_name="3D candidate groups", connectable=Connectable.BY_DEFAULT
            ),
        ] = Template("{input_image.stem}_filament_groups.ome.tif")
        table: Annotated[Path, GUIMeta(display_name="Candidate measurements")] = (
            Template("{input_image.stem}_filament_candidates.csv")
        )
        preview: Annotated[
            Path,
            ImageSpec(semantics={Semantic.INTENSITY}, layouts={Layout.PLANAR_CHANNEL}),
            GUIMeta(display_name="Filament review montage"),
        ] = Template("{input_image.stem}_filament_review.png")
        candidate_count: Annotated[
            int, GUIMeta(display_name="Geometric candidate groups")
        ]
        foreground_voxels: Annotated[int, GUIMeta(display_name="Filament voxels")]

    def process_row(self, arguments: Arguments, *, context: Any = None) -> Any:
        import numpy as np

        min_slices = integer_parameter(
            arguments.min_slices, name="min_slices", minimum=1
        )
        link_xy = finite_float(arguments.link_xy_um, name="link_xy_um")
        if link_xy < 0:
            raise ValueError("link_xy_um must be non-negative.")
        raw, spacing = read_volume(arguments.input_image)
        raw = validate_image(raw, name="input_image", dimensions=(3,))
        nuclei = validate_labels(
            registered_volume(arguments.nuclei, raw.shape, spacing),
            dimensions=(3,),
        )
        candidate = registered_volume(arguments.candidates, raw.shape, spacing)
        result, labels = _link_candidates(
            candidate > 0, spacing[1], link_xy, min_slices
        )
        ids = np.unique(labels[result])
        table = Path(arguments.table)
        preview = Path(arguments.preview)
        _write_measurements(table, labels, ids, nuclei, spacing)
        _write_preview(preview, raw, nuclei, result)
        return self.Outputs(
            mask=write_volume(arguments.mask, result.astype(np.uint8), spacing),
            labels=write_volume(arguments.labels, labels, spacing),
            table=table,
            preview=preview,
            candidate_count=len(ids),
            foreground_voxels=int(result.sum()),
        )


def _link_candidates(
    result: Any,
    y_spacing: float,
    link_xy: float,
    min_slices: int,
) -> tuple[Any, Any]:
    import numpy as np
    from scipy import ndimage as ndi

    radius = max(1, round(link_xy / y_spacing))
    window = (1, 2 * radius + 1, 2 * radius + 1)
    connectivity = np.ones((3, 3, 3))
    linked, count = cast(
        tuple[Any, int],
        ndi.label(
            ndi.maximum_filter(result, size=window),
            structure=connectivity,
        ),
    )
    if min_slices > 1:
        keep = np.zeros(count + 1, bool)
        for identifier, slices in enumerate(ndi.find_objects(linked), 1):
            if slices is not None and slices[0].stop - slices[0].start >= min_slices:
                keep[identifier] = True
        result = result & keep[linked]
        linked, _ = cast(
            tuple[Any, int],
            ndi.label(
                ndi.maximum_filter(result, size=window),
                structure=connectivity,
            ),
        )
    return result, np.where(result, linked, 0).astype(np.uint32)


def _write_measurements(
    path: Path,
    labels: Any,
    ids: Any,
    nuclei: Any,
    spacing: tuple[float, ...],
) -> None:
    import csv

    import numpy as np

    fields = [
        "candidate_group",
        "nucleus_id",
        "voxels",
        "volume_um3",
        "z_min",
        "z_max",
        "x_centroid",
        "y_centroid",
        "z_centroid",
    ]
    voxel_volume = float(np.prod(spacing))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for identifier in ids:
            zz, yy, xx = np.nonzero(labels == identifier)
            nuclear_ids, counts = np.unique(nuclei[zz, yy, xx], return_counts=True)
            writer.writerow(
                {
                    "candidate_group": int(identifier),
                    "nucleus_id": int(nuclear_ids[counts.argmax()]),
                    "voxels": len(zz),
                    "volume_um3": len(zz) * voxel_volume,
                    "z_min": int(zz.min()),
                    "z_max": int(zz.max()),
                    "x_centroid": float(xx.mean()),
                    "y_centroid": float(yy.mean()),
                    "z_centroid": float(zz.mean()),
                }
            )


def _write_preview(path: Path, raw: Any, nuclei: Any, result: Any) -> None:
    import numpy as np
    from PIL import Image, ImageDraw

    nuclear_ids = np.unique(nuclei)
    nuclear_ids = nuclear_ids[nuclear_ids > 0]
    montage = Image.new("RGB", (680, max(1, len(nuclear_ids)) * 355), (20, 20, 20))
    draw = ImageDraw.Draw(montage)
    for row, nucleus in enumerate(nuclear_ids):
        support = nuclei == nucleus
        volumes = np.sum(result & support, axis=(1, 2))
        z = (
            int(volumes.argmax())
            if volumes.any()
            else int(support.sum(axis=(1, 2)).argmax())
        )
        yy, xx = np.nonzero(support[z])
        pad = 15
        y0, y1 = max(0, int(yy.min()) - pad), min(raw.shape[1], int(yy.max()) + pad + 1)
        x0, x1 = max(0, int(xx.min()) - pad), min(raw.shape[2], int(xx.max()) + pad + 1)
        crop = raw[z, y0:y1, x0:x1].astype(float)
        lo, hi = np.percentile(crop, [2, 98])
        gray = np.asarray(
            255 * np.clip((crop - lo) / max(hi - lo, 1), 0, 1) ** 0.7, dtype=np.uint8
        )
        rgb = np.repeat(gray[..., None], 3, axis=2).astype(float)
        mask = result[z, y0:y1, x0:x1]
        rgb[mask] = rgb[mask] * 0.25 + np.array([255, 0, 200]) * 0.75
        left = Image.fromarray(gray).convert("RGB")
        right = Image.fromarray(rgb.astype(np.uint8))
        left.thumbnail((320, 320))
        right.thumbnail((320, 320))
        montage.paste(left, (10, row * 355 + 20))
        montage.paste(right, (345, row * 355 + 20))
        draw.text(
            (10, row * 355 + 3),
            f"Nucleus {int(nucleus)} / slice {z} (zero-based)",
            fill="white",
        )
        draw.text(
            (10, row * 355 + 340),
            "Raw                                       Filaments (magenta)",
            fill="white",
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    montage.save(path)
