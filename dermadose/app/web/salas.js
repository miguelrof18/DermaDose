"use strict";

const roomStates = {
  importado: "Sin calcular", pendiente: "En cola", calculando: "Calculando", terminado: "Calculado",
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
const selectedRoomProcedures = new Set();
let selectedRoomId;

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
      informe: "Generar informe PDF", visor: "Generar visor 3D al calcular"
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
  const path = roomField(form, "Carpetas exportadas del PACS", "ruta", "", {required: true, placeholder: "Ruta local de la exportación (varias, separadas por ;)"});
  const pathList = () => path.value.split(";").map(item => item.trim().replace(/^"|"$/g, "")).filter(Boolean);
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
      report.replaceChildren();
    } catch (error) { byId("case-dialog-error").textContent = error.message; }
  }
  browseButton.onclick = () => explore(pathList()[0] || "");
  const native = button("Seleccionar carpetas en Windows");
  native.title = "Puedes elegir varias carpetas: arrástralas con el ratón o usa Ctrl o Mayús.";
  native.className = "primary";
  native.onclick = async () => {
    native.disabled = true;
    try {
      const data = await nativeFoldersPicker(pathList()[0] || "");
      if (data.rutas && data.rutas.length) {
        path.value = data.rutas.join("; ");
        directories.hidden = true;
        form.requestSubmit(preview);
      }
    } catch(error) {byId("case-dialog-error").textContent = error.message;}
    finally {native.disabled = false;}
  };
  form.append(native, browseButton, directories);
  // Un solo paso: al elegir la carpeta se importa directamente (sin vista previa que confirmar).
  const preview = button("Importar", "submit");
  preview.className = "primary";
  const report = document.createElement("div");
  report.setAttribute("role", "status");
  form.append(preview, report);
  path.oninput = () => report.replaceChildren();
  form.onsubmit = action(preview, async () => {
    report.textContent = "Importando…";
    let result, imported = {};
    try {
      const paths = pathList();
      result = await jsonRequest(roomPath(room.id) + "/vista-previa", "POST",
        paths.length > 1 ? {rutas: paths} : {ruta: paths[0] || ""});
      const counts = result.recuentos;
      if (counts.pendiente || counts.revisar)
        imported = await jsonRequest(roomPath(room.id) + "/importar", "POST", {token: result.token, calcular: false});
    } catch (error) {
      report.textContent = "";
      throw error;
    }
    const counts = result.recuentos;
    if (!(counts.pendiente || counts.revisar)) {
      report.textContent = counts.duplicado
        ? "Los procedimientos de esta carpeta ya están importados en esta sala."
        : "No se encontraron informes de dosis DICOM para importar. Si elegiste un ZIP, descomprímelo primero.";
      return;
    }
    const parts = [(imported.importado || 0) + " importados"];
    if (imported.revisar) parts.push(imported.revisar + " para revisar");
    if (counts.duplicado) parts.push(counts.duplicado + " repetidos que ya estaban en esta sala");
    byId("case-dialog").close();
    await loadRooms();
    byId("rooms-message").textContent = parts.join(" · ") + ".";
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

// Procedimientos de sala que se calculan a la vez (preferencia «paralelo»). Cada cálculo ocupa
// del orden de 0,7 GB de memoria; no conviene pasar del número de núcleos del ordenador menos uno.
function parallelControl() {
  const label = document.createElement("label");
  label.className = "parallel-control";
  label.textContent = "Procedimientos a la vez ";
  const input = document.createElement("input");
  input.type = "number"; input.min = "1"; input.max = "8"; input.step = "1"; input.id = "rooms-parallel";
  input.title = "Cada cálculo ocupa unos 0,7 GB de memoria. Conviene no pasar del número de núcleos menos uno.";
  label.append(input);
  request("/api/preferencias").then(data => { input.value = data.paralelo || 1; }).catch(() => { input.value = 1; });
  input.onchange = async () => {
    const value = Math.min(8, Math.max(1, Math.round(Number(input.value) || 1)));
    input.value = value;
    try {
      await request("/api/preferencias", {method: "PUT", headers: {"Content-Type": "application/json", "X-DermaDose": "1"},
                                          body: JSON.stringify({paralelo: value})});
      byId("rooms-message").textContent = `Se calcularán ${value} procedimiento${value === 1 ? "" : "s"} a la vez.`;
    } catch (error) { byId("rooms-message").textContent = error.message; }
  };
  return label;
}

function renderRoomList(container, rooms) {
  const add = roomButton("Nueva sala", () => editRoom());
  add.className = "primary";
  const controls = document.createElement("div");
  controls.className = "toolbar";
  controls.append(add, parallelControl());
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
    const state = room.archivada ? "Archivada" : room.aviso_perfil ? "Activa · perfil cambiado" : "Activa";
    return [open, room.perfil_nombre || "—", room.procedimientos, room.calculados, state];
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
  const identity = document.createElement("div");
  identity.className = "room-identity";
  identity.append(title);
  toolbar.replaceChildren(identity);
  back.className = "room-back";
  const settings = document.createElement("div");
  settings.className = "room-actions";
  const queue = document.createElement("div");
  queue.className = "room-queue";
  const oper = async action => {
    await jsonRequest(roomPath(room.id) + "/" + action, "POST", {});
    await loadRooms();
  };
  const deleteRoom = async () => {
    const typed = window.prompt("Se eliminará la sala «" + room.nombre + "» con todos sus procedimientos, sus RDSR importados, " +
      "sus resultados y sus configuraciones. Esta acción no se puede deshacer. Los archivos de la exportación original se conservan.\n\n" +
      "Escribe el nombre de la sala para confirmar:");
    if (typed === null) return;
    const result = await jsonRequest(roomPath(room.id), "DELETE", {completa: true, nombre: typed});
    if (result.carpeta_conservada) window.alert("Sala eliminada. Su carpeta se ha conservado porque contiene otros archivos: " + result.carpeta_conservada);
    location.hash = "#/salas";
  };
  const deleteButton = roomButton("Eliminar sala", deleteRoom);
  deleteButton.className = "danger";
  if (room.archivada) {
    settings.append(roomButton("Reactivar sala", () => oper("reactivar")), deleteButton);
  } else {
    const importButton = roomButton("Importar RDSR", () => roomImport(room));
    importButton.className = "primary";
    settings.append(importButton, roomButton("Calcular todos", async () => {
      const result = await jsonRequest(roomPath(room.id) + "/calcular-todos", "POST", {});
      await loadRooms();
      byId("rooms-message").textContent = result.encolados + " procedimientos nuevos enviados a la cola." +
        (room.pausada ? " La cola está pausada. Pulsa Reanudar cola para iniciarla." : "");
    }));
    toolbar.classList.add("room-admin");
    toolbar.append(roomButton("Nueva configuración", () => editRoom(room)));
    settings.append(queue);
    const queueState = document.createElement("strong");
    queueState.className = room.pausada ? "paused" : "";
    queueState.textContent = room.pausada ? "Cola pausada" : room.recuentos.calculando ? "Cola en curso" : "";
    if (queueState.textContent) queue.append(queueState);
    queue.append(
      roomButton(room.pausada ? "Reanudar cola" : "Pausar cola", () => oper(room.pausada ? "reanudar" : "pausar")));
    if (room.recuentos.pendiente) queue.append(roomButton("Cancelar pendientes", () => {
      if (window.confirm("¿Cancelar los procedimientos pendientes de esta sala?")) return oper("cancelar-pendientes");
    }));
    const hasCases = Object.values(room.recuentos).some(Boolean);
    if (hasCases) toolbar.append(roomButton("Archivar sala", async () => {
      if (!window.confirm("¿Archivar la sala y conservar su historial? Podrás reactivarla o eliminarla después.")) return;
      await jsonRequest(roomPath(room.id), "DELETE", {});
      location.hash = "#/salas";
    }));
    toolbar.append(deleteButton);
  }
  const current = room.versiones.find(version => version.desde <= roomToday()) || room.versiones[room.versiones.length - 1];
  const config = document.createElement("p");
  config.textContent = (room.archivada ? "Sala archivada. " : "") +
    (current ? "Perfil activo: " + (current.perfil_nombre || "Nombre no disponible") + " · desde el " + roomDate(current.desde) : "Sin configuración vigente hoy.");
  const versions = document.createElement("details");
  const versionTitle = document.createElement("summary");
  versionTitle.textContent = "Versiones de la configuración";
  versions.append(versionTitle, roomTable(["Desde", "Perfil", "Número de serie", "Estación DICOM"], room.versiones.map(v =>
    [roomDate(v.desde), v.perfil_nombre || "—", v.serie || "—", v.estacion || "—"])));
  identity.append(config);
  if (room.aviso_perfil && !room.archivada) {
    // Aviso al volver a la sala tras guardar su perfil; se cierra con «OK».
    const notice = document.createElement("div");
    notice.className = "room-outdated";
    const text = document.createElement("span");
    text.textContent = "Se ha cambiado el perfil de esta sala (" + roomDate(room.aviso_perfil.slice(0, 10)) + " " +
      room.aviso_perfil.slice(11, 16) + "). Los cálculos nuevos usan la configuración modificada." +
      (room.desactualizados ? " " + room.desactualizados + (room.desactualizados === 1 ? " procedimiento se calculó" :
        " procedimientos se calcularon") + " con la anterior." : "");
    notice.append(text);
    if (room.desactualizados) notice.append(roomButton("Recalcularlos", async () => {
      await jsonRequest(roomPath(room.id) + "/aviso-perfil-visto", "POST", {});
      const result = await jsonRequest(roomPath(room.id) + "/recalcular-desactualizados", "POST", {});
      await loadRooms();
      byId("rooms-message").textContent = result.encolados + " procedimientos en cola para recalcular.";
    }));
    notice.append(roomButton("OK", async () => {
      await jsonRequest(roomPath(room.id) + "/aviso-perfil-visto", "POST", {});
      await loadRooms();
    }));
    identity.append(notice);
  }
  const summary = document.createElement("div");
  summary.className = "room-counts";
  const totalCount = Object.values(room.recuentos).reduce((sum, n) => sum + n, 0);
  const countTitle = document.createElement("strong");
  countTitle.textContent = totalCount + (totalCount === 1 ? " procedimiento" : " procedimientos");
  summary.append(countTitle);
  for (const [key,label] of Object.entries(roomStates)) {
    if (!room.recuentos[key]) continue;
    const count = document.createElement("span");
    count.dataset.state = key;
    count.textContent = label + " (" + room.recuentos[key] + ")";
    summary.append(count);
  }
  const filters = document.createElement("div");
  filters.className = "toolbar room-filters";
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
  if (selectedRoomId !== room.id) { selectedRoomProcedures.clear(); selectedRoomId = room.id; }
  const removeSelected = roomButton("Eliminar seleccionados", async () => {
    const ids = [...selectedRoomProcedures];
    if (!ids.length || !confirm("¿Eliminar " + ids.length + " procedimientos con sus informes importados y todos sus resultados? Esta acción no se puede deshacer. Los archivos de la carpeta de origen se conservan.")) return;
    await jsonRequest(roomPath(room.id) + "/eliminar-procedimientos", "POST", {ids});
    selectedRoomProcedures.clear();
    await loadRooms();
  });
  const selectedCount = document.createElement("span");
  const selection = document.createElement("div");
  selection.className = "room-selection";
  selection.append(selectedCount, removeSelected);
  filters.append(selection);
  function updateSelected() {
    selection.hidden = !selectedRoomProcedures.size;
    selectedCount.textContent = selectedRoomProcedures.size === 1 ? "1 seleccionado" : selectedRoomProcedures.size + " seleccionados";
    removeSelected.disabled = !selectedRoomProcedures.size;
  }
  updateSelected();

  let drag;
  const table = roomTable(["Identificador", "Seleccionar", "Fecha", "Procedimiento", "Estado", "Acciones"], room.procedimientos.map(item => {
    const actions = document.createElement("div");
    if (!room.archivada && item.estado === "importado" && item.intento === 0) {
      actions.append(roomButton("Calcular", async () => {
        await jsonRequest(roomPath(room.id) + "/" + item.id + "/calcular", "POST", {});
        await loadRooms();
        if (room.pausada) byId("rooms-message").textContent = "Procedimiento en cola. Pulsa Reanudar cola para iniciarlo.";
      }));
    }
    if (item.estado === "terminado") actions.append(roomButton("Ver resultado", () => openResult("sala:" + (item.carpeta || "sala-" + item.id))));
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
    const status = document.createElement("span");
    status.dataset.state = item.estado;
    status.textContent = roomStates[item.estado];
    progress.append(status);
    if (item.mensaje && item.estado !== "terminado") {
      const message = progress.appendChild(document.createElement("small"));
      message.textContent = item.mensaje;
    }
    const select = document.createElement("input"); select.type = "checkbox";
    select.setAttribute("aria-label", "Seleccionar " + description);
    select.disabled = ["calculando", "pendiente"].includes(item.estado);
    if (select.disabled) selectedRoomProcedures.delete(item.id);
    select.checked = selectedRoomProcedures.has(item.id);
    function setSelection(checked) {
      select.checked = checked;
      if (checked) selectedRoomProcedures.add(item.id); else selectedRoomProcedures.delete(item.id);
      updateSelected();
    }
    select.onchange = () => setSelection(select.checked);
    select.onpointerdown = event => {
      if (event.button === 0 && event.pointerType === "mouse" && !select.disabled) {
        drag = { checked: !select.checked, first: setSelection };
      }
    };
    select.onpointerenter = event => {
      if (!drag || event.buttons !== 1 || select.disabled) return;
      drag.first(drag.checked);
      setSelection(drag.checked);
    };
    // Identificador del procedimiento = nombre de su carpeta en la exportación del PACS (carpeta del caso). La configuración no se
    // repite en cada fila: todos los procedimientos de la sala comparten la de la sala.
    const identifier = document.createElement("code");
    identifier.textContent = item.carpeta || "sala-" + item.id;
    identifier.title = "Carpeta del caso";
    return [identifier, select, roomDate(item.fecha), description, progress, actions];
  }));
  table.onpointerup = table.onpointercancel = () => { drag = undefined; };
  table.onpointerleave = () => { drag = undefined; };
  table.onselectstart = event => { if (drag) event.preventDefault(); };
  updateSelected();
  const shownVersions = container.querySelector("details")?.open;
  versions.open = Boolean(shownVersions);
  table.classList.add("room-procedures");
  pager.classList.add("room-pager");
  container.replaceChildren(back, toolbar, versions, settings, summary, filters, table, pager);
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
