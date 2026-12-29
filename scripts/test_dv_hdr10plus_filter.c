// SPDX-License-Identifier: LGPL-2.1-or-later
// Host integration test. Include the actual patched filter so the same
// timing, ownership, worker and route decisions run here as in the player.
#include <assert.h>
#include "video/filter/vf_format.c"

int main(void)
{
    mp_time_init();
    struct vf_format_opts opts = {.hdr10plus = true};
    struct priv *priv = talloc_zero(NULL, struct priv);
    priv->opts = &opts;
    int w = 3840, h = 2160;
    struct mp_image img = {
        .imgfmt = pixfmt2imgfmt(AV_PIX_FMT_YUV420P10LE),
        .w = w, .h = h, .stride = {2*w,w,w}, .nominal_fps = 24,
        .params = {.sys_orig = PL_COLOR_SYSTEM_BT_2020_NC,
                   .transfer_orig = PL_COLOR_TRC_PQ,
                   .primaries_orig = PL_COLOR_PRIM_BT_2020,
                   .repr.levels = PL_COLOR_LEVELS_LIMITED},
    };
    for (int c = 0; c < 3; c++) {
        int samples = c ? w*h/4 : w*h;
        img.planes[c] = av_malloc(2*samples);
        assert(img.planes[c]);
        for (int i = 0; i < samples; ++i)
            AV_WL16(img.planes[c]+2*i, c ? 384 + i%256 : 64 + i%876);
    }
    measure_compatibility_frame(priv, &img);
    assert(!img.num_ff_side_data);
    struct mp_ff_side_data sd = {.type = AV_FRAME_DATA_DOVI_RPU_BUFFER, .buf = av_buffer_allocz(24)};
    MP_TARRAY_APPEND(NULL, img.ff_side_data, img.num_ff_side_data, sd);
    img.params.transfer_orig = PL_COLOR_TRC_HLG;
    measure_compatibility_frame(priv, &img);
    img.params.transfer_orig = PL_COLOR_TRC_PQ;
    img.params.repr.levels = PL_COLOR_LEVELS_FULL;
    measure_compatibility_frame(priv, &img);
    img.params.repr.levels = PL_COLOR_LEVELS_LIMITED;
    img.params.no_hdr10plus = true;
    measure_compatibility_frame(priv, &img);
    img.params.no_hdr10plus = false;
    assert(img.num_ff_side_data == 1);
    measure_compatibility_frame(priv, &img);
    assert(img.num_ff_side_data == 2);
    AVBufferRef *generated = img.ff_side_data[1].buf;
    assert(img.ff_side_data[1].type == AV_FRAME_DATA_DYNAMIC_HDR_PLUS);
    measure_compatibility_frame(priv, &img);
    assert(img.num_ff_side_data == 2 && img.ff_side_data[1].buf == generated);
    struct pz_hdr_meter serial = {0};
    AVBufferRef *reference = pz_measure_hdr(&serial, w, h, img.planes, img.stride, false, NULL);
    assert(reference && reference->size == generated->size);
    assert(!memcmp(reference->data, generated->data, reference->size));
    av_buffer_unref(&reference);
    for (int i = 0; i < img.num_ff_side_data; ++i)
        av_buffer_unref(&img.ff_side_data[i].buf);
    talloc_free(img.ff_side_data);
    for (int c = 0; c < 3; ++c) av_free(img.planes[c]);
    printf("4K HDR10+ filter matched serial reference using %d worker(s)\n", priv->meter.workers);
    talloc_free(priv);
    return 0;
}
