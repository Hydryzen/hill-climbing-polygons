# Polygon Evolution Algorithm

Image reconstruction with semi-transparent polygons using **(1+1) Hill-Climbing**.

Starting from a flat background, the algorithm approximates a reference image by moving, recoloring, and adjusting the opacity of triangles or quadrilaterals to minimize MSE.

## Implementations

- **`hill_climbing.py`** — Python + Pillow (reference).
- **`optimized/algoritmoevolutivoC.py`** — Python + C renderer via `ctypes`.

The optimized version renders only the affected bounding box and reuses buffers across calls.

## Results

| Original | Attempt 5,000 | Attempt 2,000,000 |
| :---: | :---: | :---: |
| <img width="200" src="https://github.com/user-attachments/assets/fe535532-81c7-4d38-b320-d0d65774b43b" /> | <img width="200" src="https://github.com/user-attachments/assets/c8caee4f-605b-43de-a635-ba24ade53564" /> | <img width="200" src="https://github.com/user-attachments/assets/0633f889-f62d-4e1c-9ff0-bf9afee54509" /> |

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
- **Local rendering**: only the mutated polygon's bounding box is re-rendered, not the whole image.
- **C renderer via `ctypes`**: optimization logic stays in Python; heavy rasterization runs in C.
- **Bbox filtering in Python**: only polygons intersecting the mutated region are serialized and sent to C, instead of rebuilding all buffers every attempt.
- **Checkpointing**: periodic saves plus `SIGINT`/`SIGTERM` handling; resumes automatically on restart.

## Installation

```bash
git clone https://github.com/Hydryzen/hill-climbing-polygons.git
cd hill-climbing-polygons
pip install -r requirements.txt
```

Requirements: Python 3.8+, NumPy >= 1.24, Pillow >= 10.0, GCC.

## Usage

### Original

```bash
python3 hill_climbing.py ruka_referencia.png \
    --attempts 10000 --n 600 --seed 42 --shape triangle \
    --out resultados_original
```

### Build the C renderer

```bash
gcc -O3 -shared -fPIC optimized/renderer.c -o optimized/renderer.so -lm
```

For maximum performance on the build machine, add `-march=native -ffast-math`:

```bash
gcc -O3 -march=native -ffast-math -shared -fPIC optimized/renderer.c -o optimized/renderer.so -lm
```

Drop `-march=native` if you plan to move the `.so` to another machine.

### Optimized

```bash
python3 optimized/algoritmoevolutivoC.py ruka_referencia.png \
    --renderer c \
    --attempts 10000 --n 600 --seed 42 --shape triangle \
    --out resultados_optimized
```
