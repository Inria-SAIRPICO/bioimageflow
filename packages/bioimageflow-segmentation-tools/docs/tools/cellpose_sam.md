# CellposeSAM

`CellposeSAM` segments 2D images or 3D volumes with Cellpose-SAM and writes a UInt32 label TIFF plus a distinct-label `cell_count`.
The `pretrained_model` input is passed to `CellposeModel(pretrained_model=...)` and defaults to `cpsam_v2`, matching Cellpose 4.2.1.1.

## Image Layout and 3D Segmentation

`do_3D=False` preserves the default 2D behavior: YX grayscale images, CYX with `channel_axis="first"`, or YXC with `channel_axis="last"`.
Set `do_3D=True` for ZYX grayscale volumes, CZYX with channels first, or ZYXC with channels last.
The declared channel axis must contain one to four channels.
The output volume has shape ZYX and consistent object IDs across slices.
Time series must be split into individual volumes before segmentation.

`anisotropy` is the Z voxel spacing divided by XY pixel spacing, defaults to 1.0, and must be finite and positive.
For example, 1 µm Z spacing and 0.4 µm XY spacing require `anisotropy=2.5`.
This parameter is used only in 3D mode.
`diameter` is measured in XY pixels; 0 uses the model default without an explicit diameter rescaling request.
Cellpose's 3D algorithm does not use `flow_threshold`; `cellprob_threshold` applies in both modes.
See the upstream [3D segmentation guide](https://cellpose.readthedocs.io/en/latest/do3d.html) for model behavior and sampling guidance.

```python
from bioimageflow_segmentation_tools import CellposeSAM

volume = CellposeSAM()(
    input_image="cells_zyx.tif",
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

Each worker-side `CellposeSAM` instance lazily caches one model by `pretrained_model`.
Repeated rows and retained-engine executions with the same model reuse its weights even when dimensionality, diameter, or threshold settings change.
Changing `pretrained_model` replaces the cached model, and `clear_model_cache()` releases the current-process reference explicitly.
Applications can invalidate the remote worker cache by stopping the `segmentation-cellpose-sam` environment.

The package import and schema tests stay lightweight because Cellpose is imported only when a model is acquired.
Runtime tests use deterministic fake modules first and real model execution only behind `complete` and `model_runtime` markers.
