"""Извитите тела: черният студиен фон, формата `body` (три контура), изгледът
отгоре в обвивката и увереността, която не е по-висока от формата."""
import numpy as np
import trimesh

from core.reconstruct.assembly import AssemblyReconstructor, body_mesh
from core.reconstruct.assembly_spec import AssemblySpec, Part
from core.reconstruct.hull import top_mask, visual_hull
from core.reconstruct.views import background_plain


def test_черният_студиен_фон_е_равен_фон():
    кадър = np.zeros((300, 300, 3), np.float32)               # бялата тоалетна на Bauhaus — на черно
    кадър[80:220, 60:240] = 0.95
    assert background_plain(кадър) > 0.9
    стая = np.random.default_rng(1).uniform(0.2, 0.7, (300, 300, 3)).astype(np.float32)
    assert background_plain(стая) < 0.3                         # пъстра стая — не е


def test_тялото_следва_трите_контура():
    # отгоре — тясно отзад, широко отпред; отстрани — ниско отзад, високо отпред;
    # отпред — по-тясно долу (като тоалетна)
    p = Part(name="купа", shape="body", x_mm=150, y_mm=200, z_mm=0, w_mm=300, d_mm=400, h_mm=300, colour="#ffffff",
             material="ceramic", points=[[0, 0], [1, 0], [1, 1], [0, 0.3]],
             top_points=[[0.4, 0], [0.6, 0], [1, 1], [0, 1]], front_points=[[0.3, 0], [0.7, 0], [1, 1], [0, 1]])
    m = body_mesh(p)
    v = m.vertices
    отзад, отпред = v[v[:, 1] < 60], v[v[:, 1] > 340]
    върх = v[:, 2].max()                                      # ъглите са заоблени — върхът е малко под 300
    долу, горе = v[v[:, 2] < 0.1 * върх], v[v[:, 2] > 0.85 * върх]
    assert m.is_watertight
    assert np.ptp(отзад[:, 0]) < 0.5 * np.ptp(отпред[:, 0])    # отгоре — капка
    assert отзад[:, 2].max() < 0.6 * отпред[:, 2].max()        # отстрани — клин
    assert np.ptp(долу[:, 0]) < 0.75 * np.ptp(горе[:, 0])      # отпред — стеснява се надолу
    assert np.allclose(m.bounds[1][:2], [300, 400], atol=8) and 0.8 * 300 < върх <= 302


def test_изгледът_отгоре_прави_обвивката_овална():
    W, D, H = 360.0, 500.0, 400.0
    кръг = trimesh.creation.cylinder(radius=0.18, height=0.4, sections=64)       # отгоре — кръг (в метри, glTF)
    кръг.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    кръг.apply_scale([1.0, 1.0, D / W])
    отгоре = top_mask(кръг, (W, D, H))
    assert 0.70 < отгоре.mean() < 0.85                          # кръг в квадрат ≈ π/4
    пълна = np.ones((50, 50), bool)
    без = visual_hull((W, D, H), front=пълна, side=пълна)
    със = visual_hull((W, D, H), front=пълна, side=пълна, top=отгоре)
    assert abs(със.volume) < 0.85 * abs(без.volume)                  # знакът — от посоката на стените


def test_увереността_не_е_по_висока_от_формата():
    class Размери:
        verified, confidence = True, 0.99

    class Запис:
        dimensions = Размери()

    class Съдия:
        score = 0.3

    r = AssemblyReconstructor(provider=False)
    spec = AssemblySpec(summary="x", parts=[])
    out = r.confidences_for(Запис(), Съдия(), {}, [], True, spec)
    assert out["structure"] == 0.3 and out["overall"] <= 0.45      # преди: 0,73 при съдия 30 %


def test_перспективата_на_снимката_не_прави_покрив():
    from core.reconstruct.assembly import _без_перспектива

    снимка = np.zeros((100, 120), bool)        # профил със „скосен покрив“ — горната повърхност се вижда
    for c in range(120):
        снимка[int(20 - 15 * c / 120):, c] = True
    сглобка = np.zeros((100, 120), bool)
    сглобка[20:, :] = True                       # капакът е хоризонтален
    out = _без_перспектива(снимка, сглобка, (360, 480, 400))
    редове = np.where(out.any(axis=1))[0]
    assert редове[0] >= 0.15 * out.shape[0]     # покривът е отрязан до капака (със запаса)
    чужда = np.zeros((100, 120), bool)
    чужда[90:, :] = True                         # сглобката не съвпада — остава снимката, не я реже
    само = _без_перспектива(снимка, чужда, (360, 480, 400))
    assert np.where(само.any(axis=1))[0][0] < 0.1 * само.shape[0]


def test_частите_не_висят():
    from core.reconstruct.assembly import close_gaps

    седалка = Part(name="седалка", shape="box", x_mm=180, y_mm=240, z_mm=380, w_mm=350, d_mm=450, h_mm=15,
                   colour="#ffffff", material="plastic")
    капак = Part(name="капак", shape="box", x_mm=180, y_mm=240, z_mm=410, w_mm=350, d_mm=450, h_mm=15,
                 colour="#ffffff", material="plastic")
    лампа = Part(name="лампа", shape="sphere", x_mm=800, y_mm=240, z_mm=500, w_mm=50, d_mm=50, h_mm=50,
                 colour="#ffffff", material="glass")
    spec = AssemblySpec(summary="x", parts=[седалка, капак, лампа])
    assert close_gaps(spec) == 1
    assert капак.z_mm == 395 and лампа.z_mm == 500    # капакът — върху седалката; встрани — не се пипа
