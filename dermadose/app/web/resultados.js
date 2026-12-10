"use strict";

const defaultResultColumns = [
  "fecha_procedimiento", "hora_inicio", "caso_id", "procedimiento", "sala", "superficie",
  "psd_gy", "ka_r_gy", "pka_gy_cm2", "escopia_min", "area_3gy_cm2", "seguimiento"
];
const resultLabels = {
  fecha_procedimiento: "Fecha", hora_inicio: "Hora", caso_id: "Caso", procedimiento: "Procedimiento",
  sala: "Sala", superficie: "Superficie", psd_gy: "PSD (Gy)", ka_r_gy: "Ka,r (Gy)", pka_gy_cm2: "PKA (Gy·cm²)",
  escopia_min: "Escopia (min)", area_3gy_cm2: "Área ≥ 3 Gy (cm²)", seguimiento: "Seguimiento",
  psd_1cm2_gy: "PSD en 1 cm² (Gy)", psd_u_pct: "Incertidumbre de PSD (%)",
  psd_ic95_inf_gy: "Límite inferior IC 95 % (Gy)", psd_ic95_sup_gy: "Límite superior IC 95 % (Gy)",
  dosis_max_gy: "Dosis máxima (Gy)", dosis_en_psd_gy: "Dosis en el punto de PSD (Gy)",
  umbral_gy: "Umbral (Gy)", area_cm2: "Área (cm²)", n: "Evento", kvp: "Tensión (kVp)",
  cu_mm: "Cu (mm)", angulo_primario: "Ángulo primario (°)", angulo_secundario: "Ángulo secundario (°)",
  tipo: "Tipo", n_eventos: "Eventos"
};
let resultColumns = null;
let resultQuery = {pagina: 1, orden: "fecha_procedimiento", dir: "desc"};
let requestVersion = 0;
let detailVersion = 0;
let plotLibrary;
let resultFolder;

function valueText(value) {
  return value == null || value === "" ? "—" : typeof value === "number"
    ? value.toLocaleString("es", {maximumFractionDigits: 4}) : String(value);
}

function localChart(target, pairs, title) {
  target.replaceChildren();
  if (!pairs.length) {
    target.textContent = "Sin datos.";
    return;
  }
  if (!plotLibrary) {
    plotLibrary = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/plotly.min.js";
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }
  const graph = document.createElement("div");
  target.append(graph);
  plotLibrary.then(() => {
    if (!graph.isConnected) return;
    Plotly.newPlot(graph, [{
      type: "bar",
      x: pairs.map(([key]) => key), y: pairs.map(([, count]) => count),
      marker: {color: "#7eb7fa", line: {color: "#172232", width: 1}}, width: 1,
      hovertemplate: "%{x}<br>%{y} casos<extra></extra>"
    }], {
      height: 245, margin: {t: 10, r: 12, b: 45, l: 42}, paper_bgcolor: "#172232", plot_bgcolor: "#172232",
      bargap: 0, font: {color: "#e7edf7"},
      xaxis: {title, type: "category", categoryorder: "array", categoryarray: pairs.map(([key]) => key)},
      yaxis: {title: "Casos", rangemode: "tozero", dtick: 1}
    }, {responsive: true, displayModeBar: false});
  }).catch(() => { if (graph.isConnected) graph.textContent = "No se pudo cargar el gráfico."; });
}

function procedureTable(rows) {
  const target = byId("results-procedures");
  target.replaceChildren();
  if (!rows.length) { target.textContent = "Sin datos."; return; }
  const table = document.createElement("table");
  const caption = table.createCaption();
  caption.textContent = "Dosis por procedimiento · todos los casos que coinciden con los filtros";
  const header = table.createTHead().insertRow();
  for (const label of ["Procedimiento", "Casos", "Casos con PSD / Ka,r", "PSD media (Gy)",
    "Ka,r medio (Gy)", "NRD español Ka,r (Gy)", "Media / NRD (%)", "Ka,r mediano (Gy)",
    "Mediana / NRD (%)"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = label;
    header.append(th);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    const values = [row.procedimiento, row.n, `${row.n_psd} / ${row.n_ka_r}`,
      row.psd_media_gy, row.ka_r_media_gy, row.nrd_ka_r_gy ?? "No disponible",
      row.media_sobre_nrd_pct, row.ka_r_mediana_gy, row.mediana_sobre_nrd_pct];
    values.forEach((value, index) => {
      const cell = tr.insertCell();
      cell.textContent = valueText(value);
      if ([6, 8].includes(index) && typeof value === "number") {
        cell.textContent += value > 100 ? " · Por encima" : value < 100 ? " · Por debajo" : " · Igual";
      }
    });
  }
  target.append(table);
}

function resultTable(table, rows, columns, sortable = false) {
  const head = table.tHead || table.createTHead();
  const content = table.tBodies[0] || table.createTBody();
  head.replaceChildren();
  content.replaceChildren();
  const headers = head.insertRow();
  for (const column of columns) {
    const th = document.createElement("th");
    th.scope = "col";
    const label = resultLabels[column] || column.replaceAll("_", " ");
    if (sortable) {
      const control = button(label);
      if (resultQuery.orden === column) th.setAttribute("aria-sort", resultQuery.dir === "asc" ? "ascending" : "descending");
      control.onclick = () => {
        resultQuery = {...resultQuery, orden: column, pagina: 1,
          dir: resultQuery.orden === column && resultQuery.dir === "asc" ? "desc" : "asc"};
        loadResults();
      };
      th.append(control);
    } else th.textContent = label;
    headers.append(th);
  }
  for (const row of rows) {
    const tr = content.insertRow();
    for (const key of columns) {
      const cell = tr.insertCell();
      if (key === "caso_id" && sortable) {
        const open = button(row.caso_id);
        open.onclick = () => openResult(row.caso_id);
        cell.append(open);
      } else if (key === "seguimiento") {
        cell.textContent = row[key] === 1 ? "Seguimiento" : row[key] === 0 ? "—" : valueText(row[key]);
        if (row[key] === 1) cell.classList.add("follow-up");
      } else cell.textContent = valueText(row[key]);
    }
    if (sortable) {
      if (!columns.includes("caso_id")) {
        const open = button("Abrir");
        open.onclick = () => openResult(row.caso_id);
        tr.insertCell().append(open);
      }
      tr.addEventListener("click", event => { if (!event.target.closest("button")) openResult(row.caso_id); });
    }
  }
  if (sortable && !columns.includes("caso_id")) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = "Acción";
    headers.append(th);
  }
}

function resultMetrics(container, pairs) {
  container.replaceChildren();
  for (const [label, value] of pairs) {
    const block = document.createElement("div");
    const title = document.createElement("dt");
    const measure = document.createElement("dd");
    title.textContent = label;
    measure.textContent = valueText(value);
    block.append(title, measure);
    container.append(block);
  }
}

function syncChoices(field, values) {
  const control = byId("results-filters").elements.namedItem(field);
  const selected = resultQuery[field] || "";
  control.replaceChildren(new Option("Todas", ""), ...values.map(value => new Option(value, value)));
  control.value = selected;
}

function renderColumnPicker(columns, rows) {
  const container = byId("results-columns");
  container.replaceChildren();
  for (const column of columns) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = resultColumns.includes(column);
    input.onchange = async () => {
      const old = resultColumns;
      resultColumns = input.checked ? [...old, column] : old.filter(key => key !== column);
      if (!resultColumns.length) { resultColumns = old; input.checked = true; return; }
      resultTable(byId("results-table"), rows, resultColumns, true);
      try {
        await jsonRequest("/api/preferencias", "PUT", {columnas: resultColumns});
      } catch (error) {
        byId("results-message").textContent = error.message;
      }
    };
    label.append(input, resultLabels[column] || column.replaceAll("_", " "));
    container.append(label);
  }
}

async function loadResults() {
  if (!folder || location.hash !== "#/resultados") return;
  const version = ++requestVersion;
  if (resultFolder !== folder) {
    resultFolder = folder;
    resultQuery.pagina = 1;
  }
  byId("results-message").textContent = "Cargando resultados…";
  const query = new URLSearchParams(resultQuery);
  try {
    const data = await request("/api/resultados?" + query);
    const preferences = resultColumns === null ? await request("/api/preferencias") : null;
    if (version !== requestVersion) return;
    if (resultColumns === null) {
      resultColumns = (Array.isArray(preferences.columnas) ? preferences.columnas : defaultResultColumns)
        .filter(key => data.columnas.includes(key));
      if (!resultColumns.length) resultColumns = [...defaultResultColumns];
    }
    const lastPage = Math.max(1, Math.ceil(data.total / data.por_pagina));
    if (resultQuery.pagina > lastPage) {
      resultQuery.pagina = lastPage;
      return loadResults();
    }
    byId("results-message").textContent = !data.hay_base ? "Todavía no hay casos calculados en esta carpeta."
      : data.total ? "" : "No hay resultados que coincidan con los filtros.";
    byId("results-goto-cases").hidden = data.hay_base;
    syncChoices("sala", data.opciones.sala);
    syncChoices("superficie", data.opciones.superficie);
    resultMetrics(byId("results-summary"), [
      ["Casos", data.total], ["Con seguimiento", data.resumen.seguimiento],
      ["Mediana de PSD (Gy)", data.resumen.mediana_psd], ["PSD máxima (Gy)", data.resumen.max_psd]
    ]);
    renderColumnPicker(data.columnas, data.filas);
    resultTable(byId("results-table"), data.filas, resultColumns, true);
    byId("results-page").textContent = `Página ${data.pagina} de ${lastPage}`;
    byId("results-prev").disabled = data.pagina <= 1;
    byId("results-next").disabled = data.pagina >= lastPage;
    query.delete("pagina");
    byId("results-export").href = "/api/resultados.csv?" + query;
    procedureTable(data.procedimientos);
    localChart(byId("results-months"), data.meses, "Mes");
  } catch (error) {
    if (version === requestVersion) byId("results-message").textContent = error.message;
  }
}

function resultLink(parent, title, url) {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.textContent = title;
  anchor.target = "_blank";
  anchor.rel = "noopener";
  parent.append(anchor);
}

async function openResult(id) {
  const dialog = byId("result-dialog");
  const container = byId("result-content");
  const tabs = byId("result-tabs");
  const requestId = ++detailVersion;
  byId("result-title").textContent = id;
  tabs.replaceChildren();
  container.textContent = "Cargando ficha…";
  if (!dialog.open) dialog.showModal();
  const segment = encodeURIComponent(id);
  const api = "/api/resultados/" + segment;
  const filesRoot = "/caso/" + segment;
  try {
    const result = await request(api);
    if (requestId !== detailVersion) return;
    const sections = {
      Resumen() {
        const metrics = document.createElement("dl");
        metrics.className = "result-metrics";
        const keys = ["procedimiento", "fecha_procedimiento", "superficie", "psd_gy", "psd_1cm2_gy",
          "ka_r_gy", "pka_gy_cm2", "escopia_min", "area_3gy_cm2", "n_eventos"];
        resultMetrics(metrics, keys.map(key => [resultLabels[key], result.caso[key]]));
        container.append(metrics);
      },
      Informe() {
        if (result.ficheros.includes("informe.pdf")) resultLink(container, "Abrir informe PDF", filesRoot + "/informe.pdf");
        else container.append("No hay un informe PDF generado. ");
        const generate = button("Regenerar informe");
        generate.onclick = async () => {
          try {
            const {trabajo} = await request(api + "/informe", {method: "POST", headers: {"X-DermaDose": "1"}});
            dialog.close();
            watchJob(trabajo);
          } catch (error) { container.append(error.message); }
        };
        container.append(generate);
      },
      "Mapa 3D"() {
        if (result.ficheros.includes("visor")) resultLink(container, "Abrir visor 3D", filesRoot + "/visor");
        else container.textContent = "Este cálculo no incluye un visor 3D.";
      },
      Vistas() {
        for (const image of result.ficheros.filter(name => name.endsWith(".png"))) {
          resultLink(container, image.replaceAll("_", " ").replace(".png", ""), filesRoot + "/figuras/" + image);
        }
        if (!container.childElementCount) container.textContent = "Este cálculo no incluye figuras.";
      },
      async Eventos(current) {
        const events = await request(api + "/eventos");
        if (!current()) return;
        const table = document.createElement("table");
        container.append(table);
        resultTable(table, events, ["n", "tipo", "kvp", "cu_mm", "angulo_primario",
          "angulo_secundario", "ka_r_gy", "dosis_max_gy", "dosis_en_psd_gy"]);
      },
      async Histograma(current) {
        const rows = await request(api + "/hda");
        if (!current()) return;
        const table = document.createElement("table");
        container.append(table);
        resultTable(table, rows, ["umbral_gy", "area_cm2"]);
      },
      Incertidumbre() {
        const metrics = document.createElement("dl");
        metrics.className = "result-metrics";
        resultMetrics(metrics, ["psd_u_pct", "psd_ic95_inf_gy", "psd_ic95_sup_gy"]
          .map(key => [resultLabels[key], result.caso[key]]));
        container.append(metrics);
      },
      Auditoría() {
        for (const name of result.auditoria) resultLink(container, name, api + "/auditoria/" + encodeURIComponent(name));
        if (!result.auditoria.length) container.textContent = "Sin ficheros de auditoría.";
      }
    };
    let sectionVersion = 0;
    for (const [name, render] of Object.entries(sections)) {
      const tab = button(name);
      tab.onclick = async () => {
        const token = ++sectionVersion;
        const current = () => detailVersion === requestId && sectionVersion === token;
        for (const element of tabs.children) element.setAttribute("aria-selected", String(element === tab));
        container.replaceChildren();
        try { await render(current); }
        catch (error) { if (current()) container.textContent = error.message; }
      };
      tabs.append(tab);
    }
    tabs.firstElementChild.click();
  } catch (error) {
    if (requestId === detailVersion) container.textContent = error.message;
  }
}

byId("results-filters").addEventListener("submit", event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget));
  resultQuery = {...data, orden: resultQuery.orden, dir: resultQuery.dir, pagina: 1};
  loadResults();
});
byId("results-filters").addEventListener("reset", () => {
  resultQuery = {orden: resultQuery.orden, dir: resultQuery.dir, pagina: 1};
  loadResults();
});
byId("results-prev").onclick = () => { if (resultQuery.pagina > 1) { resultQuery.pagina--; loadResults(); } };
byId("results-next").onclick = () => { resultQuery.pagina++; loadResults(); };
byId("results-rebuild").onclick = async () => {
  if (!window.confirm("¿Reconstruir la base a partir de los resultados guardados en esta carpeta?")) return;
  try {
    const {trabajo} = await request("/api/base/reconstruir", {method: "POST", headers: {"X-DermaDose": "1"}});
    watchJob(trabajo);
  } catch (error) { byId("results-message").textContent = error.message; }
};
window.addEventListener("dermadose:resultados", loadResults);
