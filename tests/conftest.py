import pytest


@pytest.fixture(autouse=True)
def _mallas_aisladas(tmp_path_factory, monkeypatch):
    """Las mallas compartidas de los tests no van a ~/.dermadose/mallas."""
    monkeypatch.setenv("DERMADOSE_MALLAS", str(tmp_path_factory.mktemp("mallas_usuario")))
