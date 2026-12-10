# Native-depth motion synthesis

Patch 0181 extends the Linux/Windows plezy-pme vector filter, including their
FEL source stacks. `engine=vectors:full-resolution=yes` requires the OpenCL
native YUV implementation. It accepts progressive 24/30 fps planar YUV up to
4096×2160, preserves 8–16-bit precision and color metadata, and uses forward /
backward motion consistency to avoid blending incompatible pixels. Hardware
copy formats are converted to a matching planar representation by MPV.

Missing OpenCL, unsupported frames, scene cuts, nonuniform cadence and kernel
failures preserve source frames. Per-frame Dolby Vision values must be
reconstructed into a common image domain before synthesis; that integration
is not claimed here. Native DV HDMI signaling is outside this filter.

`letterbox=yes` fits cropped SDR Neural input to the existing tensor, applies
the same transform to motion vectors, and crops the output before restoring
source dimensions. It avoids stretching and exposes the actual tensor and
active-content dimensions in filter metadata. Model quality/performance is
not inferred from the source resolution.

## Reproducible checks

- Resolve a patched tree with `scripts/patches.py fetch-pinned mpv linux PATH`.
- Run `bash scripts/test_pme_native_depth.sh PATH`. This executes the exact
  kernel arithmetic as C, including UHD 12-bit, cropped UHD 16-bit, pan midpoint,
  inconsistent flow, stride/bounds and cropped/tall model geometry.
- The OpenCL source can be compiled with `clang -x cl -cl-std=CL1.1 -Werror
  -fsyntax-only PATH/video/filter/plezy_pme/motion_kernels.cl`.
- Run `python3 scripts/patches.py check` and `bash scripts/test_patches.sh`.

The source tests do not establish target-GPU throughput or picture fidelity.
A release must rebuild libmpv and measure actual generated-frame rate, deadline
misses, A/V sync, gradients, cuts and occlusions on each output chain. Existing
binary packages do not gain this ABI until rebuilt and published.
