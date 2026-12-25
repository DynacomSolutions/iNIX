/* 4.INIX-613: the INIX-612 corpus runner (inix540run.c), now binding each function's arguments from reflection, with the GPU safety rules of the row.
 *   inix613run WORKDIR TARGET.metallib [VERTEX_LIB.metallib ...]
 * Same procedure as INIX-612: per function of TARGET, compile = the translator's verdict (library.txt); run = a pipeline and one command on the GPU: kernels one threadgroup of one
 * thread, fragments a three-vertex draw with the first vertex function (TARGET's, then the extra libraries') whose pipeline links. Vertex functions run when a fragment ran with them.
 * Resources are zero-filled: 64 KiB buffers, 16x16 RGBA8 textures, 1 KiB threadgroup slots. Only the slots a function declares are bound. The shared buffer is cleared before each function.
 * Functions are translated with INIX_AIR_CONTAIN=65535: a device or constant access stays in that 64 KiB window, and one that had to be moved is reported in the detail as "contained".
 * Safety:
 *   INIX_613_DENY   file of "<library> <function>" lines: never run, reported as run=denied. Read at start.
 *   INIX_613_JOURNAL  "BEGIN <library> <function>" goes here, unbuffered, before the function touches the GPU, and "END" after. The driver reads it after a crash or a loss.
 *   INIX_613_FROM   index of the first function to run; earlier ones were reported by an earlier process.
 *   A timed-out or lost device ends the process at once (exit 4): nothing else is submitted. So does a submit slower than SLOW_MS: a ring reset can complete the fence with success.
 * Functions are translated with INIX_AIR_LOOP_LIMIT, so an endless loop stops itself; such a function is reported as run=watchdog, not as run=ok.
 * Lines: FN <lib> <name> <stage> compile=<ok|refused> run=<ok|fail|deferred|denied|watchdog> | <reason> | <run detail> */
#include "inixmtl.h"
#include <fcntl.h>
#include <glob.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#define SLOW_MS 1500
#define WINDOW 65536ull

typedef struct { char name[256]; char stage[32]; int ok; char reason[512]; } TFn;
typedef struct { char base[512]; IMLibrary *lib; TFn *fns; int n; } Lib;

static char *slurp(const char *p) {
    FILE *f = fopen(p, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    char *b = malloc(n + 1); if (fread(b, 1, n, f) != (size_t)n) n = 0; b[n] = 0; fclose(f); return b;
}
static void *slurpn(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); *n = ftell(f); fseek(f, 0, SEEK_SET);
    void *b = malloc(*n); if (fread(b, 1, *n, f) != *n) *n = 0; fclose(f); return b;
}

static IMDevice *dev; static IMBuffer *buf, *flag; static IMTexture *tex[16]; static IMSampler *smp;
static int journal = -1; static char *deny; static const char *libname;

static void jot(const char *what, const char *name) {
    if (journal < 0) return;
    char l[1024]; int n = snprintf(l, sizeof l, "%s %s %s\n", what, libname, name);
    if (write(journal, l, (size_t)n) != n) { fprintf(stderr, "journal write failed\n"); _exit(5); }
}
/* the deny file holds one "<library> <function>" per line */
static int denied(const char *name) {
    if (!deny) return 0;
    char l[1024]; snprintf(l, sizeof l, "%s %s\n", libname, name);
    return strstr(deny, l) != NULL;
}
static void stop_if_lost(const char *name) {
    int st = im_device_status(dev);
    if (!st) return;
    char what[32]; snprintf(what, sizeof what, "LOST%d", st); jot(what, name);
    _exit(4);
}
static uint64_t window;
static void reset_inputs(void) { memset(im_buffer_contents(buf), 0, im_buffer_length(buf)); memset(im_buffer_contents(flag), 0, im_buffer_length(flag)); }
static int stopped(void) { return ((volatile uint32_t *)im_buffer_contents(flag))[0] != 0; }
static int moved(void) { return ((volatile uint32_t *)im_buffer_contents(flag))[1] != 0; }
static double now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
/* commit, and end the process if the device went away or the submit was slow enough to be a reset */
static int commit(IMCmd *c, const char *name) {
    double t0 = now_ms();
    int r = im_cmd_commit(c);
    stop_if_lost(name);
    if (now_ms() - t0 > SLOW_MS) { jot("SLOW", name); _exit(4); }
    return r;
}

static int load(Lib *L, const char *work, int k, const char *path, char *err, size_t errlen) {
    const char *b = strrchr(path, '/'); snprintf(L->base, sizeof L->base, "%s", b ? b + 1 : path);
    char d[1024]; snprintf(d, sizeof d, "%s/lib%d", work, k); mkdir(d, 0755);
    setenv("INIX_MTL_TMPDIR", d, 1); setenv("INIX_MTL_KEEP", "1", 1);
    size_t n = 0; void *data = slurpn(path, &n); if (!data) { snprintf(err, errlen, "cannot read"); return -1; }
    L->lib = im_library_create(dev, data, n, err, errlen);
    /* the translator's verdict for every function, from the library.txt it wrote */
    char pat[1100]; snprintf(pat, sizeof pat, "%s/inixmtl-*/out/library.txt", d);
    glob_t g; L->n = 0; L->fns = calloc(20000, sizeof(TFn));
    if (glob(pat, 0, NULL, &g) == 0 && g.gl_pathc > 0) {
        char *txt = slurp(g.gl_pathv[0]);
        TFn *cur = NULL;
        for (char *line = strtok(txt, "\n"); line; line = strtok(NULL, "\n")) {
            char a[256], s[64];
            if (!strncmp(line, "function ", 9) && sscanf(line + 9, "%255s %63s", a, s) == 2 && L->n < 20000) {
                cur = &L->fns[L->n++]; snprintf(cur->name, sizeof cur->name, "%s", a); cur->ok = strcmp(s, "unsupported") != 0; snprintf(cur->stage, sizeof cur->stage, "%s", s);
            } else if (cur && !strncmp(line, "  reason ", 9)) snprintf(cur->reason, sizeof cur->reason, "%s", line + 9);
        }
        free(txt);
    }
    globfree(&g);
    return L->lib ? 0 : -1;
}

/* A view of the declared kind: the bindless table aliases every image type, so a 2D view under a texture3d or texture2d_array declaration would be a harness error, not a result. Bins: 0 2D float, 1 3D float, 2 2D array float, 3 2D uint, 4 2D int. */
static IMTexture *extra[5][16];
static IMTexture *tex_for(const char *ty, int slot) {
    int bin = strstr(ty, "texture3d") ? 1 : strstr(ty, "texture2d_array") ? 2 : strstr(ty, "<uint") ? 3 : strstr(ty, "<int") ? 4 : 0;
    if (!bin) return tex[slot % 16];
    IMTexture **t = &extra[bin][slot % 16];
    if (!*t) {
        char err[512];
        *t = im_texture_create_ex(dev, bin == 3 ? 73 : bin == 4 ? 74 : 70, bin == 1 ? 7 : bin == 2 ? 3 : 2, 16, 16, bin == 1 ? 16 : 1, bin == 2 ? 2 : 1, 1 | 2, err, sizeof err);
        if (!*t) { printf("texture %s\n", err); _exit(3); }
    }
    return *t;
}

/* bind what the function declares, nothing more */
static void bind_args(IMCmd *c, IMFunction *f, int stage) {
    for (int i = 0; i < im_function_arg_count(f); i++) {
        int kind, slot;
        const char *ty = "";
        if (im_function_arg(f, i, &kind, &slot, NULL, NULL, &ty, NULL)) continue;
        if (kind == IM_ARG_BUFFER) im_cmd_set_buffer(c, stage, slot, window);
        else if (kind == IM_ARG_TEXTURE) im_cmd_set_texture(c, stage, slot, im_texture_index(tex_for(ty, slot)));
        else if (kind == IM_ARG_SAMPLER) im_cmd_set_sampler(c, stage, slot, im_sampler_index(smp));
        else if (kind == IM_ARG_THREADGROUP && stage == IM_STAGE_KERNEL) im_cmd_set_tgmem(c, slot, 1024);
    }
}

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: inix540run WORKDIR TARGET.metallib [VERTEX_LIB ...]\n"); return 3; }
    setvbuf(stdout, NULL, _IOLBF, 0);
    char err[2048];
    dev = im_device_create(err, sizeof err); if (!dev) { printf("no device %s\n", err); return 3; }
    fprintf(stderr, "DEVICE %s\n", im_device_name(dev));
    void *z = calloc(1, 65536); buf = im_buffer_create(dev, 3 * WINDOW, NULL); memset(im_buffer_contents(buf), 0, 3 * WINDOW); window = (im_buffer_address(buf) + WINDOW - 1) & ~(WINDOW - 1); flag = im_buffer_create(dev, 4096, z);
    const char *dp = getenv("INIX_613_DENY"), *jp = getenv("INIX_613_JOURNAL"), *fp = getenv("INIX_613_FROM");
    if (dp && *dp) deny = slurp(dp);
    if (jp && *jp) { journal = open(jp, O_WRONLY | O_CREAT | O_APPEND, 0644); if (journal < 0) { printf("no journal\n"); return 3; } }
    int from = fp && *fp ? atoi(fp) : 0;
    for (int i = 0; i < 16; i++) { tex[i] = im_texture_create(dev, 70, 16, 16, 1 | 2, err, sizeof err); if (!tex[i]) { printf("texture %s\n", err); return 3; } }
    smp = im_sampler_create(dev, 0, 0, 0, 0, 0, 0, 1);
    int nl = argc - 2; Lib *libs = calloc(nl, sizeof(Lib));
    char lerr[2048] = "";
    for (int k = 0; k < nl; k++) {
        if (load(&libs[k], argv[1], k, argv[2 + k], err, sizeof err) && k == 0) snprintf(lerr, sizeof lerr, "%s", err);
    }
    Lib *T = &libs[0]; libname = T->base;
    if (!T->n) { printf("LIB %s refused | %.300s\n", T->base, lerr); return 0; }
    for (int i = from; i < T->n; i++) {
        TFn *F = &T->fns[i];
        char run[16] = "fail", det[1024] = "";
        const char *stage = F->stage;
        int type = -1;
        if (T->lib) for (int j = 0; j < im_library_count(T->lib); j++) if (!strcmp(im_library_name(T->lib, j), F->name)) type = im_library_type(T->lib, j);
        if (denied(F->name)) { strcpy(run, "denied"); snprintf(det, sizeof det, "on the deny-list: it hung the GPU in an earlier run, so it is never run again"); }
        else if (!T->lib) snprintf(det, sizeof det, "library not created: %.300s", lerr);
        else if (type < 0) snprintf(det, sizeof det, "function not in the runtime's library (the translator lists no such function)");
        else if (type == IM_FN_KERNEL) {
            IMFunction *f = im_function_create(T->lib, F->name, NULL, 0, err, sizeof err);
            IMCompute *p = f ? im_compute_create(dev, f, err, sizeof err) : NULL;
            if (!p) snprintf(det, sizeof det, "%.600s", err);
            else {
                reset_inputs();
                jot("BEGIN", F->name);
                IMCmd *c = im_cmd_create(dev); im_cmd_set_compute(c, p); im_cmd_set_safety(c, im_buffer_address(flag), window); bind_args(c, f, IM_STAGE_KERNEL);
                int r = im_cmd_dispatch(c, 1, 1, 1, 1, 1, 1, 0);
                if (!r) r = commit(c, F->name);
                const char *ce = im_cmd_error(c);
                if (r || ce) snprintf(det, sizeof det, "rc=%d %.600s", r, ce ? ce : "");
                else if (stopped()) { strcpy(run, "watchdog"); snprintf(det, sizeof det, "stopped by the loop limit%s", moved() ? "; contained" : ""); }
                else { strcpy(run, "ok"); if (moved()) strcpy(det, "contained"); }
                im_cmd_release(c);
                jot("END", F->name);
            }
        } else if (type == IM_FN_FRAGMENT) {
            snprintf(det, sizeof det, "no vertex function to pair with");
            for (int k = 0; k < nl && strcmp(run, "ok") && strcmp(run, "watchdog"); k++) {
                if (!libs[k].lib) continue;
                for (int j = 0; j < im_library_count(libs[k].lib) && strcmp(run, "ok") && strcmp(run, "watchdog"); j++) {
                    if (im_library_type(libs[k].lib, j) != IM_FN_VERTEX) continue;
                    const char *vn = im_library_name(libs[k].lib, j);
                    IMFunction *vf = im_function_create(libs[k].lib, vn, NULL, 0, err, sizeof err);
                    IMFunction *ff = im_function_create(T->lib, F->name, NULL, 0, err, sizeof err);
                    IMRender *rp = (vf && ff) ? im_render_create(dev, vf, ff, NULL, NULL, 70, 1, err, sizeof err) : NULL;
                    if (!rp) { snprintf(det, sizeof det, "with %s: %.600s", vn, err); continue; }
                    IMTexture *rt = im_texture_create(dev, 70, 32, 32, 1 | 4, err, sizeof err);
                    reset_inputs();
                    jot("BEGIN", F->name);
                    IMCmd *c = im_cmd_create(dev);
                    double clear[4] = {0, 0, 0, 0};
                    int r = im_cmd_render_begin(c, rt, 2, 1, clear);
                    if (!r) { im_cmd_set_render(c, rp); im_cmd_set_safety(c, im_buffer_address(flag), window); bind_args(c, vf, IM_STAGE_VERTEX); bind_args(c, ff, IM_STAGE_FRAGMENT); r = im_cmd_draw(c, 3, 0, 3, 1, 0); im_cmd_render_end(c); }
                    if (!r) r = commit(c, F->name);
                    const char *ce = im_cmd_error(c);
                    if (r || ce) snprintf(det, sizeof det, "with %s: rc=%d %.600s", vn, r, ce ? ce : "");
                    else if (stopped()) { strcpy(run, "watchdog"); snprintf(det, sizeof det, "with %s:%s stopped by the loop limit%s", libs[k].base, vn, moved() ? "; contained" : ""); }
                    else { strcpy(run, "ok"); snprintf(det, sizeof det, "with %s:%s%s", libs[k].base, vn, moved() ? " contained" : ""); }
                    jot("END", F->name);
                    im_cmd_release(c); im_texture_release(rt);
                }
            }
        } else if (type == IM_FN_VERTEX) strcpy(run, "deferred");
        else snprintf(det, sizeof det, "stage %d not run by this harness", type);
        const char *sname = type == IM_FN_KERNEL ? "Kernel" : type == IM_FN_FRAGMENT ? "Fragment" : type == IM_FN_VERTEX ? "Vertex" : type == IM_FN_MESH ? "Mesh" : type == IM_FN_OBJECT ? "Object" : stage;
        printf("FN %s %s %s compile=%s run=%s | %s | %s\n", T->base, F->name, sname, F->ok ? "ok" : "refused", run, F->reason, det);
    }
    /* a ring reset shows on the next submit: one more, so the last function of a library is covered too */
    IMCmd *c = im_cmd_create(dev); int r = im_cmd_commit(c); im_cmd_release(c);
    if (r || im_device_status(dev)) { jot("LASTSUBMIT", ""); _exit(4); }
    return 0;
}
