import subprocess
import pytest

from actualizar_dermadose import integrar


def git(*args):
    return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                    "-c", "commit.gpgsign=false", *args], text=True).strip()


@pytest.mark.parametrize("estado", ["compatible", "conflicto", "preparado", "limpio"])
def test_integracion_conservadora(tmp_path, monkeypatch, estado):
    monkeypatch.chdir(tmp_path)
    git("init", "-b", "main")
    fichero = tmp_path / "ejemplo.txt"
    original = "primera\na\nb\nc\nd\nfinal\n"
    fichero.write_text(original)
    git("add", "ejemplo.txt")
    git("commit", "-m", "inicial")
    inicio = git("rev-parse", "HEAD")
    git("switch", "-c", "remoto")
    fichero.write_text(original.replace("primera", "actualizada"))
    git("commit", "-am", "actualiza")
    destino = git("rev-parse", "HEAD")
    git("switch", "main")
    local = original
    if estado != "limpio":
        local = original.replace("primera" if estado == "conflicto" else "final", "local")
        fichero.write_text(local)
    if estado == "preparado":
        git("add", "ejemplo.txt")
    integrar(destino)
    aplicado = estado in ("compatible", "limpio")
    assert git("rev-parse", "HEAD") == (destino if aplicado else inicio)
    assert fichero.read_text() == (local.replace("primera", "actualizada") if aplicado else local)
    assert not git("ls-files", "--unmerged")
    assert not git("stash", "list")
    assert bool(git("diff", "--cached", "--name-only")) == (estado == "preparado")
