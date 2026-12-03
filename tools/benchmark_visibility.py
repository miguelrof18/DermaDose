"""Benchmark of the first-entry visibility kernel on a refined copy of the XCAT body.

Only NumPy is needed: the binary STL is read here and refined by 4-way linear
subdivision (each level x4 faces), so the benchmark runs without Trimesh.
It reports the time per beam and a SHA-256 of the visibility masks, so two
versions of the kernel can be compared for speed and for identical output:

    python tools/benchmark_visibility.py --levels 4
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from skindose_verifier.raytrace import visible_faces  # noqa: E402


def read_binary_stl(path: Path) -> tuple[np.ndarray, np.ndarray]:
    data = path.read_bytes()
    count = int(np.frombuffer(data[80:84], "<u4")[0])
    record = np.dtype([("normal", "<f4", 3), ("vertices", "<f4", (3, 3)), ("attribute", "<u2")])
    triangles = np.frombuffer(data[84:84 + record.itemsize*count], dtype=record)["vertices"].astype(float)
    vertices, faces = np.unique(np.round(triangles.reshape(-1, 3), 5), axis=0, return_inverse=True)
    faces = faces.reshape(-1, 3)
    volume = np.einsum("ij,ij->i", vertices[faces[:, 0]], np.cross(vertices[faces[:, 1]], vertices[faces[:, 2]])).sum()
    return vertices, faces if volume > 0 else faces[:, ::-1]


def subdivide(vertices, faces):
    edges, inverse = np.unique(np.sort(faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1),
                               axis=0, return_inverse=True)
    middle = len(vertices) + inverse.reshape(-1, 3)
    vertices = np.vstack((vertices, vertices[edges].mean(axis=1)))
    a, b, c = faces.T
    ab, bc, ca = middle.T
    return vertices, np.vstack((np.column_stack((a, ab, ca)), np.column_stack((ab, b, bc)),
                                np.column_stack((ca, bc, c)), np.column_stack((ab, bc, ca))))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--levels", type=int, default=3, help="Subdivision levels (12 148 faces x 4^levels).")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    vertices, faces = read_binary_stl(ROOT/"skindose_verifier/data/xcat_wholebody_body.stl")
    for _ in range(args.levels):
        vertices, faces = subdivide(vertices, faces)
    normals = np.cross(vertices[faces[:, 1]]-vertices[faces[:, 0]], vertices[faces[:, 2]]-vertices[faces[:, 0]])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    centroids = vertices[faces].mean(axis=1)
    print(f"faces: {len(faces)}")
    digest = hashlib.sha256()
    total = 0.
    for angle in (0, 30, -45, 90):  # PA and obliques in the LPS axial plane, 25 cm field at 1 m
        a = np.radians(angle)
        direction = np.array([np.sin(a), -np.cos(a), 0.])
        source = np.array([0., 0., 300.]) - 810.*direction
        rays = centroids - source
        depth = rays @ direction
        radial = np.linalg.norm(rays - np.outer(depth, direction), axis=1)
        targets = np.flatnonzero((depth > 0) & (radial <= .125*depth) & (np.einsum("ij,ij->i", normals, -rays) > 1e-9))
        times = []
        for _ in range(args.repeats):
            start = time.perf_counter()
            visible, stats = visible_faces(vertices, faces, normals, source, targets)
            times.append(time.perf_counter()-start)
        digest.update(np.packbits(visible).tobytes())
        total += min(times)
        print(f"beam {angle:4d} deg: targets {len(targets):7d}, visible {int(visible.sum()):7d}, "
              f"pairs {stats['candidate_triangle_pairs']:9d}, best {min(times):.3f} s")
    print(f"total (best of {args.repeats}): {total:.3f} s; masks sha256 {digest.hexdigest()[:16]}")


if __name__ == "__main__":
    main()
