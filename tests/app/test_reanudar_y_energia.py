"""Relanzar al abrir los cálculos de sala interrumpidos y no suspender el equipo con trabajos."""
import sys
from types import SimpleNamespace

from dermadose.app.energia import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, SinSuspension
from dermadose.app.servicios.salas import MAX_INTERRUPCIONES, RESUMED, Rooms
from dermadose.app.trabajos import Jobs


def _procedimiento(con, pid, estado, interrupciones):
    con.execute("""INSERT INTO procedimientos (id,sala,version,estado,mensaje,ruta,descripcion,n_eventos,intento)
                   VALUES (?,?,NULL,?,'',?, '', 1, ?)""", (pid, "s", estado, pid, interrupciones))
    for n in range(1, interrupciones + 1):
        con.execute("INSERT INTO intentos VALUES (?,?,NULL,?,NULL)",
                    (pid, n, "calculando" if estado == "calculando" and n == interrupciones else "interrumpido"))


def test_open_requeues_interrupted_procedures(tmp_path):
    rooms = Rooms(SimpleNamespace())
    root = tmp_path/"casos"
    root.mkdir()
    with rooms.connect(root) as con:
        con.execute("INSERT INTO salas (id, nombre) VALUES ('s', 'Sala')")
        _procedimiento(con, "en_curso", "calculando", 1)            # programa cerrado o apagado al calcular
        _procedimiento(con, "cerrado", "interrumpido", 1)           # cerrado al calcular
        _procedimiento(con, "repetido", "interrumpido", MAX_INTERRUPCIONES)
        _procedimiento(con, "cancelado", "cancelado", 0)            # cancelado por el usuario
        _procedimiento(con, "fallido", "error", 0)
    rooms.stopping.set()                                            # sin trabajador: solo el estado
    rooms.activate(root)
    with rooms.connect(root) as con:
        estado = dict(con.execute("SELECT id, estado FROM procedimientos").fetchall())
        mensaje = dict(con.execute("SELECT id, mensaje FROM procedimientos").fetchall())
    assert estado == {"en_curso": "pendiente", "cerrado": "pendiente", "repetido": "interrumpido",
                      "cancelado": "cancelado", "fallido": "error"}
    assert mensaje["cerrado"] == RESUMED


def test_jobs_keep_the_computer_awake_while_running(tmp_path):
    pedido = []
    awake = SimpleNamespace(set=pedido.append)
    jobs = Jobs(lambda *_: [sys.executable, "-c", "import time; time.sleep(1)"], lambda *_: None, awake=awake)
    job = jobs.add(tmp_path, 1)
    assert pedido[-1] is True
    jobs.wait(job["id"])
    assert pedido[-1] is False


def test_inhibitor_asks_windows_and_releases():
    calls = []
    awake = SinSuspension(enabled=True, call=lambda flags: calls.append(flags) or 1)
    awake.set(True)
    assert awake.wait_applied(True)
    awake.set(False)
    assert awake.wait_applied(False)
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_inhibitor_is_a_no_op_outside_windows():
    awake = SinSuspension(enabled=False, call=lambda flags: 1/0)
    awake.set(True)
    assert not awake.activo
