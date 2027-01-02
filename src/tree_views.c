/* Dome visibility through see-through trees, for many observers. See src/tree_views.py.
 * One walk per azimuth outward from the eye gives four answers for the same rays:
 *   ref      dome against bare ground and the Capitol alone
 *   solid    every tree a solid column (the published assumption)
 *   through  buildings solid, trees thinning the view: exp(-optical depth)
 *   removed  buildings solid, no trees
 * A direction that buildings or ground close completely is abandoned; if any other direction sees the dome,
 * the closed ones are walked again to complete `ref`. Where nothing is seen in any case, `ref` is partial.
 * With `vox` (src/object_views.py) it also plays KW possible worlds at once: objects that are neither building nor
 * tree are stacks of layers, each with a bit per world saying whether it blocks there, and each world scales the
 * depth of the trees by its own factor. `worlds` gets the dome seen in each.
 * Blocks: a coarse map keeps the highest thing in each square of cells. Where a whole square stays below everything
 * that could change an answer, the walk jumps to its far side. The answers are the same with and without (tested).
 * Heights and distances in metres. Elevations are sampled evenly in tan(elevation), so the rays that
 * cross a crown cell form a contiguous range and optical depth can be kept as a difference array. */
#include <math.h>
#include <stdint.h>
#include <string.h>
#define MAXT 512
#define KW 32

#define MAXL 4
static struct { int64_t n, sh[MAXL], w[MAXL]; const float *top[MAXL], *gnd[MAXL]; } BL;

/* Levels from coarse to fine; squares of 2^sh cells. top: highest of anything, gnd: highest ground (both huge where the
 * Capitol is, so it is never jumped). n = 0 turns jumping off. */
void set_blocks(int64_t n, const int64_t *sh, const int64_t *w, const float **top, const float **gnd) {
    BL.n = n;
    for (int64_t i = 0; i < n; i++) { BL.sh[i] = sh[i]; BL.w[i] = w[i]; BL.top[i] = top[i]; BL.gnd[i] = gnd[i]; }
}

/* The most any point at height z (above the eye: a = z - eye) can reach in slope between distances s0 and s1. */
static inline double reach(double a, double s0, double s1, double c) { return a / (a > 0 ? s0 : s1) - c * s0; }

typedef struct { double z0, z1, r; } Band;

static inline double slope(double z, double sa, double sb, double c, double eye) {
    double a = (z - c * sa * sa - eye) / sa, b = (z - c * sb * sb - eye) / sb;
    return a > b ? a : b;
}

/* out: n x 4 doubles, square degrees. */
void views(int64_t n, const double *ox, const double *oy, const double *eyez, int64_t H, int64_t W, double x0, double y1,
           double cell, const float *ground, const float *hard, const float *solid, const float *kappa, const float *base,
           const uint8_t *mask, double ax, double ay, int64_t nb, const double *bands, double res, double c, double *out,
           const int32_t *vox, const uint32_t *occ, int64_t nl, double dz, const float *vtop, const double *factor, double *worlds)
{
    const Band *B = (const Band *)bands;
    double rmax = 0;
    for (int64_t b = 0; b < nb; b++) if (B[b].r > rmax) rmax = B[b].r;
    for (int64_t i = 0; i < n; i++) {
        double *o = out + 4 * i, eye = eyez[i];
        o[0] = o[1] = o[2] = o[3] = 0;
        double *wd = vox ? worlds + KW * i : 0;
        if (vox) memset(wd, 0, sizeof(double) * KW);
        double dx0 = ax - ox[i], dy0 = ay - oy[i], D = hypot(dx0, dy0);
        if (D < rmax + 2) { o[0] = NAN; continue; }
        uint32_t own = 0;                                                  /* worlds where an object is at the eye itself */
        if (vox) {
            int64_t m = (int64_t)floor((y1 - oy[i]) / cell) * W + (int64_t)floor((ox[i] - x0) / cell);
            if (vox[m] >= 0 && eye < vtop[m]) { int64_t l = (int64_t)((eye - ground[m]) / dz); if (l < nl) own = occ[vox[m] * nl + l]; }
        }
        double half = asin(rmax / D), a0 = atan2(dy0, dx0);
        double tlo = 1e9, thi = -1e9;
        for (int64_t b = 0; b < nb; b++) {
            double zl = B[b].z0 - eye - c * D * D, zh = fmin(B[b].z1, 369.0) - eye - c * D * D;
            tlo = fmin(tlo, fmin(zl / (D + B[b].r), zl / (D - B[b].r)));
            thi = fmax(thi, zh / (D - B[b].r));
        }
        double dt = res / D, da = res / D;
        int64_t nt = (int64_t)ceil((thi - tlo) / dt), na = (int64_t)ceil(2 * half / da);
        if (nt > MAXT) { nt = MAXT; }
        if (na > 400) na = 400;
        dt = (thi - tlo) / nt; da = 2 * half / na;
        double sum[4] = {0, 0, 0, 0}, w[MAXT];
        for (int64_t j = 0; j < nt; j++) { double t = tlo + (j + .5) * dt; w[j] = pow(1 + t * t, -1.5) * dt * da; }
        uint8_t shut[400] = {0};
        for (int pass = 0; pass < 2; pass++) {
        if (pass && !(sum[3] > 0)) break;
        for (int64_t k = 0; k < na; k++) {
            if (pass && !shut[k]) continue;
            double kept = sum[0];
            double phi = a0 - half + (k + .5) * da, dx = cos(phi), dy = sin(phi);
            double px = (ox[i] - x0) / cell, py = (y1 - oy[i]) / cell;     /* column, row coordinates */
            int64_t q = (int64_t)floor(px), r = (int64_t)floor(py);
            double ux = dx / cell, uy = -dy / cell;
            int sx = ux > 0 ? 1 : -1, sy = uy > 0 ? 1 : -1;
            double tdx = ux != 0 ? fabs(1 / ux) : 1e18, tdy = uy != 0 ? fabs(1 / uy) : 1e18;
            const double tx0 = ux != 0 ? ((ux > 0 ? q + 1 - px : px - q) * tdx) : 1e18;
            const double ty0 = uy != 0 ? ((uy > 0 ? r + 1 - py : py - r) * tdy) : 1e18;
            /* crossings are always start + count x step, so a jump lands on exactly the numbers a walk would */
            int64_t ix = 0, iy = 0, tried[MAXL] = {-1, -1, -1, -1};
            double tx = tx0, ty = ty0;
            double gm = -1e9, hm = -1e9, sm = -1e9, sa = fmin(tx, ty), end = D + rmax + 2;
            double dif[MAXT + 1], thr[MAXT], dep[MAXT];
            uint32_t bits[MAXT];
            if (vox) for (int64_t j = 0; j < nt; j++) bits[j] = own;
            memset(dif, 0, sizeof(double) * (nt + 1));
            if (q >= 0 && r >= 0 && q < W && r < H) {                      /* standing in a crown: the way out of the eye's own cell */
                int64_t m = r * W + q;
                if (kappa[m] > 0 && !mask[m] && base[m] < eye && solid[m] > eye) dif[0] += kappa[m] * sa;
            }
            int in = 0; int64_t jn = 0;                                    /* rays below jn have hit the Capitol */
            if (tx < ty) { q += sx; tx = tx0 + ++ix * tdx; } else { r += sy; ty = ty0 + ++iy * tdy; }
            while (sa < end && jn < nt) {
                if (r < 0 || q < 0 || r >= H || q >= W) break;
                if (!in && sa > 1e-6) {
                    int jumped = 0;
                    for (int64_t v = 0; v < BL.n; v++) {
                        int64_t sh = BL.sh[v], b = (r >> sh) * BL.w[v] + (q >> sh);
                        if (b == tried[v]) continue;
                        tried[v] = b;
                        int64_t M = ((int64_t)1 << sh) - 1;
                        int64_t nx = sx > 0 ? M + 1 - (q & M) : (q & M) + 1, ny = sy > 0 ? M + 1 - (r & M) : (r & M) + 1;
                        double X = tx0 + (ix + nx - 1) * tdx, Y = ty0 + (iy + ny - 1) * tdy, e = fmin(X, Y);
                        double lt = (hm > tlo ? hm : tlo) - 1e-12, lg = (gm > tlo ? gm : tlo) - 1e-12;
                        if (reach(BL.top[v][b] - eye, sa, e, c) >= lt || reach(BL.gnd[v][b] - eye, sa, e, c) >= lg) continue;
                        if (X < Y) {                     /* out through the side; on a tie the walk takes y first */
                            int64_t k = ty > X ? 0 : (int64_t)((X - ty) / tdy) + 1;
                            while (k > 0 && ty0 + (iy + k - 1) * tdy > X) k--;
                            while (ty0 + (iy + k) * tdy <= X) k++;
                            ix += nx; iy += k; q += sx * nx; r += sy * k;
                        } else {
                            int64_t k = tx >= Y ? 0 : (int64_t)((Y - tx) / tdx) + 1;
                            while (k > 0 && tx0 + (ix + k - 1) * tdx >= Y) k--;
                            while (tx0 + (ix + k) * tdx < Y) k++;
                            iy += ny; ix += k; r += sy * ny; q += sx * k;
                        }
                        tx = tx0 + ix * tdx; ty = ty0 + iy * tdy; sa = e;
                        jumped = 1;
                        break;
                    }
                    if (jumped) continue;
                }
                double sb = fmin(tx, ty);
                int64_t m = r * W + q;
                if (sb - sa > 1e-9 && sa > 1e-6) {
                    if (mask[m]) {
                        if (!in) { double s = 0; in = 1; for (int64_t j = 0; j < nt; j++) { s += dif[j]; thr[j] = exp(-s); dep[j] = s > 1e-9 ? s : 0; } }
                        double sl = slope(solid[m], sa, sb, c, eye);
                        double mid = .5 * (sa + sb), hx = ox[i] + mid * dx - ax, hy = oy[i] + mid * dy - ay, rad = hypot(hx, hy);
                        while (jn < nt) {
                            double t = tlo + (jn + .5) * dt;
                            if (t > sl) break;
                            double z = fmin(solid[m], eye + sa * t + c * sa * sa);
                            for (int64_t b = 0; b < nb; b++) if (z >= B[b].z0 && z < B[b].z1 && rad <= B[b].r) {
                                if (t > gm) {
                                    sum[0] += w[jn];
                                    if (t > hm) { sum[3] += w[jn]; sum[2] += w[jn] * thr[jn];
                                        if (vox) for (int v = 0; v < KW; v++) if (!(bits[jn] >> v & 1)) wd[v] += w[jn] * (dep[jn] > 0 ? exp(-dep[jn] * factor[v]) : 1);
                                    }
                                    if (t > sm) sum[1] += w[jn];
                                }
                                break;
                            }
                            jn++;
                        }
                    } else {
                        double g = slope(ground[m], sa, sb, c, eye), h = g, s;
                        if (hard[m] > ground[m]) h = slope(hard[m], sa, sb, c, eye);
                        s = h;
                        if (solid[m] > hard[m]) s = slope(solid[m], sa, sb, c, eye);
                        if (g > gm) gm = g;
                        if (h > hm) { hm = h; if (hm >= thi && !pass) { shut[k] = 1; sum[0] = kept; break; } }      /* nothing left in any case */
                        if (s > sm) sm = s;
                        if (vox && vox[m] >= 0 && !in) {
                            const uint32_t *q0 = occ + (int64_t)vox[m] * nl;
                            for (int64_t l = 0; l < nl; l++) {
                                double zb = ground[m] + l * dz, zt = fmin(zb + dz, vtop[m]);
                                if (zb >= vtop[m]) break;
                                if (!q0[l]) continue;
                                double a = (zb - c * sa * sa - eye) / sa, b = (zb - c * sb * sb - eye) / sb;
                                double fa = ceil(((a < b ? a : b) - tlo) / dt - .5), fb = floor((slope(zt, sa, sb, c, eye) - tlo) / dt - .5);
                                if (fa < 0) fa = 0;
                                if (fb > nt - 1) fb = nt - 1;
                                for (int64_t j = (int64_t)fa; j <= fb; j++) bits[j] |= q0[l];
                            }
                        }
                        if (kappa[m] > 0 && !in) {
                            double mid = .5 * (sa + sb), off = c * mid * mid + eye;
                            double lo = (base[m] - off) / mid, hi = (solid[m] - off) / mid;
                            double fa = ceil((lo - tlo) / dt - .5), fb = floor((hi - tlo) / dt - .5);
                            if (fa < 0) fa = 0;
                            if (fb > nt - 1) fb = nt - 1;
                            /* a crown wholly behind the skyline so far cannot dim anything (and would leave rounding crumbs) */
                            if (fa <= fb && hi > hm) { double x = kappa[m] * (sb - sa); dif[(int64_t)fa] += x; dif[(int64_t)fb + 1] -= x; }
                        }
                    }
                }
                sa = sb;
                if (tx < ty) { q += sx; tx = tx0 + ++ix * tdx; } else { r += sy; ty = ty0 + ++iy * tdy; }
            }
        }
        }
        const double d2 = (180 / M_PI) * (180 / M_PI);
        for (int v = 0; v < 4; v++) o[v] = sum[v] * d2;
        if (vox) for (int v = 0; v < KW; v++) wd[v] *= d2;
    }
}

/* Count, for each object layer, the pulses that went through it. A pulse is followed from its last return (x, y, z)
 * back up towards the aircraft, (dx, dy) per metre of height, until it is above every layer. */
void march(int64_t n, const double *x, const double *y, const double *z, const float *dx, const float *dy, int64_t H, int64_t W,
           double x0, double y1, double cell, const float *ground, const int32_t *vox, int64_t nl, double dz, uint16_t *pass)
{
    const double up = nl * dz + 15;
    for (int64_t i = 0; i < n; i++) {
        int64_t last = -1;
        {   /* the layer it stopped in is a hit, not a pass (unless it stopped on the ground) */
            int64_t q = (int64_t)floor((x[i] - x0) / cell), r = (int64_t)floor((y1 - y[i]) / cell);
            if (q >= 0 && r >= 0 && q < W && r < H && vox[r * W + q] >= 0) {
                double a = z[i] - ground[r * W + q];
                if (a > .3 && a < nl * dz) last = vox[r * W + q] * nl + (int64_t)(a / dz);
            }
        }
        /* exact: go from crossing to crossing of cell walls and layer floors */
        double h = 1e-6;
        for (int guard = 0; h < up && guard < 2000; guard++) {
            double px = (x[i] + h * dx[i] - x0) / cell, py = (y1 - y[i] - h * dy[i]) / cell, vx = dx[i] / cell, vy = -dy[i] / cell;
            int64_t q = (int64_t)floor(px), r = (int64_t)floor(py);
            if (q < 0 || r < 0 || q >= W || r >= H) break;
            double nx = vx > 0 ? (q + 1 - px) / vx : vx < 0 ? (q - px) / vx : 1e9, ny = vy > 0 ? (r + 1 - py) / vy : vy < 0 ? (r - py) / vy : 1e9;
            double step = fmin(nx, ny), a = z[i] + h - ground[r * W + q];
            int64_t m = r * W + q;
            if (vox[m] >= 0) {
                if (a >= 0) {
                    int64_t l = (int64_t)(a / dz);
                    if (l < nl) { int64_t k = vox[m] * nl + l; if (k != last) { if (pass[k] < 65535) pass[k]++; last = k; } }
                    step = fmin(step, (l + 1) * dz - a);
                } else step = fmin(step, -a);
            }
            h += (step > 0 ? step : 0) + 1e-6;
        }
    }
}
