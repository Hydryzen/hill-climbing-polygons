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
