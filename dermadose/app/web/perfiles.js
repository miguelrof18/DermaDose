"use strict";

let profileData = null, profileRecord = null, profileSchema = null, profileBaseline = "";
let profileDirty = false, profileEpoch = 0, profileTimer, profileRoute = "", profileFolder = null;
let profileValidation = null;
const profileErrors = new Map(), profileFields = new Map();
const cloneProfile = value => structuredClone(value);
const profileGet = (object, path) => path.split(".").reduce((value, key) => value?.[key], object);
const profileValue = value => value && typeof value === "object" && "value" in value ? value.value : value;

function profileSet(path, value, remove = false) {
  const keys = path.split(".");
  const key = keys.pop();
  let object = profileData;
  for (const part of keys) object = object[part] ??= {};
  if (remove) delete object[key]; else object[key] = value;
}

function profileNumber(value) {
  const text = String(value).trim().replace(",", ".");
  const number = Number(text);
  if (!text || !Number.isFinite(number)) throw new Error("Introduce un número, con coma o punto decimal.");
  return number;
}

function profileChange() {
  profileDirty = profileErrors.size > 0 || JSON.stringify(profileData) !== profileBaseline;
  profileValidation = null;
  if (byId("characterize-beam")) byId("characterize-beam").disabled = true;
  byId("profile-save").disabled = true;
  byId("profile-validation-state").textContent = "Pendiente de validar…";
  clearTimeout(profileTimer);
  const epoch = ++profileEpoch;
  profileTimer = setTimeout(() => validateProfile(epoch), 400);
}

function profileEdit(path, read) {
  try {
    read();
    profileErrors.delete(path);
  } catch (error) { profileErrors.set(path, error.message); }
  profileChange();
}

window.profileCanLeave = next => {
  if (!profileDirty || next === profileRoute) return true;
  if (!window.confirm("Hay cambios en el perfil sin guardar. ¿Quieres salir y descartarlos?")) return false;
  profileDirty = false;
  profileRoute = "";
  clearTimeout(profileTimer);
  profileEpoch++;
  return true;
};
window.addEventListener("beforeunload", event => {
  if (profileDirty) { event.preventDefault(); event.returnValue = ""; }
});

function distributedProfile(record) {
  return record?.id.startsWith("distribuido/");
}

function profileReadOnly(record) {
  return Boolean(record?.solo_lectura && !distributedProfile(record));
}

function profileInput(parent, label, value, options = {}) {
  const wrap = document.createElement("label");
  if (!options.heading) wrap.textContent = label;
  const input = document.createElement(options.choices ? "select" : options.multiline ? "textarea" : "input");
  input.setAttribute("aria-label", label);
  if (options.choices) for (const [key, title] of Object.entries(options.choices)) input.add(new Option(title, key));
  else if (!options.multiline) input.type = options.checkbox ? "checkbox" : "text";
  if (options.numeric) input.inputMode = "decimal";
  if (options.checkbox) input.checked = Boolean(value);
  else input.value = options.numeric && typeof value === "number" ? String(value).replace(".", ",") : value ?? "";
  input.disabled = Boolean((profileReadOnly(profileRecord) && !options.dialog) || options.readonly);
  wrap.append(input); parent.append(wrap);
  return input;
}

function profileGrid(parent, values, labels) {
  const grid = document.createElement("div"); grid.className = "profile-grid";
  parent.append(grid);
  return labels.map((label, index) => profileInput(grid, label, values?.[index], {numeric: true}));
}

function profileRows(parent, initial, columns, changed, shared = null) {
  let rows = Array.isArray(initial) ? cloneProfile(initial) : [];
  const host = document.createElement("div"); host.className = "results-scroll";
  const add = button("Añadir fila"); add.disabled = profileReadOnly(profileRecord);
  parent.append(host, add);
  if (shared) {
    shared.error = document.createElement("p");
    shared.error.className = "profile-error";
    shared.error.setAttribute("role", "status");
    host.id = "pf-" + shared.path.replaceAll(".", "-");
    parent.append(shared.error);
    profileFields.set(shared.path, {row: host, error: shared.error});
  }
  const emit = () => changed(() => rows.map(row => ({...row, ...Object.fromEntries(
    Object.keys(columns).map(key => [key, profileNumber(row[key])]))})));
  function render() {
    host.replaceChildren();
    const table = document.createElement("table"), head = table.createTHead().insertRow();
    const headings = shared ? [...Object.values(columns), shared.label, "Acción"] : [...Object.values(columns), "Acción"];
    if (shared) table.createCaption().textContent = "El aluminio añadido con el filtro de cobre es común a todas las filas.";
    for (const title of headings) {
      const th = document.createElement("th"); th.scope = "col"; th.textContent = title; head.append(th);
    }
    const body = table.createTBody(), controls = [], sharedInputs = [];
    function addSharedInput(cell, label) {
      const input = profileInput(cell, label, shared.draft, {numeric: true});
      sharedInputs.push(input);
      input.oninput = () => {
        shared.draft = input.value;
        for (const other of sharedInputs) if (other !== input) other.value = shared.draft;
        profileEdit(shared.path, () => {
          const value = profileNumber(shared.draft);
          const previous = profileGet(profileData, shared.path);
          profileSet(shared.path, previous && typeof previous === "object" ? {...previous, value} : value);
        });
      };
    }
    rows.forEach((row, index) => {
      const tr = body.insertRow(), inputs = {};
      for (const [key, title] of Object.entries(columns)) {
        const input = profileInput(tr.insertCell(), title + ", fila " + (index + 1), row[key], {numeric: true});
        inputs[key] = input;
        input.oninput = () => flush();
      }
      controls.push(inputs);
      if (shared) addSharedInput(tr.insertCell(), shared.label + ", fila " + (index + 1));
      const remove = button("Quitar fila " + (index + 1)); remove.disabled = profileReadOnly(profileRecord);
      remove.onclick = () => { rows.splice(index, 1); render(); emit(); };
      tr.insertCell().append(remove);
    });
    function flush() {
      // Conservar columnas ajenas al formulario y recoger también los borradores incompletos.
      rows = controls.map((inputs, index) => ({...rows[index], ...Object.fromEntries(
        Object.entries(inputs).map(([key, input]) => [key, input.value]))}));
      emit();
    }
    if (shared && !rows.length) {
      const empty = table.createTFoot().insertRow();
      const hint = empty.insertCell();
      hint.colSpan = Object.keys(columns).length;
      hint.textContent = "Añade una fila para registrar una medición de CHR.";
      addSharedInput(empty.insertCell(), shared.label);
      empty.insertCell();
    }
    add.onclick = () => { rows.push({}); render(); emit(); };
    host.append(table);
  }
  render();
}

function renderProfileField(parent, descriptor) {
  const {path, type, optional, source} = descriptor;
  const row = document.createElement("div"); row.className = "profile-field";
  row.id = "pf-" + path.replaceAll(".", "-");
  const title = document.createElement("h4");
  title.textContent = descriptor.label + (descriptor.unit ? " (" + descriptor.unit + ")" : "");
  const error = document.createElement("p"); error.className = "profile-error"; error.setAttribute("role", "status");
  row.append(title);
  if (descriptor.help && !path.startsWith("device.")) {
    const help = document.createElement("details"), label = document.createElement("summary"), text = document.createElement("p");
    label.textContent = "Ayuda"; text.textContent = descriptor.help; help.append(label, text); row.append(help);
  }
  let original = profileGet(profileData, path), value = profileValue(original);
  const controls = document.createElement("div"); controls.className = "profile-controls";
  let omitted = value == null;
  if (optional && !descriptor.readonly && !["kernel", "rows"].includes(type)) {
    const toggle = profileInput(row, type === "reference" ? "Referencia medida" : "No indicar", type === "reference" ? !omitted : omitted, {checkbox: true});
    toggle.onchange = () => {
      omitted = type === "reference" ? !toggle.checked : toggle.checked;
      if (omitted) {
        original = profileGet(profileData, path); value = profileValue(original);
        profileSet(path, null, true); profileErrors.delete(path); profileChange();
      }
      else if (type === "reference") {
        profileSet(path, {isocenter_on_table_mm: [0, 0, 0], readings_mm: [0, 0, 0], source: ""});
        buildProfileForm(); profileChange(); return;
      } else {
        profileSet(path, original ?? "");
        if (value == null) profileErrors.set(path, "Completa el valor del campo.");
        else profileErrors.delete(path);
        profileChange();
      }
      controls.hidden = omitted;
    };
  }
  controls.hidden = optional && omitted && !["kernel", "rows"].includes(type);
  row.append(controls, error); parent.append(row);
  profileFields.set(path, {row, error});
  let sourceInput;
  function write(next) {
    if (source) {
      const current = profileGet(profileData, path);
      const origin = sourceInput?.value.trim() || "";
      const extra = current && typeof current === "object" && !Array.isArray(current) && "value" in current ? {...current} : {};
      delete extra.value; delete extra.source;
      next = origin || Object.keys(extra).length ? {...extra, value: next, ...(origin ? {source: origin} : {})} : next;
    }
    profileSet(path, next);
  }
  let readValue;
  if (type === "matrix") {
    const table = document.createElement("table"); table.className = "profile-matrix";
    const head = table.createTHead().insertRow();
    for (const label of ["Eje del tablero", ...descriptor.labels]) { const th = document.createElement("th"); th.textContent = label; head.append(th); }
    const body = table.createTBody();
    const inputs = ["x", "y", "z"].map((axis, i) => {
      const tr = body.insertRow(); tr.insertCell().textContent = axis;
      return descriptor.labels.map((label, j) => profileInput(tr.insertCell(), axis + ", " + label, value?.[i]?.[j], {numeric: true}));
    });
    controls.append(table);
    readValue = () => inputs.map(list => list.map(input => profileNumber(input.value)));
    inputs.flat().forEach(input => { input.oninput = () => profileEdit(path, () => write(readValue())); });
  } else if (type === "vector") {
    const inputs = profileGrid(controls, value, descriptor.labels.map(text => text + " (mm)"));
    readValue = () => inputs.map(input => profileNumber(input.value));
    inputs.forEach(input => { input.oninput = () => profileEdit(path, () => write(readValue())); });
  } else if (type === "angles") {
    renderGeometryConventions(controls, value, next => profileEdit(path, () => write(next)));
  } else if (type === "reference") {
    const a = profileGrid(controls, profileValue(value?.isocenter_on_table_mm), ["Isocentro x (mm)", "Isocentro y (mm)", "Isocentro z (mm)"]);
    const b = profileGrid(controls, profileValue(value?.readings_mm), ["Lectura longitudinal (mm)", "Lectura lateral (mm)", "Altura (mm)"]);
    const origin = profileInput(controls, "Origen de la referencia medida", value?.source);
    const flush = () => profileEdit(path, () => {
      const next = {...(profileGet(profileData, path) || {}), isocenter_on_table_mm: a.map(i => profileNumber(i.value)),
        readings_mm: b.map(i => profileNumber(i.value))};
      if (origin.value.trim()) next.source = origin.value.trim(); else delete next.source;
      write(next);
    });
    [...a, ...b, origin].forEach(input => { input.oninput = flush; });
  } else if (type === "rows") {
    const shared = path === "beam.hvl_measured" ? {
      path: "beam.al_with_cu_filter_mm", label: "Aluminio añadido (mm Al)",
      draft: profileValue(profileGet(profileData, "beam.al_with_cu_filter_mm"))
    } : null;
    profileRows(controls, value, descriptor.columns, read => profileEdit(path, () => {
      write(read().sort((a, b) => a.cu_mm - b.cu_mm || a.kvp - b.kvp));
    }), shared);
  } else if (type === "calibration") {
    if (Array.isArray(value)) {
      profileRows(controls, value, descriptor.columns,
        read => profileEdit(path, () => write(read().sort((a, b) => a.kvp - b.kvp))));
    } else {
      const input = profileInput(controls, descriptor.label, value, {numeric: true, heading: true});
      input.oninput = () => profileEdit(path, () => write(profileNumber(input.value)));
    }
  } else if (type === "kernel") {
    const kernel = value && typeof value === "object" ? value : null;
    const enabled = profileInput(controls, "Activar núcleo de convolución",
      kernel ? kernel.enabled !== false : value === true, {checkbox: true});
    enabled.onchange = () => profileEdit(path, () => {
      write(kernel ? {...kernel, enabled: enabled.checked} : enabled.checked);
    });
  } else {
    const input = profileInput(controls, title.textContent, value,
      {heading: true, numeric: type === "number", choices: descriptor.choices, readonly: descriptor.readonly});
    readValue = () => type === "number" ? profileNumber(input.value) : input.value;
    const flush = () => profileEdit(path, () => write(readValue()));
    if (type === "select") input.onchange = flush; else input.oninput = flush;
  }
  if (source) {
    const origin = profileDisclosure("Origen del dato");
    controls.append(origin);
    sourceInput = profileInput(origin, "Origen: " + descriptor.label, original?.source || "");
    sourceInput.oninput = () => {
      if (profileErrors.has(path)) { write(profileValue(profileGet(profileData, path))); profileChange(); }
      else profileEdit(path, () => write(profileValue(profileGet(profileData, path))));
    };
    const note = document.createElement("small"); note.textContent = "Si no indicas el origen, se considera supuesto."; origin.append(note);
  }
}

function renderBeamAction(record) {
  const characterize = button("Caracterizar el haz");
  characterize.id = "characterize-beam";
  characterize.disabled = profileDirty || !record.spekpy || record.validacion.errores.length > 0 || !profileValue(record.datos.beam?.anode_angle_deg) || (record.datos.beam?.hvl_measured?.length || 0) < 3;
  characterize.title = !record.spekpy ? "Instala SpekPy: pip install spekpy==2.5.4" : "Requiere ángulo del ánodo, tres CHR y un perfil válido guardado";
  const help = document.createElement("p"); help.id = "characterize-help"; help.textContent = characterize.title;
  characterize.onclick = async () => {
    if (profileDirty) { byId("profile-message").textContent = "Guarda los cambios antes de caracterizar."; return; }
    const name = window.prompt("Nombre del nuevo perfil caracterizado"); if (!name) return;
    try {
      const {trabajo} = await jsonRequest("/api/perfiles/" + encodeURIComponent(record.id) + "/caracterizar", "POST", {nombre_salida: name});
      watchJob(trabajo);
    } catch (error) { byId("profile-message").textContent = error.message; }
  };
  byId("profile-block-beam").append(characterize, help);
}

const travelAxes = {
  transverse: {left: "Izquierda", right: "Derecha"},
  longitudinal: {cranial: "Craneal", caudal: "Caudal"},
  vertical: {up: "Arriba", down: "Abajo"}
};
const travelVectors = {
  left: [1, 0, 0], right: [-1, 0, 0], cranial: [0, 0, 1], caudal: [0, 0, -1],
  up: [0, -1, 0], down: [0, 1, 0]
};

function renderGeometryConventions(parent, signs, updateSigns) {
  const panel = document.createElement("div");
  panel.className = "geometry-conventions";
  const image = document.createElement("img");
  image.src = "/geometria-referencia.png";
  image.alt = "Esquema de referencia de los ángulos del arco y los desplazamientos de mesa";
  const figure = document.createElement("figure");
  const caption = document.createElement("figcaption");
  caption.textContent = "Esquema de referencia. Los sentidos efectivos son los seleccionados debajo.";
  figure.append(image, caption);
  parent.append(figure, panel);
  profileInput(panel, "El ángulo primario representa", "transverse",
    {choices: {transverse: "Derecha / izquierda"}, readonly: true});
  const primary = profileInput(panel, "Un ángulo primario positivo mueve el detector hacia", signs?.[0] ?? 1,
    {choices: {"1": "Izquierda", "-1": "Derecha"}});
  const secondary = profileInput(panel, "Un ángulo secundario positivo mueve el detector hacia", signs?.[1] ?? 1,
    {choices: {"1": "Craneal", "-1": "Caudal"}});
  primary.onchange = secondary.onchange = () => updateSigns([Number(primary.value), Number(secondary.value)]);

  const matrixPath = "table.readings_to_motion";
  const current = profileValue(profileGet(profileData, matrixPath));
  const readDirection = column => {
    const vector = current?.map(row => row?.[column]);
    if (!vector || vector.some(value => typeof value !== "number")) return "";
    const gain = Math.hypot(...vector);
    return Object.keys(travelVectors).find(key => travelVectors[key].every((component, row) =>
      gain > 0 && Math.abs(vector[row] / gain - component) < 1e-8)) || "";
  };
  const initial = [0, 1, 2].map(readDirection);
  const lateralAxis = profileInput(panel, "El recorrido lateral representa",
    initial[1] in travelAxes.transverse ? "transverse" : "longitudinal", {
      choices: {longitudinal: "Craneal / caudal", transverse: "Derecha / izquierda"}
    });
  const directionFields = [
    profileInput(panel, "Recorrido lateral positivo de la mesa", "", {choices: {"": "Selecciona un sentido"}}),
    profileInput(panel, "Recorrido longitudinal positivo de la mesa", "", {choices: {"": "Selecciona un sentido"}}),
    profileInput(panel, "Recorrido vertical positivo de la mesa", initial[2], {
      choices: {"": "Sin indicar", ...travelAxes.vertical}
    })
  ];
  function setHorizontalOptions(lateral, longitudinal) {
    const axis = lateralAxis.value;
    for (const [index, choices, previous] of [
      [0, travelAxes[axis], lateral],
      [1, travelAxes[axis === "transverse" ? "longitudinal" : "transverse"], longitudinal]
    ]) {
      directionFields[index].replaceChildren(new Option("Selecciona un sentido", ""));
      for (const [key, label] of Object.entries(choices)) directionFields[index].add(new Option(label, key));
      directionFields[index].value = previous in choices ? previous : "";
    }
  }
  setHorizontalOptions(initial[1], initial[0]);
  const pendingColumns = new Set();
  function saveTableDirections(columns) {
    columns.forEach(column => pendingColumns.add(column));
    const directions = [directionFields[1].value, directionFields[0].value, directionFields[2].value];
    if ([...pendingColumns].some(index => !directions[index])) {
      profileErrors.set(matrixPath, "Selecciona los sentidos de los ejes de mesa que estás cambiando.");
      profileChange();
      return;
    }
    profileEdit(matrixPath, () => {
      const original = profileGet(profileData, matrixPath);
      const matrix = cloneProfile(profileValue(original));
      for (const column of pendingColumns) {
        const gain = Math.hypot(...matrix.map(row => row[column])) || 1;
        matrix.forEach((row, index) => { row[column] = travelVectors[directions[column]][index] * gain; });
      }
      profileSet(matrixPath, {value: matrix, source: "Sentidos seleccionados en el editor de geometría"});
      pendingColumns.clear();
    });
  }
  lateralAxis.onchange = () => {
    setHorizontalOptions("", "");
    saveTableDirections([0, 1]);
  };
  directionFields[0].onchange = directionFields[1].onchange = () => saveTableDirections([0, 1]);
  directionFields[2].onchange = () => saveTableDirections([2]);
}

const advancedProfileFields = new Set([
  "geometry.field_size_at", "beam.spectral_dataset",
  "table.transmission.t0", "table.transmission.kvp", "table.transmission.cu_mm",
  "table.readings_to_motion", "table.reference", "table.mattress.material",
  "patient.phantom_anchor", "patient.head_from_head_edge_mm"
]);

function profileDisclosure(label) {
  const panel = document.createElement("details");
  panel.className = "profile-disclosure";
  const summary = document.createElement("summary");
  summary.textContent = label;
  panel.append(summary);
  return panel;
}

function revealProfileField(row) {
  for (let parent = row.parentElement; parent && parent.id !== "profile-form"; parent = parent.parentElement) {
    if (parent.tagName === "DETAILS") parent.open = true;
  }
  row.scrollIntoView({block: "center"});
}

function profileSectionFor(field) {
  if (field === "patient.shoulders_from_head_edge_mm") return "table";
  if (field === "table.transmission.model") return "beam";
  return field.startsWith("calibration.") ? "dosimetry" : field.split(".")[0];
}

function buildProfileForm() {
  const form = byId("profile-form"), index = byId("profile-index");
  form.replaceChildren(); index.replaceChildren(); profileFields.clear();
  form.onsubmit = event => event.preventDefault();
  for (const section of profileSchema.sections) {
    if (["patient", "calibration"].includes(section.key)) continue;
    const block = document.createElement("details"); block.open = true; block.id = "profile-block-" + section.key;
    const title = document.createElement("summary"); title.textContent = section.label; block.append(title);
    const link = document.createElement("button"); link.type = "button"; link.textContent = section.label;
    link.dataset.section = section.key;
    link.onclick = () => { block.open = true; block.scrollIntoView({block: "start"}); };
    index.append(link); form.append(block);
    const measurements = profileDisclosure("CHR medidas y espesor equivalente en aluminio");
    const fields = profileSchema.sections.flatMap(item => item.fields)
      .filter(field => profileSectionFor(field.path) === section.key);
    for (const descriptor of fields) {
      if (advancedProfileFields.has(descriptor.path) ||
          ["device.notes", "geometry.collimation", "geometry.source_to_isocenter_mm", "geometry.source_to_detector_mm"].includes(descriptor.path)) continue;
      if (descriptor.path === "beam.al_with_cu_filter_mm") continue;
      if (descriptor.path === "table.transmission.model") {
        renderProfileField(block, {...descriptor, label: "Modelo de transmisión de la mesa",
          choices: {chr: "Atenuación según la CHR", delorenzo: "Ajuste experimental de DeLorenzo"}});
      } else if (descriptor.path === "patient.shoulders_from_head_edge_mm") {
        renderProfileField(block, {...descriptor, label: "Distancia de los hombros al borde de la cabecera"});
      } else if (descriptor.path === "beam.hvl_measured") {
        measurements.id = "profile-chr";
        renderProfileField(measurements, descriptor);
        block.append(measurements);
      } else {
        renderProfileField(block, descriptor);
      }
    }

  }
}

function showProfileValidation(report) {
  profileValidation = report;
  byId("characterize-beam")?.remove();
  byId("characterize-help")?.remove();
  renderBeamAction(profileRecord);
  const container = byId("profile-validation"); container.replaceChildren();
  for (const {row, error} of profileFields.values()) { row.classList.remove("invalid", "assumed"); error.textContent = ""; }
  const errors = [...report.errores, ...[...profileErrors].map(([campo, mensaje]) => ({campo, mensaje}))];
  const errorBlocks = new Set(), assumedBlocks = new Set();
  for (const entry of errors) {
    const field = profileFields.get(entry.campo);
    if (field) { field.error.textContent = entry.mensaje; field.row.classList.add("invalid"); errorBlocks.add(profileSectionFor(entry.campo)); }
    const notice = field ? button(entry.mensaje) : document.createElement("p");
    notice.className = "profile-error";
    notice.textContent = entry.mensaje;
    if (field) notice.onclick = () => revealProfileField(field.row);
    container.append(notice);
  }
  if ("extends" in profileData && !profileReadOnly(profileRecord)) {
    const remove = button("Quitar herencia extends");
    remove.onclick = () => { delete profileData.extends; profileChange(); };
    container.append(remove);
  }
  for (const assumed of report.supuestos) {
    const path = assumed.split(" ")[0];
    const field = profileFields.get(path);
    if (field) { field.row.classList.add("assumed"); assumedBlocks.add(profileSectionFor(path)); }
  }
  const details = document.createElement("details"), heading = document.createElement("summary");
  heading.textContent = `${report.avisos.length} avisos y ${report.supuestos.length} datos supuestos`;
  details.append(heading);
  for (const message of report.avisos) { const p = document.createElement("p"); p.textContent = message; details.append(p); }
  for (const path of report.supuestos) {
    const item = button("Supuesto: " + (profileSchema.sections.flatMap(s => s.fields).find(f => f.path === path)?.label || path));
    item.onclick = () => { const field = profileFields.get(path.split(" ")[0]); if (field) revealProfileField(field.row); }; details.append(item);
  }
  container.append(details);
  byId("profile-chr-check")?.remove();
  if (report.chr.length) {
    const table = document.createElement("table"), header = table.createTHead().insertRow();
    for (const title of ["Tensión (kV)", "Cu (mm)", "CHR medida (mm Al)", "CHR del modelo (mm Al)", "Diferencia (%)"]) { const th = document.createElement("th"); th.textContent = title; header.append(th); }
    const body = table.createTBody();
    for (const row of report.chr) {
      const tr = body.insertRow();
      for (const value of [row.kvp, row.cu_mm, row.measured_mm_al, row.model_mm_al, row.relative_difference == null ? null : 100 * row.relative_difference]) tr.insertCell().textContent = valueText(value);
      if (Math.abs(row.relative_difference) > .05) {
        tr.classList.add("profile-error");
        tr.lastElementChild.append(" · Revisar (>5 %)");
      }
    }
    const check = profileDisclosure("Comprobación de las mediciones");
    check.id = "profile-chr-check";
    check.append(table);
    byId("profile-chr")?.append(check);
  }
  for (const item of byId("profile-index").children) {
    const key = item.dataset.section;
    const section = profileSchema.sections.find(s => s.key === key);
    item.textContent = section.label + (errorBlocks.has(key) ? " · Errores" : assumedBlocks.has(key) ? " · Supuestos" : "");
  }
  byId("profile-save").disabled = profileReadOnly(profileRecord) || errors.length > 0;
  byId("profile-validation-state").textContent = errors.length ? `${errors.length} errores: revisa los campos indicados.` : (profileReadOnly(profileRecord) ? "Perfil de solo lectura." : "Perfil válido para guardar.");
}

async function validateProfile(epoch = ++profileEpoch) {
  if (!profileData || !profileRecord) return;
  if (profileErrors.size) { showProfileValidation({errores: [], avisos: [], supuestos: [], chr: []}); return; }
  byId("profile-validation-state").textContent = "Validando…";
  try {
    const report = await jsonRequest("/api/perfiles/validar", "POST", {id: profileRecord.id, datos: profileData});
    if (epoch === profileEpoch) showProfileValidation(report);
  } catch (error) {
    if (epoch !== profileEpoch) return;
    byId("profile-validation-state").textContent = error.message;
    if (error.status === 409) profileTimer = setTimeout(() => validateProfile(epoch), 400);
  }
}

async function profileCreateDialog(from = "distribuido/plantilla_equipo.json", importing = false) {
  const body = modal(importing ? "Importar perfil" : "Crear perfil en la biblioteca");
  const form = document.createElement("form"); body.append(form);
  const name = profileInput(form, "Nombre del archivo", "", {dialog: true}); name.required = true;
  let file, removeInheritance;
  if (importing) {
    file = profileInput(form, "Perfil JSON", ""); file.type = "file"; file.accept = ".json,application/json"; file.required = true;
    removeInheritance = profileInput(form, "Quitar la herencia extends del archivo importado", false, {checkbox: true});
  }
  const submit = button(importing ? "Importar" : "Crear", "submit"); form.append(submit);
  form.onsubmit = action(submit, async () => {
    const payload = {nombre: name.value};
    if (importing) {
      if (file.files[0].size > 1024 * 1024) throw new Error("El perfil supera 1 MiB.");
      try { payload.datos = JSON.parse((await file.files[0].text()).replace(/^\uFEFF/, "")); }
      catch { throw new Error("El archivo no contiene un JSON válido."); }
      if (removeInheritance.checked) delete payload.datos.extends;
    } else payload.desde = from;
    const created = await jsonRequest("/api/perfiles", "POST", payload);
    byId("case-dialog").close(); location.hash = "#/perfiles/" + encodeURIComponent(created.id);
  });
}

async function removeProfile(record) {
  const message = record.solo_lectura
    ? "¿Retirar este perfil de la lista? Su archivo seguirá disponible para los cálculos."
    : "¿Eliminar este perfil de la biblioteca? Se guardará una copia en la papelera.";
  if (!window.confirm(message)) return false;
  const url = "/api/perfiles/" + encodeURIComponent(record.id);
  await jsonRequest(record.solo_lectura ? url + "/ocultar" : url, record.solo_lectura ? "POST" : "DELETE",
    {modificado_al_abrir: record.modificado});
  return true;
}

async function loadProfilePage(force = false) {
  if (!folder || !location.hash.startsWith("#/perfiles")) return;
  if (!force && profileRoute === location.hash && profileFolder === folder) return;
  profileRoute = location.hash; profileFolder = folder;
  clearTimeout(profileTimer); const epoch = ++profileEpoch;
  byId("profile-message").textContent = "Cargando perfiles…";
  const encoded = location.hash.slice("#/perfiles".length).replace(/^\//, "");
  // Never expose the previous folder's controls while a new profile is loading.
  byId("profiles-list").hidden = true;
  byId("profile-editor").hidden = true;
  try {
    if (!encoded) {
      profileRecord = profileData = null; profileDirty = false;
      const rows = await request("/api/perfiles");
      if (epoch !== profileEpoch) return;
      const host = byId("profile-rows"); host.replaceChildren();
      for (const row of rows) {
        const tr = host.insertRow();
        tr.dataset.profileId = row.id;
        tr.insertCell().textContent = row.nombre;
        tr.insertCell().textContent = [row.fabricante, row.modelo].filter(Boolean).join(" ") || "—";
        const actions = tr.insertCell();
        const open = button("Editar");
        open.onclick = () => { location.hash = "#/perfiles/" + encodeURIComponent(row.id); };
        const duplicate = button("Duplicar"); duplicate.title = "Crear un perfil a partir de este"; duplicate.onclick = () => profileCreateDialog(row.id);
        actions.append(open, duplicate);
        if (row.ubicacion === "biblioteca") {
          const rename = button("Renombrar"); rename.onclick = async () => {
            const record = await request("/api/perfiles/" + encodeURIComponent(row.id));
            const body = modal("Renombrar archivo del perfil"), input = profileInput(body, "Nombre del archivo", row.archivo);
            const save = button("Renombrar"); body.append(save);
            save.onclick = action(save, async () => { await jsonRequest("/api/perfiles/" + encodeURIComponent(row.id) + "/renombrar", "POST", {nombre: input.value, modificado_al_abrir: record.modificado}); byId("case-dialog").close(); await loadProfilePage(true); });
          };
          actions.append(rename);
        }
        {
          const remove = button("Eliminar"); remove.onclick = async () => {
            try {
              const record = await request("/api/perfiles/" + encodeURIComponent(row.id));
              if (await removeProfile(record)) await loadProfilePage(true);
            } catch (error) { byId("profile-message").textContent = error.message; }
          };
          actions.append(remove);
        }
      }
    } else {
      const [record, schema] = await Promise.all([request("/api/perfiles/" + encoded), profileSchema || request("/api/perfiles/esquema")]);
      if (epoch !== profileEpoch) return;
      profileRecord = record; profileSchema = schema; profileData = cloneProfile(record.datos);
      profileBaseline = JSON.stringify(profileData); profileDirty = false; profileErrors.clear();
      byId("profile-title").textContent = profileData.device?.name || record.id;
      byId("profile-mode").textContent = distributedProfile(record) ? "Puedes editar y guardar este perfil. Los casos y las versiones de sala ya configurados conservan su perfil." : (record.solo_lectura ? "Solo lectura." : "Biblioteca del servicio. Guardar no cambia las copias de los casos.");
      byId("profile-duplicate").textContent = record.solo_lectura ? "Crear copia editable" : "Crear copia";
      byId("profile-duplicate").onclick = () => profileCreateDialog(record.id);
      const save = byId("profile-save");
      save.textContent = "Guardar perfil";
      byId("profile-delete")?.remove();
      {
        const remove = button("Eliminar");
        remove.id = "profile-delete";
        save.parentElement.append(remove);
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            if (await removeProfile(profileRecord)) {
              profileDirty = false;
              location.hash = "#/perfiles";
            }
          } catch (error) {
            byId("profile-message").textContent = error.message;
          } finally {
            remove.disabled = false;
          }
        };
      }
      buildProfileForm(); showProfileValidation(record.validacion);


    }
    byId("profiles-list").hidden = Boolean(encoded);
    byId("profile-editor").hidden = !encoded;
    byId("profile-message").textContent = "";
  } catch (error) {
    if (epoch !== profileEpoch) return;
    profileRoute = "";
    byId("profile-message").textContent = error.message;
    byId("profile-rows").replaceChildren();
    byId("profiles-list").hidden = false;
  }
}

byId("profile-new").onclick = () => profileCreateDialog();
byId("profile-import").onclick = () => profileCreateDialog(null, true);
byId("profile-refresh").onclick = () => loadProfilePage(true);
byId("profile-back").onclick = () => { location.hash = "#/perfiles"; };
byId("profile-reload").onclick = () => { if (window.profileCanLeave("recargar")) loadProfilePage(true); };
byId("profile-save").onclick = async () => {
  clearTimeout(profileTimer); const epoch = ++profileEpoch;
  byId("profile-save").disabled = true;
  try {
    const url = "/api/perfiles/" + encodeURIComponent(profileRecord.id);
    const record = await jsonRequest(url, "PUT",
      {datos: profileData, modificado_al_abrir: profileRecord.modificado});
    if (epoch !== profileEpoch) return;
    const inputsChanged = JSON.stringify(profileData) !== JSON.stringify(record.datos);
    profileRecord = record;
    profileData = cloneProfile(record.datos);
    profileBaseline = JSON.stringify(profileData);
    profileDirty = false;
    if (inputsChanged) buildProfileForm();
    byId("profile-title").textContent = profileData.device?.name || record.id;
    showProfileValidation(record.validacion); byId("profile-validation-state").textContent = "Perfil guardado.";
  } catch (error) {
    if (epoch !== profileEpoch) return;
    byId("profile-message").textContent = error.message;
    showProfileValidation(error.data?.validacion || profileValidation || profileRecord.validacion);
  }
};
window.addEventListener("dermadose:perfiles", () => loadProfilePage());
loadProfilePage();
