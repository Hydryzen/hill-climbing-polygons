# Polygon Evolution Algorithm

<img width="425" height="686" alt="Evolution result" src="https://github.com/user-attachments/assets/f9ade39e-fbb0-426a-a5e2-7881c9077855" />

## Description

This project implements an image reconstruction algorithm using semi-transparent polygons and a **(1+1) Hill-Climbing optimization strategy**.

Given a reference image, the algorithm generates an approximation composed of triangles or quadrilaterals. Polygon attributes such as position, color, and opacity are iteratively modified to minimize the Mean Squared Error (MSE) between the generated image and the original.

The project contains two main implementations:

- **Original:** A Python implementation using Pillow for rendering.
- **Optimized:** A Python implementation integrated with a custom C rendering engine through `ctypes`.

The optimized implementation combines local region rendering, incremental buffer updates, and specialized polygon reordering to reduce computational overhead during optimization.

## Results

The following results were obtained using a custom reference image created by the author.

| Original image | Attempt 5,000 | Attempt 2,000,000 |
| :---: | :---: | :---: |
| <img width="200" alt="Original image" src="https://github.com/user-attachments/assets/fe535532-81c7-4d38-b320-d0d65774b43b" /> | <img width="200" alt="Attempt 5000" src="https://github.com/user-attachments/assets/c8caee4f-605b-43de-a635-ba24ade53564" /> | <img width="200" alt="Attempt 2000000" src="https://github.com/user-attachments/assets/0633f889-f62d-4e1c-9ff0-bf9afee54509" /> |

## Technical Architecture

```text
hill-climbing-polygons/
│
├── hill_climbing.py
├── ruka_referencia.png
├── requirements.txt
├── README.md
│
└── optimized/
    ├── algoritmoevolutivoC_incrementalcopia.py
    ├── renderer.c
    └── tests/
        ├── test_renderer.py
        ├── benchmark_renderer.py
        └── comparar_tres_versiones.sh
```

The root directory contains the original Python implementation and the reference image.

The `optimized/` directory contains the final optimized implementation. Python manages the optimization process, while the custom C renderer performs the computationally intensive rendering operations.

The `tests/` directory contains rendering correctness tests and performance benchmarks.

## Design Decisions

### Why (1+1) Hill-Climbing instead of a Genetic Algorithm?

The (1+1) Hill-Climbing strategy maintains a single candidate solution and iteratively accepts mutations that improve the objective function.

This keeps the implementation lightweight, reduces memory overhead, and provides a straightforward optimization process.

### Local Region Rendering

Recalculating the entire image after every mutation is computationally expensive.

To reduce this cost, the algorithm recalculates only the bounding box affected by a mutated polygon. This avoids unnecessary full-image rendering and error calculations.

### C Renderer Integration

To further improve performance, I implemented a custom rendering engine in C and integrated it with Python using `ctypes`.

This allows the optimization logic to remain in Python while computationally intensive rendering operations are executed in compiled C code.

### Incremental Buffer Updates

Rebuilding all rendering buffers after every polygon modification introduces unnecessary overhead.

The optimized renderer detects single-polygon modifications and updates only the corresponding buffer segments when possible.

The renderer uses a transactional approach:

- Candidate changes are applied to the rendering buffers.
- Accepted mutations are committed.
- Rejected mutations are rolled back to restore the previous state.

Structural modifications that cannot be handled through direct updates use a separate buffer reconstruction path.

### Optimized Polygon Reordering

Polygon order affects the final rendered image because polygons can overlap.

In the original incremental implementation, reordering a polygon required rebuilding the rendering buffers.

The final implementation detects when a mutation consists of moving a single polygon from one position to another. Instead of rebuilding all buffers, it moves the corresponding vertex, color, and alpha data directly within the existing arrays.

This preserves the rendering order while avoiding unnecessary buffer reconstruction.

### Checkpointing

Long-running optimization processes need to preserve their progress.

The implementation includes an automatic checkpointing system that saves the current polygon configuration and optimization state.

Interrupted executions can resume from a previous checkpoint without losing previously accumulated progress.

## Performance Benchmark

The original Python implementation and the final optimized C implementation were evaluated using the same configuration.

**Configuration:**

- Attempts: 10,000
- Maximum polygons: 600
- Random seed: 42
- Polygon shape: Triangle

| Metric | Original Python | Optimized C |
| :--- | ---: | ---: |
| Execution time | 17.75 s | 2.96 s |
| Final MSE | 2697.661 | 2675.298 |
| Polygons | 600 | 600 |

**Performance results:**

- **5.997× speedup.**
- **83.32% reduction in execution time.**
- **14.79 seconds saved** per execution.

The optimized implementation completed the benchmark in approximately one-sixth of the original execution time.

The final MSE values are not identical because differences in rendering and numerical calculations can change the optimization trajectory, even when both implementations use the same random seed.

In this benchmark, the optimized implementation obtained a final MSE approximately 0.83% lower than the original implementation.

These results measure the complete optimization process, rather than the rendering engine in isolation.

## Installation

Clone the repository:

```bash
git clone https://github.com/Hydryzen/hill-climbing-polygons.git
cd hill-climbing-polygons
```

Install Python dependencies:

```bash
pip install -r requirements.txt
```

**Prerequisites:**

- Python 3.8+
- NumPy >= 1.24.0
- Pillow >= 10.0.0
- GCC (required for compiling the C renderer)

## Usage

### Run the Original Implementation

```bash
python3 hill_climbing.py ruka_referencia.png \
    --attempts 10000 \
    --n 600 \
    --seed 42 \
    --shape triangle \
    --out resultados_original
```

### Compile the C Renderer

```bash
gcc -O3 -shared -fPIC optimized/renderer.c \
    -o optimized/renderer.so -lm
```

### Run the Final Optimized Implementation

```bash
python3 optimized/algoritmoevolutivoC_incrementalcopia.py \
    ruka_referencia.png \
    --renderer c \
    --attempts 10000 \
    --n 600 \
    --seed 42 \
    --shape triangle \
    --out resultados_optimized
```
