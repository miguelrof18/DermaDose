import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np
import pytest
from dermadose.app.servicios import resultados, casos, salas
from dermadose.salida.base_datos import _conectar, clave_paciente
from dermadose.acumulado import acumular, resumen_para_caso, procedimientos
from test_salas import app, setup_workspace, setup_room, report


def test_separate_room_origin(tmp_path):
    root = tmp_path / "cases"
    fixed = casos.rooms_root()
    for home, folder, dose in [(root, root/"P", .25), (fixed, fixed/"Room"/"P", .8)]:
        out = folder/"resultados"
        out.mkdir(parents=True)
        (out/"resultados.json").write_text("{}")
        (out/"mapa_dosis.npz").touch()
        (out/"informe_dosimetrico.pdf").write_text(str(dose))
        with closing(_conectar(home/"dermadose.sqlite")) as db, db:
            db.execute("INSERT INTO casos(caso_id,carpeta,paciente_clave,psd_gy,rdsr_sha256) VALUES ('P',?,'patient',?,'same')", (str(folder),dose))
    for key, dose in [('P',.25),('sala:P',.8)]:
        assert resultados.detail(root,key)['caso']['psd_gy'] == dose
        assert resultados.artifact(root,key,'informe.pdf')[0].read_text() == str(dose)
        assert resultados.accumulation_options(root,key,{})
    assert {r['caso_id'] for r in resultados.list_results(root,{})['filas']} == {'P','sala:P'}


def test_maps_and_time(tmp_path):
    db=tmp_path/'db.sqlite'
    k=clave_paciente('P')
    with closing(_conectar(db)) as con,con:
        for i in range(3):
            folder=tmp_path/str(i)
            folder.mkdir()
            np.savez(folder/'mapa_dosis.npz',format=np.asarray('dermadose-map-2'),dose_gy=[.7,.1],
                     vertices_mm=np.array([[0,0,0],[1,0,0],[0,1,0],[1,1,0]]),
                     faces=np.array([[0,1,2],[1,3,2]])[::(-1 if i==2 else 1)])
            con.execute("""INSERT INTO casos(caso_id,carpeta,paciente_clave,fecha_procedimiento,hora_inicio,
              rdsr_sha256,malla_sha256,ka_r_gy) VALUES(?,?,?,?,?,?,'mesh',1)""",
              (str(i),str(folder),k,'2026-01-01' if not i else '2026-01-02','08:00:00',str(i)))
        assert con.execute('select count(*) from casos').fetchone()[0]==3
    assert len(procedimientos(db,k,1))==2
    assert not acumular(db,k)['mapas_sumados_cara_a_cara']
    with closing(sqlite3.connect(db)) as con,con:
        con.execute("UPDATE casos SET hora_inicio='17:00:00' WHERE caso_id='2'")
    assert resumen_para_caso(db,'1')['n_procedimientos']==2


def test_room_inputs_and_rollback(app,tmp_path,monkeypatch):
    _,incoming=setup_workspace(app,tmp_path)
    root=casos.rooms_root()
    room=setup_room(app)
    rooms=app.rooms
    for name in ['A','B']:
        path=incoming/name/'P'
        path.mkdir(parents=True)
        report(path/'test.dcm',name)
    report(incoming/'acumulados.dcm','valid')
    prev=rooms.preview(root,room,{'ruta':str(incoming)})
    assert prev['recuentos']=={'pendiente':1,'revisar':2}
    rooms.enqueue(root,room,prev['token'],calculate=False)
    with rooms.connect(root) as con:
        item=dict(con.execute("""SELECT p.*,v.sha256 perfil_sha256,s.nombre FROM procedimientos p JOIN versiones v
               ON p.version=v.id JOIN salas s ON s.id=p.sala WHERE p.estado='importado'""").fetchone())
    folder=rooms._materialize(root,item)
    for f in (folder/'rdsr.dcm',casos.assigned_profile(folder)[0]):
        original=f.read_bytes()
        f.write_bytes(original+b' ')
        with pytest.raises(ValueError):
            rooms._materialize(root,item)
        f.write_bytes(original)
    with closing(_conectar(root/'dermadose.sqlite')) as db,db:
        db.execute("INSERT INTO casos(caso_id) VALUES (?)",(folder.name,))
    with monkeypatch.context() as m:
        def locked(*args):
            raise PermissionError('locked')
        m.setattr(Path,'rename',locked)
        with pytest.raises(PermissionError):
            rooms.remove_procedures(root,room,[item['id']])
    assert folder.is_dir()
    pending=root/'_salas'/('.retirada-'+'a'*32)
    pending.mkdir()
    folder.rename(pending/item['id'])
    rooms._tidy(root)
    assert folder.is_dir() and not pending.exists()
    with closing(sqlite3.connect(root/'dermadose.sqlite')) as db:
        assert db.execute('select count(*) from casos').fetchone()[0]==1
    rooms.remove_procedures(root,room,[item['id']])
    assert not folder.exists()

