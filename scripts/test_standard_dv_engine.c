/*
 * Render two authored Profile 8.1 frames through the library being packaged.
 * The checked-in fixture is lossless 10-bit HEVC generated from flat luma
 * codes 256 and 512 with neutral chroma. dovi_tool generated the synthetic
 * CM 4.0 RPU with different L1 peaks for the two frames.
 */
#include <epoxy/egl.h>
#include <epoxy/gl.h>
#include <mpv/client.h>
#include <mpv/pleazyng_standard_dv_frame.h>
#include <mpv/render_gl.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 128, HEIGHT = 96 };

static void require(bool condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "Standard DV packaging test: %s\n", message);
        exit(1);
    }
}

static void *resolve_gl(void *opaque, const char *name)
{
    (void)opaque;
    return (void *)eglGetProcAddress(name);
}

static void set_option(mpv_handle *player, const char *name, const char *value)
{
    int error = mpv_set_option_string(player, name, value);
    if (error < 0) {
        fprintf(stderr, "mpv option %s: %s\n", name, mpv_error_string(error));
        exit(1);
    }
}

static void report_log(mpv_event *event)
{
    if (event->event_id == MPV_EVENT_LOG_MESSAGE) {
        const mpv_event_log_message *message = event->data;
        fprintf(stderr, "mpv[%s]: %s", message->prefix, message->text);
    }
}

static void get_frame(mpv_handle *player, mpv_render_context *renderer,
                      mpv_opengl_fbo *fbo, uint64_t previous, pleazyng_standard_dv_frame_v2 *out)
{
    mpv_render_param params[] = {
        {MPV_RENDER_PARAM_OPENGL_FBO, fbo},
        {(mpv_render_param_type)PLEAZYNG_MPV_RENDER_PARAM_STANDARD_DV_FRAME, out},
        {MPV_RENDER_PARAM_INVALID, NULL},
    };
    int error = MPV_ERROR_GENERIC;
    for (int i = 0; i < 250; i++) {
        mpv_render_context_update(renderer);
        *out = (pleazyng_standard_dv_frame_v2){.frame.size = sizeof(*out)};
        error = mpv_render_context_render(renderer, params);
        if (error == 0 && out->frame.version == PLEAZYNG_STANDARD_DV_FRAME_VERSION_2 &&
            out->frame.sequence > previous)
            return;
        report_log(mpv_wait_event(player, 0.02));
    }
    fprintf(stderr, "Last frame request: %s, version=%u sequence=%llu\n",
            mpv_error_string(error), out->frame.version, (unsigned long long)out->frame.sequence);
    require(false, "decoded picture was not exported");
}

int main(int argc, char **argv)
{
    require(argc == 2, "pass the two-frame HEVC fixture");
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    require(eglInitialize(display, NULL, NULL) && eglBindAPI(EGL_OPENGL_ES_API), "initialize software EGL");
    const EGLint config_attribs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,
                                      EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLConfig config;
    EGLint configs;
    require(eglChooseConfig(display, config_attribs, &config, 1, &configs) && configs == 1, "choose GLES 3");
    const EGLint context_attribs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    const EGLint surface_attribs[] = {EGL_WIDTH, 1, EGL_HEIGHT, 1, EGL_NONE};
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attribs);
    EGLSurface surface = eglCreatePbufferSurface(display, config, surface_attribs);
    require(eglMakeCurrent(display, surface, surface, context), "make software EGL context current");
    require(epoxy_has_gl_extension("GL_EXT_texture_norm16"), "RGBA16 normalized framebuffer support");

    GLuint texture, framebuffer;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA16, WIDTH, HEIGHT, 0, GL_RGBA, GL_UNSIGNED_SHORT, NULL);
    glBindTexture(GL_TEXTURE_2D, 0);
    glGenFramebuffers(1, &framebuffer);
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    require(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE, "RGBA16 framebuffer completeness");
    glBindFramebuffer(GL_FRAMEBUFFER, 0);

    mpv_handle *player = mpv_create();
    require(player, "create player");
    set_option(player, "config", "no");
    set_option(player, "audio", "no");
    set_option(player, "vo", "libmpv");
    set_option(player, "hwdec", "no");
    set_option(player, "pause", "yes");
    set_option(player, "keep-open", "yes");
    set_option(player, "correct-pts", "no");
    set_option(player, "container-fps-override", "2");
    require(mpv_initialize(player) == 0, "initialize player");
    char *engine = mpv_get_property_string(player, "pleazyng-standard-dv-engine");
    require(engine && !strcmp(engine, "pleazyng-standard-dv-frame-v2"), "paired frame ABI v2 unavailable");
    mpv_free(engine);
    mpv_request_log_messages(player, "warn");

    mpv_render_context *renderer = NULL;
    mpv_opengl_init_params gl = {.get_proc_address = resolve_gl};
    char api[] = "opengl-next";
    mpv_render_param create[] = {
        {MPV_RENDER_PARAM_API_TYPE, api},
        {MPV_RENDER_PARAM_OPENGL_INIT_PARAMS, &gl},
        {MPV_RENDER_PARAM_INVALID, NULL},
    };
    require(mpv_render_context_create(&renderer, player, create) == 0, "create embedded renderer");
    const char *load[] = {"loadfile", argv[1], NULL};
    require(mpv_command(player, load) == 0, "open authored fixture");

    mpv_opengl_fbo fbo = {(int)framebuffer, WIDTH, HEIGHT, GL_RGBA16};
    const uint16_t l1[][3] = {{12, 2081, 1229}, {12, 3000, 1229}};
    uint64_t sequence = 0;
    int64_t pts = -1;
    for (unsigned i = 0; i < 2; i++) {
        pleazyng_standard_dv_frame_v2 frame;
        get_frame(player, renderer, &fbo, sequence, &frame);
        require(frame.frame.width == WIDTH && frame.frame.height == HEIGHT, "decoded dimensions");
        require(frame.frame.pts_ns > pts, "decoded timestamp did not advance");
        pts = frame.frame.pts_ns;
        require(!memcmp(frame.frame.level1, l1[i], sizeof(l1[i])), "L1 does not match the decoded frame");
        require(frame.block_count == 4, "CM 4.0 authored blocks missing");
        bool found_level3 = false;
        for (uint32_t j = 0; j < frame.block_count; j++) {
            const uint8_t expected[] = {8, 0, 8, 0, 8, 0};
            const pleazyng_standard_dv_block *block = &frame.blocks[j];
            if (block->level == 3) {
                found_level3 = block->length == sizeof(expected) && !memcmp(block->data, expected, sizeof(expected));
            }
        }
        require(found_level3, "L3 did not survive expansion as authored");
        uint16_t pixel[4];
        glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
        glReadPixels(WIDTH / 2, HEIGHT / 2, 1, 1, GL_RGBA, GL_UNSIGNED_SHORT, pixel);
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
        require(glGetError() == GL_NO_ERROR && pixel[3] == UINT16_MAX, "read back opponent codes");
        require(pixel[0] == (i + 1) * 1024 && pixel[1] == 2048 && pixel[2] == 2048,
                "opponent code words do not match this frame's picture");
        mpv_render_context_report_swap(renderer);
        sequence = frame.frame.sequence;
        if (i == 0) {
            const char *step[] = {"frame-step", NULL};
            require(mpv_command(player, step) == 0, "advance to second authored frame");
        }
    }
    puts("Standard DV: both decoded luma pictures match their authored L1 and CM 4.0 records");
    mpv_render_context_free(renderer);
    mpv_terminate_destroy(player);
    glDeleteFramebuffers(1, &framebuffer);
    glDeleteTextures(1, &texture);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(display, context);
    eglDestroySurface(display, surface);
    eglTerminate(display);
    return 0;
}
