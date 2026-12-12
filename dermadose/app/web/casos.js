"use strict";

const reportFields = {
  paciente: "Paciente", sexo: "Sexo", edad: "Edad (años)", peso: "Peso (kg)", talla: "Talla (cm)",
  procedimiento: "Procedimiento"
};
const calculationFields = {
  dispersion_fuera_campo: "Dispersión fuera del campo",
  visor: "Generar visor 3D",
  informe: "Generar informe PDF"
};
const tableFields = {
  espesor_carbono_mm: "Espesor equivalente de carbono (mm)",
  densidad_tablero_g_cm3: "Densidad del tablero (g/cm³)",
  espesor_colchoneta_mm: "Espesor de la colchoneta sin carga (mm)",
  densidad_colchoneta_g_cm3: "Densidad de la colchoneta sin carga (g/cm³)"
};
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

const procedures = [
  "Coronariografía diagnóstica",
  "Intervención coronaria percutánea (ICP)",
  "Coronariografía e intervención coronaria percutánea (ICP)",
  "Cateterismo cardíaco",
  "Implante valvular aórtico transcatéter (TAVI)",
  "Reparación valvular transcatéter borde a borde (TEER)",
  "Valvuloplastia con balón",
  "Cierre percutáneo de la orejuela izquierda",
  "Cierre percutáneo de comunicación intracardíaca (FOP, CIA o CIV)",
  "Cierre percutáneo de fuga paravalvular"
];

function reportForm(container, data = {}, suggestions = {}) {
  for (const [key, label] of Object.entries(reportFields)) {
    if (key === "procedimiento") {
      const current = data[key] || "";
      const choices = [["", suggestions[key] ? "RDSR: " + suggestions[key] : "Seleccione un procedimiento"],
        ...procedures.map(procedure => [procedure, procedure])];
      if (current && !procedures.includes(current)) choices.push([current, current]);
      choices.push(["__otro__", "Otro procedimiento…"]);
      const select = field(container, label, "", current, {choices});
      const custom = field(container, "Especificar procedimiento", key, current);
      custom.parentElement.hidden = true;
      select.addEventListener("change", () => {
        const other = select.value === "__otro__";
        custom.parentElement.hidden = !other;
        custom.value = other ? "" : select.value;
        if (other) custom.focus();
      });
      continue;
    }
    const choices = key === "sexo"
      ? [["", suggestions.sexo ? "RDSR: " + suggestions.sexo : "Sin indicar"], ["H", "H"], ["M", "M"]]
      : null;
    field(container, label, key, data[key], {
      choices, type: ["edad", "peso", "talla"].includes(key) ? "number" : "text",
      placeholder: suggestions[key]
    });
  }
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

function group(parent, title, fold = false) {
  const block = document.createElement(fold ? "details" : "section");
  const heading = document.createElement(fold ? "summary" : "h3");
  const values = document.createElement("div");
  heading.textContent = title;
  values.className = "case-form-grid";
  block.append(heading, values);
  parent.append(block);
  return values;
}

function filePayload(file) {
  if (!file) return Promise.reject(new Error("Seleccione el RDSR."));
  if (file.size > 23 * 1024 * 1024) return Promise.reject(new Error("El RDSR supera el límite de 23 MiB."));
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(new Error("No se pudo leer el fichero."));
    reader.readAsDataURL(file);
  });
}

async function newCase() {
  const body = modal("Nuevo caso");
  const form = document.createElement("form");
  body.append(form);
  const inputs = group(form, "Identificación y ficheros");
  const name = field(inputs, "Nombre del caso", "nombre", "", {required: true});
  const file = field(inputs, "RDSR DICOM", "rdsr", "", {type: "file", required: true});
  file.accept = ".dcm,application/dicom";
  const profiles = await request("/api/casos/perfiles?detalles=1");
  const profile = field(inputs, "Perfil de equipo", "perfil", "", {
    required: true, choices: [["", "Seleccione un perfil"], ...profiles.map(item => [item.id, item.nombre])]
  });
  const preview = document.createElement("p");
  const surface = document.createElement("p");
  surface.textContent = "Superficie · Maniquí ICRP automático";
  form.append(preview, surface);
  let summary = null;
  let revision = 0;
  function showPreview() {
    if (!summary) return;
    const label = summary.fabricante + " " + summary.modelo;
    const quantities = [
      summary.kerma_gy == null ? "" : `Ka,r · ${(summary.kerma_gy * 1000).toLocaleString("es")} mGy`,
      summary.pka_gy_m2 == null ? "" : `PKA · ${(summary.pka_gy_m2 * 10000).toLocaleString("es")} Gy·cm²`
    ].filter(Boolean);
    const mismatch = profile.value.startsWith("azurion") &&
      ((summary.fabricante && !/philips/i.test(summary.fabricante)) ||
       (summary.modelo && !/azurion/i.test(summary.modelo)));
    preview.textContent = [summary.fecha, label.trim(), `${summary.eventos} eventos`, ...quantities,
      summary.tiene_identificador ? "Con identificador de paciente" : "Sin identificador de paciente",
      mismatch ? "El equipo del RDSR difiere del perfil Azurion seleccionado." : ""].filter(Boolean).join(" · ");
  }
  file.onchange = async () => {
    const ticket = ++revision;
    summary = null;
    preview.textContent = "";
    try {
      const result = await jsonRequest("/api/casos/resumir-rdsr", "POST", {rdsr: await filePayload(file.files[0])});
      if (ticket !== revision) return;
      summary = result;
      if (!name.value) name.value = [summary.fecha, summary.procedimiento].filter(Boolean).join("_");
      showPreview();
    } catch (error) {
      if (ticket === revision) preview.textContent = error.message;
    }
  };
  profile.onchange = showPreview;
  const report = group(form, "Datos del informe", true);
  reportForm(report);
  const submit = button("Crear caso", "submit");
  submit.className = "primary";
  form.append(submit);
  form.onsubmit = action(submit, async () => {
    const created = await jsonRequest("/api/casos", "POST", {nombre: name.value, perfil: profile.value,
      rdsr: await filePayload(file.files[0]), datos_informe: formValues(report)});
    await refreshCases();
    await openCase(created.id);
  });
}

function caseTabs(container) {
  const selectors = document.createElement("div");
  selectors.setAttribute("role", "tablist");
  selectors.setAttribute("aria-label", "Secciones de la ficha");
  selectors.className = "case-tabs";
  container.append(selectors);
  const tabs = ["Ficha", "Mesa", "Factores dosimétricos"].map((title, index) => {
    const control = button(title);
    control.id = "case-tab-" + index;
    control.setAttribute("role", "tab");
    control.setAttribute("aria-controls", "case-panel-" + index);
    const panel = document.createElement("section");
    panel.id = "case-panel-" + index;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", control.id);
    selectors.append(control);
    container.append(panel);
    return {control, panel};
  });
  function focusTab(index) {
    for (const [position, {control, panel}] of tabs.entries()) {
      control.setAttribute("aria-selected", String(index === position));
      control.tabIndex = index === position ? 0 : -1;
      panel.hidden = index !== position;
    }
  }
  for (const [index, {control}] of tabs.entries()) {
    control.onclick = () => focusTab(index);
    control.onkeydown = event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
        : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      focusTab(next);
      tabs[next].control.focus();
    };
  }
  focusTab(0);
  return tabs.map(tab => tab.panel);
}

function showFactors(container, factors) {
  const content = group(container, "Factores dosimétricos");
  const cf = document.createElement("p");
  const model = document.createElement("p");
  const format = value => typeof value === "number" ? value.toLocaleString("es", {maximumFractionDigits: 6}) : "—";
  const declared = factors?.cf ?? factors?.cf_interno?.value;
  cf.textContent = "CF (factor de calibración del kerma) · " + (Array.isArray(declared)
    ? declared.map(row => format(row.kvp) + " kV: " + format(row.cf)).join(" · ") : format(declared));
  if (factors?.cf_fuente) cf.title = factors.cf_fuente;
  else if (declared != null && !factors?.cf_interno) cf.textContent += " · sin origen indicado en el perfil";
  const modelLabels = {
    spectral: "Espectro del tubo con factores de Benmakhlouf",
    benmakhlouf_2011: "Benmakhlouf et al. (2011), tabla 3",
    tabulated_water: "Factores de agua tabulados (perfil interno)"
  };
  model.textContent = "Retrodispersión y conversión a dosis en agua · " +
    (modelLabels[factors?.efectivo] || "Pendiente de un perfil válido");
  content.append(cf, model);
}

function tableForm(container, mesa) {
  if (!mesa) {
    const message = document.createElement("p");
    message.textContent = "Elige un único perfil de equipo en formato actual para editar la mesa.";
    container.append(message);
    return null;
  }
  const fields = group(container, "Tablero y colchoneta");
  for (const [key, label] of Object.entries(tableFields)) field(fields, label, key, mesa[key], {type: "number"});
  const model = field(fields, "Modelo de transmisión", "modelo", mesa.modelo, {
    choices: [["chr", "Modelo de atenuación exponencial"], ["delorenzo", "Ajuste experimental de DeLorenzo"]]
  });
  const note = document.createElement("p");
  function describeModel() {
    note.textContent = model.value === "delorenzo"
      ? "El ajuste experimental usa la calidad del haz, el área y el ángulo. Los espesores y densidades de la ficha quedan reservados para el modelo exponencial. El espesor de la colchoneta sí interviene en la colocación."
      : "La transmisión se calcula con la capa hemirreductora y las propiedades del tablero y la colchoneta. Usa el espesor de la colchoneta sin carga.";
    if (model.value === "chr" && mesa.t0 != null && !fields.querySelector('[name="espesor_carbono_mm"]').value) {
      note.textContent = "El perfil usa una transmisión T₀ de " + mesa.t0 +
        " que ya incluye la colchoneta. Introducir un espesor de carbono da prioridad al modelo por espesores.";
    }
  }
  model.onchange = describeModel;
  fields.querySelector('[name="espesor_carbono_mm"]').oninput = describeModel;
  describeModel();
  fields.append(note);
  return fields;
}

async function openCase(id) {
  const url = "/api/casos/" + encodeURIComponent(id);
  const container = modal(id);
  const [detail, profiles] = await Promise.all([request(url), request("/api/casos/perfiles?detalles=1")]);
  const [body, table, factors] = caseTabs(container);
  const mesa = tableForm(table, detail.mesa);
  const files = group(body, "Ficheros y superficie");
  const info = document.createElement("p");
  info.textContent = [detail.rdsr.join(", ") || "RDSR pendiente", detail.perfiles.join(", ") || "Perfil pendiente",
    detail.maniqui.nombre || "Maniquí ICRP automático", ...detail.maniqui.avisos].join(" · ");
  if (detail.maniqui.criterios) info.title = detail.maniqui.criterios.join(" · ");
  files.append(info);
  const replacement = field(files, "Sustituir RDSR", "rdsr", "", {type: "file"});
  replacement.accept = ".dcm,application/dicom";
  const replaceRdsr = button("Guardar RDSR");
  files.append(replaceRdsr);
  replaceRdsr.onclick = action(replaceRdsr, async () => {
    await jsonRequest(url + "/ficheros", "POST", {rdsr: await filePayload(replacement.files[0])});
    await refreshCases();
    await openCase(id);
  });
  const profile = field(files, "Perfil asignado", "perfil", detail.perfil_asignado || "", {
    choices: [["", "Seleccione un perfil"], ...profiles.map(item => [item.id, item.nombre])]
  });
  const replaceProfile = button("Guardar perfil");
  files.append(replaceProfile);
  replaceProfile.onclick = action(replaceProfile, async () => {
    if (!window.confirm("Se asignará este perfil al caso. Si ya hay resultados, vuelve a calcular para aplicar el cambio. ¿Continuar?")) return;
    await jsonRequest(url + "/ficheros", "POST", {perfil: profile.value});
    await refreshCases();
    await openCase(id);
  });
  const report = group(body, "Datos del informe", true);
  reportForm(report, detail.datos_informe, {procedimiento: detail.procedimiento, ...detail.sugerencias});
  const options = group(body, "Opciones de cálculo", true);
  for (const [key, label] of Object.entries(calculationFields)) {
    field(options, label, key, detail.opciones[key] ?? (key === "visor" || key === "informe"), {type: "checkbox"});
  }
  options.parentElement.open = true;
  showFactors(factors, detail.factores);
  const commands = document.createElement("div");
  commands.className = "actions";
  container.append(commands);
  if (detail.tiene_informe) commands.append(reportLink(id));
  else if (detail.estado === "calculado") {
    const generate = button("Generar informe");
    commands.append(generate);
    generate.onclick = action(generate, async () => {
      await save();
      const {trabajo} = await request("/api/resultados/" + encodeURIComponent(id) + "/informe",
        {method: "POST", headers: {"X-DermaDose": "1"}});
      byId("case-dialog").close();
      watchJob(trabajo);
    });
  }
  const save = async () => {
    if (mesa) await jsonRequest(url + "/mesa", "PUT", formValues(mesa));
    await jsonRequest(url + "/opciones", "PUT", formValues(options));
    await jsonRequest(url + "/datos", "PUT", formValues(report));
  };
  const saveButton = button("Guardar");
  commands.append(saveButton);
  saveButton.onclick = action(saveButton, async () => { await save(); await openCase(id); });
  for (const [key, label] of [["comprobar", "Comprobar entradas"], ["calcular", "Calcular"]]) {
    const launch = button(label);
    commands.append(launch);
    launch.onclick = action(launch, async () => {
      await save();
      const {trabajo} = await request(url + "/" + key, {method: "POST", headers: {"X-DermaDose": "1"}});
      byId("case-dialog").close();
      watchJob(trabajo);
    });
  }
}

byId("new-case").onclick = () => newCase().catch(error => { byId("case-dialog-error").textContent = error.message; });
