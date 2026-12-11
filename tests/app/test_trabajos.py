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


def test_batch_preflight_and_independent_results(tmp_path):
    one, two = tmp_path / 'uno', tmp_path / 'dos'
    for folder in (one, two):
        folder.mkdir()
    commands = []
    def build(folder, output):
        commands.append(folder.name)
        return [sys.executable, '-c', "import sys; sys.exit(2)" if folder == one else "print('ok')"]
    published = []
    jobs = Jobs(build, lambda folder, _: published.append(folder.name))
    try:
        with pytest.raises(JobConflict):
            jobs.add_batch([(one, ()), (one, ())], 1)
        assert jobs.list() == []
        batch = jobs.add_batch([(one, ('--sin-informe',)), (two, ('--rapido',))], 1)
        assert [jobs.history[j['id']].options for j in batch] == [('--sin-informe',), ('--rapido',)]
        assert jobs.wait(batch[0]['id'])['estado'] == 'error'
        assert jobs.wait(batch[1]['id'])['estado'] == 'terminado'
        assert published == ['dos'] and commands == ['uno', 'dos']
    finally:
        jobs.close()


def test_batch_conflict_does_not_enqueue_other_cases(tmp_path):
    one, two = tmp_path / 'uno', tmp_path / 'dos'
    one.mkdir(); two.mkdir()
    jobs = Jobs(lambda *_: [sys.executable, '-c', 'import time; time.sleep(20)'])
    try:
        first = jobs.add(one, 1)
        with pytest.raises(JobConflict):
            jobs.add_batch([(two, ()), (one, ())], 1)
        assert [job['id'] for job in jobs.list()] == [first['id']]
    finally:
        jobs.close()


def test_characterization_publishes_new_profile_and_tables(tmp_path, monkeypatch):
    import json
    from dermadose.app import trabajos
    library = tmp_path / '_perfiles'; library.mkdir()
    source = library / 'original.json'; source.write_text('{}')
    target = library / 'nuevo.json'
    def command(source, stage):
        code = "from pathlib import Path; import json; p=Path(" + repr(str(stage)) + "); (p/'tablas').mkdir(); (p/'tablas'/'metadata.json').write_text('{}'); (p/'perfil.json').write_text(json.dumps({'beam':{'spectral_dataset':'tablas'}}))"
        return [sys.executable, '-c', code]
    monkeypatch.setattr(trabajos, 'characterization_command', command)
    jobs = Jobs()
    try:
        job = jobs.add(library, 1, kind='caracterizar', options=(str(source),), destination=target)
        assert jobs.wait(job['id'])['estado'] == 'terminado'
        data = json.loads(target.read_text())
        assert (library / data['beam']['spectral_dataset'] / 'metadata.json').is_file()
        assert source.read_text() == '{}'
        previous = target.read_bytes()
        again = jobs.add(library, 1, kind='caracterizar', options=(str(source),), destination=target)
        assert jobs.wait(again['id'])['estado'] == 'error'
        assert target.read_bytes() == previous
    finally:
        jobs.close()
