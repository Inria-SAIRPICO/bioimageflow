# bioimageflow-segmentation-tools

`bioimageflow-segmentation-tools` contains segmentation wrappers for classical
threshold/watershed workflows and optional deep-learning models. It is the
package to install when a workflow needs label images from intensity,
probability, or binary inputs.

Package discovery requires only `bioimageflow-core`.
Classical tool runtime environments provide ImageIO, NumPy, SciPy, scikit-image, and tifffile where file-format handling needs it.
Cellpose, StarDist, TensorFlow, and other model-runtime dependencies live in isolated `EnvironmentSpec` environments and are imported inside `process_row`, so graph construction and schema tests remain lightweight.
Default label-output paths use TIFF so label IDs are not written to an unsuitable lossy input format.

## Tools

- [ThresholdSegment](tools/threshold_segment.md): threshold and connected
  component labeling.
- [OtsuThresholdSegment](tools/otsu_threshold_segment.md): global Otsu thresholding
  with connected-component labeling.
- [LocalThresholdSegment](tools/local_threshold_segment.md): Sauvola adaptive
  thresholding with connected-component labeling.
- [WatershedSegment](tools/watershed_segment.md): marker-controlled foreground
  splitting.
- [DistanceWatershedSegment](tools/distance_watershed_segment.md): marker-free
  distance-transform watershed.
- [SplitTouchingObjects](tools/split_touching_objects.md): split clumped label masks
  with distance watershed semantics.
- [FilterLabels](tools/filter_labels.md): filter labels by area, border contact,
  intensity, and shape.
- [PostprocessLabels](tools/postprocess_labels.md): minimum-size filtering and
  sequential relabeling.
- [Cellpose3](tools/cellpose3.md): Cellpose v3 pretrained model wrapper.
- [CellposeSAM](tools/cellpose_sam.md): Cellpose-SAM model wrapper.
- [StarDistSegmenter](tools/stardist_segmenter.md): StarDist 2D pretrained
  model wrapper.
- [InstanSegSegment](tools/instanseg_segmenter.md): nuclei or cell segmentation with a named or local model.
- [Nagini3DSegment](tools/nagini3d_segmenter.md): volumetric labels, probabilities, parametric surfaces, and curvature.

## Calibrated volume segmentation

- [Intranuclear filament candidates](workflows/intranuclear_filament_candidates.md): controlled Cellpose 3D nuclear segmentation and classical enhancement, shape filtering, and candidate grouping.

## Demo Workflow

- [BBBC038 segmentation benchmark](workflows/bbbc038_segmentation_benchmark.md):
  comparison of Cellpose v3, Cellpose-SAM, StarDist, InstanSeg, and a classical branch on BBBC038-style nuclei masks.
- [InstanSeg cell segmentation](workflows/instanseg_cell_segmentation.md): cell masks and region measurements.
- [NAGINI-3D CAPS segmentation](workflows/nagini3d_caps_segmentation.md): volumetric segmentation and surface-curvature summaries.

## NAGINI-3D License

The third-party `nagini3D` runtime is AGPL-3.0 and is installed only inside its isolated execution environment.
Review that license before distributing an environment containing NAGINI-3D; weights and datasets are not bundled.

## Tests and Demo Data

Run package tests with:

```bash
uv run pytest packages/bioimageflow-segmentation-tools/tests
```

Fast tests execute the classical tools on small local fixtures and verify that heavy tools build workflow graphs without importing model dependencies.
Optional model-runtime validation should be marked `complete`, `wetlands`, and `model_runtime`; public datasets additionally use `public_data` and define expected object-count or benchmark ranges.
