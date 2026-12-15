import pytest


@pytest.fixture(autouse=True)
def isolate_rooms(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("DERMADOSE_SALAS", str(tmp_path_factory.mktemp("salas")))
