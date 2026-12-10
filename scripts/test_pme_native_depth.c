// Compile and execute the exact OpenCL kernel logic as C for deterministic
// pixel qualification without requiring a graphics device in the build host.
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static size_t invocation;
static size_t get_global_id(unsigned dimension) { assert(dimension == 0); return invocation; }
#define PZ_MOTION_HOST_TEST
#include "plezy_pme/motion_kernels.cl"
#include "plezy_pme/opencl_motion.h"

static void write_sample(unsigned char *p, size_t i, int bytes, unsigned value) {
    p[i * bytes] = (unsigned char)value;
    if (bytes == 2) p[i * bytes + 1] = (unsigned char)(value >> 8);
}
static void native_depth_identity(int width, int height, int bits, int xs, int ys) {
    const int bytes = bits > 8 ? 2 : 1;
    const size_t samples = (size_t)width * height + 2 * ((width + (1 << xs) - 1) >> xs) * ((height + (1 << ys) - 1) >> ys);
    const size_t blocks = (size_t)((width + 31) / 32) * ((height + 31) / 32);
    unsigned char *a = malloc(samples * bytes), *out = malloc(samples * bytes);
    PzFlow *f = calloc(blocks, sizeof(*f)), *b = calloc(blocks, sizeof(*b));
    assert(a && out && f && b);
    for (size_t i = 0; i < samples; i++) write_sample(a, i, bytes, (unsigned)(i * 37) & ((1u << bits) - 1u));
    memset(out, 0, samples * bytes);
    for (invocation = 0; invocation < samples; invocation++)
        pz_motion_warp(a, a, out, f, b, width, height, xs, ys, bytes, bits, 0.37f);
    assert(memcmp(a, out, samples * bytes) == 0);
    free(a); free(out); free(f); free(b);
}
static void translation_midpoint(void) {
    enum { W = 256, H = 128, SHIFT = 8 };
    const size_t samples = W * H * 3 / 2, blocks = W / 32 * H / 32;
    unsigned char *a = calloc(samples, 1), *b = calloc(samples, 1), *out = calloc(samples, 1);
    PzFlow *f = calloc(blocks, sizeof(*f)), *r = calloc(blocks, sizeof(*r));
    assert(a && b && out && f && r);
    // A smooth translating field with a non-linear horizontal profile makes
    // halfway motion differ measurably from an unwarped temporal average.
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
        a[y * W + x] = (unsigned char)(16 + (x * x / 64 + y * 3) % 200);
        b[y * W + x] = a[y * W + (x > SHIFT ? x - SHIFT : 0)];
    }
    for (size_t i = W * H; i < samples; i++) a[i] = b[i] = 128;
    for (invocation = 0; invocation < blocks; invocation++) pz_motion_estimate(a, b, f, r, W, H, 1, 8);
    unsigned correct = 0;
    for (size_t i = 0; i < blocks; i++) if (f[i].x == SHIFT && f[i].y == 0) correct++;
    assert(correct >= blocks / 3);
    // Warp precision is tested independently of matching ambiguity by using
    // the known flow of the authored sequence.
    for (size_t i = 0; i < blocks; i++) { f[i] = (PzFlow){SHIFT, 0, 0}; r[i] = (PzFlow){-SHIFT, 0, 0}; }
    for (invocation = 0; invocation < samples; invocation++) pz_motion_warp(a, b, out, f, r, W, H, 1, 1, 1, 8, 0.5f);
    unsigned long error = 0, blend_error = 0;
    for (int y = 0; y < H; y++) for (int x = SHIFT; x < W - SHIFT; x++) {
        int expected = a[y * W + x - SHIFT / 2];
        error += abs((int)out[y * W + x] - expected);
        blend_error += abs(((int)a[y * W + x] + b[y * W + x]) / 2 - expected);
    }
    assert(error == 0 && blend_error > 1000);
    // Metadata cut/occlusion fallback must not ghost incompatible fields.
    for (size_t i = 0; i < blocks; i++) r[i].x = SHIFT;
    for (invocation = 0; invocation < samples; invocation++) pz_motion_warp(a, b, out, f, r, W, H, 1, 1, 1, 8, 0.25f);
    assert(memcmp(a, out, samples) == 0);
    free(a); free(b); free(out); free(f); free(r);
}
static void bounds_and_stride(void) {
    assert(!pz_motion_dimensions(16384, 16384, 1, 1, 10));
    assert(!pz_motion_dimensions(3840, 2160, 1, 1, 32));
    assert(pz_motion_dimensions(3840, 2160, 1, 1, 12));
    unsigned char source[2][8] = {{1,2,3,4,99,99,99,99},{5,6,7,8,99,99,99,99}};
    unsigned char chroma[] = {10,11}, dst[12] = {0};
    const unsigned char *planes[3] = {(const unsigned char *)source, chroma, chroma};
    int strides[] = {8,2,2};
    assert(pz_motion_pack(dst, planes, strides, 4, 2, 1, 1, 1));
    assert(memcmp(dst, "\1\2\3\4\5\6\7\10\12\13\12\13", 12) == 0);
    strides[0] = 3;
    assert(!pz_motion_pack(dst, planes, strides, 4, 2, 1, 1, 1));
    PzMotion empty = {0};
    unsigned char *output[] = {dst,dst,dst};
    assert(!pz_motion_render(&empty, output, strides, 0.5f));
    assert(!pz_motion_render(&empty, output, strides, NAN));
    pz_motion_close(&empty);
}
#include "plezy_pme/model_geometry.h"
static void model_geometry(void) {
    struct pme_model_geometry g;
    assert(pme_model_geometry(1920, 800, 1920, 1080, &g));
    assert(g.x == 0 && g.y == 140 && g.width == 1920 && g.height == 800);
    assert(pme_model_geometry(1280, 536, 1920, 1080, &g));
    assert(g.x == 0 && g.y == 138 && g.width == 1920 && g.height == 804);
    assert(pme_model_geometry(1920, 800, 1280, 720, &g));
    assert(g.x == 0 && g.y == 94 && g.width == 1280 && g.height == 532);
    assert(pme_model_geometry(720, 1080, 1920, 1080, &g));
    assert(g.x == 600 && g.y == 0 && g.width == 720 && g.height == 1080);
    assert(pme_model_geometry(256, 144, 1920, 1080, &g));
    assert(g.x == 0 && g.y == 0 && g.width == 1920 && g.height == 1080);
    assert(!pme_model_geometry(1919, 800, 1920, 1080, &g));
    assert(!pme_model_geometry(8192, 4320, 1920, 1080, &g));
    assert(!pme_model_geometry(0, 800, 1920, 1080, &g));
    puts("Model geometry: crop padding, aspect preservation, chroma alignment and bounds passed");
}
int main(void) {
    model_geometry();
    bounds_and_stride();
    translation_midpoint();
    native_depth_identity(256, 128, 8, 1, 1);
    native_depth_identity(257, 129, 10, 1, 1);
    native_depth_identity(3840, 2160, 12, 1, 1);
    native_depth_identity(3840, 1600, 16, 0, 0);
    puts("Motion pixels: full UHD and cropped UHD, 8/10/12/16-bit, pan midpoint, occlusion and strides passed");
    return 0;
}
