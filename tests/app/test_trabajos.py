import sys
import time

import pytest

from dermadose.app.trabajos import ACTIVE, JobConflict, Jobs


def wait_for(predicate):
    for _ in range(500):
        value = predicate()
        if value:
            return value
        time.sleep(.01)
    pytest.fail("No se alcanzó el estado esperado.")


def test_queue_log_and_cancel_keep_previous_results(tmp_path):
    one, two = tmp_path / "uno", tmp_path / "dos"
    for folder in (one, two):
        folder.mkdir()
        (folder / "resultados").mkdir()
        (folder / "resultados" / "anterior").touch()
    published = []

    def builder(folder, output):
        code = ("import time; print('Calculando 1/2', flush=True); time.sleep(20)"
                if folder == one else "print('Calculando 2/2', flush=True)")
        return [sys.executable, "-c", code]

    jobs = Jobs(builder, lambda folder, stage: published.append(folder))
    try:
        job = jobs.add(one, 1)
        queued = jobs.add(two, 1)
        assert queued["estado"] == "en_cola"
        with pytest.raises(JobConflict):
            jobs.add(one, 1)
        wait_for(lambda: jobs.get(job["id"])["fase"] == "Calculando 1/2")
        log = jobs.log(job["id"], 0)
        assert log["lineas"][-1] == "Calculando 1/2"
        assert jobs.log(job["id"], log["siguiente"])["lineas"] == []
        jobs.cancel(job["id"])
        wait_for(lambda: jobs.get(queued["id"])["estado"] not in ACTIVE)
        assert jobs.get(job["id"])["estado"] == "cancelado"
        assert jobs.get(queued["id"])["estado"] == "terminado"
        assert published == [two]
        assert (one / "resultados" / "anterior").is_file()
    finally:
        jobs.close()


def test_process_eof_and_controlled_error(tmp_path):
    folder = tmp_path / "caso"
    folder.mkdir()
    code = "import sys; assert sys.stdin.read() == ''; print('ERROR CONTROLADO: Falta la malla'); sys.exit(2)"
    jobs = Jobs(lambda *_: [sys.executable, "-c", code])
    try:
        job = jobs.add(folder, 1)
        result = wait_for(lambda: jobs.get(job["id"]) if jobs.get(job["id"])["fin"] else None)
        assert result["estado"] == "error"
        assert result["codigo_salida"] == 2 and result["error"] == "Falta la malla"
    finally:
        jobs.close()
