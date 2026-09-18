"""Прави модел на плосък предмет от снимката и обявените размери.

Възстановяването от една снимка не вижда дебелината и надува плоското до
куб: картина 60×90 см излизаше дълбока колкото е широка. Но точно при
тези предмети не е нужно да се гадае — магазинът обявява размерите, а
снимката е самото лице. Затова тук моделът се **построява**: плоча с
точните размери, върху която ляга снимката на продукта.

Точността е по построение: щом магазинът пише 200×140 см, моделът е
200×140 см до милиметър. Нищо не се измисля — няма размери, няма модел.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh

# Дебелина по вид, в милиметри. Числата са от самите продукти: рамка на
# картина, гърбът на телевизор, влакното на килим.
THICKNESS_MM = {
    "wall_art": 30.0,
    "mirror": 25.0,
    "rug": 12.0,
    "tv": 65.0,
    "curtain": 20.0,
    "moulding": 20.0,
}

LYING = {"rug"}          # тези лежат на пода, лицето им гледа нагоре


@dataclass(frozen=True)
class Panel:
    """Какво се строи."""

    width_mm: float
    height_mm: float
    thickness_mm: float
    lying: bool


def texture_with_edge(image: np.ndarray, mask: np.ndarray) -> "Image.Image":
    """Снимката плюс една ивица отдолу в среден цвят — за кантовете.

    Кантът на картина или на телевизор не се вижда на снимката; вместо да
    се опъва лицето върху него, взима се средният цвят на самия предмет.
    """
    from PIL import Image

    pixels = image[mask][:, :3] if mask.any() else image.reshape(-1, 3)
    average = np.clip(pixels.mean(axis=0), 0, 255).astype(np.uint8)

    strip = max(2, image.shape[0] // 64)
    canvas = np.zeros((image.shape[0] + strip, image.shape[1], 3), np.uint8)
    canvas[:image.shape[0]] = image[:, :, :3]
    canvas[image.shape[0]:] = average
    return Image.fromarray(canvas), image.shape[0] / canvas.shape[0]


def build(panel: Panel, image: np.ndarray, mask: np.ndarray) -> trimesh.Trimesh:
    """Плоча с точните размери, с лице към -Z (или нагоре при килимите).

    Върховете са по осите, тоест габаритният куб пасва точно на предмета —
    затова такъв модел никога не застава накриво.
    """
    width = panel.width_mm / 1000.0
    height = panel.height_mm / 1000.0
    depth = panel.thickness_mm / 1000.0

    texture, face_share = texture_with_edge(image, mask)

    # осем върха на плочата; лицето е при z = -depth/2
    x, y, z = width / 2, height / 2, depth / 2
    vertices = np.array([
        [-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],      # лице
        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z],          # гръб
    ], dtype=float)

    # навивката е обратна на часовника, гледано отвън — иначе обемът
    # излиза отрицателен и браузърът показва вътрешността
    faces = np.array([
        [0, 2, 1], [0, 3, 2],        # лице (-Z)
        [4, 5, 6], [4, 6, 7],        # гръб (+Z)
        [0, 4, 7], [0, 7, 3],        # ляво
        [1, 2, 6], [1, 6, 5],        # дясно
        [0, 1, 5], [0, 5, 4],        # долу
        [3, 7, 6], [3, 6, 2],        # горе
    ])

    # лицето взима цялата снимка; всичко друго — ивицата с кантовия цвят
    edge_v = 1.0
    uv = np.zeros((len(vertices), 2))
    uv[0], uv[1], uv[2], uv[3] = (0, face_share), (1, face_share), (1, 0), (0, 0)
    uv[4], uv[5], uv[6], uv[7] = (0, edge_v), (1, edge_v), (1, edge_v), (0, edge_v)

    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(
        uv=uv, image=texture, material=trimesh.visual.material.SimpleMaterial(image=texture))

    if panel.lying:
        # килимът ляга на пода: лицето от -Z става нагоре
        mesh.apply_transform(trimesh.transformations.rotation_matrix(
            np.pi / 2, [1, 0, 0]))
    mesh.apply_translation(-mesh.bounds[0] * np.array([0, 1, 0]))   # стъпва на пода
    return mesh


def panel_for(category: str, width_mm: float, height_mm: float) -> Panel:
    return Panel(width_mm=width_mm, height_mm=height_mm,
                 thickness_mm=THICKNESS_MM.get(category, 25.0),
                 lying=category in LYING)
