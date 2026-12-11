"use strict";

const byId = id => document.getElementById(id);
const dialog = byId("folder-dialog");
const pathInput = byId("path");
let folder = null;
let sequence = 0;

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error.mensaje);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

function renderPage() {
  const links = Array.from(document.querySelectorAll("header nav a"));
  const link = links.find(item => item.hash === location.hash || location.hash.startsWith(item.hash + "/")) || links[0];
  for (const item of links) item.removeAttribute("aria-current");
  link.setAttribute("aria-current", "page");
  byId("page-title").textContent = link.textContent;
  byId("folder").textContent = folder || "Carpeta de casos sin seleccionar";
  const showCases = Boolean(folder) && link.hash === "#/casos";
  const showRooms = Boolean(folder) && link.hash === "#/salas";
  byId("rooms-panel").hidden = !showRooms;
  if (showRooms) window.dispatchEvent(new Event("dermadose:salas"));
  const showResults = Boolean(folder) && link.hash === "#/resultados";
  const showProfiles = Boolean(folder) && link.hash === "#/perfiles";
  byId("profiles-panel").hidden = !showProfiles;
  if (showProfiles) window.dispatchEvent(new Event("dermadose:perfiles"));
  byId("case-panel").hidden = !showCases;
  byId("results-panel").hidden = !showResults;
  if (showResults) window.dispatchEvent(new Event("dermadose:resultados"));
  byId("job-panel").hidden = !(showCases || showProfiles) || !activeJob;
  if (showCases) refreshCases();
  byId("page-message").textContent = showCases || showResults || showProfiles || showRooms ? "" : folder
    ? "La carpeta está lista. Esta pantalla se habilitará en una próxima entrega."
    : "Selecciona una carpeta para empezar.";
}

async function browse(path) {
  const id = ++sequence;
  byId("error").textContent = "";

  try {
    const data = await request("/api/sistema/carpetas?" + new URLSearchParams({ruta: path}));
    if (id !== sequence) return;
    pathInput.value = data.ruta || "";
    byId("directories").replaceChildren();
    byId("parent").disabled = data.ruta === null;
    byId("parent").onclick = () => browse(data.padre || "");
    for (const directory of data.carpetas) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = directory.nombre;
      button.addEventListener("click", () => browse(directory.ruta));
      row.append(button);
      byId("directories").append(row);
    }
    if (!data.carpetas.length) {
      const row = document.createElement("li");
      row.textContent = "Sin subcarpetas";
      byId("directories").append(row);
    }
  } catch (error) {
    if (id === sequence) byId("error").textContent = error.message;
  }
}

function openFolder() {
  dialog.showModal();
  pathInput.value = folder || "";
  browse(pathInput.value);
  const recent = byId("recent-folders");
  recent.hidden = true;
  const list = byId("recent-folder-list");
  list.replaceChildren();
  request("/api/preferencias").then(data => {
    if (!dialog.open) return;
    list.replaceChildren();
    for (const path of data.carpetas_recientes || []) {
      const row = list.appendChild(document.createElement("li"));
      const item = row.appendChild(document.createElement("button"));
      item.type = "button";
      item.textContent = path;
      item.onclick = () => selectCaseFolder(path, item);
    }
    recent.hidden = !list.children.length;
  }).catch(error => { if (dialog.open) byId("error").textContent = error.message; });
}
byId("open-folder").addEventListener("click", openFolder);
byId("browse-form").addEventListener("submit", event => {
  event.preventDefault();
  browse(pathInput.value.trim().replace(/^"|"$/g, ""));
});
async function selectCaseFolder(path, button) {
  if (window.profileCanLeave && !window.profileCanLeave("cambiar-carpeta")) return;
  button.disabled = true;
  byId("error").textContent = "";
  try {
    const data = await request("/api/preferencias", {
      method: "PUT", headers: {"Content-Type": "application/json", "X-DermaDose": "1"},
      body: JSON.stringify({carpeta_casos: path})
    });
    folder = data.carpeta_casos;
    dialog.close();
    renderPage();
    byId("status").textContent = "Carpeta guardada.";
  } catch (error) {
    byId("error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}
byId("select-folder").addEventListener("click", event => {
  selectCaseFolder(pathInput.value.trim().replace(/^"|"$/g, ""), event.currentTarget);
});
const labels = {
  incompleto: "Incompleto", listo: "Listo", calculado: "Calculado",
  en_cola: "En cola", ejecutando: "Calculando", terminado: "Terminado",
  error: "Error", cancelado: "Cancelado"
};
let cases = [];
let caseRequest = 0;
let activeJob = null;
const selectedCases = new Set();
let selectionFolder = null;
let batchRunning = false;

function reportLink(id) {
  const report = document.createElement("a");
  report.className = "report-link";
  report.href = "/caso/" + encodeURIComponent(id) + "/informe.pdf";
  report.target = "_blank";
  report.rel = "noopener";
  report.textContent = "Ver informe";
  report.setAttribute("aria-label", "Ver informe de " + id + " (nueva pestaña)");
  return report;
}

function updateBatchSelection() {
  const button = byId("calculate-batch");
  button.textContent = "Calcular seleccionados (" + selectedCases.size + ")";
  button.disabled = batchRunning || !selectedCases.size || selectedCases.size > 50;
}

function drawCases() {
  if (selectionFolder !== folder) { selectedCases.clear(); selectionFolder = folder; }
  for (const id of selectedCases) if (!cases.some(row => row.id === id && row.estado !== "incompleto")) selectedCases.delete(id);
  updateBatchSelection();
  const search = byId("case-search").value.toLocaleLowerCase("es");
  const state = byId("case-status").value;
  const rows = cases.filter(row => (!state || row.estado === state) &&
    (row.id + " " + row.procedimiento).toLocaleLowerCase("es").includes(search));
  byId("case-rows").replaceChildren();
  byId("case-empty").textContent = rows.length ? "" : "No hay casos para mostrar.";
  for (const row of rows) {
    const tr = document.createElement("tr");
    for (const value of [row.id, row.fecha.replace(/^(\d{4})(\d{2})(\d{2})$/, "$3/$2/$1") || "—",
                         row.procedimiento || "—", labels[row.estado]]) {
      const td = tr.insertCell();
      td.textContent = value;
    }
    const select = document.createElement("input"); select.type = "checkbox";
    select.setAttribute("aria-label", "Seleccionar " + row.id); select.disabled = row.estado === "incompleto";
    select.checked = selectedCases.has(row.id);
    select.onchange = () => { if (select.checked) selectedCases.add(row.id); else selectedCases.delete(row.id); updateBatchSelection(); };
    tr.cells[0].prepend(select);
    tr.cells[3].title = row.motivo;
    if (row.motivo) {
      const reason = document.createElement("small");
      reason.textContent = row.motivo;
      tr.cells[3].append(reason);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Calcular";
    button.disabled = row.estado === "incompleto";
    button.onclick = async () => {
      button.disabled = true;
      try {
        const {trabajo} = await request("/api/casos/" + encodeURIComponent(row.id) + "/calcular",
                                        {method: "POST", headers: {"X-DermaDose": "1"}});
        watchJob(trabajo);
      } catch (error) {
        byId("status").textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = "Abrir";
    open.onclick = () => openCase(row.id).catch(error => {
      byId("case-dialog-error").textContent = error.message;
    });
    const actions = tr.insertCell();
    actions.append(open, button);
    if (row.tiene_informe) {
      actions.append(reportLink(row.id));
    }
    byId("case-rows").append(tr);
  }
}

async function refreshCases() {
  const id = ++caseRequest;
  try {
    const data = await request("/api/casos");
    if (id !== caseRequest) return;
    cases = data;
    drawCases();
  } catch (error) {
    if (id === caseRequest) byId("status").textContent = error.message;
  }
}

byId("calculate-batch").onclick = async () => {
  const button = byId("calculate-batch"); button.disabled = true; batchRunning = true;
  try {
    const response = await request("/api/casos/calcular-lote", {method: "POST", headers: {"X-DermaDose": "1", "Content-Type": "application/json"}, body: JSON.stringify({ids: [...selectedCases]})});
    selectedCases.clear(); drawCases(); watchBatch(response.trabajos);
  } catch (error) { batchRunning = false; byId("status").textContent = error.message; }
  finally { updateBatchSelection(); }
};
let batchEpoch = 0;
function watchBatch(jobs) {
  const epoch = ++batchEpoch;
  byId("batch-panel").hidden = false;
  const states = new Map(jobs.map(job => [job.id, job]));
  async function poll() {
    if (epoch !== batchEpoch) return;
    let failed = false;
    try {
      const updates = await request("/api/trabajos");
      if (epoch !== batchEpoch) return;
      for (const job of updates) if (states.has(job.id)) states.set(job.id, job);
      byId("batch-jobs").replaceChildren();
      let complete = 0, errors = 0, cancelled = 0;
      for (const job of states.values()) {
        const active = ["en_cola", "ejecutando"].includes(job.estado);
        if (!active) complete++;
        if (job.estado === "error") errors++;
        if (job.estado === "cancelado") cancelled++;
        const li = document.createElement("li"); li.textContent = job.caso + " · " + (job.error || job.fase);
        const details = document.createElement("button"); details.type = "button"; details.textContent = "Ver progreso"; details.onclick = () => watchJob(job); li.append(" ", details);
        if (active) {
          const cancel = document.createElement("button"); cancel.type = "button"; cancel.textContent = "Cancelar";
          cancel.onclick = async () => { try { await request("/api/trabajos/" + job.id + "/cancelar", {method: "POST", headers: {"X-DermaDose": "1"}}); } catch (error) { byId("status").textContent = error.message; } };
          li.append(cancel);
        }
        byId("batch-jobs").append(li);
      }
      byId("batch-status").textContent = complete + " de " + states.size + " finalizados · " + errors + (errors === 1 ? " fallido" : " fallidos") + " · " + cancelled + (cancelled === 1 ? " cancelado" : " cancelados");
      if (complete === states.size) { batchRunning = false; updateBatchSelection(); refreshCases(); return; }
    } catch (error) { failed = true; byId("batch-status").textContent = error.message + " Reintentando…"; }
    setTimeout(poll, failed ? 2500 : 750);
  }
  poll();
}

function relevantJobLine(line) {
  const message = line.trim();
  return /^(?:aviso|advertencia|error(?: controlado)?|warning):/iu.test(message) ||
    /^(?:maniquí elegido:|postura RDSR:|TC → tablero:|generando\s|guardando\s)/iu.test(message);
}

function watchJob(job) {
  activeJob = job.id;
  byId("job-panel").hidden = location.hash === "#/resultados";
  byId("jobTitle").textContent = ({caracterizar: "Caracterización del haz", comprobar: "Comprobación", informe: "Informe", informe_posicion: "Informe de posición",
    acumulado: "Dosis acumulada", recalcular_posicion: "Recálculo de posición",
    reconstruir_base: "Reconstrucción de la base"}[job.tipo] || "Cálculo") + " · " + job.caso;
  byId("job-log").textContent = "";
  byId("job-status").textContent = labels[job.estado];
  byId("cancel-job").hidden = false;
  let start = 0;
  async function poll() {
    if (activeJob !== job.id) return;
    try {
      const state = await request("/api/trabajos/" + job.id);
      const log = await request("/api/trabajos/" + job.id + "/log?desde=" + start);
      if (activeJob !== job.id) return;
      byId("job-status").textContent = state.error || state.fase;
      byId("job-log").textContent += log.lineas.filter(relevantJobLine).map(line => line + "\n").join("");
      start = log.siguiente;
      const active = ["en_cola", "ejecutando"].includes(state.estado);
      byId("cancel-job").hidden = !active;
      if (active || !log.terminado) setTimeout(poll, 750);
      else {
        refreshCases();
        if (state.estado === "terminado" && state.perfil_id) {
          const link = document.createElement("a"); link.href = "#/perfiles/" + encodeURIComponent(state.perfil_id); link.textContent = "Abrir perfil caracterizado";
          byId("job-status").append(" · ", link);
        }
        if (state.estado === "terminado" && state.tipo === "informe") {
          const link = reportLink(state.caso);
          byId("job-status").append(" · ", link);
        }
        if (location.hash === "#/resultados") window.dispatchEvent(new Event("dermadose:resultados"));
      }
    } catch (error) {
      if (activeJob === job.id) byId("job-status").textContent = error.message;
    }
  }
  poll();
}
byId("case-search").addEventListener("input", drawCases);
byId("case-status").addEventListener("change", drawCases);
byId("refresh-cases").addEventListener("click", refreshCases);
byId("cancel-job").addEventListener("click", async () => {
  try {
    await request("/api/trabajos/" + activeJob + "/cancelar",
                  {method: "POST", headers: {"X-DermaDose": "1"}});
  } catch (error) {
    byId("job-status").textContent = error.message;
  }
});

let previousHash = location.hash;
window.addEventListener("hashchange", () => {
  if (window.profileCanLeave && !window.profileCanLeave(location.hash)) { location.hash = previousHash; return; }
  previousHash = location.hash;
  renderPage();
  byId("page-title").focus();
});
renderPage();
request("/api/estado").then(data => {
  folder = data.carpeta_casos;
  renderPage();
  if (!folder && !dialog.open) openFolder();
  if (data.trabajos_activos.length && !activeJob && (!location.hash || location.hash === "#/casos"))
    watchJob(data.trabajos_activos[0]);
}).catch(error => { byId("status").textContent = error.message; });
