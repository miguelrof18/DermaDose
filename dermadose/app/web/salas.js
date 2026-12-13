"use strict";

const roomStates = {
  pendiente: "Pendiente", calculando: "Calculando", terminado: "Calculado",
  revisar: "Para revisar", error: "Fallido", interrumpido: "Interrumpido", cancelado: "Cancelado", resuelto: "Incidencia resuelta"
};
const roomPath = id => "/api/salas/" + encodeURIComponent(id);
const roomHash = id => "#/salas/" + encodeURIComponent(id);
let roomView = 0;
let roomTimer;
let roomSearch = "";
let roomPage = 1;
let roomFilter = "";
let roomSince = "";
let roomUntil = "";
let roomSnapshot;

function roomButton(label, callback) {
  const control = button(label);
  control.onclick = async () => {
    control.disabled = true;
    try { await callback(); }
    catch (error) { byId("rooms-message").textContent = error.message; }
    finally { control.disabled = false; }
  };
  return control;
}

function roomField(parent, label, name, value, options) {
  const input = field(parent, label, name, value, options);
  input.setAttribute("aria-label", label);
  return input;
}

function roomDate(value) {
  return value ? value.split("-").reverse().join("/") : "—";
}

function roomToday() {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

async function editRoom(room = null, changeConfig = true) {
  const profiles = changeConfig ? await request("/api/casos/perfiles?detalles=1") : [];
  const body = modal(room ? changeConfig ? "Nueva configuración de sala" : "Editar nombre de sala" : "Nueva sala");
  const form = document.createElement("form");
  const fields = document.createElement("div");
  fields.className = "case-form-grid";
  body.append(form);
  form.append(fields);
  const name = roomField(fields, "Nombre de la sala", "nombre", room?.nombre, {required: true});
  name.maxLength = 120;
  const previous = room?.versiones?.[0];
  let config;
  if (changeConfig) {
    config = document.createElement("div");
    config.className = "case-form-grid";
    form.append(config);
    roomField(config, "Perfil del equipo", "perfil", previous?.perfil, {
      required: true,
      choices: [["", "Selecciona un perfil"], ...profiles.map(item => [item.id, item.nombre])]
    });
    roomField(config, "Vigente desde", "desde", room ? roomToday() : "", {type: "date", required: true});
    roomField(config, "Número de serie del angiógrafo", "serie", previous?.serie);
    const note = document.createElement("p");
    note.textContent = "Indica la fecha a partir de la cual aplica el perfil. El número de serie permite verificar la sala.";
    config.append(note);

    const options = document.createElement("details");
    options.className = "profile-disclosure";
    const summary = document.createElement("summary");
    summary.textContent = "Opciones comunes de cálculo";
    options.append(summary);
    const controls = document.createElement("div");
    controls.className = "case-form-grid";
    options.append(controls);
    config.append(options);
    const saved = previous?.opciones || {};
    const flags = {
      informe: "Generar informe PDF", visor: "Generar visor 3D"
    };
    for (const [key, label] of Object.entries(flags)) roomField(controls, label, key, saved[key] || false, {type: "checkbox"});
  }
  const submit = button("Guardar sala", "submit");
  submit.className = "primary";
  form.append(submit);
  form.onsubmit = action(submit, async () => {
    const payload = {nombre: name.value};
    if (config) {
      const {perfil, desde, serie, ...opciones} = formValues(config);
      payload.configuracion = {perfil, desde, serie, opciones};
    }
    const result = await jsonRequest(room ? roomPath(room.id) : "/api/salas", room ? "PUT" : "POST", payload);
    byId("case-dialog").close();
    if (location.hash === roomHash(result.id)) loadRooms();
    else location.hash = roomHash(result.id);
  });
}

function roomImport(room) {
  const body = modal("Importar RDSR en " + room.nombre);
  const form = document.createElement("form");
  form.className = "room-import";
  body.append(form);
  const path = roomField(form, "Carpeta exportada del PACS", "ruta", "", {required: true, placeholder: "Ruta local de la exportación"});
  const browseButton = button("Explorar carpetas");
  const directories = document.createElement("div");
  directories.className = "room-directories";
  directories.hidden = true;
  async function explore(location) {
    try {
      const data = await request("/api/sistema/carpetas?" + new URLSearchParams({ruta: location}));
      path.value = data.ruta || "";
      directories.replaceChildren();
      if (data.ruta) {
        const up = button("Subir un nivel");
        up.onclick = () => explore(data.padre || "");
        directories.append(up);
      }
      for (const entry of data.carpetas) {
        const next = button(entry.nombre);
        next.onclick = () => explore(entry.ruta);
        directories.append(next);
      }
      directories.hidden = false;
      invalidate();
    } catch (error) { byId("case-dialog-error").textContent = error.message; }
  }
  browseButton.onclick = () => explore(path.value.trim().replace(/^"|"$/g, ""));
  form.append(browseButton, directories);
  const trusted = roomField(form, "Confirmo que la exportación pertenece a esta sala aunque el RDSR no identifique el equipo", "confirmar_procedencia",
    false, {type: "checkbox"});
  const preview = button("Revisar carpeta", "submit");
  const enqueue = button("Importar y calcular");
  enqueue.className = "primary";
  enqueue.hidden = true;
  const report = document.createElement("div");
  report.setAttribute("role", "status");
  form.append(preview, enqueue, report);
  let snapshot;
  let revision = 0;
  function invalidate() {
    revision++;
    snapshot = undefined;
    enqueue.hidden = true;
    report.replaceChildren();
  }
  path.oninput = trusted.onchange = invalidate;
  form.onsubmit = action(preview, async () => {
    invalidate();
    const version = revision;
    report.textContent = "Revisando informes…";
    let result;
    try {
      result = await jsonRequest(roomPath(room.id) + "/vista-previa", "POST", {
        ruta: path.value.trim().replace(/^"|"$/g, ""), confirmar_procedencia: trusted.checked
      });
    } catch (error) {
      if (version === revision) report.textContent = "";
      throw error;
    }
    if (version !== revision) return;
    snapshot = result;
    const counts = result.recuentos;
    report.textContent = (counts.pendiente || 0) + " listos · " + (counts.revisar || 0) + " para revisar · " +
      (counts.duplicado || 0) + " repetidos · " + result.omitidos + " archivos omitidos";
    if (result.incidencias.length) {
      const list = document.createElement("ul");
      for (const item of result.incidencias) list.appendChild(document.createElement("li")).textContent = item.archivo + " · " + item.mensaje;
      report.append(list);
    }
    enqueue.hidden = !(counts.pendiente || counts.revisar);
    if (!counts.pendiente && counts.revisar) enqueue.textContent = "Registrar incidencias";
    else enqueue.textContent = "Importar y calcular";
  });
  enqueue.onclick = action(enqueue, async () => {
    if (!snapshot) return;
    const result = await jsonRequest(roomPath(room.id) + "/importar", "POST", {token: snapshot.token});
    byId("case-dialog").close();
    await loadRooms();
    byId("rooms-message").textContent = (result.pendiente || 0) + " en cola y " + (result.revisar || 0) + " para revisar.";
  });
}

function roomTable(headers, rows) {
  const outer = document.createElement("div");
  outer.className = "results-scroll";
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const value of headers) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = value;
    head.append(th);
  }
  const body = table.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
    }
  }
  outer.append(table);
  return outer;
}

function renderRoomList(container, rooms) {
  const add = roomButton("Nueva sala", () => editRoom());
  add.className = "primary";
  const controls = document.createElement("div");
  controls.className = "toolbar";
  controls.append(add);
  container.replaceChildren(controls);
  if (!rooms.length) {
    const empty = document.createElement("p");
    empty.textContent = "Crea una sala para asociar un equipo e importar sus informes.";
    container.append(empty);
    return;
  }
  container.append(roomTable(["Sala", "Perfil activo", "Procedimientos", "Calculados", "Estado"], rooms.map(room => {
    const open = button(room.nombre);
    open.onclick = () => { location.hash = roomHash(room.id); };
    return [open, room.perfil_nombre || "—", room.procedimientos, room.calculados, room.archivada ? "Archivada" : "Activa"];
  })));
}

function renderRoom(container, room) {
  const toolbar = document.createElement("div");
  toolbar.className = "toolbar";
  const back = document.createElement("a");
  back.href = "#/salas";
  back.textContent = "Todas las salas";
  toolbar.append(back);
  const title = document.createElement("h2");
  title.textContent = room.nombre;
  const settings = document.createElement("div");
  settings.className = "toolbar";
  const oper = async action => {
    await jsonRequest(roomPath(room.id) + "/" + action, "POST", {});
    await loadRooms();
  };
  if (room.archivada) {
    settings.append(roomButton("Reactivar sala", () => oper("reactivar")));
  } else {
    const importButton = roomButton("Importar RDSR", () => roomImport(room));
    importButton.className = "primary";
    settings.append(importButton, roomButton("Editar sala", () => editRoom(room, false)),
      roomButton("Nueva configuración", () => editRoom(room)),
      roomButton(room.pausada ? "Reanudar cola" : "Pausar cola", () => oper(room.pausada ? "reanudar" : "pausar")));
    if (room.recuentos.pendiente) settings.append(roomButton("Cancelar pendientes", () => {
      if (window.confirm("¿Cancelar los procedimientos pendientes de esta sala?")) return oper("cancelar-pendientes");
    }));
    const hasCases = Object.values(room.recuentos).some(Boolean);
    settings.append(roomButton(hasCases ? "Archivar sala" : "Eliminar sala", async () => {
      if (!window.confirm(hasCases ? "¿Archivar la sala y conservar su historial?" : "¿Eliminar esta sala vacía?")) return;
      await jsonRequest(roomPath(room.id), "DELETE", {});
      location.hash = "#/salas";
    }));
  }
  const current = room.versiones.find(version => version.desde <= roomToday());
  const config = document.createElement("p");
  config.textContent = (room.archivada ? "Sala archivada. " : room.pausada ? "Cola pausada. " : "") +
    (current ? "Perfil activo: " + (current.perfil_nombre || "Nombre no disponible") + " · desde el " + roomDate(current.desde) : "Sin configuración vigente hoy.");
  const versions = document.createElement("details");
  const versionTitle = document.createElement("summary");
  versionTitle.textContent = "Versiones de la configuración";
  versions.append(versionTitle, roomTable(["Desde", "Perfil", "Número de serie", "Estación DICOM"], room.versiones.map(v =>
    [roomDate(v.desde), v.perfil_nombre || "—", v.serie || "—", v.estacion || "—"])));
  const summary = document.createElement("p");
  summary.textContent = Object.entries(roomStates).map(([key, label]) => label + ": " + (room.recuentos[key] || 0)).join(" · ");
  const filters = document.createElement("div");
  filters.className = "toolbar";
  const filter = roomField(filters, "Estado", "", roomFilter, {choices: [["", "Todos"], ...Object.entries(roomStates)]});
  const since = roomField(filters, "Desde", "", roomSince, {type: "date"});
  const until = roomField(filters, "Hasta", "", roomUntil, {type: "date"});
  const search = roomField(filters, "Buscar", "", roomSearch, {type: "search"});
  search.id = "room-search";
  configurePatientSearch(search);
  search.oninput = () => {
    clearTimeout(roomTimer);
    ++roomView;
    roomSearch = search.value;
    roomPage = 1;
    roomTimer = setTimeout(() => loadRooms(), 280);
  };
  filters.prepend(search.parentElement);
  since.onchange = until.onchange = () => {
    roomSince = since.value;
    roomUntil = until.value;
    roomPage = 1;
    loadRooms();
  };
  filter.onchange = () => { roomFilter = filter.value; roomPage = 1; loadRooms(); };
  const pager = document.createElement("div");
  pager.className = "toolbar";
  const total = room.total_filtrado;
  if (roomSearch.trim()) {
    const matches = document.createElement("span");
    matches.setAttribute("role", "status");
    matches.textContent = total === 1 ? "1 coincidencia" : total + " coincidencias";
    filters.append(matches);
  }
  const prev = roomButton("Anterior", () => { roomPage--; return loadRooms(); });
  const next = roomButton("Siguiente", () => { roomPage++; return loadRooms(); });
  prev.disabled = roomPage <= 1;
  next.disabled = roomPage * 50 >= total;
  pager.append(prev, document.createTextNode("Página " + roomPage), next);
  const table = roomTable(["Fecha", "Procedimiento", "Configuración", "Estado", "Acciones"], room.procedimientos.map(item => {
    const actions = document.createElement("div");
    if (item.estado === "terminado") actions.append(roomButton("Ver resultado", () => openResult("sala-" + item.id)));
    if (!room.archivada && ["error", "interrumpido", "cancelado"].includes(item.estado)) {
      actions.append(roomButton("Reintentar", async () => {
        await jsonRequest(roomPath(room.id) + "/" + item.id + "/reintentar", "POST", {});
        await loadRooms();
      }));
    }
    if (["pendiente", "calculando"].includes(item.estado)) actions.append(roomButton("Cancelar", async () => {
      await jsonRequest(roomPath(room.id) + "/" + item.id + "/cancelar", "POST", {});
      await loadRooms();
    }));
    const description = item.descripcion || item.archivo || item.id.slice(0, 8);
    const progress = document.createElement("div");
    progress.textContent = roomStates[item.estado];
    if (item.mensaje && item.estado !== "terminado") {
      const message = progress.appendChild(document.createElement("small"));
      message.textContent = item.mensaje;
    }
    return [roomDate(item.fecha), description, item.perfil ? item.perfil + " · " + roomDate(item.desde) : "—",
      progress, actions];
  }));
  const shownVersions = container.querySelector("details")?.open;
  versions.open = Boolean(shownVersions);
  container.replaceChildren(toolbar, title, settings, config, versions, summary, filters, table, pager);
}

async function loadRooms(activePoll = false) {
  clearTimeout(roomTimer);
  const hash = location.hash;
  const root = folder;
  if (!root || !(hash === "#/salas" || hash.startsWith("#/salas/"))) return;
  const id = hash.split("/")[2];
  const version = ++roomView;
  const isCurrent = () => roomView === version && folder === root && location.hash === hash;
  try {
    const query = new URLSearchParams({pagina: roomPage, estado: roomFilter, desde: roomSince, hasta: roomUntil});
    const url = id ? roomPath(id) + "?" + query : "/api/salas";
    const data = id && roomSearch.trim()
      ? await jsonRequest(url, "POST", {buscar: roomSearch.trim()}) : await request(url);
    if (!isCurrent()) return;
    const container = byId("rooms-content");
    if (!activePoll || byId("rooms-message").textContent.endsWith("Reintentando…")) byId("rooms-message").textContent = "";
    if (!id) renderRoomList(container, data);
    else {
      const snapshot = JSON.stringify(data);
      if (!activePoll || snapshot !== roomSnapshot) {
        const input = document.activeElement;
        const keepFocus = input?.id === "room-search";
        renderRoom(container, data);
        if (keepFocus) {
          const field = byId("room-search");
          field.focus({preventScroll: true});
          field.setSelectionRange(input.selectionStart, input.selectionEnd);
        }
      }
      roomSnapshot = snapshot;
      if (data.recuentos.calculando || (data.recuentos.pendiente && !data.pausada))
        roomTimer = setTimeout(() => loadRooms(true), 2000);
    }
  } catch (error) {
    if (!isCurrent()) return;
    const retry = activePoll && (!error.status || error.status >= 500);
    byId("rooms-message").textContent = error.message + (retry ? " Reintentando…" : "");
    if (retry) roomTimer = setTimeout(() => loadRooms(true), 4000);
  }
}

window.addEventListener("dermadose:salas", () => {
  roomPage = 1;
  roomSearch = roomFilter = roomSince = roomUntil = "";
  roomSnapshot = undefined;
  byId("rooms-content").replaceChildren();
  loadRooms();
});
loadRooms();
