/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Use the checked-out MPV tree's patched adapter and pinned FFmpeg headers. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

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
    return dv_display_metadata((const uint8_t *)test, sizeof(*test), fel, out, NULL);
}

static void test_extended_trim(void)
{
    AVDOVIDmData block = {
        .level = 8,
        .display_extension_length = 10,
        .display_extension = {0x0d, 0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc, 0xde, 0xf1, 0x23},
    };
    pleazyng_standard_dv_block out;
    assert(dv_extension_to_wire(&block, &out));
    const uint8_t expected[] = {0x0d, 0x01, 0x23, 0x04, 0x56, 0x07, 0x89, 0x0a, 0xbc, 0x0d, 0xef, 0x01, 0x23};
    assert(out.length == sizeof(expected) && out.level == 8 && !memcmp(out.data, expected, sizeof(expected)));
    block.display_extension_length = 11;
    assert(!dv_extension_to_wire(&block, &out));
    block.display_extension_length = 12;
    block.display_extension[11] = 1;
    assert(!dv_extension_to_wire(&block, &out));  // Non-zero low padding.
    block.display_extension[11] = 0;
    assert(dv_extension_to_wire(&block, &out) && out.length == 15);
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
    test.extension[2] = (AVDOVIDmData) {
        .level = 3,
        .display_extension_length = 5,
        .display_extension = {0x12, 0x34, 0x56, 0x78, 0x90},
    };
    assert(!extract(&test, false, &out));  // A v1 caller would lose the CM4 block.
    pleazyng_standard_dv_frame_v2 extended = {0};
    assert(dv_display_metadata((const uint8_t *)&test, sizeof(test), false, &extended.frame, &extended));
    const uint8_t expected[] = {0x01, 0x23, 0x04, 0x56, 0x07, 0x89};
    assert(extended.block_count == 1 && extended.blocks[0].length == sizeof(expected) &&
           !memcmp(extended.blocks[0].data, expected, sizeof(expected)));
    test.extension[2].display_extension[4] |= 1;
    extended = (pleazyng_standard_dv_frame_v2){0};
    assert(!dv_display_metadata((const uint8_t *)&test, sizeof(test), false, &extended.frame, &extended));
    test.extension[2].level = 5;
    test.metadata.color_offset++;
    assert(!extract(&test, false, &out));
    test_extended_trim();
    puts("Standard DV metadata: authored fields, IPT, FEL, and exact CM4 extension syntax passed");
}
