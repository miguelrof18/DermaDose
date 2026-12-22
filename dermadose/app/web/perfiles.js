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
    const toggle = profileInput(row, "No indicar", omitted, {checkbox: true});
    toggle.onchange = () => {
      omitted = toggle.checked;
      if (omitted) {
        original = profileGet(profileData, path); value = profileValue(original);
        profileSet(path, null, true); profileErrors.delete(path); profileChange();
      }
      else {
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
      const origin = sourceInput ? sourceInput.value.trim() : (typeof current?.source === "string" ? current.source : "");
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
    inputs.forEach((input,i) => { input.oninput = () => profileEdit(path, () => {
      write(readValue());
      if (path === "table.size_mm" && i === 1) byId("table-calibration")?.onresizeTable();
    }); });
  } else if (type === "angles") {
    renderGeometryConventions(controls, value, next => profileEdit(path, () => write(next)));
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
    if (descriptor.toggle) renderProfileToggle(controls, descriptor.toggle);
  }
  if (source && path.startsWith("beam.")) {
    const origin = profileDisclosure("Referencia de las medidas");
    controls.append(origin);
    sourceInput = profileInput(origin, "Origen: " + descriptor.label, original?.source || "");
    sourceInput.oninput = () => {
      if (profileErrors.has(path)) { write(profileValue(profileGet(profileData, path))); profileChange(); }
      else profileEdit(path, () => write(profileValue(profileGet(profileData, path))));
    };

  }
}

// Casilla a la derecha de un campo (p. ej. «Considerarla en el modelo de atenuación» junto al espesor de
// la colchoneta). Guarda true/false en su ruta; conserva la referencia si el valor la tenía.
function renderProfileToggle(controls, toggle) {
  controls.classList.add("profile-inline");
  const stored = profileValue(profileGet(profileData, toggle.path));
  const checked = stored == null ? toggle.default : stored === true || String(stored).toLowerCase() === "true";
  const box = profileInput(controls, toggle.label, checked, {checkbox: true});
  box.onchange = () => profileEdit(toggle.path, () => {
    const previous = profileGet(profileData, toggle.path);
    profileSet(toggle.path, previous && typeof previous === "object" && !Array.isArray(previous)
      ? {...previous, value: box.checked} : box.checked);
  });
}

// Factores constantes para una sala sin caracterizar: se usan si falta el dato del perfil o falla su cálculo.
function renderDefaultFactors(block, fields) {
  const readonly = profileReadOnly(profileRecord);
  const note = document.createElement("p");
  note.textContent = "Para una sala sin caracterizar, o como reserva. Cada factor se usa cuando falta el dato del perfil o no se puede calcular en algún evento. Los que dejes en blanco no se usan.";
  const flag = fields.find(field => field.type === "boolean"), factors = fields.filter(field => field.type === "default");
  const fill = button("Rellenar con valores orientativos"); fill.id = "default-factors-fill"; fill.disabled = readonly;
  const always = profileInput(block, flag.label, profileValue(profileGet(profileData, flag.path)) === true, {checkbox: true});
  always.onchange = () => profileEdit(flag.path, () => profileSet(flag.path, always.checked));
  block.insertBefore(note, always.parentElement);
  block.append(fill);
  const inputs = factors.map(descriptor => {
    const {path} = descriptor, row = document.createElement("div");
    row.className = "profile-field"; row.id = "pf-" + path.replaceAll(".", "-");
    const title = document.createElement("h4"); title.textContent = descriptor.label;
    const help = document.createElement("details"), summary = document.createElement("summary"), text = document.createElement("p");
    summary.textContent = "Ayuda"; text.textContent = descriptor.help; help.append(summary, text);
    const controls = document.createElement("div"); controls.className = "profile-controls";
    const input = profileInput(controls, descriptor.label + " por defecto", profileValue(profileGet(profileData, path)), {numeric: true, heading: true});
    input.placeholder = "Sin valor por defecto";
    const origin = document.createElement("small"), use = document.createElement("p"), error = document.createElement("p");
    origin.textContent = profileGet(profileData, path)?.source || "";
    use.className = "default-factor-use"; use.dataset.factor = path.split(".")[1];
    error.className = "profile-error"; error.setAttribute("role", "status");
    controls.append(origin); row.append(title, help, controls, use, error); block.append(row);
    profileFields.set(path, {row, error});
    input.oninput = () => {
      origin.textContent = "";
      profileEdit(path, () => {
        if (!input.value.trim()) profileSet(path, null); else profileSet(path, profileNumber(input.value));
      });
    };
    return {descriptor, input, origin};
  });
  fill.onclick = () => {
    for (const {descriptor, input, origin} of inputs) {
      if (input.value.trim()) continue;     // no pisa lo que ya está escrito
      const {value, source} = descriptor.suggested;
      input.value = String(value).replace(".", ",");
      origin.textContent = "Orientativo: " + source;
      profileErrors.delete(descriptor.path);
      profileSet(descriptor.path, {value, source: "Orientativo: " + source});
    }
    profileChange();
  };
}

function showDefaultFactorUse(usage) {
  for (const item of document.querySelectorAll(".default-factor-use")) {
    const use = usage?.[item.dataset.factor];
    item.textContent = !use ? "" : use.mode === "fallback"
      ? "Ahora manda el dato del perfil; este valor solo entra en los eventos en que falle."
      : "Se usa en todos los eventos: " + use.reason + ".";
    item.classList.toggle("active", Boolean(use && use.mode !== "fallback"));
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
  image.alt = "Tubo de rayos X bajo el tablero y detector sobre el paciente. Ejemplo de sentidos positivos. Detector: primario hacia la izquierda del paciente y secundario craneal. Mesa: lateral craneal, longitudinal hacia la izquierda del paciente y altura hacia abajo.";
  const figure = document.createElement("figure");
  const caption = document.createElement("figcaption");
  caption.textContent = "Ejemplo basado en el convenio de Bayer Radimetrics. La derecha y la izquierda son las del paciente.";
  figure.append(image, caption);
  parent.append(figure, panel);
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
      byId("table-calibration")?.onaxes();
    });
  }
  lateralAxis.onchange = () => {
    setHorizontalOptions("", "");
    saveTableDirections([0, 1]);
  };
  directionFields[0].onchange = directionFields[1].onchange = () => saveTableDirections([0, 1]);
  directionFields[2].onchange = () => saveTableDirections([2]);
}

// The ruler gives a point in tabletop coordinates. The motion matrix applies
// signs and gains to subsequent reading differences, never to this point.
function rulerField(x, y, horizontal) {
  return `<g transform="translate(${x} ${y})">
    <rect x="-43" y="-43" width="86" height="86" fill="#326b60" fill-opacity=".09" stroke="#21594f" stroke-width="3"/>
    <g transform="rotate(${horizontal ? 90 : 0})">
      <path d="M-43 0H43" stroke="#fffaf4" stroke-width="6"/>
      <path d="M-43 0H43" stroke="#ac321e" stroke-width="3"/>
      <path d="M-25 -6L-12 0L-25 6Z M25 -6L12 0L25 6Z" fill="#ac321e"/>
    </g>
  </g>`;
}

function rulerGuide(axis) {
  if (axis === 0) return `<svg viewBox="0 0 440 165" role="img" aria-label="Regla desde el borde de cabecera hacia los pies">
    <rect width="440" height="165" rx="12" fill="#faf6ee"/>
    <path d="M168 165V24Q168 12 180 12H260Q272 12 272 24V165" fill="#cdc5b9" stroke="#a49b8e" stroke-width="2"/><path d="M168 157l8 -4 9 4 9 -4 9 4M237 157l8 -4 9 4 9 -4 9 4" stroke="#a49b8e" fill="none" stroke-width="1.5"/>
    <path d="M170 82H270" stroke="#766f67" stroke-dasharray="5 5"/>
    <rect x="208" y="12" width="24" height="128" fill="#ebc88e" stroke="#865f32"/>
    <path d="M208 12V140" stroke="#614d33" stroke-width="16" stroke-dasharray="1 6" transform="translate(8 0)"/>
    ${rulerField(220,82,false)}
    <path d="M265 82H278" stroke="#964224" stroke-width="2"/>
    <g font-family="Segoe UI" font-size="16" font-weight="600" fill="#283f43">
      <path d="M208 12H232" stroke="#614d33" stroke-width="2"/>
      <rect x="209" y="15" width="22" height="16" fill="#ebc88e"/>
      <text x="220" y="28" text-anchor="middle" fill="#503c27" font-size="16" font-weight="600">0</text>
      <text x="24" y="51">Cabecera</text><text x="102" y="151">Pies</text>
      <text x="284" y="87" fill="#904222">Lee aquí</text>
    </g></svg>`;
  const horizontal = axis === 1;
  const labels = ["Cabecera", "Derecha del paciente", "Cara superior"][axis];
  const end = ["Pies", "Izquierda del paciente", "Isocentro"][axis];
  const ticks = Array.from({length: 21}, (_, i) =>
    '<path d="M' + i*10 + ' 0v' + (i%5 ? 7 : 14) + '"/>').join("");
  const drawing = horizontal
    ? '<path d="M36 163V58Q36 46 48 46H392Q404 46 404 58V163" fill="#cdc5b9" stroke="#a49b8e" stroke-width="2"/><path d="M220 130V163" stroke="#766f67" stroke-dasharray="5 5"/><path d="M36 157l9 -4 9 4 9 -4 9 4M368 157l9 -4 9 4 9 -4 9 4" stroke="#a49b8e" fill="none" stroke-width="1.5"/><g transform="translate(36 73)">'
    : '<rect x="42" y="130" width="356" height="12" rx="3" fill="#afa79c"/><path d="M56 50H380" stroke="#516c82" stroke-dasharray="5 4"/><g transform="translate(220 130) rotate(-90) scale(.5 1)">';
  const [x,y] = horizontal ? [196,83] : [230,50];
  return `<svg viewBox="0 0 440 165" role="img" aria-label="Regla desde ${labels} hacia ${end}">
    <rect width="440" height="165" rx="12" fill="#faf6ee"/>
    ${drawing}<rect width="200" height="20" fill="#ebc88e" stroke="#865f32"/>
    <g stroke="#614d33" stroke-width="1.5">${ticks}</g></g>
    ${rulerField(x,y,horizontal)}
    <path d="${horizontal ? 'M196 128V136' : 'M275 50L287 67'}" stroke="#964224" stroke-width="2" fill="none"/>
    <g fill="#283f43" font-family="Segoe UI" font-size="16" font-weight="600">
      <g transform="${horizontal ? 'translate(36 83)' : 'translate(230 130) rotate(-90)'}">
        <rect x="1" y="-10" width="18" height="20" fill="#ebc88e"/>
        <path d="M0 -10V10" stroke="#614d33" stroke-width="2"/>
        <text transform="translate(10 0) rotate(${horizontal ? 0 : 90})" text-anchor="middle" y="5.5" fill="#503c27" font-size="16" font-weight="600">0</text>
      </g>
      <text x="20" y="${horizontal?30:108}">${labels}</text>
      <text x="418" y="30" text-anchor="end">${end}</text>
      <text x="${horizontal?196:323}" y="${horizontal?149:78}" text-anchor="middle" fill="#904222">Lee aquí</text>
    </g></svg>`;
}

function renderTableCalibration(block) {
  const path = "table.reference";
  const get = key => profileValue(profileGet(profileData, "table." + key));
  const panel = profileDisclosure("Calibraci\u00f3n geom\u00e9trica de la mesa");
  panel.id = "table-calibration";
  panel.open = true;
  block.append(panel);
  const note = document.createElement("p");
  note.textContent = "Usa im\u00e1genes de calibraci\u00f3n sin paciente, con el tablero nivelado y el arco en la misma posici\u00f3n de traslaci\u00f3n. Los dibujos son orientativos.";
  const grid = document.createElement("div"); grid.className = "ruler-grid";
  const error = document.createElement("p"); error.className = "profile-error"; error.role = "alert";
  profileFields.set(path, {row:panel, error});
  const summary = document.createElement("p");
  summary.role = "status";
  const instruction = document.createElement("p");
  instruction.className = "ruler-instruction";
  instruction.textContent = "¿Qué valor anotar? Con la regla centrada, anota la marca de la regla que coincide con el centro de la imagen adquirida sin recortar (línea roja del dibujo). Escribe esa distancia desde el cero en mm, sin restar la lectura del RDSR. Si la regla está en cm, multiplica por 10.";
  const legend = document.createElement("div");
  legend.className = "ruler-legend";
  for (const text of ["Imagen adquirida", "Línea central · lee la marca donde cruza la regla"]) {
    const item = document.createElement("span");
    item.textContent = text;
    legend.append(item);
  }
  panel.append(note, instruction, legend, grid);
  const ref = get("reference");
  const point = profileValue(ref?.isocenter_on_table_mm);
  const readings = profileValue(ref?.readings_mm);
  const format = n => !Number.isFinite(n) ? "—" : n.toLocaleString("es-ES", {maximumFractionDigits: 6});
  const matrix = () => get("readings_to_motion");
  function axes() {
    const m = matrix();
    if (!Array.isArray(m) || m.length !== 3 || !m.every(r => Array.isArray(r) && r.length === 3)) return null;
    const order = [2,0,1].map(r => m?.[r]?.findIndex(v => Number.isFinite(v) && v !== 0));
    if (new Set(order).size !== 3 || order[2] !== 2 ||
        order.some((c,i) => !(c >= 0) || m[[2,0,1][i]].some((v,j) => j !== c && v !== 0))) return null;
    return order;
  }
  const names = ["Table Longitudinal Position · DCM 113751", "Table Lateral Position · DCM 113752", "Table Height Position · DCM 113753"];
  const width = get("size_mm")?.[1];
  const initial = point && [ -point[2], point[0] + width/2, -point[1] ];
  const cards = ["Cabeza a pies", "Derecha a izquierda", "Altura"].map((title,i) => {
    const card = document.createElement("div"); grid.append(card);
    const h = document.createElement("h4"); h.textContent = (i+1) + ". " + title;
    const guide = document.createElement("div"); guide.innerHTML = rulerGuide(i);
    const text = document.createElement("p");
    text.textContent = [
      "Arco a 0\u00b0/0\u00b0. Coloca el cero en el borde de cabecera y aumenta hacia los pies.",
      "Arco a 0\u00b0/0\u00b0. Coloca el cero en el borde derecho del paciente en dec\u00fabito supino y mide hacia su izquierda.",
      "Proyecci\u00f3n lateral a 90\u00b0, secundario a 0\u00b0. Mide en vertical desde la cara superior del tablero, sin colchoneta, hacia arriba. Si el isocentro queda por debajo de esa cara, escribe la distancia en negativo (p. ej., \u2212155)."
    ][i];
    card.append(h, guide, text);
    const ruler = profileInput(card, "Regla (mm) \u00b7 " + title, initial?.[i], {numeric:true});
    const label = document.createElement("small"); card.append(label);
    const image = profileInput(card, "RDSR (mm) \u00b7 " + title, readings?.[axes()?.[i]], {numeric:true});
    return {ruler, image, label, h, title};
  });
  const beam = profileInput(panel, "Longitudinal Beam Position · 99PHI-IXR-XPER 015 (mm, opcional)", ref?.beam_reference_mm, {numeric:true});
  const warning = document.createElement("p");
  warning.textContent = "La posici\u00f3n del haz se guarda para cotejo. El c\u00e1lculo presupone que permanece fija. Si el arco se traslada, esta calibraci\u00f3n por s\u00ed sola no basta.";
  const apply = button("Aplicar calibraci\u00f3n");
  const clear = button("Quitar referencia");
  const actions = document.createElement("div"); actions.className = "toolbar"; actions.append(apply,clear);
  panel.append(warning, actions, summary, error);
  const display = () => {
    const r = get("reference");
    clear.hidden = !r;
    summary.textContent = r ? "Isocentro en el tablero (x, y, z) en mm \u00b7 " +
      (Array.isArray(profileValue(r.isocenter_on_table_mm)) ? profileValue(r.isocenter_on_table_mm) : []).map(format).join(" / ") : "Sin referencia medida.";
    const b = r?.beam_reference_mm;
    if (Number.isFinite(b) && axes()?.[0] === 1 && Array.isArray(profileValue(r.isocenter_on_table_mm)) && Array.isArray(profileValue(r.readings_mm))) {
      const [x,y,z] = profileValue(r.isocenter_on_table_mm);
      const [l,t,h] = profileValue(r.readings_mm);
      summary.textContent += "\nCotejo Philips, f\u00f3rmulas estimadas en mm \u00b7 Lateral " + format(b-t-z) +
        " \u00b7 Longitudinal " + format(x+get("size_mm")[1]/2-l) + " \u00b7 Altura " + format(h-y) + ".";
    }
  };
  function pending() {
    clear.hidden = false;
    summary.textContent = "";
    profileErrors.set(path, "Aplica la calibraci\u00f3n antes de guardar o recarga el perfil para descartar los cambios.");
    profileChange();
  }
  function refreshAxes() {
    const order = axes();
    cards.forEach((card,i) => {
      const axisName = order ? ["Longitudinal", "Lateral", "Altura"][order[i]] : "";
      const direction = i === 2 || !axisName ? card.title : axisName + " · " + card.title;
      card.h.textContent = (i+1) + ". " + direction;
      card.image.parentElement.firstChild.textContent = "RDSR (mm) · " + (axisName || card.title);
      card.image.setAttribute("aria-label", "RDSR (mm) · " + (axisName || card.title));
      card.label.textContent = order ? names[order[i]] : "Comprueba los ejes de mesa en Geometr\u00eda.";
    });
    apply.disabled = !order || profileReadOnly(profileRecord);
    beam.parentElement.hidden = order?.[0] !== 1;
  }
  panel.oninput = pending;
  let previous = axes()?.[0];
  panel.onaxes = () => {
    refreshAxes();
    if (previous !== axes()?.[0]) {
      previous = axes()?.[0];
      cards.slice(0,2).forEach(c => { c.image.value = ""; });
      beam.value = "";
      if (get("reference") || profileErrors.has(path)) pending();
    }
  };
  panel.onresizeTable = () => {
    if (get("reference") && !profileErrors.has(path)) pending();
  };
  apply.onclick = () => {
    profileEdit(path, () => {
      const order = axes();
      if (!order) throw new Error("Revisa los sentidos de la mesa.");
      const [length,w] = get("size_mm");
      const [head,right,up] = cards.map(c => profileNumber(c.ruler.value));
      // La altura puede ser negativa: isocentro por debajo de la cara superior del tablero.
      if (!(length > 0 && w > 0 && head >= 0 && head <= length && right >= 0 && right <= w && Number.isFinite(up)))
        throw new Error("Comprueba las medidas de la regla y las dimensiones del tablero en mm.");
      const raw = [];
      cards.forEach((c,i) => { raw[order[i]] = profileNumber(c.image.value); });
      const next = {...get("reference"), isocenter_on_table_mm:[right-w/2,-up,-head], readings_mm:raw,
        source:"Regla en mm desde cabecera, borde derecho del paciente y superficie del tablero. Haz fijo."};
      if (order[0] === 1 && beam.value.trim()) next.beam_reference_mm = profileNumber(beam.value);
      else delete next.beam_reference_mm;
      profileSet(path,next);
      display();
      summary.textContent += "\nPulsa Guardar perfil para conservar la referencia.";
    });
    error.textContent = profileErrors.get(path) || "";
  };
  clear.onclick = () => {
    if (!confirm("\u00bfQuitar la referencia medida de este perfil?")) return;
    profileEdit(path, () => profileSet(path,null,true));
    for (const input of panel.querySelectorAll("input")) input.value = "";
    display();
  };
  panel.onstored = display;
  refreshAxes(); display();
}

const advancedProfileFields = new Set([
  "geometry.field_size_at", "beam.spectral_dataset",
  "table.transmission.t0", "table.transmission.kvp", "table.transmission.cu_mm",
  "table.readings_to_motion", "table.reference", "table.mattress.material"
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
  if (field === "table.reference") return "geometry";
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
    if (section.key === "default_factors") { renderDefaultFactors(block, section.fields); continue; }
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
        if (descriptor.path === "geometry.angle_signs") renderTableCalibration(block);
      }
    }

  }
}

function showProfileValidation(report) {
  profileValidation = report;
  byId("characterize-beam")?.remove();
  byId("characterize-help")?.remove();
  renderBeamAction(profileRecord);
  showDefaultFactorUse(report.factores_por_defecto);
  const container = byId("profile-validation"); container.replaceChildren();
  for (const {row, error} of profileFields.values()) { row.classList.remove("invalid", "assumed"); error.textContent = ""; }
  const errors = [...report.errores, ...[...profileErrors].map(([campo, mensaje]) => ({campo, mensaje}))];
  const errorBlocks = new Set();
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
  if (report.avisos.length) {
    const details = profileDisclosure(report.avisos.length + " avisos");
    for (const message of report.avisos) {
      const p = document.createElement("p"); p.textContent = message; details.append(p);
    }
    container.append(details);
  }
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
    if (!key) continue;
    const section = profileSchema.sections.find(s => s.key === key);
    item.textContent = section.label + (errorBlocks.has(key) ? " · Errores" : "");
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
    byId("table-calibration")?.onstored();
    byId("profile-title").textContent = profileData.device?.name || record.id;
    showProfileValidation(record.validacion); byId("profile-validation-state").textContent = "Perfil guardado.";
    await offerRoomRecalculation(record.salas_actualizadas || []);
  } catch (error) {
    if (epoch !== profileEpoch) return;
    byId("profile-message").textContent = error.message;
    showProfileValidation(error.data?.validacion || profileValidation || profileRecord.validacion);
  }
};
window.addEventListener("dermadose:perfiles", () => loadProfilePage());
loadProfilePage();


// Salas que usan el perfil guardado: ya tienen la versión nueva y verán un aviso al abrirlas.
async function offerRoomRecalculation(rooms) {
  if (!rooms.length) return;
  const busy = rooms.filter(r => r.ocupada).map(r => "«" + r.nombre + "»");
  const updated = rooms.filter(r => !r.ocupada).map(r => "«" + r.nombre + "»");
  let note = updated.length ? "También se ha actualizado en " + (updated.length === 1 ? "la sala " : "las salas ") + updated.join(", ") + ". " : "";
  if (busy.length) note += "En " + busy.join(", ") + " se actualizará al terminar el cálculo en curso y abrir de nuevo la aplicación.";
  byId("profile-validation-state").textContent = "Perfil guardado. " + note;
}
