# Polygon Evolution Algorithm

Image reconstruction with semi-transparent polygons using **(1+1) Hill-Climbing**.

Starting from a flat background, the algorithm approximates a reference image by moving, recoloring, and adjusting the opacity of triangles or quadrilaterals to minimize MSE.

## Implementations

- **`hill_climbing.py`** — Simpler Python + Pillow implementation, with layer reordering.
- **`optimized/algoritmoevolutivoC.py`** — Evolution loop and renderer in C via `ctypes`; Python handles I/O and checkpoints.

The optimized version renders only local regions and reuses buffers across calls.

## Results

| Original | Attempt 5,000 | Attempt 2,000,000 |
| :---: | :---: | :---: |
| <img width="200" src="https://github.com/user-attachments/assets/fe535532-81c7-4d38-b320-d0d65774b43b" /> | <img width="200" src="https://github.com/user-attachments/assets/c8caee4f-605b-43de-a635-ba24ade53564" /> | <img width="200" src="https://github.com/user-attachments/assets/0f8a6924-65dd-44f0-8b9b-b71db679b4e5" /> |

## Benchmark

Average of 3 runs (seeds 1–3), 100,000 attempts, up to 600 triangles, 425×686 reference image.

| Implementation | Time | MSE (lower is better) | Peak RSS |
| :--- | ---: | ---: | ---: |
| `hill_climbing.py` | 153.76 s | 614.61 | 57.6 MiB |
| `optimized/algoritmoevolutivoC.py` | **4.61 s** | 601.66 | 69.2 MiB |

The optimized version was **33.4× faster** in this benchmark and used about 11.6 MiB more memory.

> **Note:** This compares two implementations, not only Python vs. C. `hill_climbing.py` can reorder layers, while the optimized version cannot, and they use different random number generators. The same seed does not produce the same search, and the speedup cannot be attributed to C alone. MSE was lower for the optimized version in 2 of 3 seeds, which is not enough to claim better quality. Local redraws in `hill_climbing.py` can also differ slightly from a full redraw.

<sub>Environment: Ubuntu 24.04 cloud VM, 2 vCPUs (Intel Xeon @ 2.10 GHz), Python 3.13.18, NumPy 2.5.3, Pillow 13.0.0, Clang 18.1.3. Measured at commit `4922777`. Wall time of the whole process, excluding the first C compilation. Both used checkpoints every 1,000 attempts and snapshots every 5,000. MSE was computed from `final.png`. Results will vary across machines.</sub>

## Layout

```text
hill-climbing-polygons/
├── hill_climbing.py
├── ruka_referencia.png
├── requirements.txt
├── README.md
└── optimized/
    ├── algoritmoevolutivoC.py
    └── renderer.c
```

## Design decisions

- **(1+1) Hill-Climbing** instead of a genetic algorithm: single candidate, minimal memory, straightforward flow.
- **C evolution loop**: mutations, rendering, error calculation, and acceptance run in C.
- **Cached scanlines**: each polygon is rasterized when loaded, created, or mutated, then its spans are reused.
- **Partial rows and early rejection**: only potentially changed row segments are re-rendered, stopping once a candidate cannot improve.
- **Checkpointing**: periodic saves plus `SIGINT`/`SIGTERM` handling; resumes automatically on restart.

## Installation

```bash
git clone https://github.com/Hydryzen/hill-climbing-polygons.git
cd hill-climbing-polygons
pip install -r requirements.txt
```

Requirements: Python 3.8+, NumPy >= 1.24, Pillow >= 10.0, GCC or Clang for the optimized version.

## Usage

### Original

```bash
python3 hill_climbing.py ruka_referencia.png \
    --attempts 10000 --n 600 --seed 42 --shape triangle \
    --out resultados_original
```

### Optimized

The C code is compiled automatically on first run (Linux/Termux).

```bash
python3 optimized/algoritmoevolutivoC.py ruka_referencia.png \
    --attempts 10000 --n 600 --seed 42 --shape triangle \
    --out resultados_optimized
```


## Documentation

*   **[View Experimental Report (PDF)](https://github.com/Hydryzen/hill-climbing-polygons/blob/main/report/report.pdf)**

