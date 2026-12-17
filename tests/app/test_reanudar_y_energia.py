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


def test_room_queue_runs_as_many_procedures_as_paralelo(tmp_path):
    import threading, time
    from dermadose.app.servicios import salas as modulo

    class FakeJobs:
        def __init__(self):
            self.lock = threading.Lock(); self.running = 0; self.peak = 0; self.n = 0
        def list(self):
            return []
        def add(self, folder, parallel, **kw):
            with self.lock:
                self.n += 1; self.running += 1; self.peak = max(self.peak, self.running)
                return {"id": f"j{self.n}"}
        def wait(self, job_id):
            time.sleep(.4)
            with self.lock:
                self.running -= 1
            return {"estado": "terminado", "error": None, "fase": "Terminado"}
        def cancel(self, job_id):
            pass

    jobs = FakeJobs()
    server = SimpleNamespace(jobs=jobs, effective_preferences=lambda: {"paralelo": 3})
    rooms = Rooms(server)
    root = tmp_path/"casos"; root.mkdir()
    with rooms.connect(root) as con:
        con.execute("INSERT INTO salas (id, nombre) VALUES ('s', 'Sala')")
        con.execute("INSERT INTO versiones VALUES ('v','s','2015-01-01','p.json','','','{}','x')")
        for i in range(6):
            con.execute("""INSERT INTO procedimientos (id,sala,version,estado,mensaje,ruta,descripcion,n_eventos)
                           VALUES (?, 's', 'v', 'pendiente', '', ?, '', 1)""", (f"p{i}", f"p{i}"))
    rooms._materialize = lambda root, item: tmp_path/item["id"]
    rooms.activate(root)
    deadline = time.time() + 15
    while time.time() < deadline:
        with rooms.connect(root) as con:
            if con.execute("SELECT count(*) FROM procedimientos WHERE estado='terminado'").fetchone()[0] == 6:
                break
        time.sleep(.1)
    rooms.stop(); rooms.join()
    assert len(rooms.workers) == 3 and jobs.peak == 3 and jobs.n == 6
    assert not rooms.active
