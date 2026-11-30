import argparse
import os
import pickle
import random
import signal
import sys
import time
import numpy as np
from PIL import Image, ImageDraw
import ctypes

class Poly:
    __slots__ = ("pts", "color", "alpha", "kind")

    def __init__(self, pts, color, alpha, kind):
        self.pts = pts
        self.color = color
        self.alpha = alpha
        self.kind = kind

    def bbox(self, w, h, pad=0):
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        x0 = max(0, min(xs) - pad)
        y0 = max(0, min(ys) - pad)
        x1 = min(w, max(xs) + pad + 1)
        y1 = min(h, max(ys) + pad + 1)
        return x0, y0, x1, y1

    def clone(self):
        return Poly(list(self.pts), self.color, self.alpha, self.kind)


class CRenderer:
    def __init__(self, library_path=None):
        if library_path is None:
            library_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "renderer.so"
            )

        self.lib = ctypes.CDLL(library_path)

        FloatPtr = ctypes.POINTER(ctypes.c_float)
        IntPtr = ctypes.POINTER(ctypes.c_int)
        BytePtr = ctypes.POINTER(ctypes.c_uint8)

        self.lib.render_region_local.argtypes = [
            FloatPtr,
            FloatPtr,
            IntPtr,
            IntPtr,
            BytePtr,
            BytePtr,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        self.lib.render_region_local.restype = None

        # Estado aceptado del renderer.
        self._polys = None
        self._buffers = None

        # Transacción pendiente.
        self._pending = None

    def _build_buffers(self, polys):
        polygon_count = len(polys)
        total_points = sum(len(p.pts) for p in polys)

        vertices = np.empty(max(1, total_points * 2), dtype=np.int32)
        offsets = np.empty(polygon_count + 1, dtype=np.int32)
        colors = np.empty(max(1, polygon_count * 3), dtype=np.uint8)
        alphas = np.empty(max(1, polygon_count), dtype=np.uint8)

        offsets[0] = 0
        point_cursor = 0

        for i, p in enumerate(polys):
            for px, py in p.pts:
                vertices[point_cursor * 2] = px
                vertices[point_cursor * 2 + 1] = py
                point_cursor += 1

            offsets[i + 1] = point_cursor
            colors[i * 3:i * 3 + 3] = p.color
            alphas[i] = p.alpha

        return vertices, offsets, colors, alphas

    def _call_c(self, background, buffers, polygon_count,
                image_width, image_height, x0, y0, x1, y1):

        vertices, offsets, colors, alphas = buffers

        rw = x1 - x0
        rh = y1 - y0

        output = np.empty((rh, rw, 3), dtype=np.float32)

        FloatPtr = ctypes.POINTER(ctypes.c_float)
        IntPtr = ctypes.POINTER(ctypes.c_int)
        BytePtr = ctypes.POINTER(ctypes.c_uint8)

        self.lib.render_region_local(
            output.ctypes.data_as(FloatPtr),
            background.ctypes.data_as(FloatPtr),
            vertices.ctypes.data_as(IntPtr),
            offsets.ctypes.data_as(IntPtr),
            colors.ctypes.data_as(BytePtr),
            alphas.ctypes.data_as(BytePtr),
            polygon_count,
            image_width,
            image_height,
            x0,
            y0,
            x1,
            y1
        )

        return output

    def _same_order(self, polys):
        return (
            self._polys is not None
            and len(polys) == len(self._polys)
            and all(a is b for a, b in zip(polys, self._polys))
        )

    def _find_single_replacement(self, polys):
        if self._polys is None or len(polys) != len(self._polys):
            return None

        changed = []

        for i, (old, new) in enumerate(zip(self._polys, polys)):
            if old is not new:
                changed.append(i)

                if len(changed) > 1:
                    return None

        if len(changed) != 1:
            return None

        i = changed[0]
        old = self._polys[i]
        new = polys[i]

        # Los buffers solo pueden actualizarse directamente
        # si el número de puntos no cambia.
        if len(old.pts) != len(new.pts):
            return None

        return i, old, new


    def _find_single_reorder(self, polys):
        if self._polys is None or len(polys) != len(self._polys):
            return None

        old_indices = {id(p): i for i, p in enumerate(self._polys)}

        try:
            positions = tuple(old_indices[id(p)] for p in polys)
        except KeyError:
            return None

        original = tuple(range(len(polys)))

        if positions == original:
            return None

        i = next(
            j for j, (a, b) in enumerate(zip(positions, original))
            if a != b
        )

        possibilities = {
            (positions[i], i),
            (i, positions.index(i)),
        }

        valid = []

        for old_idx, new_idx in possibilities:
            expected = list(original)
            moved = expected.pop(old_idx)
            expected.insert(new_idx, moved)

            if tuple(expected) == positions:
                valid.append((old_idx, new_idx))

        return valid[0] if valid else None

    def _move_buffer_entry(self, old_idx, new_idx):
        vertices, offsets, colors, alphas = self._buffers

        if old_idx == new_idx:
            return

        lengths = np.diff(offsets)

        start = int(offsets[old_idx])
        end = int(offsets[old_idx + 1])
        count = end - start

        segment = vertices[start * 2:end * 2].copy()
        color = colors[old_idx * 3:old_idx * 3 + 3].copy()
        alpha = alphas[old_idx].copy()

        if new_idx < old_idx:
            dest = int(offsets[new_idx])

            shifted = vertices[dest * 2:start * 2].copy()

            vertices[(dest + count) * 2:end * 2] = shifted
            vertices[dest * 2:(dest + count) * 2] = segment

            shifted_colors = colors[new_idx * 3:old_idx * 3].copy()
            shifted_alphas = alphas[new_idx:old_idx].copy()

            colors[(new_idx + 1) * 3:(old_idx + 1) * 3] = shifted_colors
            colors[new_idx * 3:new_idx * 3 + 3] = color

            alphas[new_idx + 1:old_idx + 1] = shifted_alphas
            alphas[new_idx] = alpha

            lengths[new_idx + 1:old_idx + 1] = lengths[new_idx:old_idx].copy()

        else:
            dest = int(offsets[new_idx + 1]) - count

            shifted = vertices[end * 2:(dest + count) * 2].copy()

            vertices[start * 2:dest * 2] = shifted
            vertices[dest * 2:(dest + count) * 2] = segment

            shifted_colors = colors[(old_idx + 1) * 3:(new_idx + 1) * 3].copy()
            shifted_alphas = alphas[old_idx + 1:new_idx + 1].copy()

            colors[old_idx * 3:new_idx * 3] = shifted_colors
            colors[new_idx * 3:new_idx * 3 + 3] = color

            alphas[old_idx:new_idx] = shifted_alphas
            alphas[new_idx] = alpha

            lengths[old_idx:new_idx] = lengths[old_idx + 1:new_idx + 1].copy()

        lengths[new_idx] = count
        offsets[0] = 0
        np.cumsum(lengths, out=offsets[1:])



    def render(self, background, polys, image_width, image_height,
               x0, y0, x1, y1):

        if self._pending is not None:
            raise RuntimeError(
                "Hay una transacción anterior sin resolver"
            )

        polygon_count = len(polys)
        candidate = tuple(polys)

        # Primera renderización: construir el estado inicial.
        if self._buffers is None:
            buffers = self._build_buffers(candidate)

            output = self._call_c(
                background, buffers, polygon_count,
                image_width, image_height,
                x0, y0, x1, y1
            )

            self._polys = candidate
            self._buffers = buffers
            return output

        # No ha cambiado ningún polígono ni su orden.
        if self._same_order(candidate):
            return self._call_c(
                background, self._buffers, polygon_count,
                image_width, image_height,
                x0, y0, x1, y1
            )

        # Caso incremental: reemplazo de un polígono.
        replacement = self._find_single_replacement(candidate)

        if replacement is not None:
            i, old, new = replacement

            vertices, offsets, colors, alphas = self._buffers

            start = int(offsets[i])
            end = int(offsets[i + 1])

            old_vertices = vertices[start * 2:end * 2].copy()
            old_colors = colors[i * 3:i * 3 + 3].copy()
            old_alpha = alphas[i].copy()

            self._pending = {
                "type": "replacement",
                "candidate": candidate,
                "index": i,
                "start": start,
                "end": end,
                "old_vertices": old_vertices,
                "old_colors": old_colors,
                "old_alpha": old_alpha,
            }

            try:
                for j, (px, py) in enumerate(new.pts):
                    pos = (start + j) * 2
                    vertices[pos] = px
                    vertices[pos + 1] = py

                colors[i * 3:i * 3 + 3] = new.color
                alphas[i] = new.alpha

                return self._call_c(
                    background, self._buffers, polygon_count,
                    image_width, image_height,
                    x0, y0, x1, y1
                )

            except Exception:
                self.resolve(False)
                raise

        # Caso incremental: mover un único polígono.
        reorder = self._find_single_reorder(candidate)

        if reorder is not None:
            old_idx, new_idx = reorder

            self._pending = {
                "type": "reorder",
                "candidate": candidate,
                "old_idx": old_idx,
                "new_idx": new_idx,
            }

            try:
                self._move_buffer_entry(old_idx, new_idx)

                return self._call_c(
                    background, self._buffers, polygon_count,
                    image_width, image_height,
                    x0, y0, x1, y1
                )

            except Exception:
                self.resolve(False)
                raise

        # Adición u otro cambio estructural:
        # construir buffers temporales sin tocar el estado aceptado.
        candidate_buffers = self._build_buffers(candidate)

        self._pending = {
            "type": "rebuild",
            "candidate": candidate,
            "buffers": candidate_buffers,
        }

        try:
            return self._call_c(
                background, candidate_buffers, polygon_count,
                image_width, image_height,
                x0, y0, x1, y1
            )

        except Exception:
            self.resolve(False)
            raise

    def resolve(self, accepted):
        """
        Confirma o revierte la última renderización candidata.
        accepted=True: conservar la mutación.
        accepted=False: recuperar el estado anterior.
        """

        if self._pending is None:
            return

        pending = self._pending

        if pending["type"] == "replacement":
            if accepted:
                self._polys = pending["candidate"]

            else:
                vertices, offsets, colors, alphas = self._buffers

                i = pending["index"]
                start = pending["start"]
                end = pending["end"]

                vertices[start * 2:end * 2] = pending["old_vertices"]
                colors[i * 3:i * 3 + 3] = pending["old_colors"]
                alphas[i] = pending["old_alpha"]

        elif pending["type"] == "reorder":
            if accepted:
                self._polys = pending["candidate"]
            else:
                self._move_buffer_entry(
                    pending["new_idx"],
                    pending["old_idx"]
                )

        elif pending["type"] == "rebuild":
            if accepted:
                self._polys = pending["candidate"]
                self._buffers = pending["buffers"]

        self._pending = None

def random_poly(w, h, target_arr, kind="triangle"):
    n_pts = {"triangle": 3, "quad": 4}.get(kind, 3)
    cx, cy = random.randint(0, w - 1), random.randint(0, h - 1)
    size = random.randint(max(4, w // 25), max(8, w // 8))
    pts = [
        (
            min(w - 1, max(0, cx + random.randint(-size, size))),
            min(h - 1, max(0, cy + random.randint(-size, size))),
        )
        for _ in range(n_pts)
    ]
    color = tuple(int(c) for c in target_arr[cy, cx])
    alpha = random.randint(40, 180)
    return Poly(pts, color, alpha, kind)





class Canvas:
    def __init__(self, w, h, bg, target_arr, polys=None,
                 c_renderer=None):
        self.w, self.h = w, h
        self.bg = np.array(bg, dtype=np.float32)
        self.target = target_arr.astype(np.float32)
        self.polys = polys or []
        self.c_renderer = c_renderer

        self._scratch = None
        self._scratch_draw = None

        if self.c_renderer is None:
            self._scratch = Image.new(
                "RGBA", (w, h), (0, 0, 0, 0)
            )
            self._scratch_draw = ImageDraw.Draw(self._scratch)

        self.canvas = self._render_region(0, 0, w, h, self.polys)
        diff = self.canvas - self.target
        self.total_sq_err = float(np.sum(diff * diff))

    def _render_region(self, x0, y0, x1, y1, polys):
        rw, rh = x1 - x0, y1 - y0

        if rw <= 0 or rh <= 0:
            return None

        if self.c_renderer is not None:
            return self.c_renderer.render(
                self.bg, polys, self.w, self.h,
                x0, y0, x1, y1
            )

        region = np.tile(self.bg, (rh, rw, 1)).astype(np.float32)

        for p in polys:
            pb0x, pb0y, pb1x, pb1y = p.bbox(self.w, self.h)

            if (pb1x <= x0 or pb0x >= x1 or
                    pb1y <= y0 or pb0y >= y1):
                continue

            ix0 = max(x0, pb0x)
            iy0 = max(y0, pb0y)
            ix1 = min(x1, pb1x)
            iy1 = min(y1, pb1y)

            self._scratch_draw.polygon(
                p.pts,
                fill=(*p.color, p.alpha)
            )

            layer = self._scratch.crop((ix0, iy0, ix1, iy1))
            larr = np.asarray(layer, dtype=np.float32)
            a = larr[:, :, 3:4] / 255.0

            ry0, ry1 = iy0 - y0, iy1 - y0
            rx0, rx1 = ix0 - x0, ix1 - x0

            region_slice = region[ry0:ry1, rx0:rx1]

            region[ry0:ry1, rx0:rx1] = (
                larr[:, :, :3] * a +
                region_slice * (1 - a)
            )

            self._scratch.paste(
                (0, 0, 0, 0),
                (pb0x, pb0y, pb1x, pb1y)
            )

        return region

    def try_mutation(self, mutate_fn):
        new_polys, (x0, y0, x1, y1) = mutate_fn(self.polys)

        old_region = self.canvas[y0:y1, x0:x1, :]
        target_region = self.target[y0:y1, x0:x1, :]
        old_err = float(np.sum((old_region - target_region) ** 2))

        new_region = self._render_region(x0, y0, x1, y1, new_polys)
        new_err = float(np.sum((new_region - target_region) ** 2))

        delta = new_err - old_err

        # Confirmar o revertir los buffers del renderer.
        if self.c_renderer is not None:
            self.c_renderer.resolve(delta < 0)

        return delta, new_region, (x0, y0, x1, y1), new_polys

    def apply(self, new_region, bbox, new_polys, delta):
        x0, y0, x1, y1 = bbox
        self.canvas[y0:y1, x0:x1, :] = new_region
        self.polys = new_polys
        self.total_sq_err += delta

    def to_image(self):
        return Image.fromarray(
            np.clip(self.canvas, 0, 255).astype(np.uint8)
        )


def mse(canvas):
    return canvas.total_sq_err / (canvas.w * canvas.h * 3)


def save_checkpoint(path, polys, attempt, seed, bg, w, h):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump({
            "polys": polys,
            "attempt": attempt,
            "seed": seed,
            "bg": bg,
            "w": w,
            "h": h,
            "random_state": random.getstate(),
            "numpy_random_state": np.random.get_state(),
        }, f)
    os.replace(tmp, path)  # escritura atómica: no corrompe si se corta la luz/proceso


def load_checkpoint(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception as e:
        print(f"Checkpoint corrupto, se ignora ({e})")
        return None


def run(target_path, out_dir, n_polys=600, attempts=200000,
        shape="triangle", seed=42, snapshot_every=5000,
        checkpoint_every=1000, checkpoint_path=None,
        renderer="python", renderer_lib=None):
    os.makedirs(out_dir, exist_ok=True)
    checkpoint_path = checkpoint_path or os.path.join(out_dir, "checkpoint.pkl")

    target_img = Image.open(target_path).convert("RGB")
    w, h = target_img.size
    target_arr = np.array(target_img)

    if renderer == "c":
        c_renderer = CRenderer(renderer_lib)
        print("Renderizador: C")
    else:
        c_renderer = None
        print("Renderizador: Python/Pillow")

    ckpt = load_checkpoint(checkpoint_path)

    if ckpt and ckpt["w"] == w and ckpt["h"] == h:
        seed = ckpt["seed"]

        if "random_state" in ckpt:
            random.setstate(ckpt["random_state"])
            np.random.set_state(ckpt["numpy_random_state"])
        else:
            # Compatibilidad con checkpoints antiguos.
            random.seed(seed)
            np.random.seed(seed)

        bg = ckpt["bg"]
        canvas = Canvas(
            w, h, bg, target_arr,
            polys=ckpt["polys"],
            c_renderer=c_renderer
        )
        start_attempt = ckpt["attempt"]

        print(
            f"Reanudando desde intento {start_attempt} "
            f"({len(canvas.polys)} polígonos ya aceptados)"
        )

    else:
        random.seed(seed)
        np.random.seed(seed)

        bg = tuple(
            int(c) for c in target_arr.reshape(-1, 3).mean(axis=0)
        )

        canvas = Canvas(
            w, h, bg, target_arr,
            c_renderer=c_renderer
        )
        start_attempt = 0

        print(f"Empezando desde cero. Imagen: {w}x{h}")

    # Guardar checkpoint si llega Ctrl+C o el sistema manda SIGTERM
    # (esto último es justo lo que hace Android/Termux al matar el proceso)
    def handle_signal(signum, frame):
        print(f"\nSeñal {signum} recibida — guardando checkpoint antes de salir...")
        save_checkpoint(checkpoint_path, canvas.polys, attempt, seed, bg, w, h)
        canvas.to_image().save(f"{out_dir}/final_interrumpido.png")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    t0 = time.time()
    accepted = 0
    poly_budget = n_polys
    attempt = start_attempt

    while attempt < attempts:
        attempt += 1
        polys = canvas.polys
        r = random.random()

        if len(polys) < poly_budget and r < 0.5:
            def mut(plist, _shape=shape):
                np_ = random_poly(w, h, target_arr, _shape)
                bbox = np_.bbox(w, h)
                return plist + [np_], bbox
        elif polys and r < 0.85:
            idx = random.randrange(len(polys))

            def mut(plist, _idx=idx):
                old = plist[_idx]
                new = old.clone()
                choice = random.random()
                if choice < 0.5:
                    new.pts = [
                        (min(w - 1, max(0, x + random.randint(-4, 4))),
                         min(h - 1, max(0, y + random.randint(-4, 4))))
                        for x, y in new.pts
                    ]
                elif choice < 0.8:
                    r_, g_, b_ = new.color
                    new.color = (
                        min(255, max(0, r_ + random.randint(-15, 15))),
                        min(255, max(0, g_ + random.randint(-15, 15))),
                        min(255, max(0, b_ + random.randint(-15, 15))),
                    )
                else:
                    new.alpha = min(255, max(15, new.alpha + random.randint(-20, 20)))
                ob0 = old.bbox(w, h)
                nb0 = new.bbox(w, h)
                bbox = (min(ob0[0], nb0[0]), min(ob0[1], nb0[1]),
                        max(ob0[2], nb0[2]), max(ob0[3], nb0[3]))
                new_list = list(plist)
                new_list[_idx] = new
                return new_list, bbox
        elif polys:
            idx = random.randrange(len(polys))

            def mut(plist, _idx=idx):
                new_list = list(plist)
                p = new_list.pop(_idx)
                new_pos = random.randrange(len(new_list) + 1)
                new_list.insert(new_pos, p)
                bbox = p.bbox(w, h)
                return new_list, bbox
        else:
            continue

        delta, new_region, bbox, new_polys = canvas.try_mutation(mut)
        if delta < 0:
            canvas.apply(new_region, bbox, new_polys, delta)
            accepted += 1

        if attempt % checkpoint_every == 0:
            save_checkpoint(checkpoint_path, canvas.polys, attempt, seed, bg, w, h)

        if attempt % snapshot_every == 0:
            elapsed = time.time() - t0
            cur_mse = mse(canvas)
            print(f"intento {attempt:6d}/{attempts} | polígonos {len(canvas.polys):3d} "
                  f"| MSE {cur_mse:8.3f} | aceptados {accepted:5d} "
                  f"({100*accepted/(attempt-start_attempt+1):.1f}%) | {elapsed:.1f}s")
            canvas.to_image().save(f"{out_dir}/snap_{attempt:06d}.png")

    save_checkpoint(checkpoint_path, canvas.polys, attempt, seed, bg, w, h)
    canvas.to_image().save(f"{out_dir}/final.png")
    print(f"\nCompletado en {time.time()-t0:.1f}s. MSE final: {mse(canvas):.3f}, "
          f"polígonos: {len(canvas.polys)}")
    return canvas


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("target", default="ruka_referencia.png", nargs="?")
    ap.add_argument("--out", default="resultados_ruka")
    ap.add_argument("--n", type=int, default=600, help="máximo de polígonos")
    ap.add_argument("--attempts", type=int, default=2000000)
    ap.add_argument("--shape", default="triangle", choices=["triangle", "quad"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--checkpoint-every", type=int, default=1000)
    ap.add_argument("--renderer", choices=["python", "c"], default="python")
    ap.add_argument("--renderer-lib", default=None)
    args = ap.parse_args()
    run(
    args.target, args.out, args.n, args.attempts,
    args.shape, args.seed,
    checkpoint_every=args.checkpoint_every,
    renderer=args.renderer,
    renderer_lib=args.renderer_lib
    )
