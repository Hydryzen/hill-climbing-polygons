import argparse
import os
import pickle
import signal
import sys
import time
import numpy as np
from PIL import Image, ImageDraw
import ctypes


# ---------------------------------------------------------------------------
# PRNG rápido (xorshift64*)
# ---------------------------------------------------------------------------

class FastRNG:
    __slots__ = ("state",)

    def __init__(self, seed):
        s = (seed ^ 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        self.state = s or 0xDEADBEEFCAFEBABE

    def next_u64(self):
        x = self.state
        x ^= (x >> 12) & 0xFFFFFFFFFFFFFFFF
        x ^= (x << 25) & 0xFFFFFFFFFFFFFFFF
        x ^= (x >> 27) & 0xFFFFFFFFFFFFFFFF
        self.state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def randint(self, a, b):
        return a + (self.next_u64() % (b - a + 1))

    def random(self):
        return (self.next_u64() >> 11) * (1.0 / 9007199254740992.0)

    def randrange(self, n):
        return self.next_u64() % n


# ---------------------------------------------------------------------------
# Poly con bbox cacheado
# ---------------------------------------------------------------------------

class Poly:
    __slots__ = ("pts", "color", "alpha", "kind", "_bbox")

    def __init__(self, pts, color, alpha, kind):
        self.pts = pts
        self.color = color
        self.alpha = alpha
        self.kind = kind
        self._bbox = None

    def bbox(self, w, h):
        if self._bbox is None:
            xs = [p[0] for p in self.pts]
            ys = [p[1] for p in self.pts]
            self._bbox = (
                max(0, min(xs)),
                max(0, min(ys)),
                min(w, max(xs) + 1),
                min(h, max(ys) + 1),
            )
        return self._bbox

    def clone(self):
        return Poly(list(self.pts), self.color, self.alpha, self.kind)


# ---------------------------------------------------------------------------
# CRenderer: filtra por bbox + buffers numpy reutilizados
# ---------------------------------------------------------------------------

class CRenderer:
    def __init__(self, library_path=None):
        if library_path is None:
            library_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "renderer.so"
            )
        self.lib = ctypes.CDLL(library_path)

        FloatPtr = ctypes.POINTER(ctypes.c_float)
        IntPtr = ctypes.POINTER(ctypes.c_int)
        BytePtr = ctypes.POINTER(ctypes.c_uint8)

        self.lib.render_region_local.argtypes = [
            FloatPtr, FloatPtr, IntPtr, IntPtr, BytePtr, BytePtr,
            ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ]
        self.lib.render_region_local.restype = None

        self._v_cap = self._p_cap = 0
        self._vertices = self._offsets = self._colors = self._alphas = None
        self._output = None
        self._out_shape = (0, 0)

    def _ensure_buffers(self, n_polys, total_pts, rh, rw):
        if self._p_cap < n_polys:
            cap = max(64, n_polys * 2)
            self._offsets = np.empty(cap + 1, dtype=np.int32)
            self._colors = np.empty(cap * 3, dtype=np.uint8)
            self._alphas = np.empty(cap, dtype=np.uint8)
            self._p_cap = cap
        if self._v_cap < total_pts:
            cap = max(256, total_pts * 2)
            self._vertices = np.empty(cap * 2, dtype=np.int32)
            self._v_cap = cap
        if self._out_shape != (rh, rw):
            self._output = np.empty((rh, rw, 3), dtype=np.float32)
            self._out_shape = (rh, rw)

    def render(self, background, polys, image_width, image_height,
               x0, y0, x1, y1):
        rh, rw = y1 - y0, x1 - x0
        if rw <= 0 or rh <= 0:
            return None

        active = [
            p for p in polys
            if not (p.bbox(image_width, image_height)[2] <= x0
                    or p.bbox(image_width, image_height)[0] >= x1
                    or p.bbox(image_width, image_height)[3] <= y0
                    or p.bbox(image_width, image_height)[1] >= y1)
        ]

        n = len(active)
        if n == 0:
            out = np.empty((rh, rw, 3), dtype=np.float32)
            out[:] = background
            return out

        total_pts = sum(len(p.pts) for p in active)
        self._ensure_buffers(n, total_pts, rh, rw)

        v, o, c, a = self._vertices, self._offsets, self._colors, self._alphas

        o[0] = 0
        cur = 0
        for i, p in enumerate(active):
            for px, py in p.pts:
                v[cur] = px
                v[cur + 1] = py
                cur += 2
            o[i + 1] = cur // 2
            c[i * 3] = p.color[0]
            c[i * 3 + 1] = p.color[1]
            c[i * 3 + 2] = p.color[2]
            a[i] = p.alpha

        FloatPtr = ctypes.POINTER(ctypes.c_float)
        IntPtr = ctypes.POINTER(ctypes.c_int)
        BytePtr = ctypes.POINTER(ctypes.c_uint8)

        self.lib.render_region_local(
            self._output.ctypes.data_as(FloatPtr),
            background.ctypes.data_as(FloatPtr),
            v.ctypes.data_as(IntPtr),
            o.ctypes.data_as(IntPtr),
            c.ctypes.data_as(BytePtr),
            a.ctypes.data_as(BytePtr),
            n, image_width, image_height,
            x0, y0, x1, y1,
        )
        return self._output


# ---------------------------------------------------------------------------
# Generación de polígonos
# ---------------------------------------------------------------------------

def random_poly(rng, w, h, target_arr, kind):
    n_pts = 3 if kind == "triangle" else 4
    cx, cy = rng.randint(0, w - 1), rng.randint(0, h - 1)
    lo = max(4, w // 25)
    hi = max(8, w // 8)
    size = rng.randint(lo, hi)
    pts = []
    for _ in range(n_pts):
        px = cx + rng.randint(-size, size)
        py = cy + rng.randint(-size, size)
        pts.append((
            0 if px < 0 else (w - 1 if px > w - 1 else px),
            0 if py < 0 else (h - 1 if py > h - 1 else py),
        ))
    col = target_arr[cy, cx]
    return Poly(pts, (int(col[0]), int(col[1]), int(col[2])),
                rng.randint(40, 180), kind)


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------

class Canvas:
    def __init__(self, w, h, bg, target_arr, polys=None, c_renderer=None):
        self.w, self.h = w, h
        self.bg = np.array(bg, dtype=np.float32)
        self.target = target_arr.astype(np.float32)
        self.polys = polys if polys is not None else []
        self.c_renderer = c_renderer

        if self.c_renderer is None:
            self._scratch = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            self._scratch_draw = ImageDraw.Draw(self._scratch)

        self.canvas = self._render_region(0, 0, w, h, self.polys)
        diff = self.canvas - self.target
        self.total_sq_err = float(np.einsum("ijk,ijk->", diff, diff))

    def _render_region(self, x0, y0, x1, y1, polys):
        rw, rh = x1 - x0, y1 - y0
        if rw <= 0 or rh <= 0:
            return None

        if self.c_renderer is not None:
            return self.c_renderer.render(
                self.bg, polys, self.w, self.h, x0, y0, x1, y1
            )

        region = np.empty((rh, rw, 3), dtype=np.float32)
        region[:] = self.bg
        for p in polys:
            pb0x, pb0y, pb1x, pb1y = p.bbox(self.w, self.h)
            if pb1x <= x0 or pb0x >= x1 or pb1y <= y0 or pb0y >= y1:
                continue
            ix0, iy0 = max(x0, pb0x), max(y0, pb0y)
            ix1, iy1 = min(x1, pb1x), min(y1, pb1y)

            self._scratch_draw.polygon(p.pts, fill=(*p.color, p.alpha))
            larr = np.asarray(
                self._scratch.crop((ix0, iy0, ix1, iy1)), dtype=np.float32
            )
            a = larr[:, :, 3:4] * (1.0 / 255.0)

            sl = region[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0]
            sl *= (1.0 - a)
            sl += larr[:, :, :3] * a

            self._scratch.paste((0, 0, 0, 0), (pb0x, pb0y, pb1x, pb1y))
        return region

    def _region_err(self, x0, y0, x1, y1, region):
        d = region - self.target[y0:y1, x0:x1, :]
        return float(np.einsum("ijk,ijk->", d, d))

    def try_mutation(self, new_polys, bbox):
        x0, y0, x1, y1 = bbox
        old_err = self._region_err(
            x0, y0, x1, y1, self.canvas[y0:y1, x0:x1, :]
        )
        new_region = self._render_region(x0, y0, x1, y1, new_polys)
        new_err = self._region_err(x0, y0, x1, y1, new_region)
        return new_err - old_err, new_region, bbox, new_polys

    def apply(self, new_region, bbox, new_polys, delta):
        x0, y0, x1, y1 = bbox
        self.canvas[y0:y1, x0:x1, :] = new_region
        self.polys = new_polys
        self.total_sq_err += delta

    def to_image(self):
        return Image.fromarray(np.clip(self.canvas, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def mse(canvas):
    return canvas.total_sq_err / (canvas.w * canvas.h * 3)


def save_checkpoint(path, polys, attempt, seed, bg, w, h):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump({"polys": polys, "attempt": attempt, "seed": seed,
                     "bg": bg, "w": w, "h": h}, f)
    os.replace(tmp, path)


def load_checkpoint(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception as e:
        print(f"Checkpoint corrupto, se ignora ({e})")
        return None


# ---------------------------------------------------------------------------
# Mutaciones
# ---------------------------------------------------------------------------

def _mut_add(plist, rng, w, h, target_arr, shape):
    p = random_poly(rng, w, h, target_arr, shape)
    return plist + [p], p.bbox(w, h)


def _mut_perturb(plist, idx, rng, w, h):
    old = plist[idx]
    new = old.clone()
    choice = rng.random()

    if choice < 0.5:
        new.pts = [
            (0 if (nx := x + rng.randint(-4, 4)) < 0
             else (w - 1 if nx > w - 1 else nx),
             0 if (ny := y + rng.randint(-4, 4)) < 0
             else (h - 1 if ny > h - 1 else ny))
            for x, y in new.pts
        ]
    elif choice < 0.8:
        r_, g_, b_ = new.color
        nr, ng, nb = (r_ + rng.randint(-15, 15),
                      g_ + rng.randint(-15, 15),
                      b_ + rng.randint(-15, 15))
        new.color = (0 if nr < 0 else (255 if nr > 255 else nr),
                     0 if ng < 0 else (255 if ng > 255 else ng),
                     0 if nb < 0 else (255 if nb > 255 else nb))
    else:
        na = new.alpha + rng.randint(-20, 20)
        new.alpha = 15 if na < 15 else (255 if na > 255 else na)

    ob0, nb0 = old.bbox(w, h), new.bbox(w, h)
    bbox = (min(ob0[0], nb0[0]), min(ob0[1], nb0[1]),
            max(ob0[2], nb0[2]), max(ob0[3], nb0[3]))
    new_list = list(plist)
    new_list[idx] = new
    return new_list, bbox


# ---------------------------------------------------------------------------
# Bucle principal
# ---------------------------------------------------------------------------

def run(target_path, out_dir, n_polys=600, attempts=200000,
        shape="triangle", seed=42, snapshot_every=5000,
        checkpoint_every=1000, checkpoint_path=None,
        renderer="python", renderer_lib=None):

    os.makedirs(out_dir, exist_ok=True)
    checkpoint_path = checkpoint_path or os.path.join(out_dir, "checkpoint.pkl")

    target_img = Image.open(target_path).convert("RGB")
    w, h = target_img.size
    target_arr = np.array(target_img)

    c_renderer = CRenderer(renderer_lib) if renderer == "c" else None
    print(f"Renderizador: {'C' if c_renderer else 'Python/Pillow'}")

    ckpt = load_checkpoint(checkpoint_path)
    if ckpt and ckpt["w"] == w and ckpt["h"] == h:
        seed_used = ckpt["seed"]
        bg = ckpt["bg"]
        canvas = Canvas(w, h, bg, target_arr,
                        polys=ckpt["polys"], c_renderer=c_renderer)
        start_attempt = ckpt["attempt"]
        print(f"Reanudando desde intento {start_attempt} "
              f"({len(canvas.polys)} polígonos ya aceptados)")
    else:
        seed_used = seed
        bg = tuple(int(c) for c in target_arr.reshape(-1, 3).mean(axis=0))
        canvas = Canvas(w, h, bg, target_arr, c_renderer=c_renderer)
        start_attempt = 0
        print(f"Empezando desde cero. Imagen: {w}x{h}")

    rng = FastRNG(seed_used)
    state = {"attempt": start_attempt}

    def handle_signal(signum, frame):
        print(f"\nSeñal {signum} recibida — guardando checkpoint...")
        save_checkpoint(checkpoint_path, canvas.polys, state["attempt"],
                        seed_used, bg, w, h)
        canvas.to_image().save(os.path.join(out_dir, "final_interrumpido.png"))
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    t0 = time.time()
    accepted = 0
    attempt = start_attempt

    while attempt < attempts:
        attempt += 1
        state["attempt"] = attempt
        polys = canvas.polys
        r = rng.random()

        if len(polys) < n_polys and r < 0.5:
            new_polys, bbox = _mut_add(polys, rng, w, h, target_arr, shape)
        elif polys:
            idx = rng.randrange(len(polys))
            new_polys, bbox = _mut_perturb(polys, idx, rng, w, h)
        else:
            continue

        delta, new_region, bbox, new_polys = canvas.try_mutation(
            new_polys, bbox
        )
        if delta < 0:
            canvas.apply(new_region, bbox, new_polys, delta)
            accepted += 1

        if attempt % checkpoint_every == 0:
            save_checkpoint(checkpoint_path, canvas.polys, attempt,
                            seed_used, bg, w, h)

        if attempt % snapshot_every == 0:
            done = attempt - start_attempt
            pct = 100.0 * accepted / done if done else 0.0
            print(f"intento {attempt:6d}/{attempts} | polígonos "
                  f"{len(canvas.polys):3d} | MSE {mse(canvas):8.3f} | "
                  f"aceptados {accepted:5d} ({pct:.1f}%) | "
                  f"{time.time() - t0:.1f}s")
            canvas.to_image().save(
                os.path.join(out_dir, f"snap_{attempt:06d}.png")
            )

    save_checkpoint(checkpoint_path, canvas.polys, attempt, seed_used, bg, w, h)
    canvas.to_image().save(os.path.join(out_dir, "final.png"))
    print(f"\nCompletado en {time.time() - t0:.1f}s. "
          f"MSE final: {mse(canvas):.3f}, polígonos: {len(canvas.polys)}")
    return canvas


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("target", default="ruka_referencia.png", nargs="?")
    ap.add_argument("--out", default="resultados_ruka")
    ap.add_argument("--n", type=int, default=600, help="máximo de polígonos")
    ap.add_argument("--attempts", type=int, default=2000000)
    ap.add_argument("--shape", default="triangle", choices=["triangle", "quad"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--checkpoint-every", type=int, default=1000)
    ap.add_argument("--snapshot-every", type=int, default=5000)
    ap.add_argument("--renderer", choices=["python", "c"], default="python")
    ap.add_argument("--renderer-lib", default=None)
    args = ap.parse_args()

    run(args.target, args.out, args.n, args.attempts,
        args.shape, args.seed,
        snapshot_every=args.snapshot_every,
        checkpoint_every=args.checkpoint_every,
        renderer=args.renderer, renderer_lib=args.renderer_lib)
