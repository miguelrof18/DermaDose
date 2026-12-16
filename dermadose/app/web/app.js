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
  if (selectionFolder !== folder) {
    ++caseRequest;
    clearTimeout(caseSearchTimer);
    byId("case-search").value = "";
    selectionFolder = folder;
    selectedCases.clear();
    cases = [];
    resetCasePage();
  }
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

const casePageSize = 100;
let casePage = 0;
let caseSearchTimer;
let patientQuery = "";
const patientSearchHint = "PatientID, clave, caso o procedimiento";
function configurePatientSearch(input) {
  input.placeholder = patientSearchHint;
  input.title = "PatientID o clave de paciente completos. Caso o procedimiento por texto parcial.";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.maxLength = 256;
  input.style.width = "min(32ch, 78vw)";
}
function caseSearchKey(value) {
  return value.trim().toLocaleLowerCase("es").normalize("NFD").replace(/[\u0300-\u0302\u0308]/g, "");
}
function resetCasePage() { casePage = 0; drawCases(); }
byId("case-prev").onclick = () => { casePage--; drawCases(); };
byId("case-next").onclick = () => { casePage++; drawCases(); };

function drawCases() {
  updateBatchSelection();
  const search = caseSearchKey(byId("case-search").value);
  const state = byId("case-status").value;
  const rows = cases.filter(row => (!state || row.estado === state) &&
    (row.searchKey.includes(search) || (row.coincidencia_paciente && patientQuery === byId("case-search").value.trim())));
  casePage = Math.max(0, Math.min(casePage, Math.ceil(rows.length / casePageSize) - 1));
  const start = casePage * casePageSize;
  const end = Math.min(start + casePageSize, rows.length);
  byId("case-pages").hidden = rows.length <= casePageSize;
  byId("case-range").textContent = rows.length ? (start + 1) + "–" + end + " de " + rows.length : "";
  byId("case-prev").disabled = !start;
  byId("case-next").disabled = end === rows.length;
  const fragment = document.createDocumentFragment();
  byId("case-empty").textContent = rows.length ? "" : "No hay casos para mostrar.";
  for (const row of rows.slice(start, end)) {
    const tr = document.createElement("tr");
    for (const value of [row.id, row.fecha.replace(/^(\d{4})(\d{2})(\d{2})$/, "$3/$2/$1") || "—",
                         row.procedimiento || "—", labels[row.estado]]) {
      const td = tr.insertCell();
      td.textContent = value;
    }
    const select = document.createElement("input"); select.type = "checkbox";
    select.setAttribute("aria-label", "Seleccionar " + row.id); select.disabled = row.estado === "incompleto";
    select.checked = selectedCases.has(row.id);
    select.onchange = () => {
      if (select.checked && selectedCases.size >= 50) {
        select.checked = false;
        byId("status").textContent = "Puedes seleccionar hasta 50 casos por lote.";
        return;
      }
      if (select.checked) selectedCases.add(row.id);
      else selectedCases.delete(row.id);
      if (byId("status").textContent.startsWith("Puedes seleccionar")) byId("status").textContent = "";
      updateBatchSelection();
    };
    tr.cells[0].prepend(select);
    tr.cells[3].dataset.state = row.estado;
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
    fragment.append(tr);
  }
  byId("case-rows").replaceChildren(fragment);
}

async function refreshCases() {
  const id = ++caseRequest;
  try {
    const query = byId("case-search").value.trim();
    const data = query ? await jsonRequest("/api/casos/buscar", "POST", {buscar: query}) : await request("/api/casos");
    if (id !== caseRequest) return;
    patientQuery = query;
    const available = new Set();
    for (const row of data) {
      row.searchKey = caseSearchKey(row.id + " " + (row.procedimiento || ""));
      if (row.estado !== "incompleto") available.add(row.id);
    }
    for (const key of selectedCases) if (!available.has(key)) selectedCases.delete(key);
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
  let snapshot;
  const states = new Map(jobs.map(job => [job.id, job]));
  async function poll() {
    if (epoch !== batchEpoch) return;
    let failed = false;
    try {
      const updates = await request("/api/trabajos");
      if (epoch !== batchEpoch) return;
      for (const job of updates) if (states.has(job.id)) states.set(job.id, job);
      const next = JSON.stringify(Array.from(states.values(), j => [j.estado, j.error, j.fase]));
      if (snapshot === next) { setTimeout(poll, 750); return; }
      snapshot = next;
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
    } catch (error) { snapshot = undefined; failed = true; byId("batch-status").textContent = error.message + " Reintentando…"; }
    setTimeout(poll, failed ? 2500 : 750);
  }
  poll();
}

function relevantJobLine(line) {
  const message = line.trim();
  return /^(?:aviso|advertencia|error(?: controlado)?|warning):/iu.test(message) ||
    /^(?:maniquí elegido:|postura RDSR:|TC → tablero:|generando\s|guardando\s)/iu.test(message);
}

let jobEpoch = 0;
function watchJob(job) {
  // La dosis acumulada muestra su progreso en la ficha de Resultados.
  if (job.tipo === "acumulado") return;
  const epoch = ++jobEpoch;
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
    if (epoch !== jobEpoch) return;
    try {
      const [state, log] = await Promise.all([
        request("/api/trabajos/" + job.id),
        request("/api/trabajos/" + job.id + "/log?desde=" + start),
      ]);
      if (epoch !== jobEpoch) return;
      byId("job-status").textContent = state.error || state.fase;
      const lines = log.lineas.filter(relevantJobLine);
      if (lines.length) byId("job-log").append(lines.join("\n") + "\n");
      start = log.siguiente;
      const active = ["en_cola", "ejecutando"].includes(state.estado);
      byId("cancel-job").hidden = !active;
      if (active || !log.terminado) setTimeout(poll, 750);
      else {
        activeJob = null;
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
      if (epoch !== jobEpoch) return;
      const retry = !error.status || error.status >= 500;
      byId("job-status").textContent = error.message + (retry ? " Reintentando…" : "");
      if (retry) setTimeout(poll, 2500);
      else { activeJob = null; byId("cancel-job").hidden = true; }
    }
  }
  poll();
}
configurePatientSearch(byId("case-search"));
byId("case-search").addEventListener("input", () => {
  clearTimeout(caseSearchTimer);
  ++caseRequest;
  resetCasePage();
  caseSearchTimer = setTimeout(refreshCases, 280);
});
byId("case-status").addEventListener("change", resetCasePage);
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
  const visibleJob = data.trabajos_activos.find(job => job.tipo !== "acumulado");
  if (visibleJob && !activeJob && (!location.hash || location.hash === "#/casos")) watchJob(visibleJob);
}).catch(error => { byId("status").textContent = error.message; });

async function nativeFolderPicker(initial) {
  return request("/api/sistema/seleccionar-carpeta", {
    method:"POST", headers:{"X-DermaDose":"1", "Content-Type":"application/json"},
    body:JSON.stringify({ruta:initial || ""})
  });
}
async function nativeFoldersPicker(initial) {
  return request("/api/sistema/seleccionar-carpetas", {
    method:"POST", headers:{"X-DermaDose":"1", "Content-Type":"application/json"},
    body:JSON.stringify({ruta:initial || ""})
  });
}
byId("native-folder").onclick = async () => {
  const button = byId("native-folder");
  button.disabled = true;
  try {
    const data = await nativeFolderPicker(pathInput.value);
    if (data.ruta) await selectCaseFolder(data.ruta,button);
  } catch(error) { byId("error").textContent = error.message; }
  finally {button.disabled = false;}
};
