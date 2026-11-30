# Polygon Evolution Algorithm

<img width="425" height="686" alt="Evolution result" src="https://github.com/user-attachments/assets/f9ade39e-fbb0-426a-a5e2-7881c9077855" />

## Description

This project implements an image reconstruction algorithm using semi-transparent polygons and a **(1+1) Hill-Climbing optimization strategy**.

The algorithm takes a reference image and generates an approximate representation composed of triangles and quadrilaterals. Polygon attributes such as position, color, and opacity are iteratively modified to minimize the Mean Squared Error (MSE) between the generated image and the original.

The project includes an original Python implementation and an optimized implementation using a custom C rendering engine integrated with Python through `ctypes`.

The C implementation uses incremental buffer updates to avoid rebuilding the entire rendering state after every mutation.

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
    ├── algoritmoevolutivo.py
    ├── algoritmoevolutivoC.py
    ├── renderer.c
    └── tests/
        ├── test_renderer.py
        ├── benchmark_renderer.py
        ├── comparar_100k.sh
        ├── comparar_python_incremental.sh
        └── comparar_checkpoints.py
```

The root directory contains the original Python implementation and the reference image.

The `optimized/` directory contains the optimized implementations. Python handles the optimization logic, while the custom C renderer executes the computationally intensive rendering operations.

The C implementation uses incremental rendering buffers, updating only the data associated with a modified polygon whenever possible. Structural changes, such as adding or reordering polygons, are handled separately.

The `tests/` directory contains rendering equivalence tests, performance benchmarks, and scripts for comparing optimization results.

## Design Decisions

### Why (1+1) Hill-Climbing instead of a Genetic Algorithm?

The (1+1) Hill-Climbing strategy maintains a single candidate solution and iteratively accepts mutations that improve the objective function.

This keeps the implementation lightweight and reduces memory overhead while providing a straightforward optimization process.

### Local Region Rendering

Recalculating the MSE of the entire image after every mutation is computationally expensive.

To reduce this cost, I implemented a local region rendering approach: only the bounding box affected by a mutated polygon is recalculated.

This avoids unnecessary full-image rendering operations and significantly improves computational efficiency.

### C Renderer Integration

To further improve performance, I implemented a custom rendering engine in C and integrated it with Python using `ctypes`.

This allows the optimization logic to remain in Python while computationally intensive rendering operations are executed in compiled C code.

### Incremental Buffer Updates

The initial C implementation rebuilt the rendering buffers whenever the polygon configuration changed.

The incremental implementation reduces this overhead by detecting single-polygon modifications and updating only the corresponding buffer segment.

When a mutation is rejected, the previous rendering state is restored. When accepted, the pending changes are committed.

Structural modifications, such as adding or reordering polygons, use a separate buffer update path to preserve consistency.

This approach substantially reduces the overhead associated with preparing rendering data for each mutation.

### Checkpointing

Long-running optimization processes need to preserve their progress.

The implementation includes an automatic checkpointing system that saves the current polygon configuration and optimization state.

Interrupted executions can resume from a previous checkpoint without losing previously accumulated progress.

## Performance Benchmarks

Two different benchmarks were conducted to evaluate rendering performance and overall algorithm execution.

### 1. Complete Algorithm Comparison

The original Python implementation and the incremental C implementation were evaluated using the same configuration:

- Attempts: 100,000
- Polygons: 600
- Random seed: 42
- Polygon shape: Triangle

| Metric | Python Original | C Incremental |
| :--- | ---: | ---: |
| Execution time | 305.53 s | 47.37 s |
| Final MSE | 672.583 | 683.792 |
| Polygons | 600 | 600 |

**Performance improvement:**

- **6.45× speedup.**
- **84.50% reduction in execution time.**
- Approximately 4 minutes and 18 seconds saved.

The final MSE values were calculated directly from the generated images against the reference image.

The implementations do not produce identical optimization trajectories, even with the same random seed. Small differences in rendering and optimization decisions can lead to different accepted mutations over time.

The C implementation obtained a final MSE approximately 1.67% higher than the Python implementation in this benchmark. The resulting images were visually similar, despite differences in their underlying polygon configurations.

### 2. Isolated Renderer Benchmark

The rendering engines were also compared independently.

Configuration:

- Resolution: 256 × 256.
- Polygons: 100.
- Executions: 30.
- Exact pixel equivalence verified before timing.

| Metric | C | Pillow |
| :--- | ---: | ---: |
| Median execution time | 0.948 ms | 152.352 ms |
| Mean execution time | 0.915 ms | 142.690 ms |

**Results:**

- 160.64× speedup.
- 99.38% reduction in rendering time.
- Exact pixel equivalence in the tested configuration.

These results correspond to the isolated renderer benchmark, not the complete optimization algorithm.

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

### Compile the C Renderer

```bash
gcc -O3 -shared -fPIC optimized/renderer.c \
    -o optimized/renderer.so -lm
```

### Run the Optimized Implementation

```bash
python3 optimized/algoritmoevolutivoC.py \
    --renderer c \
    --attempts 100000 \
    --n 600 \
    --seed 42 \
    --out results/c
```

The reference image defaults to `ruka_referencia.png` in the project root.

## Testing

Run the renderer equivalence tests:

```bash
python3 optimized/tests/test_renderer.py
```

Run the isolated renderer benchmark:

```bash
python3 optimized/tests/benchmark_renderer.py
```

Run the Python versus incremental C comparison:

```bash
bash optimized/tests/comparar_python_incremental.sh
```

Compare the generated checkpoints:

```bash
python3 optimized/tests/comparar_checkpoints.py
```

The renderer tests verify pixel-level equivalence against Pillow in the tested configurations. The checkpoint comparison script checks optimization metadata, polygon configurations, and reconstructed images.
