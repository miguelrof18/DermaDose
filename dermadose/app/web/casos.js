"use strict";

const reportFields = {
  paciente: "Paciente", sexo: "Sexo", edad: "Edad (años)", peso: "Peso (kg)", talla: "Talla (cm)",
  procedimiento: "Procedimiento", region: "Región", medico: "Médico",
  sala: "Sala", centro: "Centro"
};
const calculationFields = {
  espesor_colchoneta_mm: "Colchoneta bajo carga (mm)", distancia_hombros_mm: "Cabecera a hombros (mm)",
  distancia_cabeza_mm: "Cabeza al borde (mm)", desplazamiento_lateral_mm: "Desplazamiento lateral (mm)",
  desplazamiento_longitudinal_mm: "Desplazamiento longitudinal (mm)", giro_deg: "Giro (°)",
  evento_referencia: "Evento de referencia", permitir_estimaciones: "Admitir colocación estimada",
  sin_ajuste_apoyo: "Desactivar el ajuste del apoyo", dispersion_fuera_campo: "Dispersión fuera del campo",
  rapido: "Cálculo rápido sin informe ni figuras", visor: "Generar visor 3D"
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
  "Intervención coronaria percutánea primaria (ICP primaria)",
  "Intervención coronaria percutánea de oclusión crónica total (ICP de OCT)",
  "Cateterismo cardíaco derecho",
  "Cateterismo cardíaco izquierdo",
  "Cateterismo cardíaco derecho e izquierdo",
  "Implante valvular aórtico transcatéter (TAVI)",
  "Reparación mitral transcatéter borde a borde (TEER mitral)",
  "Reparación tricuspídea transcatéter borde a borde (TEER tricuspídea)",
  "Valvuloplastia aórtica con balón",
  "Valvuloplastia mitral con balón",
  "Cierre percutáneo de la orejuela izquierda",
  "Cierre percutáneo de foramen oval permeable (FOP)",
  "Cierre percutáneo de comunicación interauricular (CIA)",
  "Cierre percutáneo de comunicación interventricular (CIV)",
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
  const profiles = await request("/api/casos/perfiles");
  const profile = field(inputs, "Perfil de equipo", "perfil", "", {
    required: true, choices: [["", "Seleccione un perfil"], ...profiles.map(item => [item, item])]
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

async function openCase(id) {
  const url = "/api/casos/" + encodeURIComponent(id);
  const body = modal(id);
  const [detail, profiles] = await Promise.all([request(url), request("/api/casos/perfiles")]);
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
  const profile = field(files, "Sustituir perfil", "perfil", "", {
    choices: [["", "Seleccione un perfil"], ...profiles.map(item => [item, item])]
  });
  const replaceProfile = button("Guardar perfil");
  files.append(replaceProfile);
  replaceProfile.onclick = action(replaceProfile, async () => {
    await jsonRequest(url + "/ficheros", "POST", {perfil: profile.value});
    await refreshCases();
    await openCase(id);
  });
  const report = group(body, "Datos del informe", true);
  reportForm(report, detail.datos_informe, {procedimiento: detail.procedimiento, ...detail.sugerencias});
  const options = group(body, "Opciones de cálculo", true);
  for (const [key, label] of Object.entries(calculationFields)) {
    const flags = ["permitir_estimaciones", "sin_ajuste_apoyo", "dispersion_fuera_campo", "rapido", "visor"];
    field(options, label, key, detail.opciones[key] ?? (key === "visor" ? true : ""), {
      type: flags.includes(key) ? "checkbox" : key === "evento_referencia" ? "text" : "number",
      help: key === "evento_referencia" ? "kerma_weighted, first, max_kerma o un número de evento" : null
    });
  }
  const commands = document.createElement("div");
  commands.className = "actions";
  body.append(commands);
  const save = async () => {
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
