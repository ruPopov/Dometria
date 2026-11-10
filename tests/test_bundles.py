"""Пакетите на огледа: моделите в тях са свити с gltfpack (build.свит_модел),
огледът ги разчита с MeshoptDecoder, а стъклото е без втория проход.

Свиването трябва да пази всичко, на което огледът стъпва: имената на
възлите, вида на материала (`archi` в extras), UV за картините и позициите
в метри (по тях се нанася шарката на дървото и плата). С целочислени
позиции и без UV кадрите се разминаваха (сравнено на кадър, 09.11.2026)."""
import json
import struct
from pathlib import Path

import pytest

import build

ROOT = Path(__file__).resolve().parent.parent
VIEWER = ROOT / "viewer"


def _gltf(байтове: bytes) -> dict:
    assert байтове[:4] == b"glTF"
    дълж, вид = struct.unpack_from("<I4s", байтове, 12)
    assert вид == b"JSON"
    return json.loads(байтове[20:20 + дълж])


def _модел() -> Path:
    # мебел с картина или поне с материал с вид — от декора в хранилището
    for път in sorted((ROOT / "assets" / "decor").rglob("*.glb")):
        if ".lod" not in път.name:
            данни = _gltf(път.read_bytes())
            if any((m.get("extras") or {}).get("archi") for m in данни.get("materials", [])):
                return път
    pytest.skip("няма модел с вид на материала")


@pytest.mark.skipif(not build.GLTFPACK.exists(), reason="няма vendor/gltfpack")
def test_свиването_пази_каквото_огледът_ползва(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "GLTFPACK_CACHE", tmp_path / "cache")
    път = _модел()
    преди, след = _gltf(път.read_bytes()), _gltf(build.свит_модел(път))
    assert "EXT_meshopt_compression" in след.get("extensionsUsed", [])
    assert len(build.свит_модел(път)) < път.stat().st_size
    # имената на възлите и видът на материалите
    assert {n.get("name") for n in преди["nodes"]} <= {n.get("name") for n in след["nodes"]}
    assert sorted((m.get("extras") or {}).get("archi") or "" for m in преди["materials"]) == \
           sorted((m.get("extras") or {}).get("archi") or "" for m in след["materials"])
    # позициите и UV — числа с плаваща запетая, не цели
    for mesh in след["meshes"]:
        for примитив in mesh["primitives"]:
            for атрибут in ("POSITION", "TEXCOORD_0"):
                if атрибут in примитив["attributes"]:
                    assert след["accessors"][примитив["attributes"][атрибут]]["componentType"] == 5126
    # UV остават, макар във файла да няма текстура
    with_uv = lambda g: sum("TEXCOORD_0" in p["attributes"] for m in g["meshes"] for p in m["primitives"])
    assert with_uv(след) == with_uv(преди)
    # второто свиване е от кеша
    assert list((tmp_path / "cache").glob("*.glb"))


def test_без_gltfpack_моделът_е_какъвто_е(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "GLTFPACK", tmp_path / "няма")
    път = tmp_path / "a.glb"
    път.write_bytes(b"glTF" + b"A" * 20)
    assert build.свит_модел(път) == път.read_bytes()


def test_огледът_разчита_свитите_модели():
    текст = (VIEWER / "furniture.js").read_text(encoding="utf-8")
    assert "setMeshoptDecoder(MeshoptDecoder)" in текст
    assert (VIEWER / "lib" / "jsm" / "libs" / "meshopt_decoder.module.js").exists()
    # моделът се разчита, щом пристигнат неговите байтове; без пакет — поотделно
    assert "function bytesOf(bundle, offset, length)" in текст
    assert "loader.loadAsync(url + свежо)" in текст


def test_стъклото_е_без_втория_проход():
    текст = (VIEWER / "materials.js").read_text(encoding="utf-8")
    assert "if(!TRANSMISSION) return thinGlass(m);" in текст
    assert "'gl_FragColor = vec4( totalSpecular, diffuseColor.a );'" in текст
    # стъклото не хвърля сянка — по знака, не по transmission (вече е 0)
    assert "dressed.some(m => m.userData.glass)" in текст
