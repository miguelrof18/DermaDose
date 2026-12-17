from types import SimpleNamespace

import numpy as np
import pytest

from dermadose.salida.archivos import MALLAS, cargar_mapa, guardar_mapa, huella_malla
from dermadose.salida.base_datos import compactar_resultados


def _superficie(desplazamiento=0.):
    v = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [10, 10, 0]], float) + desplazamiento
    f = np.array([[0, 1, 2], [1, 3, 2]])
    return SimpleNamespace(mesh=SimpleNamespace(vertices=v, faces=f))


def _caso(raiz, nombre):
    res = raiz/"sala"/nombre/"resultados"
    res.mkdir(parents=True)
    return res


def test_cases_share_one_mesh_and_store_only_its_hash(tmp_path):
    (tmp_path/"dermadose.sqlite").touch()          # carpeta de casos
    a, b = _caso(tmp_path, "c1"), _caso(tmp_path, "c2")
    guardar_mapa(a/"mapa_dosis.npz", dose_gy=[.5, 0.], surface=_superficie())
    guardar_mapa(b/"mapa_dosis.npz", dose_gy=[.1, .2], surface=_superficie())
    mallas = list((tmp_path/MALLAS).glob("*.npz"))
    assert len(mallas) == 1
    with np.load(a/"mapa_dosis.npz") as f:
        assert "faces" not in f.files and str(f["format"]) == "dermadose-map-3"
        assert str(f["mesh_sha256"]) == mallas[0].stem
    m = cargar_mapa(b)
    np.testing.assert_array_equal(m["faces"], [[0, 1, 2], [1, 3, 2]])
    np.testing.assert_allclose(m["area_mm2"], [50, 50])
    np.testing.assert_allclose(m["dose_gy"], [.1, .2], rtol=1e-6)
    # Otra colocación es otra malla.
    guardar_mapa(_caso(tmp_path, "c3")/"mapa_dosis.npz", dose_gy=[1., 1.], surface=_superficie(5.))
    assert len(list((tmp_path/MALLAS).glob("*.npz"))) == 2


def test_missing_or_altered_mesh_is_an_error(tmp_path):
    (tmp_path/"dermadose.sqlite").touch()
    res = _caso(tmp_path, "c1")
    guardar_mapa(res/"mapa_dosis.npz", dose_gy=[.5, 0.], surface=_superficie())
    malla = next((tmp_path/MALLAS).glob("*.npz"))
    np.savez_compressed(malla, vertices_mm=np.zeros((4, 3), np.float32), faces=np.zeros((2, 3), np.int32))
    with pytest.raises(FileNotFoundError, match="Falta la malla"):
        cargar_mapa(res)
    malla.unlink()
    with pytest.raises(FileNotFoundError):
        cargar_mapa(res)


def test_without_case_root_uses_user_store(tmp_path, monkeypatch):
    import dermadose.salida.archivos as archivos
    monkeypatch.setattr(archivos, "_NIVELES_MALLAS", 3)  # sin subir fuera de tmp_path
    usuario = tmp_path/"usuario"
    monkeypatch.setenv("DERMADOSE_MALLAS", str(usuario))
    res = tmp_path/"suelto"/"resultados"
    res.mkdir(parents=True)
    guardar_mapa(res/"mapa_dosis.npz", dose_gy=[.5, 0.], surface=_superficie())
    assert len(list(usuario.glob("*.npz"))) == 1
    assert cargar_mapa(res)["faces"].shape == (2, 3)


def test_compactar_moves_embedded_mesh_to_shared_store(tmp_path):
    (tmp_path/"dermadose.sqlite").touch()
    res = _caso(tmp_path, "viejo")
    s = _superficie()
    np.savez_compressed(res/"mapa_dosis.npz", dose_gy=np.array([.3, .4], np.float32), format=np.asarray("dermadose-map-2"),
                        vertices_mm=s.mesh.vertices.astype(np.float32), faces=s.mesh.faces.astype(np.int32))
    compactar_resultados(res)
    with np.load(res/"mapa_dosis.npz") as f:
        assert "faces" not in f.files
        assert str(f["mesh_sha256"]) == huella_malla(s.mesh.vertices, s.mesh.faces)
    np.testing.assert_allclose(cargar_mapa(res)["dose_gy"], [.3, .4], rtol=1e-6)
