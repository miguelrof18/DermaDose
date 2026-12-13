"""Presentación y compatibilidad de informes acumulados."""
from dermadose.app.servicios.informe_acumulado import render


def test_report_legacy_snapshot():
    data = dict(n_procedimientos=2, mapas_sumados_cara_a_cara=True, psd_acumulada_gy=1.2,
                desde="2025-01-23", hasta="2025-01-23",
                grupos_por_superficie=[dict(casos=["a", "b"], superficie="ICRP", psd_acumulada_gy=1.2)],
                procedimientos=[dict(caso_id="a", procedimiento="<b>ICP</b>", psd_gy=.5),
                                dict(caso_id="b", psd_gy=1.)])
    html = render(data, "<test>").decode()
    assert "23/01/2025" in html and "1,2000" in html
    assert "width:50.000%" in html and "width:100.000%" in html
    assert "&lt;b&gt;ICP" in html and "<test>" not in html
    assert "Escopia (min)" not in html and "vuelve a calcular" in html


def test_report_multiple_surfaces():
    data = dict(n_procedimientos=2, mapas_sumados_cara_a_cara=False, suma_psd_gy=2.3, hay_mapa=True,
                grupos_por_superficie=[dict(casos=[k], superficie="TC", psd_acumulada_gy=d)
                                       for k, d in [("a", 1.2), ("b", 1.1)]],
                procedimientos=[dict(caso_id="a", psd_gy=1.2, escopia_min=0),
                                dict(caso_id="b", psd_gy=1.1)])
    html = render(data, "a").decode()
    assert "cota superior" in html and "2,3000" in html and "<img" not in html
    assert "G1" in html and "G2" in html
    assert "<dd>0</dd>" in html and "<dd>—</dd>" in html
