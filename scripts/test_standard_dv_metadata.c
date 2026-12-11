/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Use the checked-out MPV tree's patched adapter and pinned FFmpeg headers. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#include "video/out/gpu_next/pleazyng_standard_dv.h"

struct fixture {
    AVDOVIMetadata metadata;
    AVDOVIRpuDataHeader header;
    AVDOVIDataMapping mapping;
    AVDOVIColorMetadata color;
    AVDOVIDmData extension[3];
};

static bool extract(struct fixture *test, bool fel, pleazyng_standard_dv_frame *out)
{
    *out = (pleazyng_standard_dv_frame){0};
    return dv_display_metadata((const uint8_t *)test, sizeof(*test), fel, out);
}

int main(void)
{
    struct fixture test = {
        .metadata = {
            .header_offset = offsetof(struct fixture, header),
            .mapping_offset = offsetof(struct fixture, mapping),
            .color_offset = offsetof(struct fixture, color),
            .ext_block_offset = offsetof(struct fixture, extension),
            .ext_block_size = sizeof(AVDOVIDmData),
            .num_ext_blocks = 3,
        },
        .header = {.bl_bit_depth = 10, .vdr_bit_depth = 12, .disable_residual_flag = 1},
        .color = {
            .signal_full_range_flag = 1, .signal_bit_depth = 12, .signal_eotf = UINT16_MAX,
            .ycc_to_rgb_offset = {{1, 16}, {1, 2}, {1, 2}},
            .source_min_pq = 16, .source_max_pq = 3079,
        },
        .extension = {
            {.level = 1, .l1 = {.min_pq = 16, .max_pq = 3079, .avg_pq = 1200}},
            {.level = 2, .l2 = {.target_max_pq = 2500, .ms_weight = -1}},
            {.level = 5, .l5 = {.left_offset = 4, .right_offset = 8, .top_offset = 12, .bottom_offset = 16}},
        },
    };
    for (int i = 0; i < 9; i++) {
        test.color.ycc_to_rgb_matrix[i] = (AVRational){i % 4 ? 0 : 1, 1};
        test.color.rgb_to_lms_matrix[i] = (AVRational){i % 4 ? 0 : 1, 1};
    }
    pleazyng_standard_dv_frame out;
    assert(extract(&test, false, &out));
    assert(out.level1[2] == 1200 && out.trims[0][0] == 2500 && out.trims[0][6] == UINT16_MAX);
    assert(out.active_area[0] == 4 && out.active_area[1] == 8 && out.active_area[2] == 12 && out.active_area[3] == 16);
    assert(out.opponent_to_rgb_q13[0] == 8192 && out.rgb_to_lms_q14[4] == 16384);
    test.header.disable_residual_flag = 0;
    assert(!extract(&test, false, &out));
    assert(extract(&test, true, &out) && (out.flags & PLEAZYNG_STANDARD_DV_FEL_COMPOSED));
    test.header.disable_residual_flag = 1;
    test.header.bl_video_full_range_flag = 1;
    test.color.signal_color_space = 2;
    test.color.ycc_to_rgb_offset[0].num = 0;
    assert(extract(&test, false, &out) && (out.flags & PLEAZYNG_STANDARD_DV_IPT));
    test.extension[2].level = 8;
    assert(!extract(&test, false, &out));
    test.extension[2].level = 5;
    test.metadata.color_offset++;
    assert(!extract(&test, false, &out));
    puts("Standard DV metadata: authored fields, IPT, required FEL, malformed offsets and unsupported trims passed");
}
