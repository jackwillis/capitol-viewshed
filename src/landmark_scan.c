/* Compiled core of the "compiled-scan" landmark engine (#13); see src/landmark_scan.py.
 *
 * Same answer, bit for bit, as landmark_extent.render + label_hits + extent_metrics:
 *  - a chord's ends, its cell, ga, gb and the wall height use the same IEEE double operations in
 *    the same order as the Python code (compile with -ffp-contract=off, never -ffast-math);
 *  - no transcendental function is evaluated here: cos/sin/tan values come from Python;
 *  - sums follow numpy's pairwise summation (checked against numpy when the library is loaded).
 *
 * What it saves: no temporary arrays; the scan stops once every elevation has hit; and stretches
 * of a ray that cannot hit are skipped with a max-height pyramid. A stretch is skipped only if the
 * highest cell of every block it may touch stays SLACK feet below the lowest unresolved
 * line, far more than any rounding error, so every skipped chord would have failed the exact test. */

#define _POSIX_C_SOURCE 199309L
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef int64_t i64;

#define SHIFT1 4                 /* 16-cell blocks, 12-cell stretches */
#define SHIFT2 7                 /* 128-cell blocks, 96-cell stretches */
#define STEP1 12.0
#define PER2 8
#define SLACK 1e-3

typedef struct {
    i64 h, w;
    const float *top;
    float *m1, *m2;              /* block maxima; a block with a non-finite cell is +inf */
    i64 h1, w1, h2, w2;
    int holes;
} Surface;

typedef struct {
    i64 h, w;
    double cell, west, north;
    const uint8_t *mask;
    i64 br0, bc0, bh, bw;        /* mask bounding box */
    const double *axis_d;        /* distance of each box cell's centre from the axis */
    i64 nbands;
    const double *bands;         /* code, zmin, zmax, rmax */
    Surface ref, full;
} Scene;

/* --- pyramid ------------------------------------------------------------------------------- */

static int build(const float *a, i64 h, i64 w, int shift, float **out, i64 *oh, i64 *ow, int *holes) {
    i64 b = (i64)1 << shift, H = (h + b - 1) >> shift, W = (w + b - 1) >> shift;
    float *m = malloc((size_t)(H * W) * sizeof(float));
    if (!m) return -1;
    for (i64 i = 0; i < H * W; i++) m[i] = -INFINITY;
    for (i64 r = 0; r < h; r++) {
        float *o = m + (r >> shift) * W;
        const float *p = a + r * w;
        for (i64 c = 0; c < w; c++) {
            float v = p[c];
            if (!isfinite(v)) { v = INFINITY; if (holes) *holes = 1; }
            if (v > o[c >> shift]) o[c >> shift] = v;
        }
    }
    *out = m; *oh = H; *ow = W;
    return 0;
}

static int surface_init(Surface *s, const float *top, i64 h, i64 w) {
    memset(s, 0, sizeof *s);
    s->h = h; s->w = w; s->top = top;
    if (build(top, h, w, SHIFT1, &s->m1, &s->h1, &s->w1, &s->holes)) return -1;
    return build(s->m1, s->h1, s->w1, SHIFT2 - SHIFT1, &s->m2, &s->h2, &s->w2, NULL);
}

void scene_free(Scene *S) {
    if (!S) return;
    free(S->ref.m1); free(S->ref.m2); free(S->full.m1); free(S->full.m2); free(S);
}

/* The arrays are borrowed: the caller keeps them alive and unchanged. */
Scene *scene_new(const float *ref, const float *full, const uint8_t *mask, i64 h, i64 w,
                 double cell, double west, double north, i64 br0, i64 bc0, i64 bh, i64 bw,
                 const double *axis_d, i64 nbands, const double *bands) {
    Scene *S = calloc(1, sizeof *S);
    if (!S) return NULL;
    S->h = h; S->w = w; S->cell = cell; S->west = west; S->north = north; S->mask = mask;
    S->br0 = br0; S->bc0 = bc0; S->bh = bh; S->bw = bw; S->axis_d = axis_d;
    S->nbands = nbands; S->bands = bands;
    if (surface_init(&S->ref, ref, h, w) || surface_init(&S->full, full, h, w)) { scene_free(S); return NULL; }
    return S;
}

static inline float block_max(const float *m, i64 H, i64 W, int shift, i64 r0, i64 r1, i64 c0, i64 c1) {
    r0 >>= shift; r1 >>= shift; c0 >>= shift; c1 >>= shift;
    if (r0 < 0) r0 = 0;
    if (c0 < 0) c0 = 0;
    if (r1 >= H) r1 = H - 1;
    if (c1 >= W) c1 = W - 1;
    float v = -INFINITY;
    for (i64 r = r0; r <= r1; r++)
        for (i64 c = c0; c <= c1; c++) { float x = m[r * W + c]; if (x > v) v = x; }
    return v;
}

/* --- one ray over one surface -------------------------------------------------------------- */

/* Grid-line crossings along one axis, as ray_chords makes them: (k*cell - p0)/dd, increasing in s. */
typedef struct { double p0, dd, cell; i64 k0, n, sg; } Cross;

static inline double cross_s(const Cross *x, i64 i) {
    return i < x->n ? ((double)(x->k0 + x->sg * i) * x->cell - x->p0) / x->dd : INFINITY;
}

static void cross_init(Cross *x, double p0, double dd, double smax, double cell) {
    x->p0 = p0; x->dd = dd; x->cell = cell; x->n = 0; x->k0 = 0; x->sg = 1;
    if (!(fabs(dd) > 1e-12)) return;
    double end = p0 + dd * smax, lo = p0 < end ? p0 : end, hi = p0 < end ? end : p0;
    i64 a = (i64)floor(lo / cell) + 1, b = (i64)ceil(hi / cell);
    if (b <= a) return;
    x->n = b - a;
    if (dd > 0) x->k0 = a; else { x->k0 = b - 1; x->sg = -1; }
}

/* Index of the first crossing with s > a. */
static inline i64 cross_seek(const Cross *x, double a) {
    if (x->n == 0) return 0;
    double g = floor(fabs(a * x->dd) / x->cell);
    i64 i = g > (double)x->n ? x->n : (i64)g;
    while (i > 0 && cross_s(x, i - 1) > a) i--;
    while (i < x->n && cross_s(x, i) <= a) i++;
    return i;
}

static inline uint8_t label(const Scene *S, i64 r, i64 c, double z) {
    double d = S->axis_d[(r - S->br0) * S->bw + (c - S->bc0)];
    for (i64 b = 0; b < S->nbands; b++) {
        const double *q = S->bands + 4 * b;
        if (z >= q[1] && z < q[2] && d <= q[3]) return (uint8_t)q[0];
    }
    return 15;                                                     /* BODY */
}

/* Labels of one azimuth's rays. Returns 0, or 1 if the ray touches a hole. */
static int scan_ray(const Scene *S, const Surface *F, i64 orow, i64 ocol, double ox, double oy, double eye_z,
                    double dx, double dy, const Cross *X, const Cross *Y, double smax, double c, const double *t, i64 nt, uint8_t *lab) {
    const double cell = S->cell, west = S->west, north = S->north;
    const i64 h = S->h, w = S->w;
    const double gc0 = (ox - west) / cell, gr0 = (north - oy) / cell, gcd = dx / cell, grd = -dy / cell;
    const double step = STEP1 * cell;
    const i64 nstep = (i64)ceil(smax / step);
    i64 p = 0, ix = 0, iy = 0;
    double sa = -1.0, nx = 0, ny = 0;                              /* sa < 0: the walk must be re-seeked */
    memset(lab, 0, (size_t)nt);
    for (i64 m = 0; m < nstep; m++) {
        double T = p < nt ? t[p] : INFINITY;
        for (int level = (m % PER2 == 0) ? 2 : 1; level >= 1; level--) {
            double a = (double)m * step, b = (double)(m + (level == 2 ? PER2 : 1)) * step;
            double ca = gc0 + a * gcd, cb = gc0 + b * gcd, ra = gr0 + a * grd, rb = gr0 + b * grd;
            /* one cell of margin on each side: a cell touching the stretch has its corner within it */
            i64 c0 = (i64)floor(ca < cb ? ca : cb) - 1, c1 = (i64)floor(ca < cb ? cb : ca) + 1;
            i64 r0 = (i64)floor(ra < rb ? ra : rb) - 1, r1 = (i64)floor(ra < rb ? rb : ra) + 1;
            float zm = level == 2 ? block_max(F->m2, F->h2, F->w2, SHIFT2, r0, r1, c0, c1)
                                  : block_max(F->m1, F->h1, F->w1, SHIFT1, r0, r1, c0, c1);
            double la = T * a, lb = T * b, q = c > 0 ? c * a * a : c * b * b;
            if ((double)zm - eye_z + SLACK < (la < lb ? la : lb) + q) {
                if (level == 2) m += PER2 - 1;
                goto next;                                          /* nothing here reaches the line */
            }
        }
        {
            double a = (double)m * step, b = (double)(m + 1) * step;
            if (sa < a) {                                           /* start with the chord that contains a */
                ix = cross_seek(X, a); iy = cross_seek(Y, a);
                nx = cross_s(X, ix); ny = cross_s(Y, iy);
                sa = 0.0;
                if (ix > 0) { double v = cross_s(X, ix - 1); if (v > sa) sa = v; }
                if (iy > 0) { double v = cross_s(Y, iy - 1); if (v > sa) sa = v; }
            }
            while (sa < b) {
                double sb = nx < ny ? nx : ny;
                if (sb > smax) sb = smax;
                if (!(sb > sa)) {
                    if (sb >= smax) return 0;                       /* the end of the ray */
                    while (nx <= sa) nx = cross_s(X, ++ix);
                    while (ny <= sa) ny = cross_s(Y, ++iy);
                    continue;
                }
                if (sb - sa > 1e-9) {
                    double sm = 0.5 * (sa + sb);
                    double fc = floor((ox + sm * dx - west) / cell), fr = floor((north - (oy + sm * dy)) / cell);
                    if (!(fr >= 0 && fr < (double)h && fc >= 0 && fc < (double)w)) return 0;   /* left the grid */
                    i64 r = (i64)fr, cc = (i64)fc;
                    if (r != orow || cc != ocol) {
                        double z = (double)F->top[r * w + cc];
                        if (F->holes && !isfinite(z)) return 1;
                        double la = T * sa, lb = T * sb, q = c > 0 ? c * sa * sa : c * sb * sb;
                        if (z - eye_z + SLACK >= (la < lb ? la : lb) + q && p < nt) {
                            double s1 = sa > 1e-6 ? sa : 1e-6;
                            double qa = c * s1 * s1, qb = c * sb * sb;
                            double ga = (z - qa - eye_z) / s1, gb = (z - qb - eye_z) / sb;
                            double g = ga > gb ? ga : gb;
                            if (g > T) {                            /* the first chord above these lines */
                                if (S->mask[r * w + cc]) {
                                    do {
                                        double zh = ga > T ? eye_z + sa * T + c * (sa * sa) : z;
                                        lab[p++] = label(S, r, cc, zh);
                                        T = p < nt ? t[p] : INFINITY;
                                    } while (p < nt && g > T);
                                } else {
                                    do { lab[p++] = 1; T = p < nt ? t[p] : INFINITY; } while (p < nt && g > T);
                                }
                                if (p == nt && !F->holes) return 0;
                            }
                        }
                    }
                }
                if (sb >= smax) return 0;
                while (nx <= sb) nx = cross_s(X, ++ix);
                while (ny <= sb) ny = cross_s(Y, ++iy);
                sa = sb;
            }
        }
    next:;
    }
    return 0;
}

/* --- metrics ------------------------------------------------------------------------------- */

/* numpy's pairwise summation of a contiguous array of doubles. */
static double pairwise(const double *a, i64 n) {
    if (n < 8) {
        double r = -0.0;
        for (i64 i = 0; i < n; i++) r += a[i];
        return r;
    }
    if (n <= 128) {
        double r[8];
        i64 i;
        for (int k = 0; k < 8; k++) r[k] = a[k];
        for (i = 8; i < n - (n % 8); i += 8)
            for (int k = 0; k < 8; k++) r[k] += a[i + k];
        double s = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for (; i < n; i++) s += a[i];
        return s;
    }
    i64 n2 = n / 2;
    n2 -= n2 % 8;
    return pairwise(a, n2) + pairwise(a + n2, n - n2);
}

double pairwise_sum(const double *a, i64 n) { return n ? pairwise(a, n) + 0.0 : 0.0; }

/* Groups: the six parts (labels 10..15), the dome group (10..14), the whole Capitol (10..15). */
#define NG 8
static int measure(const uint8_t *lab, i64 na, i64 nt, const double *w, double *deg2, i64 *rays) {
    i64 n[NG] = {0}, off[NG], at[NG], tot = 0;
    for (i64 i = 0; i < na * nt; i++) if (lab[i] >= 10) n[lab[i] - 10]++;
    n[6] = n[0] + n[1] + n[2] + n[3] + n[4];
    n[7] = n[6] + n[5];
    for (int g = 0; g < NG; g++) { off[g] = at[g] = tot; tot += n[g]; }
    double *buf = malloc((size_t)(tot + 1) * sizeof(double));
    if (!buf) return -1;
    for (i64 i = 0; i < na; i++) {
        const uint8_t *l = lab + i * nt;
        for (i64 j = 0; j < nt;) {
            uint8_t v = l[j];
            i64 e = j + 1;
            while (e < nt && l[e] == v) e++;
            if (v >= 10) {
                size_t len = (size_t)(e - j) * sizeof(double);
                memcpy(buf + at[v - 10], w + j, len); at[v - 10] += e - j;
                if (v < 15) { memcpy(buf + at[6], w + j, len); at[6] += e - j; }
                memcpy(buf + at[7], w + j, len); at[7] += e - j;
            }
            j = e;
        }
    }
    for (int g = 0; g < NG; g++) { rays[g] = n[g]; deg2[g] = pairwise_sum(buf + off[g], n[g]); }
    free(buf);
    return 0;
}

static double now(void) {
    struct timespec q;
    clock_gettime(CLOCK_MONOTONIC, &q);
    return (double)q.tv_sec + 1e-9 * (double)q.tv_nsec;
}

/* One observer. w is the solid angle per elevation row. lab_out, if given, receives the labels
 * (2, na, nt), reference first; seconds the time of the scans and of the metrics. Returns 0, 1 (the surface has a hole on a ray) or -1 (no memory). */
int view(const Scene *S, i64 orow, i64 ocol, double ox, double oy, double eye_z, i64 na, const double *dx, const double *dy, i64 nt,
         const double *t, const double *w, double smax, double c, double *ref_deg2, double *vis_deg2,
         i64 *ref_rays, i64 *vis_rays, i64 *violations, double *seconds, uint8_t *lab_out) {
    i64 n = na * nt;
    uint8_t *lab = lab_out ? lab_out : malloc((size_t)(2 * n) + 1);
    if (!lab) return -1;
    int rc = 0;
    double t0 = now();
    for (i64 i = 0; i < na && !rc; i++) {
        Cross X, Y;
        cross_init(&X, ox - S->west, dx[i], smax, S->cell);
        cross_init(&Y, S->north - oy, -dy[i], smax, S->cell);
        rc = scan_ray(S, &S->ref, orow, ocol, ox, oy, eye_z, dx[i], dy[i], &X, &Y, smax, c, t, nt, lab + i * nt)
             || scan_ray(S, &S->full, orow, ocol, ox, oy, eye_z, dx[i], dy[i], &X, &Y, smax, c, t, nt, lab + n + i * nt);
    }
    double t1 = now();
    if (!rc) {
        i64 v = 0;
        for (i64 i = 0; i < n; i++) v += (lab[n + i] >= 10) & (lab[n + i] != lab[i]);
        *violations = v;
        if (measure(lab, na, nt, w, ref_deg2, ref_rays) || measure(lab + n, na, nt, w, vis_deg2, vis_rays)) rc = -1;
    }
    seconds[0] = t1 - t0; seconds[1] = now() - t1;
    if (!lab_out) free(lab);
    return rc;
}

/* --- angular grid -------------------------------------------------------------------------- */

/* view_grid needs only extremes over the mask's cells. This finds, with approximate arithmetic, every
 * cell that could hold one (within 1e-9, against rounding errors near 1e-15); Python then
 * evaluates the original expressions on those cells alone. x, y, ground, top: per mask cell.
 * Returns the number of cells, or -1 when the caller must use every cell. */
static inline double pseudo(double u, double v) {                  /* increasing in the angle of (u, v) */
    double r = v / (fabs(u) + fabs(v));
    return u >= 0 ? r : (v >= 0 ? 2.0 - r : -2.0 - r);
}

i64 grid_candidates(i64 n, const double *x, const double *y, const float *ground, const float *top, double ox,
                    double oy, double eye_z, double ux, double uy, double half, double *tmp, i64 *idx, i64 cap) {
    double *lo = tmp, *hi = tmp + n, *el = tmp + 2 * n, *eh = tmp + 3 * n, *ss = tmp + 4 * n;
    double mlo = INFINITY, mhi = -INFINITY, mel = INFINITY, meh = -INFINITY, ms = 0;
    int bad = 0;
    for (i64 i = 0; i < n; i++) {
        double dx = x[i] - ox, dy = y[i] - oy, s = sqrt(dx * dx + dy * dy);
        double u = dx * ux + dy * uy, v = dy * ux - dx * uy;
        double sp = half / s, cp = sqrt(1.0 - sp * sp);
        bad |= (s <= 2.0 * half) | ((u < 0) & (fabs(v) < 0.05 * s + 2.0 * half));
        lo[i] = pseudo(u * cp + v * sp, v * cp - u * sp);
        hi[i] = pseudo(u * cp - v * sp, v * cp + u * sp);
        double a = s + half, b = s - half;
        el[i] = ((double)ground[i] - eye_z) / (a > 0.5 ? a : 0.5);
        eh[i] = ((double)top[i] - eye_z) / (b > 0.5 ? b : 0.5);
        ss[i] = s;
    }
    if (bad) return -1;                                             /* on the mask, or cells behind the eye */
    for (i64 i = 0; i < n; i++) {
        mlo = lo[i] < mlo ? lo[i] : mlo; mhi = hi[i] > mhi ? hi[i] : mhi;
        mel = el[i] < mel ? el[i] : mel; meh = eh[i] > meh ? eh[i] : meh; ms = ss[i] > ms ? ss[i] : ms;
    }
    if (!(isfinite(mlo) && isfinite(mhi) && isfinite(mel) && isfinite(meh))) return -1;
    double tl = 1e-9 * (1 + fabs(mel)), th = 1e-9 * (1 + fabs(meh));
    i64 k = 0;
    for (i64 i = 0; i < n; i++)
        if ((lo[i] <= mlo + 1e-9) | (hi[i] >= mhi - 1e-9) | (el[i] <= mel + tl) | (eh[i] >= meh - th)
            | (ss[i] >= ms * (1 - 1e-9))) {
            if (k == cap) return -1;
            idx[k++] = i;
        }
    return k;
}
