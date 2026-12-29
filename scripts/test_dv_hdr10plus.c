// SPDX-License-Identifier: LGPL-2.1-or-later
// cc -std=c11 -O3 -I<patched mpv>/video/filter -I<ffmpeg> scripts/test_dv_hdr10plus.c <ffmpeg>/libavutil/libavutil.a -lm -pthread
#include <assert.h>
#include <stdio.h>
#include <time.h>
#include "pleazyng_hdr10plus.h"

int main(void)
{
    struct pz_hdr_meter meter = {0};
    uint8_t y[8], cb[4], cr[2];
    uint8_t *planes[] = {y, cb, cr};
    int pitch[] = {4,4,2};
    for (int i = 0; i < 4; ++i) AV_WL16(y + 2*i, i == 3 ? 940 : 64);
    AV_WL16(cb,512);
    AV_WL16(cr,512);
    assert(!pz_measure_hdr(&meter, 3, 2, planes, pitch, false, NULL));
    assert(!pz_measure_hdr(&meter, 4, 2, planes, pitch, false, NULL));
    size_t bytes;
    AVDOVIMetadata *dovi = av_dovi_metadata_alloc(&bytes);
    assert(dovi);
    AVBufferRef *dv = av_buffer_create((uint8_t *)dovi, bytes, av_buffer_default_free, NULL, 0);
    assert(dv);
    dovi->num_ext_blocks = 1;
    AVDOVIDmData *trim = av_dovi_get_ext(dovi, 0);
    trim->level = 2;
    trim->l2.target_max_pq = 3079;
    trim->l2.trim_slope = trim->l2.trim_offset = trim->l2.trim_power = 2048;
    AVBufferRef *data = pz_measure_hdr(&meter, 2, 2, planes, pitch, false, dv);
    assert(data);
    AVDynamicHDRPlus *hdr = (void *)data->data;
    AVHDRPlusColorTransformParams *p = hdr->params;
    assert(p->maxscl[1].num == 100000 && p->average_maxrgb.num == 25000);
    assert(p->fraction_bright_pixels.num == 250 && p->num_distribution_maxrgb_percentiles == 9);
    assert(p->distribution_maxrgb[5].percentile.num == 0 && p->distribution_maxrgb[6].percentile.num == 100000);
    assert(p->tone_mapping_flag && p->num_bezier_curve_anchors == 9);
    for (int i = 1; i < 9; ++i)
        assert(p->bezier_curve_anchors[i].num >= p->bezier_curve_anchors[i-1].num);
    uint8_t *t35 = NULL;
    size_t size = 0;
    assert(!av_dynamic_hdr_plus_to_t35(hdr, &t35, &size));
    AVDynamicHDRPlus *parsed = av_dynamic_hdr_plus_alloc(NULL);
    assert(parsed && !av_dynamic_hdr_plus_from_t35(parsed, t35, size));
    assert(parsed->params[0].tone_mapping_flag && parsed->params[0].num_bezier_curve_anchors == 9);
    assert(parsed->params[0].average_maxrgb.num == 25000);
    av_free(t35);
    av_free(parsed);
    av_buffer_unref(&data);
    dovi->num_ext_blocks = 2;
    av_dovi_get_ext(dovi, 1)->level = 254;
    for (int i = 0; i < 4; ++i) AV_WL16(y + 2*i, 940 << 6);
    AV_WL16(cb,512 << 6);
    AV_WL16(cb+2,512 << 6);
    planes[2] = NULL;
    for (int bad = 0; bad < 2; ++bad) {
        if (bad) dovi->ext_block_offset = SIZE_MAX;
        data = pz_measure_hdr(&meter, 2, 2, planes, pitch, true, dv);
        assert(data);
        hdr = (void *)data->data;
        assert(!hdr->params[0].tone_mapping_flag && hdr->params[0].average_maxrgb.num == 100000);
        av_buffer_unref(&data);
    }
    av_buffer_unref(&dv);
    puts("Dolby Vision compatibility measurements and T.35 roundtrip passed");
    return 0;
}
