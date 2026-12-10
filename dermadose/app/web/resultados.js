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
  tipo: "Tipo", n_eventos: "Eventos", superficie: "Superficie",
  psd_acumulada_gy: "PSD acumulada (Gy)", area_2gy_cm2: "Área ≥ 2 Gy (cm²)", area_5gy_cm2: "Área ≥ 5 Gy (cm²)",
  posicion: "Posición", lateral_mm: "Lateral (mm)", longitudinal_mm: "Longitudinal (mm)",
  giro_deg: "Giro (°)", diferencia_pct: "Diferencia de PSD (%)"
};
let resultColumns = null;
let resultQuery = {pagina: 1, orden: "fecha_procedimiento", dir: "desc"};
let requestVersion = 0;
let detailVersion = 0;
let resultFolder;
const selectedResults = new Set();

function comparisonSelection() {
  const control = byId("results-compare");
  control.textContent = `Comparar (${selectedResults.size}/4)`;
  control.disabled = selectedResults.size < 2;
}

function valueText(value) {
  return value == null || value === "" ? "—" : typeof value === "number"
    ? value.toLocaleString("es", {maximumFractionDigits: 4}) : String(value);
}

function localChart(target, pairs, title) {
  target.replaceChildren();
  if (!Array.isArray(pairs) || !pairs.length) {
    target.textContent = "Sin datos.";
    return;
  }
  const width = Math.max(320, target.clientWidth || 640, pairs.length * 52 + 70);
  const left = 55, top = 25, height = 190, plotWidth = width - left - 15;
  const maximum = Math.max(1, ...pairs.map(([, count]) => count));
  const step = Math.max(1, Math.ceil(maximum / 5));
  const ceiling = Math.ceil(maximum / step) * step;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${width} 275`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Casos por mes: " + pairs.map(([month, n]) => `${month}: ${n}`).join(", "));
  svg.style.width = width + "px";
  function node(tag, attrs, text) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
    if (text != null) element.textContent = text;
    svg.append(element);
    return element;
  }
  for (let value = 0; value <= ceiling; value += step) {
    const y = top + height * (1 - value / ceiling);
    node("line", {x1: left, x2: width - 15, y1: y, y2: y, stroke: "#334966"});
    node("text", {x: left - 8, y: y + 4, "text-anchor": "end", fill: "#a9b9cd", "font-size": 12}, value);
  }
  const slotWidth = plotWidth / pairs.length;
  const barWidth = Math.min(90, slotWidth);
  pairs.forEach(([month, count], index) => {
    const x = left + index * slotWidth + (slotWidth - barWidth) / 2;
    const bar = node("rect", {x, y: top + height * (1 - count / ceiling),
      width: barWidth, height: height * count / ceiling, fill: "#7eb7fa", stroke: "#172232"});
    const tooltip = document.createElementNS("http://www.w3.org/2000/svg", "title");
    tooltip.textContent = `${month}: ${count} casos`;
    bar.append(tooltip);
    node("text", {x: x + barWidth / 2, y: 235, "text-anchor": "middle", fill: "#a9b9cd", "font-size": 11}, month);
    if (count > 0) node("text", {x: x + barWidth / 2, y: Math.max(16, top + height * (1 - count / ceiling) - 6),
      "text-anchor": "middle", fill: "#e7edf7", "font-size": 12}, count);
  });
  node("text", {x: left, y: 15, fill: "#e7edf7", "font-size": 12}, "Casos");
  node("text", {x: width / 2, y: 265, "text-anchor": "middle", fill: "#e7edf7", "font-size": 12}, title);
  target.append(svg);
}

function summarizeProcedureRows(rows) {
  const aliases = new Map([
    ...["coronariografia", "coronariografia diagnostica", "angiografia coronaria", "coronary angiography", "ca", "cag"]
      .map(value => [value, "Coronariografía"]),
    ...["icp", "pci", "ptca", "actp", "angioplastia coronaria", "intervencion coronaria percutanea",
      "intervencion coronaria percutanea (icp)", "percutaneous coronary intervention"]
      .map(value => [value, "Intervención coronaria percutánea"])
  ]);
  const groups = new Map();
  for (const row of rows) {
    const name = String(row.procedimiento || "").trim().replace(/\s+/g, " ") || "Sin especificar";
    const normalized = name.toLocaleLowerCase("es").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    const label = aliases.get(normalized) || name;
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push(row);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b, "es")).map(([procedimiento, cases]) => {
    const valid = key => cases.map(row => row[key]).filter(value => typeof value === "number" && Number.isFinite(value) && value >= 0);
    const average = values => values.length ? values.reduce((sum, n) => sum + n, 0) / values.length : null;
    const psd = valid("psd_gy"), kar = valid("ka_r_gy").sort((a, b) => a - b);
    const typical = kar.length ? (kar[Math.floor((kar.length - 1) / 2)] + kar[Math.floor(kar.length / 2)]) / 2 : null;
    const reference = ({"Coronariografía": .530, "Intervención coronaria percutánea": 1.300})[procedimiento] ?? null;
    const mean = average(kar);
    return {procedimiento, n: cases.length, n_psd: psd.length, n_ka_r: kar.length,
      psd_media_gy: average(psd), ka_r_media_gy: mean, ka_r_mediana_gy: typical, nrd_ka_r_gy: reference,
      media_sobre_nrd_pct: reference && mean != null ? 100 * mean / reference : null,
      mediana_sobre_nrd_pct: reference && typical != null ? 100 * typical / reference : null};
  });
}

async function loadProcedureSummary(data, query, version) {
  if (Array.isArray(data.procedimientos)) return data.procedimientos;
  // Servidores anteriores no incluyen el resumen: reunir todas las páginas filtradas.
  const rows = [...data.filas];
  const pages = Math.ceil(data.total / data.por_pagina);
  for (let page = 1; page <= pages; page++) {
    if (page === data.pagina) continue;
    if (version !== requestVersion) return null;
    const next = new URLSearchParams(query);
    next.set("pagina", page);
    const result = await request("/api/resultados?" + next);
    rows.push(...result.filas);
  }
  return summarizeProcedureRows(rows);
}

function procedureTable(rows) {
  const target = byId("results-procedures");
  target.replaceChildren();
  if (!Array.isArray(rows)) {
    target.textContent = "No se pudo obtener el resumen por procedimiento.";
    return;
  }
  if (!rows.length) { target.textContent = "Sin datos para los filtros seleccionados."; return; }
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
      if (typeof value === "number") cell.classList.add("result-numeric");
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
  if (sortable) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = "Comparar";
    headers.append(th);
  }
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
    if (sortable) {
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = selectedResults.has(row.caso_id);
      checkbox.setAttribute("aria-label", "Comparar caso " + row.caso_id);
      checkbox.onchange = () => {
        if (checkbox.checked && selectedResults.size >= 4) {
          checkbox.checked = false;
          byId("results-message").textContent = "Puede comparar entre dos y cuatro casos.";
          return;
        }
        if (checkbox.checked) selectedResults.add(row.caso_id);
        else selectedResults.delete(row.caso_id);
        comparisonSelection();
      };
      tr.insertCell().append(checkbox);
    }
    for (const key of columns) {
      const cell = tr.insertCell();
      if (typeof row[key] === "number") cell.classList.add("result-numeric");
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
      const cell = tr.insertCell();
      if (row.tiene_informe) cell.append(reportLink(row.caso_id));
      else cell.textContent = "Sin informe";
      tr.addEventListener("click", event => { if (!event.target.closest("button, a, input, label")) openResult(row.caso_id); });
    }
  }
  if (sortable && !columns.includes("caso_id")) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = "Acción";
    headers.append(th);
  }
  if (sortable) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = "Informe";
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
    selectedResults.clear();
    comparisonSelection();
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
    localChart(byId("results-months"), data.meses, "Mes");
    byId("results-procedures").textContent = "Preparando tabla…";
    const procedures = await loadProcedureSummary(data, query, version);
    if (version !== requestVersion) return;
    procedureTable(procedures);
  } catch (error) {
    if (version === requestVersion) {
      byId("results-message").textContent = error.message;
      byId("results-procedures").textContent = "No se pudo cargar la tabla. Vuelve a aplicar los filtros para intentarlo de nuevo.";
    }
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

function resultFrame(container, url, title) {
  const frame = document.createElement("iframe");
  frame.className = "result-viewer";
  frame.title = title;
  frame.src = url;
  container.append(frame);
}

async function showInteractive(container, id, number = 0, current = () => true) {
  const data = await request("/api/resultados/" + encodeURIComponent(id) + "/interactivo",
    {method: "POST", headers: {"X-DermaDose": "1"}});
  if (!current()) return;
  container.replaceChildren();
  resultFrame(container, data.url.replace(/\/visor\/0$/, "/visor/" + number), "Mover paciente · " + id);
}

async function compareResults() {
  const requestId = ++detailVersion;
  const dialog = byId("result-dialog");
  const container = byId("result-content");
  byId("result-title").textContent = "Comparación de casos";
  byId("result-tabs").replaceChildren();
  container.textContent = "Cargando comparación…";
  if (!dialog.open) dialog.showModal();
  try {
    const result = await jsonRequest("/api/resultados/comparar", "POST", {ids: [...selectedResults]});
    if (requestId !== detailVersion) return;
    container.replaceChildren();
    const table = document.createElement("table");
    const header = table.createTHead().insertRow();
    for (const title of ["Magnitud", ...result.casos.map(row => row.caso_id)]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = title;
      header.append(th);
    }
    const body = table.createTBody();
    for (const key of ["procedimiento", "superficie", "psd_gy", "psd_1cm2_gy", "ka_r_gy", "pka_gy_cm2", "escopia_min", "area_3gy_cm2"]) {
      const row = body.insertRow();
      row.insertCell().textContent = resultLabels[key] || key;
      result.casos.forEach((item, index) => {
        const cell = row.insertCell();
        if (typeof item[key] === "number") cell.classList.add("result-numeric");
        cell.textContent = valueText(item[key]);
        const difference = item.diferencia_pct[key];
        if (index && difference != null) cell.append(" (" + (difference > 0 ? "+" : "") + valueText(difference) + " %)");
      });
    }
    const note = document.createElement("p");
    note.textContent = "Diferencia respecto al primer caso seleccionado. Si el valor de referencia es cero o falta, no se calcula un porcentaje.";
    container.append(table, note);
  } catch (error) { if (requestId === detailVersion) container.textContent = error.message; }
}

async function renderAccumulation(container, api, current) {
  const result = await request(api + "/acumulado");
  if (!current()) return;
  container.replaceChildren();
  const note = document.createElement("p");
  note.textContent = result.nota;
  const metrics = document.createElement("dl");
  metrics.className = "result-metrics";
  const values = [["Procedimientos", result.n_procedimientos], ["Desde", result.desde], ["Hasta", result.hasta]];
  if (result.mapas_sumados_cara_a_cara) values.push(["PSD acumulada (Gy)", result.psd_acumulada_gy]);
  else values.push(["Suma de PSD, cota superior (Gy)", result.suma_psd_gy]);
  resultMetrics(metrics, values);
  const table = document.createElement("table");
  resultTable(table, result.procedimientos, ["caso_id", "fecha_procedimiento", "procedimiento", "superficie", "psd_gy"]);
  const groups = document.createElement("table");
  resultTable(groups, result.grupos_por_superficie, ["superficie", "psd_acumulada_gy", "area_2gy_cm2", "area_3gy_cm2", "area_5gy_cm2"]);
  container.append(note, metrics, table, groups);
  if (result.hay_mapa) {
    const img = document.createElement("img");
    img.src = api.replace("/api/resultados/", "/caso/") + "/acumulado.png?" + Date.now();
    img.alt = "Mapa de dosis acumulada";
    img.className = "result-image";
    container.append(img);
  }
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
        if (result.ficheros.includes("informe.pdf")) {
          resultLink(container, "Abrir informe PDF", filesRoot + "/informe.pdf");
          resultFrame(container, filesRoot + "/informe.pdf", "Informe dosimétrico · " + id);
        }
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
      "Mapa 3D"(current) {
        if (result.ficheros.includes("visor")) {
          const move = button("Mover paciente");
          move.onclick = async () => {
            move.disabled = true;
            try { await showInteractive(container, id, 0, current); }
            catch (error) { container.append(error.message); move.disabled = false; }
          };
          container.append(move);
          resultLink(container, "Abrir visor 3D", filesRoot + "/visor");
          resultFrame(container, filesRoot + "/visor", "Mapa 3D · " + id);
        } else {
          container.textContent = "Este cálculo no incluye un visor 3D. ";
          const generate = button("Generar visor");
          generate.onclick = async () => {
            generate.disabled = true;
            try {
              const {trabajo} = await request(api + "/visor", {method: "POST", headers: {"X-DermaDose": "1"}});
              dialog.close(); watchJob(trabajo);
            } catch (error) { if (current()) container.append(error.message); generate.disabled = false; }
          };
          container.append(generate);
        }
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
    if (result.procedimientos_paciente > 1) {
      const warning = document.createElement("p");
      warning.textContent = `Este paciente tiene ${result.procedimientos_paciente} procedimientos registrados.`;
      tabs.append(warning);
      sections["Dosis acumulada"] = async current => {
        const form = document.createElement("form");
        form.className = "toolbar";
        const label = document.createElement("label");
        label.textContent = "Últimos días (vacío: todo el histórico) ";
        const days = document.createElement("input");
        days.type = "number"; days.min = "1"; days.max = "36500"; days.step = "1";
        label.append(days);
        const calculate = button("Calcular dosis acumulada", "submit");
        form.append(label, calculate);
        const content = document.createElement("div");
        container.append(form, content);
        try { await renderAccumulation(content, api, current); }
        catch (error) { if (current()) content.textContent = "Pulsa «Calcular dosis acumulada» para generar el resumen."; }
        form.onsubmit = async event => {
          event.preventDefault(); calculate.disabled = true;
          try {
            const {trabajo} = await jsonRequest(api + "/acumulado", "POST", days.value ? {dias: Number(days.value)} : {});
            watchJob(trabajo);
            while (current()) {
              const state = await request("/api/trabajos/" + trabajo.id);
              if (!current()) return;
              content.textContent = state.error || state.fase;
              if (state.fin) {
                if (state.estado === "terminado") await renderAccumulation(content, api, current);
                break;
              }
              await new Promise(resolve => setTimeout(resolve, 750));
            }
          } catch (error) { if (current()) content.textContent = error.message; }
          finally { calculate.disabled = false; }
        };
      };
    }
    if (result.posiciones?.length) sections.Posiciones = current => {
      const table = document.createElement("table");
      const rows = result.posiciones.map(row => ({posicion: row.label, lateral_mm: row.offset?.lateral_mm,
        longitudinal_mm: row.offset?.longitudinal_mm, giro_deg: row.offset?.rotation_deg,
        psd_gy: row.psd_mgy == null ? null : row.psd_mgy / 1000, diferencia_pct: row.diferencia_pct}));
      resultTable(table, rows, ["posicion", "lateral_mm", "longitudinal_mm", "giro_deg", "psd_gy", "diferencia_pct"]);
      result.posiciones.forEach((row, index) => {
        const open = button("Ver posición");
        open.onclick = () => showInteractive(container, id, row.number, current).catch(error => { if (current()) container.append(error.message); });
        table.tBodies[0].rows[index].insertCell().append(open);
      });
      const th = document.createElement("th");
      th.scope = "col"; th.textContent = "Visor";
      table.tHead.rows[0].append(th);
      const note = document.createElement("p");
      note.textContent = "Variantes de prueba, sin registrar en la base. Diferencia de PSD respecto a la posición original.";
      container.append(note, table);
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
    tabs.querySelector("button").click();
  } catch (error) {
    if (requestId === detailVersion) container.textContent = error.message;
  }
}

byId("results-filters").addEventListener("submit", event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget));
  selectedResults.clear(); comparisonSelection();
  resultQuery = {...data, orden: resultQuery.orden, dir: resultQuery.dir, pagina: 1};
  loadResults();
});
byId("results-filters").addEventListener("reset", () => {
  selectedResults.clear(); comparisonSelection();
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
byId("results-compare").onclick = compareResults;
byId("result-dialog").addEventListener("close", () => { detailVersion++; });
