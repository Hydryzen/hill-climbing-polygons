"""Reconstruye una imagen con polígonos mediante una estrategia (1+1).

Este archivo maneja la entrada/salida; el cálculo está en renderer.c, que se
compila solo la primera vez (y de nuevo si se modifica).
"""
import argparse
import ctypes
import hashlib
import os
import pickle
import shutil
import signal
import subprocess
import tempfile
import time

import numpy as np
from PIL import Image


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
# Núcleo en C
# ---------------------------------------------------------------------------

MAXV, MAXS = 4, 8         # igual que en renderer.c
BATCH = 1000              # intentos por llamada (tiempo de reacción a Ctrl+C)


class Context(ctypes.Structure):
    _fields_ = (
        [(n, ctypes.c_int32) for n in (
            "width", "height", "max_polys", "quad", "count", "free_slot")]
        + [("rng", ctypes.c_uint64), ("accepted", ctypes.c_int64),
           ("total_err", ctypes.c_double)]
        + [(n, ctypes.c_void_p) for n in (
            "bg", "target", "canvas", "prefix", "out", "row_range", "order",
            "pts", "nv", "color", "alpha", "box", "src", "row_count",
            "spans", "active")]
    )


def build_kernel():
    source = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "renderer.c")
    cc = next((c for c in (os.environ.get("CC"), "clang", "gcc", "cc")
               if c and shutil.which(c)), None)
    if cc is None:
        raise SystemExit("No hay compilador de C. En Termux: pkg install clang")

    # En Termux no se puede cargar un .so desde /sdcard: se usa el HOME.
    cache = os.path.join(os.path.expanduser("~"), ".cache", "ruka")
    os.makedirs(cache, exist_ok=True)
    # -ffp-contract=off: sin FMA, mismo redondeo en cualquier CPU.
    flags = ["-O3", "-funroll-loops", "-ffp-contract=off", "-shared", "-fPIC"]
    with open(source, "rb") as f:
        key = f.read() + " ".join([cc] + flags).encode()
    lib_path = os.path.join(
        cache, f"renderer_{hashlib.sha1(key).hexdigest()[:12]}.so")

    if not os.path.exists(lib_path):
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            so_path = os.path.join(tmp, "renderer.so")
            subprocess.run([cc, *flags, source, "-o", so_path, "-lm"],
                           check=True)
            os.replace(so_path, lib_path)

    lib = ctypes.CDLL(lib_path)
    ref = ctypes.POINTER(Context)
    lib.load_slot.argtypes = [ref, ctypes.c_int]
    lib.render_full.argtypes = [ref]
    lib.evolve.argtypes = [ref, ctypes.c_int64]
    for f in (lib.load_slot, lib.render_full, lib.evolve):
        f.restype = None
    return lib


def seed_state(seed):
    s = (seed ^ 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    return s or 0xDEADBEEFCAFEBABE


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------

class Canvas:
    """Reserva la memoria que usa el núcleo en C (una sola vez)."""

    def __init__(self, w, h, bg, target_arr, max_polys, rng_state,
                 shape="triangle", polys=()):
        if max(w, h) > 32767:
            raise ValueError("La imagen no puede superar 32767 px por lado")
        self.w, self.h = w, h
        self.lib = build_kernel()
        slots = max(max_polys, len(polys)) + 1   # +1: slot del candidato

        def zeros(shape_, dtype=np.int32):
            return np.zeros(shape_, dtype=dtype)

        self.bg = np.array(bg, dtype=np.float32)
        self.target = np.ascontiguousarray(
            target_arr.transpose(2, 0, 1), dtype=np.float32)
        self.planes = zeros((3, h, w), np.float32)
        self.prefix = zeros((h, w + 1), np.float64)
        self.order = zeros(slots)
        self.pts = zeros((slots, MAXV, 2))
        self.nv = zeros(slots)
        self.color = zeros((slots, 3))
        self.alpha = zeros(slots)
        arrays = dict(
            bg=self.bg, target=self.target, canvas=self.planes,
            prefix=self.prefix, out=zeros(3 * h * w, np.float32),
            row_range=zeros((h, 2)), order=self.order, pts=self.pts,
            nv=self.nv, color=self.color, alpha=self.alpha,
            box=zeros((slots, 4)), src=zeros((slots, 4), np.float32),
            row_count=zeros((slots, h), np.uint8),
            spans=zeros((slots, h, MAXS, 2), np.int16),
            active=zeros(slots))
        self._arrays = arrays                    # mantiene viva la memoria

        self.ctx = Context(
            width=w, height=h, max_polys=max_polys, quad=shape == "quad",
            count=len(polys), free_slot=len(polys), rng=rng_state,
            **{k: a.ctypes.data for k, a in arrays.items()})

        for i, p in enumerate(polys):
            n = len(p.pts)
            self.order[i] = i
            self.pts[i, :n] = p.pts
            self.nv[i] = n
            self.color[i] = p.color
            self.alpha[i] = p.alpha
            self.lib.load_slot(self.ctx, i)
        self.lib.render_full(self.ctx)

    def evolve(self, steps):
        self.lib.evolve(self.ctx, steps)

    @property
    def polys(self):
        """Polígonos en orden de capa (formato del checkpoint original)."""
        result = []
        for s in self.order[:self.ctx.count]:
            n = int(self.nv[s])
            result.append(Poly(
                [tuple(q) for q in self.pts[s, :n].tolist()],
                tuple(self.color[s].tolist()), int(self.alpha[s]),
                "triangle" if n == 3 else "quad"))
        return result

    @property
    def total_sq_err(self):
        return self.ctx.total_err

    @property
    def canvas(self):
        """Lienzo en formato (alto, ancho, 3), float32."""
        return self.planes.transpose(1, 2, 0)

    def to_image(self):
        return Image.fromarray(
            np.clip(self.canvas, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def mse(canvas):
    return canvas.total_sq_err / (canvas.w * canvas.h * 3)


def save_checkpoint(path, polys, attempt, seed, bg, w, h, rng_state):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump({"polys": polys, "attempt": attempt, "seed": seed,
                     "bg": bg, "w": w, "h": h, "rng_state": rng_state}, f,
                    protocol=pickle.HIGHEST_PROTOCOL)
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
# Bucle principal
# ---------------------------------------------------------------------------

def run(target_path, out_dir, n_polys=600, attempts=200000,
        shape="triangle", seed=42, snapshot_every=10000,
        checkpoint_every=10000, checkpoint_path=None):

    os.makedirs(out_dir, exist_ok=True)
    checkpoint_path = checkpoint_path or os.path.join(out_dir, "checkpoint.pkl")

    target_img = Image.open(target_path).convert("RGB")
    w, h = target_img.size
    target_arr = np.array(target_img)

    ckpt = load_checkpoint(checkpoint_path)
    if ckpt and ckpt["w"] == w and ckpt["h"] == h:
        seed_used, bg = ckpt["seed"], ckpt["bg"]
        start_attempt = ckpt["attempt"]
        # Un checkpoint del script original no guarda el estado aleatorio:
        # se usa otra secuencia para no repetir la inicial.
        state = ckpt.get("rng_state") or seed_state(seed_used + start_attempt)
        canvas = Canvas(w, h, bg, target_arr, n_polys, state, shape,
                        ckpt["polys"])
        print(f"Reanudando desde intento {start_attempt} "
              f"({canvas.ctx.count} polígonos ya aceptados)")
    else:
        seed_used, start_attempt = seed, 0
        bg = tuple(int(c) for c in target_arr.reshape(-1, 3).mean(axis=0))
        canvas = Canvas(w, h, bg, target_arr, n_polys,
                        seed_state(seed), shape)
        print(f"Empezando desde cero. Imagen: {w}x{h}")

    def checkpoint():
        save_checkpoint(checkpoint_path, canvas.polys, attempt,
                        seed_used, bg, w, h, canvas.ctx.rng)

    # El manejador solo marca la señal: así nunca se guarda un estado a medias.
    stop = []

    def handle_signal(signum, frame):
        stop.append(signum)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    t0 = time.time()
    attempt = start_attempt

    while attempt < attempts and not stop:
        # Avanza hasta el siguiente evento: checkpoint, imagen o fin.
        steps = min(BATCH, attempts - attempt,
                    checkpoint_every - attempt % checkpoint_every,
                    snapshot_every - attempt % snapshot_every)
        canvas.evolve(steps)
        attempt += steps

        if attempt % checkpoint_every == 0:
            checkpoint()

        if attempt % snapshot_every == 0:
            done = attempt - start_attempt
            accepted = canvas.ctx.accepted
            print(f"intento {attempt:6d}/{attempts} | polígonos "
                  f"{canvas.ctx.count:3d} | MSE {mse(canvas):8.3f} | "
                  f"aceptados {accepted:5d} ({100.0 * accepted / done:.1f}%) | "
                  f"{time.time() - t0:.1f}s")
            canvas.to_image().save(
                os.path.join(out_dir, f"snap_{attempt:06d}.png"))

    checkpoint()
    if stop:
        print(f"\nSeñal {stop[0]} recibida: checkpoint guardado.")
        canvas.to_image().save(os.path.join(out_dir, "final_interrumpido.png"))
    else:
        canvas.to_image().save(os.path.join(out_dir, "final.png"))
        print(f"\nCompletado en {time.time() - t0:.1f}s. "
              f"MSE final: {mse(canvas):.3f}, polígonos: {canvas.ctx.count}")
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
    ap.add_argument("--checkpoint-every", type=int, default=10000)
    ap.add_argument("--snapshot-every", type=int, default=10000)
    args = ap.parse_args()

    run(args.target, args.out, args.n, args.attempts,
        args.shape, args.seed,
        snapshot_every=args.snapshot_every,
        checkpoint_every=args.checkpoint_every)
