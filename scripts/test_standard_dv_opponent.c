/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Run with EGL_PLATFORM=surfaceless and the paired Linux libplacebo. This exercises
 * the actual opponent shader, its row orientation and its fail-closed FEL path.
 */
#include <epoxy/egl.h>
#include <epoxy/gl.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

#include <libplacebo/opengl.h>
#include <libplacebo/renderer.h>

static pl_voidfunc_t get_proc(const char *name)
{
    return eglGetProcAddress(name);
}

int main(void)
{
    const EGLint attributes[] = {
        EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_NONE
    };
    const EGLint context_attributes[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    const EGLint surface_attributes[] = {EGL_WIDTH, 4, EGL_HEIGHT, 4, EGL_NONE};
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    EGLConfig config;
    EGLint configs;
    assert(display != EGL_NO_DISPLAY && eglInitialize(display, NULL, NULL));
    assert(eglBindAPI(EGL_OPENGL_ES_API));
    assert(eglChooseConfig(display, attributes, &config, 1, &configs) && configs == 1);
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attributes);
    EGLSurface surface = eglCreatePbufferSurface(display, config, surface_attributes);
    assert(context != EGL_NO_CONTEXT && surface != EGL_NO_SURFACE);
    assert(eglMakeCurrent(display, surface, surface, context));
    pl_log log = pl_log_create(PL_API_VER, pl_log_params(.log_cb = pl_log_color, .log_level = PL_LOG_WARN));
    pl_opengl gl = pl_opengl_create(log, pl_opengl_params(
        .get_proc_addr = get_proc, .egl_display = display, .egl_context = context, .allow_software = true
    ));
    assert(gl);
    pl_gpu gpu = gl->gpu;
    const pl_fmt rgba16 = pl_find_named_fmt(gpu, "rgba16");
    assert(rgba16 && rgba16->type == PL_FMT_UNORM);
    const uint16_t source[2][2][4] = {
        {{512, 1024, 2048, UINT16_MAX}, {768, 1024, 2048, UINT16_MAX}},
        {{1024, 1024, 2048, UINT16_MAX}, {1280, 1024, 2048, UINT16_MAX}},
    };
    pl_tex input = pl_tex_create(gpu, pl_tex_params(
        .w = 2, .h = 2, .format = rgba16, .sampleable = true, .initial_data = source
    ));
    GLuint framebuffer = 0, texture = 0;
    glGenFramebuffers(1, &framebuffer);
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA16, 2, 4, 0, GL_RGBA, GL_UNSIGNED_SHORT, NULL);
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    assert(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    pl_tex output = pl_opengl_wrap(gpu, pl_opengl_wrap_params(
        .framebuffer = framebuffer, .width = 2, .height = 4, .iformat = GL_RGBA16
    ));
    assert(input && output);
    struct pl_dovi_metadata data = {0};
    struct pl_frame image = {
        .num_planes = 1,
        .planes = {{.texture = input, .components = 4, .component_mapping = {0, 1, 2, 3}}},
        .repr = {.sys = PL_COLOR_SYSTEM_DOLBYVISION, .levels = PL_COLOR_LEVELS_FULL,
                 .bits = {.sample_depth = 16, .color_depth = 12}, .dovi = &data},
    };
    pl_renderer renderer = pl_renderer_create(log, gpu);
    assert(pl_render_pleazyng_dovi_opponent(renderer, &image, output, 1, 2, 256));
    uint16_t readback[4][2][4];
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glReadPixels(0, 0, 2, 4, GL_RGBA, GL_UNSIGNED_SHORT, readback);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    assert(glGetError() == GL_NO_ERROR);
    for (int x = 0; x < 2; x++) {
        assert(readback[0][x][0] == 256 && readback[3][x][0] == 256);
        assert(readback[0][x][1] == 2048 && readback[3][x][2] == 2048);
        assert(readback[1][x][0] == source[0][x][0] && readback[2][x][0] == source[1][x][0]);
    }
    data.nlq_active = true;
    assert(!pl_render_pleazyng_dovi_opponent(renderer, &image, output, 1, 2, 256));
    for (int c = 0; c < 3; c++) {
        data.nlq[c].deadzone_threshold = 0.03125;
        data.nlq[c].hdr_in_max = 0.25;
    }
    pl_tex enhancement_texture = pl_tex_create(gpu, pl_tex_params(
        .w = 2, .h = 2, .format = rgba16, .sampleable = true, .initial_data = source
    ));
    assert(enhancement_texture);
    struct pl_frame enhancement = image;
    enhancement.planes[0].texture = enhancement_texture;
    enhancement.repr.sys = PL_COLOR_SYSTEM_BT_2020_NC;
    enhancement.repr.dovi = NULL;
    image.enhancement_layer = &enhancement;
    assert(pl_render_pleazyng_dovi_opponent(renderer, &image, output, 1, 2, 256));
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glReadPixels(0, 0, 2, 4, GL_RGBA, GL_UNSIGNED_SHORT, readback);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    assert(glGetError() == GL_NO_ERROR);
    for (int y = 0; y < 2; y++) {
        for (int x = 0; x < 2; x++)
            assert(readback[y + 1][x][0] == source[y][x][0] + 128);
    }
    pl_renderer_destroy(&renderer);
    pl_tex_destroy(gpu, &input);
    pl_tex_destroy(gpu, &enhancement_texture);
    pl_tex_destroy(gpu, &output);
    pl_opengl_destroy(&gl);
    pl_log_destroy(&log);
    glDeleteFramebuffers(1, &framebuffer);
    glDeleteTextures(1, &texture);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroySurface(display, surface);
    eglDestroyContext(display, context);
    eglTerminate(display);
    puts("Standard DV opponent shader: RGBA16 readback, row order, bars, FEL residual and missing-FEL refusal passed");
}
