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

const jsonRequest = (url, method, data) => request(url, {
  method, headers: {"Content-Type": "application/json", "X-DermaDose": "1"}, body: JSON.stringify(data)
});

function field(parent, label, name, value = "", options = {}) {
  const wrapper = document.createElement("label");
  const input = document.createElement(options.choices ? "select" : "input");
  wrapper.textContent = label;
  input.name = name;
  if (options.choices) {
    for (const [key, title] of options.choices) input.add(new Option(title, key));
  } else {
    input.type = options.type || "text";
    if (input.type === "number") input.step = "any";
  }
  input.required = Boolean(options.required);
  input.value = value ?? "";
  if (input.type === "checkbox") input.checked = Boolean(value);
  if (options.placeholder != null) input.placeholder = options.placeholder;
  if (options.help) input.title = options.help;
  wrapper.append(input);
  parent.append(wrapper);
  return input;
}

function formValues(container) {
  return Object.fromEntries(Array.from(container.querySelectorAll("[name]:not([name=''])")).map(input =>
    [input.name, input.type === "checkbox" ? input.checked : input.value]));
}

function button(label, type = "button") {
  const node = document.createElement("button");
  node.type = type;
  node.textContent = label;
  return node;
}

function modal(title) {
  const view = byId("case-dialog");
  byId("case-dialog-title").textContent = title;
  byId("case-dialog-body").replaceChildren();
  byId("case-dialog-error").textContent = "";
  if (!view.open) view.showModal();
  return byId("case-dialog-body");
}

function action(node, callback) {
  return async event => {
    event.preventDefault();
    node.disabled = true;
    byId("case-dialog-error").textContent = "";
    try {
      await callback();
    } catch (error) {
      byId("case-dialog-error").textContent = error.message;
    } finally {
      node.disabled = false;
    }
  };
}

function renderPage() {
  const links = Array.from(document.querySelectorAll("header nav a"));
  let link = links.find(item => item.hash === location.hash || location.hash.startsWith(item.hash + "/"));
  if (!link) {
    link = links[0];
    history.replaceState(null, "", link.hash);
  }
  previousHash = location.hash;
  for (const item of links) item.removeAttribute("aria-current");
  link.setAttribute("aria-current", "page");
  byId("page-title").textContent = link.textContent;
  byId("folder").textContent = folder || "Carpeta de casos sin seleccionar";
  const showRooms = Boolean(folder) && link.hash === "#/salas";
  byId("rooms-panel").hidden = !showRooms;
  if (showRooms) window.dispatchEvent(new Event("dermadose:salas"));
  const showResults = Boolean(folder) && link.hash === "#/resultados";
  const showProfiles = Boolean(folder) && link.hash === "#/perfiles";
  byId("profiles-panel").hidden = !showProfiles;
  if (showProfiles) window.dispatchEvent(new Event("dermadose:perfiles"));
  byId("results-panel").hidden = !showResults;
  if (showResults) window.dispatchEvent(new Event("dermadose:resultados"));
  byId("job-panel").hidden = !showProfiles || !activeJob;
  byId("page-message").textContent = folder ? "" : "Selecciona una carpeta para empezar.";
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
let activeJob = null;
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

const patientSearchHint = "PatientID, clave, caso o procedimiento";
function configurePatientSearch(input) {
  input.placeholder = patientSearchHint;
  input.title = "PatientID o clave de paciente completos. Caso o procedimiento por texto parcial.";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.maxLength = 256;
  input.style.width = "min(32ch, 78vw)";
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
  renderPage();
  byId("page-title").focus();
});
renderPage();
request("/api/estado").then(data => {
  folder = data.carpeta_casos;
  renderPage();
  if (!folder && !dialog.open) openFolder();
  const visibleJob = data.trabajos_activos.find(job => job.tipo !== "acumulado");
  if (visibleJob && !activeJob && location.hash.startsWith("#/perfiles")) watchJob(visibleJob);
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
