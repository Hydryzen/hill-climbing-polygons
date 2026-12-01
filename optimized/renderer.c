/*
 * Núcleo de ruka: rasterizado compatible con Pillow (polygon_generic) +
 * composición, error y rechazo temprano.
 *
 *
 *  - Las filas de un polígono se calculan UNA vez (prepare) como
 *    intervalos [inicio, fin] y se reutilizan en cada evaluación.
 *  - En cada fila solo se redibuja el tramo que toca el polígono viejo o
 *    el nuevo; el resto no puede cambiar.
 *  - El bucle evolutivo completo corre aquí; Python solo hace entrada/salida.
 */
#include <stdint.h>
#include <string.h>
#include <math.h>

#define MAXV 4              /* triángulos y cuadriláteros */
#define MAXS (2 * MAXV)     /* intervalos por fila, caso peor */

#define ROUND_UP(f) \
    ((int)((f) >= 0.0 ? floor((f) + 0.5F) : -floor(fabs(f) + 0.5F)))

#define ROUND_DOWN(f) \
    ((int)((f) >= 0.0 ? ceil((f) - 0.5F) : -ceil(fabs(f) - 0.5F)))

typedef struct {
    int d;
    int x0, y0;
    int xmin, ymin, xmax, ymax;
    float dx;
} Edge;

static void add_edge(Edge *e, int x0, int y0, int x1, int y1)
{
    e->xmin = (x0 <= x1) ? x0 : x1;
    e->xmax = (x0 <= x1) ? x1 : x0;

    e->ymin = (y0 <= y1) ? y0 : y1;
    e->ymax = (y0 <= y1) ? y1 : y0;

    if (y0 == y1) {
        e->d = 0;
        e->dx = 0.0f;
    } else {
        e->dx = (float)(x1 - x0) / (float)(y1 - y0);
        e->d = (y0 == e->ymin) ? 1 : -1;
    }

    e->x0 = x0;
    e->y0 = y0;
}
typedef struct { int16_t a, b; } Span;     /* ambos extremos incluidos */

/* Añade [a, b] manteniendo la lista ordenada y sin solapes, para que
   ningún píxel se mezcle dos veces (equivale a la máscara). */
static int add_span(Span *s, int n, int a, int b, int width)
{
    if (a < 0) a = 0;
    if (b >= width) b = width - 1;
    if (a > b) return n;

    int i = 0;
    while (i < n && s[i].b + 1 < a) i++;
    int j = i;
    while (j < n && s[j].a <= b + 1) {
        if (s[j].a < a) a = s[j].a;
        if (s[j].b > b) b = s[j].b;
        j++;
    }
    memmove(s + i + 1, s + j, (size_t)(n - j) * sizeof(Span));
    s[i].a = (int16_t)a;
    s[i].b = (int16_t)b;
    return n - (j - i) + 1;
}

/* Calcula los intervalos de cada fila del polígono. Sin malloc. */
static void prepare(const int32_t *vertices, int count, int width, int height,
             uint8_t *row_count, Span *spans)
{
    Edge edges[MAXV];
    Edge *edge_table[MAXV];
    float xx[2 * MAXV];
    int n = 0;

    for (int i = 0; i < count - 1; i++) {
        int x0 = vertices[i * 2], y0 = vertices[i * 2 + 1];
        int x1 = vertices[i * 2 + 2], y1 = vertices[i * 2 + 3];

        /* Pillow une segmentos horizontales consecutivos. */
        if (y0 == y1 && i != 0 && y0 == vertices[i * 2 - 1]) {
            Edge *last = &edges[n - 1];
            if (x1 > x0 && x0 > vertices[i * 2 - 2]) {
                last->xmax = x1;
                continue;
            } else if (x1 < x0 && x0 < vertices[i * 2 - 2]) {
                last->xmin = x1;
                continue;
            }
        }
        add_edge(&edges[n++], x0, y0, x1, y1);
    }
    int end = count - 1;
    if (vertices[end * 2] != vertices[0] ||
        vertices[end * 2 + 1] != vertices[1]) {
        add_edge(&edges[n++], vertices[end * 2], vertices[end * 2 + 1],
                 vertices[0], vertices[1]);
    }

    int ymin = height - 1, ymax = 0, edge_count = 0;
    for (int i = 0; i < n; i++) {
        if (edges[i].ymin < ymin) ymin = edges[i].ymin;
        if (edges[i].ymax > ymax) ymax = edges[i].ymax;
        if (edges[i].ymin != edges[i].ymax)
            edge_table[edge_count++] = &edges[i];
    }
    int polygon_ymax = ymax;
    if (ymin < 0) ymin = 0;
    if (ymax >= height) ymax = height - 1;

    for (int y = ymin; y <= ymax; y++) {
        Span *s = spans + (size_t)y * MAXS;
        int ns = 0, j = 0;

        /* Las aristas horizontales se dibujan por separado. */
        for (int i = 0; i < n; i++)
            if (edges[i].ymin == y && edges[i].ymax == y)
                ns = add_span(s, ns, edges[i].xmin, edges[i].xmax, width);

        for (int i = 0; i < edge_count; i++) {
            Edge *current = edge_table[i];

            if (y >= current->ymin && y <= current->ymax) {
                xx[j++] =
                    (y - current->y0) * current->dx + current->x0;

                if (y == current->ymax && y < polygon_ymax) {
                    xx[j] = xx[j - 1];
                    j++;
                }
                else if ((y == current->ymin || y == current->ymax) &&
                         current->dx != 0.0f) {

                    for (int q = 0; q < i; q++) {
                        Edge *other = edge_table[q];

                        if ((y != other->ymin && y != other->ymax) ||
                            other->dx == 0.0f) {
                            continue;
                        }

                        if (roundf(xx[j - 1]) ==
                            roundf(
                                (y - other->y0) * other->dx + other->x0
                            )) {

                            int offset = (y == current->ymax) ? -1 : 1;

                            float adjacent =
                                (y + offset - current->y0) *
                                current->dx + current->x0;

                            if (y + offset >= other->ymin &&
                                y + offset <= other->ymax) {

                                float adjacent_other =
                                    (y + offset - other->y0) *
                                    other->dx + other->x0;

                                if (xx[j - 1] > adjacent + 1.0f &&
                                    xx[j - 1] > adjacent_other + 1.0f) {

                                    xx[j - 1] =
                                        roundf(fmaxf(
                                            adjacent,
                                            adjacent_other
                                        )) + 1.0f;
                                }
                                else if (xx[j - 1] < adjacent - 1.0f &&
                                         xx[j - 1] < adjacent_other - 1.0f) {

                                    xx[j - 1] =
                                        roundf(fminf(
                                            adjacent,
                                            adjacent_other
                                        )) - 1.0f;
                                }

                                break;
                            }
                        }
                    }
                }
            }
        }

        /* Ordenación por inserción: son como mucho 8 valores. */
        for (int i = 1; i < j; i++) {
            float v = xx[i];
            int k = i;
            while (k > 0 && xx[k - 1] > v) { xx[k] = xx[k - 1]; k--; }
            xx[k] = v;
        }
        for (int i = 1; i < j; i += 2) {
            int a = ROUND_UP(xx[i - 1]);
            int b = ROUND_DOWN(xx[i]);
            ns = add_span(s, ns, a, b, width);
        }
        row_count[y] = (uint8_t)ns;
    }
}

/* Debe coincidir con la clase Context de ruka.py. */
typedef struct {
    int32_t width, height;
    int32_t max_polys, quad;
    int32_t count, free_slot;
    uint64_t rng;
    int64_t accepted;
    double total_err;
    const float *bg;            /* 3 */
    const float *target;        /* planos: 3 x alto x ancho */
    float *canvas;              /* planos: 3 x alto x ancho */
    double *prefix;             /* error acumulado: alto x (ancho + 1) */
    float *out;                 /* región candidata, en planos */
    int32_t *row_range;         /* alto x 2: tramo redibujado [lo, hi) */
    int32_t *order;             /* capa -> slot */
    int32_t *pts;               /* slot x MAXV x 2 */
    int32_t *nv;                /* slot */
    int32_t *color;             /* slot x 3 */
    int32_t *alpha;             /* slot */
    int32_t *box;               /* slot x 4: x0, y0, x1, y1 */
    float *src;                 /* slot x 4: color*alpha (3) y 1-alpha */
    uint8_t *row_count;         /* slot x alto */
    Span *spans;                /* slot x alto x MAXS */
    int32_t *active;
} Context;

/* Deja un slot listo para dibujar a partir de pts, nv, color y alpha. */
void load_slot(Context *c, int s)
{
    const int32_t *p = c->pts + 2 * MAXV * s;
    int32_t *box = c->box + 4 * s;
    int x0 = p[0], y0 = p[1], x1 = p[0], y1 = p[1];

    for (int i = 1; i < c->nv[s]; i++) {
        if (p[2*i] < x0) x0 = p[2*i];
        if (p[2*i] > x1) x1 = p[2*i];
        if (p[2*i+1] < y0) y0 = p[2*i+1];
        if (p[2*i+1] > y1) y1 = p[2*i+1];
    }
    box[0] = x0 > 0 ? x0 : 0;
    box[1] = y0 > 0 ? y0 : 0;
    box[2] = x1 + 1 < c->width ? x1 + 1 : c->width;
    box[3] = y1 + 1 < c->height ? y1 + 1 : c->height;

    const float a = (float)c->alpha[s] / 255.0f;
    for (int ch = 0; ch < 3; ch++)
        c->src[4*s + ch] = (float)c->color[3*s + ch] * a;
    c->src[4*s + 3] = 1.0f - a;

    prepare(p, c->nv[s], c->width, c->height,
            c->row_count + (size_t)s * c->height,
            c->spans + (size_t)s * c->height * MAXS);
}

static void blend(float *restrict p, int len, float add, float inv)
{
    for (int i = 0; i < len; i++) p[i] = add + p[i] * inv;
}

static double row_error(const float *restrict r, const float *restrict g,
                        const float *restrict b, const float *restrict tr,
                        const float *restrict tg, const float *restrict tb,
                        int len)
{
    /* 8 acumuladores independientes: el compilador puede usar SIMD. */
    double acc[8] = {0};
    int x = 0;
    for (; x + 8 <= len; x += 8) {
        for (int k = 0; k < 8; k++) {
            float dr = r[x+k] - tr[x+k], dg = g[x+k] - tg[x+k];
            float db = b[x+k] - tb[x+k];
            acc[k] += (double)(dr*dr + dg*dg + db*db);
        }
    }
    for (; x < len; x++) {
        float dr = r[x] - tr[x], dg = g[x] - tg[x], db = b[x] - tb[x];
        acc[0] += (double)(dr*dr + dg*dg + db*db);
    }
    return ((acc[0] + acc[1]) + (acc[2] + acc[3])) +
           ((acc[4] + acc[5]) + (acc[6] + acc[7]));
}

/* Amplía [lo, hi) con lo que el slot s pinta en la fila y. */
static void extend(const Context *c, int s, int y, int *lo, int *hi)
{
    if (s < 0 || y < c->box[4*s+1] || y >= c->box[4*s+3]) return;
    size_t at = (size_t)s * c->height + y;
    int n = c->row_count[at];
    if (!n) return;
    const Span *sp = c->spans + at * MAXS;
    if (sp[0].a < *lo) *lo = sp[0].a;
    if (sp[n-1].b + 1 > *hi) *hi = sp[n-1].b + 1;
}

/* Renderiza en c->out y devuelve error_nuevo - error_viejo al cambiar el
   polígono old_slot por new_slot (-1 = ninguno). Si ya no puede mejorar,
   abandona y devuelve 0. force=1: render completo de la región. */
static double evaluate(const Context *c, int layers, int new_slot,
                       int old_slot, const int *r, int force)
{
    const int x0 = r[0], y0 = r[1], x1 = r[2], y1 = r[3];
    const int rw = x1 - x0, W = c->width, H = c->height;
    const size_t area = (size_t)rw * (y1 - y0), plane = (size_t)W * H;
    int m = 0;
    double old_err = 0.0, new_err = 0.0;

    for (int y = y0; y < y1; y++) {
        int lo = W, hi = 0;
        if (force) {
            lo = x0;
            hi = x1;
        } else {
            extend(c, new_slot, y, &lo, &hi);
            extend(c, old_slot, y, &lo, &hi);
            if (lo >= hi) lo = hi = x0;
            const double *p = c->prefix + (size_t)y * (W + 1);
            old_err += p[hi] - p[lo];
        }
        c->row_range[2*y] = lo;
        c->row_range[2*y+1] = hi;
    }
    if (!force && old_err <= 0.0) return 0.0;

    for (int i = 0; i < layers; i++) {
        int s = c->order[i];
        const int32_t *b = c->box + 4 * s;
        if (b[0] < x1 && b[2] > x0 && b[1] < y1 && b[3] > y0)
            c->active[m++] = s;
    }

    for (int y = y0; y < y1; y++) {
        const int lo = c->row_range[2*y], hi = c->row_range[2*y+1];
        const int len = hi - lo;
        if (len <= 0) continue;

        float *row[3];
        for (int ch = 0; ch < 3; ch++) {
            row[ch] = c->out + ch * area + (size_t)(y - y0) * rw + (lo - x0);
            for (int x = 0; x < len; x++) row[ch][x] = c->bg[ch];
        }
        for (int k = 0; k < m; k++) {
            const int s = c->active[k];
            const int32_t *box = c->box + 4 * s;
            if (y < box[1] || y >= box[3] || box[0] >= hi || box[2] <= lo)
                continue;
            size_t at = (size_t)s * H + y;
            const Span *sp = c->spans + at * MAXS;
            const float *src = c->src + 4 * s;
            for (int q = 0; q < c->row_count[at]; q++) {
                int a = sp[q].a > lo ? sp[q].a : lo;
                int e = sp[q].b + 1 < hi ? sp[q].b + 1 : hi;
                if (a >= e) continue;
                for (int ch = 0; ch < 3; ch++)
                    blend(row[ch] + (a - lo), e - a, src[ch], src[3]);
            }
        }
        const float *t = c->target + (size_t)y * W + lo;
        new_err += row_error(row[0], row[1], row[2],
                             t, t + plane, t + 2 * plane, len);
        /* El error solo crece fila a fila. */
        if (!force && new_err >= old_err) return 0.0;
    }
    return new_err - old_err;
}

/* Copia los tramos aceptados al lienzo y actualiza el error acumulado. */
static void commit(const Context *c, const int *r)
{
    const int x0 = r[0], y0 = r[1], x1 = r[2], y1 = r[3];
    const int rw = x1 - x0, W = c->width;
    const size_t area = (size_t)rw * (y1 - y0), plane = (size_t)W * c->height;

    for (int y = y0; y < y1; y++) {
        const int lo = c->row_range[2*y], hi = c->row_range[2*y+1];
        if (lo >= hi) continue;
        size_t at = (size_t)y * W;
        for (int ch = 0; ch < 3; ch++)
            memcpy(c->canvas + ch * plane + at + lo,
                   c->out + ch * area + (size_t)(y - y0) * rw + (lo - x0),
                   (size_t)(hi - lo) * sizeof(float));
        double *p = c->prefix + (size_t)y * (W + 1);
        for (int x = lo; x < W; x++) {
            float dr = c->canvas[at + x] - c->target[at + x];
            float dg = c->canvas[plane + at + x] - c->target[plane + at + x];
            float db = c->canvas[2*plane + at + x] - c->target[2*plane + at + x];
            p[x + 1] = p[x] + (double)(dr*dr + dg*dg + db*db);
        }
    }
}

/* Dibuja el lienzo completo con las capas actuales. */
void render_full(Context *c)
{
    const int full[4] = {0, 0, c->width, c->height};
    evaluate(c, c->count, -1, -1, full, 1);
    commit(c, full);
    c->total_err = 0.0;
    for (int y = 0; y < c->height; y++)
        c->total_err += c->prefix[(size_t)y * (c->width + 1) + c->width];
}

/* ------------------------------------------------------------------ */
/* Evolución (misma secuencia aleatoria que el script original)       */
/* ------------------------------------------------------------------ */

static uint64_t next_u64(Context *c)       /* xorshift64* */
{
    uint64_t x = c->rng;
    x ^= x >> 12;
    x ^= x << 25;
    x ^= x >> 27;
    c->rng = x;
    return x * 0x2545F4914F6CDD1DULL;
}

static int rand_int(Context *c, int a, int b)
{
    return a + (int)(next_u64(c) % (uint64_t)(b - a + 1));
}

static double rand_unit(Context *c)
{
    return (double)(next_u64(c) >> 11) * (1.0 / 9007199254740992.0);
}

static int clamp(int v, int lo, int hi)
{
    return v < lo ? lo : (v > hi ? hi : v);
}

static void random_poly(Context *c, int s)
{
    const int w = c->width, h = c->height;
    const int n = c->quad ? 4 : 3;
    const int cx = rand_int(c, 0, w - 1);
    const int cy = rand_int(c, 0, h - 1);
    const int lo = w / 25 > 4 ? w / 25 : 4;
    const int hi = w / 8 > 8 ? w / 8 : 8;
    const int size = rand_int(c, lo, hi);
    int32_t *p = c->pts + 2 * MAXV * s;

    for (int i = 0; i < n; i++) {
        p[2*i] = clamp(cx + rand_int(c, -size, size), 0, w - 1);
        p[2*i+1] = clamp(cy + rand_int(c, -size, size), 0, h - 1);
    }
    c->nv[s] = n;
    for (int ch = 0; ch < 3; ch++)
        c->color[3*s + ch] =
            (int)c->target[(size_t)ch * w * h + (size_t)cy * w + cx];
    c->alpha[s] = rand_int(c, 40, 180);
}

/* Copia el polígono `from` en el slot `to` y lo modifica un poco. */
static void perturb(Context *c, int from, int to)
{
    int32_t *p = c->pts + 2 * MAXV * to;
    memcpy(p, c->pts + 2 * MAXV * from, 2 * MAXV * sizeof(int32_t));
    memcpy(c->color + 3 * to, c->color + 3 * from, 3 * sizeof(int32_t));
    c->nv[to] = c->nv[from];
    c->alpha[to] = c->alpha[from];

    const double choice = rand_unit(c);
    if (choice < 0.5) {
        for (int i = 0; i < c->nv[to]; i++) {
            p[2*i] = clamp(p[2*i] + rand_int(c, -4, 4), 0, c->width - 1);
            p[2*i+1] = clamp(p[2*i+1] + rand_int(c, -4, 4),
                             0, c->height - 1);
        }
    } else if (choice < 0.8) {
        for (int ch = 0; ch < 3; ch++)
            c->color[3*to + ch] =
                clamp(c->color[3*to + ch] + rand_int(c, -15, 15), 0, 255);
    } else {
        c->alpha[to] = clamp(c->alpha[to] + rand_int(c, -20, 20), 15, 255);
    }
}

/* Ejecuta `steps` intentos de la estrategia (1+1). */
void evolve(Context *c, int64_t steps)
{
    while (steps-- > 0) {
        const double u = rand_unit(c);
        const int adding = c->count < c->max_polys && u < 0.5;
        if (!adding && c->count == 0) continue;

        const int idx = adding ? c->count
                               : (int)(next_u64(c) % (uint64_t)c->count);
        const int slot = c->free_slot;
        const int old_slot = adding ? -1 : c->order[idx];

        if (adding) random_poly(c, slot);
        else perturb(c, old_slot, slot);
        load_slot(c, slot);

        int r[4];
        memcpy(r, c->box + 4 * slot, sizeof r);
        if (!adding) {
            const int32_t *o = c->box + 4 * old_slot;
            if (o[0] < r[0]) r[0] = o[0];
            if (o[1] < r[1]) r[1] = o[1];
            if (o[2] > r[2]) r[2] = o[2];
            if (o[3] > r[3]) r[3] = o[3];
        }

        c->order[idx] = slot;
        const double delta =
            evaluate(c, c->count + adding, slot, old_slot, r, 0);

        /* El umbral descarta "mejoras" que son ruido de coma flotante. */
        if (delta < -1e-4) {
            commit(c, r);
            c->total_err += delta;
            c->accepted++;
            if (adding) c->free_slot = ++c->count;
            else c->free_slot = old_slot;
        } else if (!adding) {
            c->order[idx] = old_slot;
        }
    }
}
