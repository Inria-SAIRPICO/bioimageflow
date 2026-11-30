# Intranuclear filament candidates

This workflow starts from a calibrated multichannel OME-TIFF.
It uses I/O Tools 0.4.0 or later and Segmentation Tools 0.5.0 or later.
Select the nuclear and target fluorescence channels separately with `SelectChannel`, specifying the source layout and each zero-based channel index.
The workflow requires registered scalar `ZYX` volumes with physical X, Y, and Z sizes.

1. Connect the nuclear intensity volume to `Cellpose3`.
   A reference recipe uses `model_type="nuclei"`, `do_3D=True`, `xy_downsample=4`, `diameter=136`, and `anisotropy_from_metadata=True`.
   Set `normalization="global_percentiles"`, `percentile_low=1`, `percentile_high=99.9`, `clip_normalized=True`, `min_size=128`, `flow3D_smooth=1`, `resample=False`, and `cellprob_threshold=0`.
   Diameter is in native XY pixels and minimum size is on the reduced inference grid.
2. Connect the target fluorescence and nucleus labels to `EnhanceIntranuclearVolume`.
   Use `method="tophat"` for the reference recipe, or `method="ridge"` for the multiscale Hessian option.
   The top-hat response uses a Gaussian sigma of 0.65 native XY pixels and a disk radius of `max(2, round(0.85 / XY_spacing_um))`.
   For each nucleus and slice, the tool fills internal holes and estimates noise from the high-frequency residual in the interior.
   The outputs are a noise-normalized feature image, the interior mask, and a boundary-distance feature image in micrometres.
3. Connect those outputs to `FilterIntranuclearShapes`.
   The reference parameters are `low=2`, `high=5`, `border_um=2.4`, `min_pixels=6`, `min_length_um=2`, and `min_elongation=3.5`.
   Hysteresis grows strong seeds into 8-connected weaker pixels in each XY slice.
   The physical extent is four times the major covariance standard deviation, and elongation is the ratio of principal-axis standard deviations.
4. Connect the candidate mask, nucleus labels, and target intensity to `GroupIntranuclearCandidates`.
   The reference uses `min_slices=2` and `link_xy_um=0.5`.
   Adjacent-slice linking uses XY square dilations and 26-connected groups. Only pixels from the input candidate mask are retained in the output.
   Outputs include calibrated binary and group-label TIFFs, a CSV with geometric measurements, and a raw/overlay montage.

The reference settings were calibrated for a particular acquisition and may need adjustment for other samples.
Group membership is geometric and group counts do not establish biological structure counts.
