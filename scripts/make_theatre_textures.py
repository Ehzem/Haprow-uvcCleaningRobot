#!/usr/bin/env python3
"""Generate deterministic textures for the realistic operating theatre model."""

from pathlib import Path

import numpy as np
from PIL import Image


SEED = 20261205
TILE_PIXELS = 64
OUTPUT = (Path(__file__).resolve().parents[1]
          / 'src/yahboom_rosmaster/yahboom_rosmaster_gazebo/models'
          / 'theatre_textures/materials/textures')


def save_png(path: Path, pixels: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), 'RGB').save(path)


def wall_texture(rng: np.random.Generator, tiles_x: int, tiles_z: int) -> np.ndarray:
    width = tiles_x * TILE_PIXELS
    height = tiles_z * TILE_PIXELS
    image = np.full((height, width, 3), (232, 233, 229), dtype=np.float32)
    noise = rng.normal(0.0, 1.8, image.shape[:2])
    image += noise[:, :, None]
    grout = 3
    for x in range(0, width, TILE_PIXELS):
        image[:, max(0, x - grout // 2):x + (grout + 1) // 2] = (190, 193, 190)
    for y in range(0, height, TILE_PIXELS):
        image[max(0, y - grout // 2):y + (grout + 1) // 2, :] = (190, 193, 190)
    return image


def wall_tiles(rng: np.random.Generator) -> np.ndarray:
    # The requested wall_tiles.png is the reference back-panel texture:
    # 28 tiles wide by 9 tiles high.
    return wall_texture(rng, 28, 9)


def steel_panel(rng: np.random.Generator) -> np.ndarray:
    width = 21 * TILE_PIXELS
    height = 3 * TILE_PIXELS
    x = np.arange(width, dtype=np.float32)[None, :]
    directional = 5.0 * np.sin(x / 7.0)
    noise = rng.normal(0.0, 3.0, (height, width))
    base = 166.0 + directional + noise
    return np.repeat(base[:, :, None], 3, axis=2) * np.array([1.0, 1.01, 1.03])


def vinyl_floor(rng: np.random.Generator) -> np.ndarray:
    width = 28 * TILE_PIXELS
    height = 21 * TILE_PIXELS
    image = np.full((height, width, 3), (178, 184, 181), dtype=np.float32)
    image += rng.normal(0.0, 7.0, image.shape)
    return image


def main() -> None:
    rng = np.random.default_rng(SEED)
    save_png(OUTPUT / 'wall_tiles.png', wall_tiles(rng))
    save_png(OUTPUT / 'wall_tiles_side.png', wall_texture(rng, 21, 9))
    save_png(OUTPUT / 'wall_tiles_front.png', wall_texture(rng, 12, 9))
    save_png(OUTPUT / 'wall_tiles_header.png', wall_texture(rng, 5, 1))
    save_png(OUTPUT / 'steel_panel.png', steel_panel(rng))
    save_png(OUTPUT / 'vinyl_floor.png', vinyl_floor(rng))
    for name in ('wall_tiles.png', 'wall_tiles_side.png', 'wall_tiles_front.png',
                 'wall_tiles_header.png', 'steel_panel.png', 'vinyl_floor.png'):
        path = OUTPUT / name
        with Image.open(path) as image:
            print(f'{path}: {image.width}x{image.height} pixels, {path.stat().st_size} bytes')


if __name__ == '__main__':
    main()
