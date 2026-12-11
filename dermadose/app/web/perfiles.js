"use strict";

let profileData = null, profileRecord = null, profileSchema = null, profileBaseline = "";
let profileDirty = false, profileEpoch = 0, profileTimer, profileRoute = "", profileFolder = null;
let profileValidation = null;
let profileThicknessBackup;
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
  clearTimeout(profileTimer);
  profileEpoch++;
  return true;
};
window.addEventListener("beforeunload", event => {
  if (profileDirty) { event.preventDefault(); event.returnValue = ""; }
});

function profileInput(parent, label, value, options = {}) {
  const wrap = document.createElement("label");
  wrap.textContent = label;
  const input = document.createElement(options.choices ? "select" : options.multiline ? "textarea" : "input");
  input.setAttribute("aria-label", label);
  if (options.choices) for (const [key, title] of Object.entries(options.choices)) input.add(new Option(title, key));
  else if (!options.multiline) input.type = options.checkbox ? "checkbox" : "text";
  if (options.numeric) input.inputMode = "decimal";
  if (options.checkbox) input.checked = Boolean(value);
  else input.value = options.numeric && typeof value === "number" ? String(value).replace(".", ",") : value ?? "";
  input.disabled = Boolean((profileRecord?.solo_lectura && !options.dialog) || options.readonly);
  wrap.append(input); parent.append(wrap);
  return input;
}

function profileGrid(parent, values, labels) {
  const grid = document.createElement("div"); grid.className = "profile-grid";
  parent.append(grid);
  return labels.map((label, index) => profileInput(grid, label, values?.[index], {numeric: true}));
}

function profileRows(parent, initial, columns, changed) {
  let rows = Array.isArray(initial) ? cloneProfile(initial) : [];
  const host = document.createElement("div"); host.className = "results-scroll";
  const add = button("Añadir fila"); add.disabled = profileRecord.solo_lectura;
  parent.append(host, add);
  const emit = () => changed(() => rows.map(row => ({...row, ...Object.fromEntries(
    Object.keys(columns).map(key => [key, profileNumber(row[key])]))})));
  function render() {
    host.replaceChildren();
    const table = document.createElement("table"), head = table.createTHead().insertRow();
    for (const title of [...Object.values(columns), "Acción"]) {
      const th = document.createElement("th"); th.scope = "col"; th.textContent = title; head.append(th);
    }
    const body = table.createTBody(), controls = [];
    rows.forEach((row, index) => {
      const tr = body.insertRow(), inputs = {};
      for (const [key, title] of Object.entries(columns)) {
        const input = profileInput(tr.insertCell(), title + ", fila " + (index + 1), row[key], {numeric: true});
        inputs[key] = input;
        input.oninput = () => flush();
      }
      controls.push(inputs);
      const remove = button("Quitar fila " + (index + 1)); remove.disabled = profileRecord.solo_lectura;
      remove.onclick = () => { rows.splice(index, 1); render(); emit(); };
      tr.insertCell().append(remove);
    });
    function flush() {
      // Conservar columnas ajenas al formulario y recoger también los borradores incompletos.
      rows = controls.map((inputs, index) => ({...rows[index], ...Object.fromEntries(
        Object.entries(inputs).map(([key, input]) => [key, input.value]))}));
      emit();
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
  if (optional && !descriptor.readonly) {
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
  controls.hidden = optional && omitted;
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
    profileRows(controls, value, descriptor.columns, read => profileEdit(path, () => {
      write(read().sort((a, b) => a.cu_mm - b.cu_mm || a.kvp - b.kvp));
    }));
  } else if (type === "calibration") {
    const mode = profileInput(controls, "Tipo de calibración", Array.isArray(value) ? "table" : "single",
      {choices: {single: "Un valor", table: "Por tensión"}});
    const inner = document.createElement("div"); controls.append(inner);
    function renderCalibration(current) {
      inner.replaceChildren();
      if (mode.value === "table") profileRows(inner, current, descriptor.columns,
        read => profileEdit(path, () => write(read().sort((a, b) => a.kvp - b.kvp))));
      else {
        const input = profileInput(inner, descriptor.label, current, {numeric: true});
        readValue = () => profileNumber(input.value);
        input.oninput = () => profileEdit(path, () => write(readValue()));
      }
    }
    renderCalibration(value);
    mode.onchange = () => {
      const next = mode.value === "table" ? [{kvp: "", cf: 1}, {kvp: "", cf: 1}] : 1;
      write(next); renderCalibration(next); profileChange();
    };
  } else if (type === "kernel") {
    const kernel = typeof value === "object" && value ? value : {};
    const enabled = profileInput(controls, "Activado", typeof value === "boolean" ? value : kernel.enabled, {checkbox: true});
    const details = document.createElement("details"), summary = document.createElement("summary");
    summary.textContent = "Opciones del núcleo"; details.append(summary); controls.append(details);
    const shape = profileInput(details, "Forma", kernel.shape || "exponential_over_r", {choices: {exponential_over_r: "Exponencial dividido por la distancia"}});
    const inputs = {};
    for (const [key, label] of [["margin_mm", "Margen (mm)"], ["grid_mm", "Paso de rejilla (mm)"], ["length_cm", "Longitud del núcleo (cm)"]]) {
      const input = profileInput(details, label, kernel[key] ?? (key === "margin_mm" ? 100 : ""), {numeric: true});
      const auto = key !== "margin_mm" ? profileInput(details, "Automático: " + label, kernel[key] == null, {checkbox: true}) : null;
      inputs[key] = {input, auto};
    }
    const flush = () => profileEdit(path, () => write({...kernel, enabled: enabled.checked, shape: shape.value,
      ...Object.fromEntries(Object.entries(inputs).map(([key, {input, auto}]) => [key, auto?.checked ? null : profileNumber(input.value)]))}));
    enabled.onchange = () => {
      if (typeof value === "boolean") profileEdit(path, () => write(enabled.checked)); else flush();
    };
    shape.onchange = flush;
    for (const {input, auto} of Object.values(inputs)) {
      input.oninput = flush;
      if (auto) auto.onchange = flush;
    }
  } else {
    const input = profileInput(controls, descriptor.label + (descriptor.unit ? " (" + descriptor.unit + ")" : ""), value,
      {numeric: type === "number", choices: descriptor.choices, readonly: descriptor.readonly});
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
      const inputs = byId("profile-form").querySelectorAll(".profile-matrix input");
      matrix.flat().forEach((value, index) => {
        if (inputs[index]) inputs[index].value = String(value).replace(".", ",");
      });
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
  "geometry.field_size_at", "geometry.collimation", "beam.spectral_dataset",
  "table.readings_to_motion", "table.reference", "table.mattress.material",
  "table.transmission.model", "patient.phantom_anchor", "patient.head_from_head_edge_mm",
  "patient.shoulders_from_head_edge_mm", "dosimetry.scatter_kernel"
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

function buildProfileForm() {
  const form = byId("profile-form"), index = byId("profile-index");
  form.replaceChildren(); index.replaceChildren(); profileFields.clear();
  form.onsubmit = event => event.preventDefault();
  for (const section of profileSchema.sections) {
    if (section.key === "patient") continue;
    const block = document.createElement("details"); block.open = true; block.id = "profile-block-" + section.key;
    const title = document.createElement("summary"); title.textContent = section.label; block.append(title);
    const link = document.createElement("button"); link.type = "button"; link.textContent = section.label;
    link.dataset.section = section.key;
    link.onclick = () => { block.open = true; block.scrollIntoView({block: "start"}); };
    index.append(link); form.append(block);
    if (section.key === "table") {
      const measured = profileValue(profileGet(profileData, "table.transmission.t0")) != null &&
        profileValue(profileGet(profileData, "table.tabletop.thickness_mm")) == null;
      const toggle = profileInput(block, "Usar transmisión medida (T₀), que ya incluye la colchoneta", measured, {checkbox: true});
      toggle.onchange = () => {
        if (profileErrors.size) {
          toggle.checked = !toggle.checked;
          byId("profile-message").textContent = "Completa los campos pendientes antes de cambiar el modo de transmisión.";
          return;
        }
        if (toggle.checked) {
          profileThicknessBackup = cloneProfile(profileGet(profileData, "table.tabletop.thickness_mm"));
          profileSet("table.tabletop.thickness_mm", null, true);
          if (profileGet(profileData, "table.transmission.t0") == null) profileSet("table.transmission.t0", "");
        } else {
          profileSet("table.transmission.t0", null, true);
          if (profileThicknessBackup != null) profileSet("table.tabletop.thickness_mm", profileThicknessBackup);
        }
        buildProfileForm(); profileChange();
      };
    }
    const advanced = profileDisclosure("Ajustes avanzados");
    const measurements = profileDisclosure("CHR medidas y espesor equivalente en aluminio");
    for (const descriptor of section.fields) {
      if (["device.notes", "geometry.source_to_isocenter_mm", "geometry.source_to_detector_mm"].includes(descriptor.path)) continue;
      if (descriptor.path === "beam.hvl_measured") {
        measurements.id = "profile-chr";
        renderProfileField(measurements, descriptor);
        block.append(measurements);
      } else {
        renderProfileField(advancedProfileFields.has(descriptor.path) ? advanced : block, descriptor);
      }
    }
    if (section.key === "device") continue;
    block.append(advanced);
    const notes = Object.entries(profileData[section.key] || {}).filter(([key]) => key.startsWith("_") && key !== "_ayuda");
    if (!notes.length) notes.push(["_nota", ""]);
    notes.forEach(([key, value], n) => {
      const input = profileInput(advanced, notes.length > 1 ? "Nota " + (n + 1) : "Nota", typeof value === "string" ? value : JSON.stringify(value, null, 2), {multiline: true});
      input.oninput = () => profileEdit(section.key + "." + key, () => profileSet(section.key + "." + key,
        typeof value === "string" ? input.value : JSON.parse(input.value)));
    });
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
    if (field) { field.error.textContent = entry.mensaje; field.row.classList.add("invalid"); errorBlocks.add(entry.campo.split(".")[0]); }
    const notice = field ? button(entry.mensaje) : document.createElement("p");
    notice.className = "profile-error";
    notice.textContent = entry.mensaje;
    if (field) notice.onclick = () => revealProfileField(field.row);
    container.append(notice);
  }
  if ("extends" in profileData && !profileRecord.solo_lectura) {
    const remove = button("Quitar herencia extends");
    remove.onclick = () => { delete profileData.extends; profileChange(); };
    container.append(remove);
  }
  for (const assumed of report.supuestos) {
    const path = assumed.split(" ")[0];
    const field = profileFields.get(path);
    if (field) { field.row.classList.add("assumed"); assumedBlocks.add(path.split(".")[0]); }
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
  byId("profile-save").disabled = profileRecord.solo_lectura || errors.length > 0;
  byId("profile-validation-state").textContent = errors.length ? `${errors.length} errores: revisa los campos indicados.` : (profileRecord.solo_lectura ? "Perfil de solo lectura." : "Perfil válido para guardar.");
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

async function profileCompareDialog(left, rows) {
  const body = modal("Comparar perfiles: " + left.archivo);
  const label = document.createElement("label"); label.textContent = "Comparar con ";
  const select = document.createElement("select"); select.setAttribute("aria-label", "Comparar con");
  for (const row of rows.filter(row => row.id !== left.id)) {
    const option = document.createElement("option"); option.value = row.id;
    option.textContent = row.archivo + " — " + (row.caso ? "Caso: " + row.caso : row.ubicacion);
    select.append(option);
  }
  label.append(select); body.append(label);
  const run = button("Mostrar diferencias"); run.disabled = !select.options.length; body.append(run);
  const output = document.createElement("div"); body.append(output);
  run.onclick = action(run, async () => {
    const rows = await request("/api/perfiles/comparar?" + new URLSearchParams({a: left.id, b: select.value}));
    output.replaceChildren();
    const message = document.createElement("p"); message.textContent = rows.length ? rows.length + " campos diferentes. Cada celda muestra valor y origen." : "Los perfiles tienen los mismos valores y orígenes."; output.append(message);
    if (!rows.length) return;
    const table = document.createElement("table"), head = table.createTHead().insertRow();
    for (const title of ["Campo", left.archivo, select.selectedOptions[0].textContent]) {
      const th = document.createElement("th"); th.textContent = title; head.append(th);
    }
    const tbody = table.createTBody();
    const format = value => {
      if (typeof value === "number") return value.toLocaleString("es-ES", {maximumSignificantDigits: 15});
      if (value === null) return "null";
      if (Array.isArray(value)) return "[" + value.map(format).join("; ") + "]";
      if (typeof value === "object") return Object.entries(value).map(([key, val]) => key + ": " + format(val)).join("; ");
      return String(value);
    };
    const describe = item => !item.presente ? "Ausente" : format(item.valor) + " · Origen: " + (item.origen || "No indicado");
    for (const row of rows) {
      const tr = tbody.insertRow();
      for (const value of [row.campo, describe(row.a), describe(row.b)]) tr.insertCell().textContent = value;
    }
    output.style.overflowX = "auto"; output.append(table);
  });
}

async function trashLibraryProfile(record) {
  if (!window.confirm("¿Eliminar este perfil de la biblioteca? Se guardará una copia en la papelera.")) return false;
  await jsonRequest("/api/perfiles/" + encodeURIComponent(record.id), "DELETE",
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
  byId("profiles-list").hidden = Boolean(encoded); byId("profile-editor").hidden = !encoded;
  try {
    if (!encoded) {
      profileRecord = profileData = null; profileDirty = false;
      const rows = await request("/api/perfiles");
      if (epoch !== profileEpoch) return;
      const host = byId("profile-rows"); host.replaceChildren();
      for (const row of rows) {
        const tr = host.insertRow();
        for (const value of [row.nombre + " (" + row.archivo + ")", row.fabricante + " " + row.modelo,
          row.ubicacion === "caso" ? "Caso: " + row.caso : row.ubicacion === "distribuido" ? "Distribuido" : "Biblioteca", row.modificado ? new Date(row.modificado).toLocaleString("es-ES") : "—", row.estado, row.supuestos ?? "—"]) tr.insertCell().textContent = value;
        const actions = tr.insertCell();
        const open = button(row.ubicacion !== "biblioteca" ? "Consultar" : "Editar");
        open.onclick = () => { location.hash = "#/perfiles/" + encodeURIComponent(row.id); };
        const duplicate = button("Duplicar"); duplicate.title = "Crear un perfil a partir de este"; duplicate.onclick = () => profileCreateDialog(row.id);
        const download = document.createElement("a"); download.textContent = "Descargar"; download.href = "/api/perfiles/" + encodeURIComponent(row.id) + "/descargar";
        const compare = button("Comparar"); compare.onclick = () => profileCompareDialog(row, rows);
        actions.append(open, duplicate, download, compare);
        if (row.ubicacion === "biblioteca") {
          const rename = button("Renombrar"); rename.onclick = async () => {
            const record = await request("/api/perfiles/" + encodeURIComponent(row.id));
            const body = modal("Renombrar archivo del perfil"), input = profileInput(body, "Nombre del archivo", row.archivo);
            const save = button("Renombrar"); body.append(save);
            save.onclick = action(save, async () => { await jsonRequest("/api/perfiles/" + encodeURIComponent(row.id) + "/renombrar", "POST", {nombre: input.value, modificado_al_abrir: record.modificado}); byId("case-dialog").close(); await loadProfilePage(true); });
          };
          const remove = button("Eliminar"); remove.onclick = async () => {
            try {
              const record = await request("/api/perfiles/" + encodeURIComponent(row.id));
              if (await trashLibraryProfile(record)) await loadProfilePage(true);
            } catch (error) { byId("profile-message").textContent = error.message; }
          };
          actions.append(rename, remove);
        }
      }
    } else {
      const [record, schema] = await Promise.all([request("/api/perfiles/" + encoded), profileSchema || request("/api/perfiles/esquema")]);
      if (epoch !== profileEpoch) return;
      profileRecord = record; profileSchema = schema; profileData = cloneProfile(record.datos);
      profileBaseline = JSON.stringify(profileData); profileDirty = false; profileErrors.clear();
      profileThicknessBackup = undefined;
      byId("profile-title").textContent = profileData.device?.name || record.id;
      byId("profile-mode").textContent = record.solo_lectura ? "Solo lectura. Pulsa «Crear copia editable» para modificar este perfil en la biblioteca." : "Biblioteca del servicio. Guardar no cambia las copias de los casos.";
      byId("profile-duplicate").textContent = record.solo_lectura ? "Crear copia editable" : "Crear copia";
      byId("profile-duplicate").onclick = () => profileCreateDialog(record.id);
      const save = byId("profile-save");
      byId("profile-delete")?.remove();
      if (!record.solo_lectura) {
        const remove = button("Eliminar");
        remove.id = "profile-delete";
        save.parentElement.append(remove);
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            if (await trashLibraryProfile(profileRecord)) {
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
      byId("profile-download").href = "/api/perfiles/" + encoded + "/descargar";
      buildProfileForm(); showProfileValidation(record.validacion);


    }
    byId("profile-message").textContent = "";
  } catch (error) { if (epoch === profileEpoch) byId("profile-message").textContent = error.message; }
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
    const record = await jsonRequest("/api/perfiles/" + encodeURIComponent(profileRecord.id), "PUT",
      {datos: profileData, modificado_al_abrir: profileRecord.modificado});
    if (epoch !== profileEpoch) return;
    profileRecord = record; profileBaseline = JSON.stringify(profileData); profileDirty = false;
    showProfileValidation(record.validacion); byId("profile-validation-state").textContent = "Perfil guardado.";
  } catch (error) {
    if (epoch !== profileEpoch) return;
    byId("profile-message").textContent = error.message;
    if (error.data?.validacion) showProfileValidation(error.data.validacion);
  }
};
window.addEventListener("dermadose:perfiles", () => loadProfilePage());
loadProfilePage();
