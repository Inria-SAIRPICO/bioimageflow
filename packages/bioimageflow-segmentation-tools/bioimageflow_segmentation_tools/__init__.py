"""BioImageFlow segmentation tools."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cellpose_sam import CellposeSAM as CellposeSAM
    from .cellpose_v3 import Cellpose3 as Cellpose3
    from .classical import DistanceWatershedSegment as DistanceWatershedSegment
    from .classical import FilterLabels as FilterLabels
    from .classical import LocalThresholdSegment as LocalThresholdSegment
    from .classical import OtsuThresholdSegment as OtsuThresholdSegment
    from .classical import PostprocessLabels as PostprocessLabels
    from .classical import SplitTouchingObjects as SplitTouchingObjects
    from .classical import ThresholdSegment as ThresholdSegment
    from .classical import WatershedSegment as WatershedSegment
    from .instanseg_segmenter import InstanSegSegment as InstanSegSegment
    from .intranuclear_candidates import GroupIntranuclearCandidates as GroupIntranuclearCandidates
    from .intranuclear_enhancement import EnhanceIntranuclearVolume as EnhanceIntranuclearVolume
    from .intranuclear_shape_filter import FilterIntranuclearShapes as FilterIntranuclearShapes
    from .nagini3d_segmenter import Nagini3DSegment as Nagini3DSegment
    from .stardist_segmenter import StarDistSegmenter as StarDistSegmenter


_EXPORTS = {
    "CellposeSAM": ("cellpose_sam", "CellposeSAM"),
    "Cellpose3": ("cellpose_v3", "Cellpose3"),
    "DistanceWatershedSegment": ("classical", "DistanceWatershedSegment"),
    "FilterLabels": ("classical", "FilterLabels"),
    "InstanSegSegment": ("instanseg_segmenter", "InstanSegSegment"),
    "GroupIntranuclearCandidates": ("intranuclear_candidates", "GroupIntranuclearCandidates"),
    "EnhanceIntranuclearVolume": ("intranuclear_enhancement", "EnhanceIntranuclearVolume"),
    "FilterIntranuclearShapes": ("intranuclear_shape_filter", "FilterIntranuclearShapes"),
    "LocalThresholdSegment": ("classical", "LocalThresholdSegment"),
    "Nagini3DSegment": ("nagini3d_segmenter", "Nagini3DSegment"),
    "OtsuThresholdSegment": ("classical", "OtsuThresholdSegment"),
    "PostprocessLabels": ("classical", "PostprocessLabels"),
    "SplitTouchingObjects": ("classical", "SplitTouchingObjects"),
    "StarDistSegmenter": ("stardist_segmenter", "StarDistSegmenter"),
    "ThresholdSegment": ("classical", "ThresholdSegment"),
    "WatershedSegment": ("classical", "WatershedSegment"),
}

__all__ = [
    "CellposeSAM",
    "Cellpose3",
    "DistanceWatershedSegment",
    "FilterLabels",
    "InstanSegSegment",
    "GroupIntranuclearCandidates",
    "EnhanceIntranuclearVolume",
    "FilterIntranuclearShapes",
    "LocalThresholdSegment",
    "Nagini3DSegment",
    "OtsuThresholdSegment",
    "PostprocessLabels",
    "SplitTouchingObjects",
    "StarDistSegmenter",
    "ThresholdSegment",
    "WatershedSegment",
]


def __getattr__(name: str) -> Any:
    # Keep model families independent at import time; their incompatible ML
    # runtimes are imported only when the selected tool runs in its environment.
    try:
        module_name, attribute_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    module = import_module(f".{module_name}", __name__)
    value = getattr(module, attribute_name)
    globals()[name] = value
    return value
