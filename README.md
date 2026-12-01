# Polygon Evolution Algorithm

Image reconstruction with semi-transparent polygons using **(1+1) Hill-Climbing**.

Starting from a flat background, the algorithm approximates a reference image by moving, recoloring, and adjusting the opacity of triangles or quadrilaterals to minimize MSE.

## Implementations

- **`hill_climbing.py`** — Python + Pillow (reference).
- **`optimized/algoritmoevolutivoC.py`** — Evolution loop and renderer in C via `ctypes`; Python handles I/O and checkpoints.

The optimized version renders only local regions and reuses buffers across calls.

## Results

| Original | Attempt 5,000 | Attempt 2,000,000 |
| :---: | :---: | :---: |
| <img width="200" src="https://github.com/user-attachments/assets/fe535532-81c7-4d38-b320-d0d65774b43b" /> | <img width="200" src="https://github.com/user-attachments/assets/c8caee4f-605b-43de-a635-ba24ade53564" /> |<img width="225" height="686" alt="snap_2000000" src="https://github.com/user-attachments/assets/0f8a6924-65dd-44f0-8b9b-b71db679b4e5" />
 |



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
