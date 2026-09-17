from typing import Callable, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
# ПРОМЯНА спрямо оригинала: вместо torchmcubes се ползва scikit-image.
#
# torchmcubes се компилира на място и иска съвпадение между версиите на
# CUDA и на компилатора. PyMCubes също няма готово колело за Python 3.14.
# scikit-image има и дава същата повърхност, само че на процесора — при
# решетка 256 това са няколко секунди, което не тежи.
from skimage import measure as _measure


def marching_cubes(volume, threshold):
    """Повърхността на плътността, върната като тензори (върхове, стени)."""
    grid = volume.detach().cpu().numpy().astype("float32")
    vertices, faces, _normals, _values = _measure.marching_cubes(grid, float(threshold))
    # Стените се обръщат: scikit-image ги нарежда в обратен ред спрямо
    # torchmcubes. Без това всеки меш излиза наопаки — браузърът показва
    # вътрешността му и мебелта изглежда като безформена топка.
    faces = faces[:, ::-1]
    return (
        torch.from_numpy(vertices.copy()).float(),
        torch.from_numpy(faces.copy()).long(),
    )


class IsosurfaceHelper(nn.Module):
    points_range: Tuple[float, float] = (0, 1)

    @property
    def grid_vertices(self) -> torch.FloatTensor:
        raise NotImplementedError


class MarchingCubeHelper(IsosurfaceHelper):
    def __init__(self, resolution: int) -> None:
        super().__init__()
        self.resolution = resolution
        self.mc_func: Callable = marching_cubes
        self._grid_vertices: Optional[torch.FloatTensor] = None

    @property
    def grid_vertices(self) -> torch.FloatTensor:
        if self._grid_vertices is None:
            # keep the vertices on CPU so that we can support very large resolution
            x, y, z = (
                torch.linspace(*self.points_range, self.resolution),
                torch.linspace(*self.points_range, self.resolution),
                torch.linspace(*self.points_range, self.resolution),
            )
            x, y, z = torch.meshgrid(x, y, z, indexing="ij")
            verts = torch.cat(
                [x.reshape(-1, 1), y.reshape(-1, 1), z.reshape(-1, 1)], dim=-1
            ).reshape(-1, 3)
            self._grid_vertices = verts
        return self._grid_vertices

    def forward(
        self,
        level: torch.FloatTensor,
    ) -> Tuple[torch.FloatTensor, torch.LongTensor]:
        level = -level.view(self.resolution, self.resolution, self.resolution)
        v_pos, t_pos_idx = self.mc_func(level.detach(), 0.0)
        # ПРОМЯНА спрямо оригинала: размяната на осите отпада.
        #
        # Оригиналът обръща [2, 1, 0], защото torchmcubes връща върховете в
        # ред (k, j, i). scikit-image ги връща в реда на самата решетка,
        # тоест (x, y, z), и размяната обръща мебелите настрани.
        v_pos = v_pos / (self.resolution - 1.0)
        return v_pos.to(level.device), t_pos_idx.to(level.device)
