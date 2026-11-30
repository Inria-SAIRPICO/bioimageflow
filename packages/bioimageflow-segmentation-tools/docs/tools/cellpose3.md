# Cellpose3

`Cellpose3` wraps Cellpose v3 pretrained models such as `cyto3` and `nuclei`.
It segments 2D images or 3D volumes and writes a UInt32 label TIFF plus `cell_count`, the number of distinct positive label IDs.
The isolated environment keeps `cellpose==3.1.1.1`, preserving the faster pre-SAM model implementation.
That version supports true volumetric segmentation through [`do_3D`](https://cellpose.readthedocs.io/en/v3.1.1.1/api.html).

## Image Layout and 3D Segmentation

`do_3D=False` is the default and preserves 2D behavior: inputs are YX grayscale, CYX with `channel_axis="first"`, or YXC with `channel_axis="last"`.
Set `do_3D=True` for ZYX grayscale volumes, CZYX with channels first, or ZYXC with channels last.
The returned label volume has shape ZYX, with object IDs shared across slices.
The mode explicitly distinguishes a ZYX stack from a 2D channel image, including stacks with only three or four slices.
Time series are not supported; split them into individual volumes before segmentation.

For grayscale images and volumes, use `channel=0` and `nuclear_channel=0`.
For channel images, the existing Cellpose selectors apply: 0 means grayscale/no nuclear channel, and 1, 2, or 3 select channels.
The declared channel axis must contain one to four channels.

`anisotropy` is the Z voxel spacing divided by XY pixel spacing and defaults to 1.0.
For example, use 2.5 for 1 µm Z spacing and 0.4 µm XY spacing.
It must be finite and positive and is used only in 3D mode.
`diameter` is the approximate object diameter in XY pixels; 0 requests size estimation in 2D and the model default diameter in 3D, where automatic size estimation is unavailable.
`flow_threshold` is passed through but is unused by Cellpose's 3D algorithm; `cellprob_threshold` applies in both modes.

## Minimal Examples

```python
from bioimageflow_segmentation_tools import Cellpose3

cellpose = Cellpose3()(input_image="cells.tif", model_type="cyto3", diameter=25.0)

volume = Cellpose3()(
    input_image="cells_zyx.tif",
    model_type="cyto3",
    do_3D=True,
    diameter=25.0,
    anisotropy=2.5,
)
```

## Inference grid and normalization

`xy_downsample` defaults to 1 and block-averages only X and Y.
Both XY sizes must divide evenly by the factor.
`diameter` and explicit `anisotropy` refer to the native input grid.
The wrapper divides both by the factor before 3D inference, and divides diameter by the factor in 2D as well.
Set `anisotropy_from_metadata=True` in 3D to derive the native ratio from OME-TIFF with positive calibrated Z, Y, and X sizes and equal physical XY spacing.
Explicit axes in the TIFF must agree with the chosen input layout.

`normalization` can be `runtime` (default), `disabled`, or `global_percentiles`.
The global mode computes `percentile_low` and `percentile_high` independently for each channel over all spatial samples after pooling.
The values must be finite and satisfy `0 ≤ low < high ≤ 100`.
The wrapper subtracts the lower percentile and divides by the greater of the percentile range and 1, so a constant image becomes zero.
`clip_normalized=True` clamps these values to 0–1.
Global mode disables Cellpose normalization so the result is not normalized twice.

`min_size` is measured in pixels (2D) or voxels (3D) on the inference grid.
`flow3D_smooth` passes a Gaussian sigma in the runtime's flow-grid coordinates.
`resample` controls Cellpose runtime resampling independently of the wrapper's nearest-neighbor XY label restoration.
UInt32 TIFF output always uses the native grid and carries available OME voxel sizes and units.

## Model Reuse

Each worker-side `Cellpose3` instance lazily caches one model by `model_type`.
Repeated rows and retained-engine executions with the same model reuse its weights even when dimensionality, diameter, channel, or threshold settings change.
Changing `model_type` replaces the cached model, and `clear_model_cache()` releases the current-process reference explicitly.
Applications can invalidate the remote worker cache by stopping the `segmentation-cellpose-v3` environment.

## Dependencies and Failure Modes

BioImageFlow core APIs, Cellpose 3.1.1.1, imageio, NumPy, packaging, and tifffile run in the isolated environment.
Cellpose is imported lazily when a model is acquired; package discovery and graph construction do not import it.
Missing dependencies, invalid model names, incompatible layouts or channels, invalid parameters, GPU or memory limits, and unreadable inputs can fail execution.
