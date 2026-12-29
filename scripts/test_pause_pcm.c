#include <assert.h>
#include <stdbool.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#define MPMIN(a,b) ((a) < (b) ? (a) : (b))
#include "pcm.inc"

// Compile ao_get_delay against a device whose queue is empty after reset.
#define MPMAX(a,b) ((a) > (b) ? (a) : (b))
#define MP_TIME_NS_TO_S(n) ((n) * 1e-9)
#define mp_time_ns() 0
#define mp_mutex_lock(x) ((void)0)
#define mp_mutex_unlock(x) ((void)0)
#define mp_async_queue_get_samples(q) (q)
#define mp_aframe_get_size(p) (*(p))
struct mp_pcm_state { double delay; };
struct buffer_state {
    struct pause_pcm history;
    struct mp_pcm_state prepause_state;
    bool recover_pause;
    int64_t end_time_ns;
    int queue, *pending;
};
struct driver { bool write; };
struct ao {
    struct buffer_state *buffer_state;
    const struct driver *driver;
    int samplerate;
    double delay;
};
static void get_dev_state(struct ao *ao, struct mp_pcm_state *state)
{
    state->delay = ao->delay;
}
#include "delay.inc"

static void check_delay(void)
{
    unsigned char data[4800];
    struct buffer_state state = {
        .history = {.data = data, .valid = 4800, .remaining = 960},
        .recover_pause = true, .prepause_state.delay = 0.080, .queue = 2400,
    };
    const struct driver driver = {.write = true};
    struct ao ao = {.buffer_state = &state, .driver = &driver, .samplerate = 48000};
    // The driver is empty. 80ms flushed + 20ms left from an earlier
    // partial replay + 50ms still waiting in the filter queue.
    assert(fabs(ao_get_delay(&ao) - 0.150) < 1e-9);
    assert(state.history.remaining == 960 && state.recover_pause);
    state.prepause_state.delay = 42; // cannot recover more than valid history
    assert(fabs(ao_get_delay(&ao) - 0.150) < 1e-9);
    state.prepause_state.delay = NAN;
    assert(fabs(ao_get_delay(&ao) - 0.070) < 1e-9);
    // The worker has moved 30ms of that replay to the device.
    state.recover_pause = false;
    state.history.remaining = 3360;
    ao.delay = 0.030;
    assert(fabs(ao_get_delay(&ao) - 0.150) < 1e-9);
    state.history = (struct pause_pcm){0};
    assert(fabs(ao_get_delay(&ao) - 0.080) < 1e-9);
}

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
    check_delay();
    check(1, 2);
    check(2, 1);
    check(2, 2);
    puts("PCM resume replay tests passed");
}
