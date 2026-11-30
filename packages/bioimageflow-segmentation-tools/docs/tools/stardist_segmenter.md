# StarDistSegmenter

`StarDistSegmenter` wraps StarDist 2D and 3D pretrained models for star-convex nuclei or cell-like objects.
It supports 2D fluorescence models, an H&E RGB model, and the pretrained `3D_demo` fluorescence model through `StarDist3D`.
Outputs are a UInt32 label TIFF `mask` and `object_count`, the number of distinct positive label IDs.

## Model Selection and Layout

`model_name` determines the spatial dimensionality.
The default `2D_versatile_fluo`, `2D_paper_dsb2018`, and `2D_versatile_he` retain their 2D behavior.
Select `model_name="3D_demo"` for volumetric segmentation with consistent object IDs across Z slices.
This is the demonstration model registered by [StarDist 0.9.2](https://github.com/stardist/stardist/blob/0.9.2/stardist/models/__init__.py); assess its suitability for your imaging domain and voxel sampling.
The wrapper does not resample volumes or adjust the model's trained anisotropy automatically.

For 2D fluorescence, use YX grayscale, CYX with `channel_axis="first"`, or YXC with `channel_axis="last"`.
For 3D fluorescence, use ZYX grayscale, CZYX with channels first, or ZYXC with channels last.
For channel images or volumes, `channel` selects the zero-based fluorescence channel before normalization and inference.
Grayscale images and volumes require `channel=0`.
The H&E model requires RGB or RGBA on the declared channel axis and ignores `channel`.
Time series must be split into individual volumes before segmentation.

Normalization uses `normalize_low` and `normalize_high` percentiles across all spatial axes: YX in 2D and ZYX in 3D.
Optional `prob_thresh` and `nms_thresh` override the pretrained model's prediction thresholds.
The output shape matches the spatial shape of the selected image or volume.

## Minimal Examples

```python
from bioimageflow_segmentation_tools import StarDistSegmenter

stardist = StarDistSegmenter()(
    input_image="nuclei.tif",
    model_name="2D_versatile_fluo",
)

volume = StarDistSegmenter()(
    input_image="nuclei_zyx.tif",
    model_name="3D_demo",
)
```

## Model Reuse

Each worker-side `StarDistSegmenter` instance lazily caches one model by `model_name`.
Repeated rows and retained-engine executions with the same model reuse its weights even when channel, prediction-threshold, or normalization settings change.
Changing `model_name`, including switching between 2D and 3D, replaces the cached model, and `clear_model_cache()` releases the current-process reference explicitly.
Invalid probability and NMS thresholds are refused before model acquisition, including on the first call.
Applications can invalidate the remote worker cache by stopping the `segmentation-stardist` environment.

## Dependencies and Failure Modes

BioImageFlow core APIs, TensorFlow, StarDist 0.9.2, csbdeep normalization, imageio, NumPy, and tifffile run in the isolated environment.
Objects should be reasonably star-convex and match the selected pretrained model's domain.
Missing dependencies, unsupported shapes, out-of-range channels, model download/cache failures, memory limits, and poor normalization percentiles can fail execution or produce poor labels.
