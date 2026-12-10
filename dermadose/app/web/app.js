"use strict";

const byId = id => document.getElementById(id);
const dialog = byId("folder-dialog");
const pathInput = byId("path");
let folder = null;
let sequence = 0;

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error.mensaje);
  return data;
}

function renderPage() {
  const links = Array.from(document.querySelectorAll("nav a"));
  const link = links.find(item => item.hash === location.hash) || links[0];
  for (const item of links) item.removeAttribute("aria-current");
  link.setAttribute("aria-current", "page");
  byId("page-title").textContent = link.textContent;
  byId("folder").textContent = folder || "Carpeta de casos sin seleccionar";
  byId("page-message").textContent = folder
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
    byId("parent").disabled = !data.padre;
    byId("parent").onclick = () => browse(data.padre);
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
}
byId("open-folder").addEventListener("click", openFolder);
byId("roots").addEventListener("click", () => browse(""));
byId("browse-form").addEventListener("submit", event => {
  event.preventDefault();
  browse(pathInput.value.trim().replace(/^"|"$/g, ""));
});
byId("select-folder").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  byId("error").textContent = "";
  try {
    const data = await request("/api/preferencias", {
      method: "PUT", headers: {"Content-Type": "application/json", "X-DermaDose": "1"},
      body: JSON.stringify({carpeta_casos: pathInput.value.trim().replace(/^"|"$/g, "")})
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
});
window.addEventListener("hashchange", () => {
  renderPage();
  byId("page-title").focus();
});
renderPage();
request("/api/estado").then(data => {
  folder = data.carpeta_casos;
  renderPage();
  if (!folder && !dialog.open) openFolder();
}).catch(error => { byId("status").textContent = error.message; });
