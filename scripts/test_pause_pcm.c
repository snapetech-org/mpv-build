#include <assert.h>
#include <stdbool.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define MPMIN(a,b) ((a) < (b) ? (a) : (b))
#include "pcm.inc"

static void check(int planes, int stride)
{
    unsigned char storage[24], block[2][24], result[2][24];
    void *input[] = {block[0], block[1]};
    void *output[] = {result[0], result[1]};
    struct pause_pcm r = {.capacity = 6, .stride = stride, .planes = planes,
                          .data = storage};
    for (int i = 0; i < planes; i++)
        for (int j = 0; j < 9 * stride; j++)
            block[i][j] = 1 + 32 * i + j;

    pause_pcm_copy(&r, input, 4, true);
    for (int i = 0; i < planes; i++)
        input[i] = block[i] + 4 * stride;
    pause_pcm_copy(&r, input, 5, true);
    assert(r.valid == 6 && r.remaining == 0);
    pause_pcm_recover(&r, NAN, 48000);
    pause_pcm_recover(&r, -1, 48000);
    assert(r.remaining == 0);
    pause_pcm_recover(&r, 5.0 / 48000, 48000);
    assert(r.remaining == 5);
    pause_pcm_copy(&r, output, 2, false);
    for (int i = 0; i < planes; i++)
        assert(!memcmp(result[i], block[i] + 4 * stride, 2 * stride));
    r.remaining -= 2;
    // Pause again after only the first of those two frames reached the DAC.
    pause_pcm_recover(&r, 1.0 / 48000, 48000);
    assert(r.remaining == 4);
    pause_pcm_copy(&r, output, 4, false);
    for (int i = 0; i < planes; i++)
        assert(!memcmp(result[i], block[i] + 5 * stride, 4 * stride));
    pause_pcm_recover(&r, 1000, 48000);
    assert(r.remaining == 6);
    r.head = r.valid = r.remaining = 0;
    pause_pcm_recover(&r, 1, 48000);
    assert(!r.remaining);
}

int main(void)
{
    check(1, 2);
    check(2, 1);
    check(2, 2);
    puts("PCM resume replay tests passed");
}
