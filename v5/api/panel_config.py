"""Panel de configuración: cambiar Odoo y Wompi sin redeploy.

Mismo espíritu que `panel.py`: un solo HTML servido por la propia API, sin
build, sin frameworks. Los valores se guardan en Secret Manager (ver
`secretos.py`) y se aplican al proceso en caliente — no hace falta reiniciar
Cloud Run para que un cambio de credenciales tome efecto.

Usa un token PROPIO (`CONFIG_ADMIN_TOKEN`), distinto del `API_TOKEN` que
comparten n8n, el webhook de Odoo y el panel de pagos: filtrar esta página
detrás del mismo token que usan integraciones automáticas sería exponer la
posibilidad de reescribir credenciales de pago a cualquiera que tenga ese
token para, por ejemplo, sincronizar stock.
"""

from __future__ import annotations

PANEL_CONFIG_HTML = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Configuración — Odoo / Wompi</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    font-family: system-ui, -apple-system, sans-serif;
    max-width: 640px; margin: 0 auto; padding: 20px;
    background: #f5f6f8; color: #1a1a1a;
  }
  @media (prefers-color-scheme: dark) {
    body { background: #16181c; color: #e8e8e8; }
    .card { background: #22252b !important; border-color: #333 !important; }
    input, select { background: #2a2d33; color: #e8e8e8; border-color: #444; }
  }
  h1 { font-size: 1.3rem; margin: 0 0 4px; }
  .sub { color: #888; font-size: .85rem; margin: 0 0 18px; }
  #token-row { display: flex; gap: 8px; margin-bottom: 20px; }
  input, select {
    width: 100%; padding: 9px 11px; border: 1px solid #ccc; border-radius: 8px;
    font-size: .9rem; margin-bottom: 10px;
  }
  #token-row input { margin-bottom: 0; }
  label { font-size: .82rem; color: #666; display: block; margin-bottom: 3px; }
  button {
    border: 0; border-radius: 8px; padding: 9px 16px; font-size: .9rem;
    font-weight: 600; cursor: pointer; background: #2563eb; color: #fff;
  }
  button:disabled { opacity: .5; cursor: default; }
  button.secundario { background: #64748b; margin-right: 8px; }
  .card {
    background: #fff; border: 1px solid #e3e5e9; border-radius: 12px;
    padding: 18px; margin-bottom: 16px;
  }
  .card h2 { font-size: 1.05rem; margin: 0 0 12px; }
  .msg { font-size: .85rem; min-height: 1.2em; margin: 8px 0 0; }
  .msg.ok { color: #16a34a; }
  .msg.err { color: #dc2626; }
</style>
</head>
<body>
  <h1>Configuración de integraciones</h1>
  <p class="sub">Cambios en caliente — no hace falta redeploy. WhatsApp se sigue
  configurando directo en n8n.</p>

  <div id="token-row">
    <input id="token" type="password" placeholder="Token de administración">
    <button onclick="guardarToken()">Entrar</button>
  </div>
  <p class="msg err" id="err-token"></p>

  <div id="contenido" style="display:none">

    <div class="card">
      <h2>Odoo</h2>
      <label>Backend activo</label>
      <select id="backend">
        <option value="sheets">Sheets (actual)</option>
        <option value="odoo">Odoo</option>
        <option value="memoria">Memoria (demo)</option>
      </select>
      <label>URL (ej: https://tuempresa.odoo.com)</label>
      <input id="odoo_url" placeholder="https://...">
      <label>Base de datos</label>
      <input id="odoo_db">
      <label>Usuario</label>
      <input id="odoo_usuario">
      <label>Contraseña / API key</label>
      <input id="odoo_password" type="password" placeholder="dejar en blanco para no cambiarla">
      <button class="secundario" onclick="probarOdoo()" id="btn-probar">Probar conexión</button>
      <p class="msg" id="msg-odoo"></p>
    </div>

    <div class="card">
      <h2>Wompi</h2>
      <label>Modo de pago</label>
      <select id="pago">
        <option value="comprobante">Foto + comprobante manual</option>
        <option value="wompi">Wompi (link de pago real)</option>
      </select>
      <label>Llave pública (pub_test_... o pub_prod_...)</label>
      <input id="wompi_public_key">
      <label>Secreto de integridad</label>
      <input id="wompi_integrity_secret" type="password" placeholder="dejar en blanco para no cambiarlo">
      <label>Secreto de eventos (webhook)</label>
      <input id="wompi_events_secret" type="password" placeholder="dejar en blanco para no cambiarlo">
    </div>

    <button onclick="guardar()" id="btn-guardar">Guardar cambios</button>
    <p class="msg" id="msg-guardar"></p>
  </div>

<script>
let TOKEN = localStorage.getItem("config_token") || "";
document.getElementById("token").value = TOKEN;
if (TOKEN) cargar();

function guardarToken() {
  TOKEN = document.getElementById("token").value.trim();
  localStorage.setItem("config_token", TOKEN);
  cargar();
}

function cab() {
  return { "x-api-key": TOKEN, "Content-Type": "application/json" };
}

async function cargar() {
  const err = document.getElementById("err-token");
  try {
    const r = await fetch("config/actual", { headers: cab() });
    if (r.status === 401) { err.textContent = "Token inválido."; return; }
    err.textContent = "";
    const d = await r.json();
    document.getElementById("backend").value = d.backend || "sheets";
    document.getElementById("odoo_url").value = d.odoo_url || "";
    document.getElementById("odoo_db").value = d.odoo_db || "";
    document.getElementById("odoo_usuario").value = d.odoo_usuario || "";
    document.getElementById("odoo_password").placeholder =
      d.odoo_password_enmascarada || "dejar en blanco para no cambiarla";
    document.getElementById("pago").value = d.pago || "comprobante";
    document.getElementById("wompi_public_key").value = d.wompi_public_key || "";
    document.getElementById("wompi_integrity_secret").placeholder =
      d.wompi_integrity_secret_enmascarada || "dejar en blanco para no cambiarlo";
    document.getElementById("wompi_events_secret").placeholder =
      d.wompi_events_secret_enmascarada || "dejar en blanco para no cambiarlo";
    document.getElementById("contenido").style.display = "block";
  } catch (e) {
    err.textContent = "No se pudo conectar con la API.";
  }
}

async function probarOdoo() {
  const btn = document.getElementById("btn-probar");
  const msg = document.getElementById("msg-odoo");
  btn.disabled = true; msg.className = "msg"; msg.textContent = "Probando…";
  try {
    const r = await fetch("config/probar-odoo", {
      method: "POST", headers: cab(),
      body: JSON.stringify({
        odoo_url: document.getElementById("odoo_url").value.trim(),
        odoo_db: document.getElementById("odoo_db").value.trim(),
        odoo_usuario: document.getElementById("odoo_usuario").value.trim(),
        odoo_password: document.getElementById("odoo_password").value,
      }),
    });
    const d = await r.json();
    msg.className = "msg " + (d.ok ? "ok" : "err");
    msg.textContent = d.detalle;
  } catch (e) {
    msg.className = "msg err"; msg.textContent = "No se pudo conectar con la API.";
  }
  btn.disabled = false;
}

async function guardar() {
  const btn = document.getElementById("btn-guardar");
  const msg = document.getElementById("msg-guardar");
  btn.disabled = true; msg.className = "msg"; msg.textContent = "Guardando…";
  try {
    const r = await fetch("config/guardar", {
      method: "POST", headers: cab(),
      body: JSON.stringify({
        backend: document.getElementById("backend").value,
        odoo_url: document.getElementById("odoo_url").value.trim(),
        odoo_db: document.getElementById("odoo_db").value.trim(),
        odoo_usuario: document.getElementById("odoo_usuario").value.trim(),
        odoo_password: document.getElementById("odoo_password").value,
        pago: document.getElementById("pago").value,
        wompi_public_key: document.getElementById("wompi_public_key").value.trim(),
        wompi_integrity_secret: document.getElementById("wompi_integrity_secret").value,
        wompi_events_secret: document.getElementById("wompi_events_secret").value,
      }),
    });
    const d = await r.json();
    msg.className = "msg " + (d.ok ? "ok" : "err");
    msg.textContent = d.ok ? "Guardado y aplicado." : d.detalle;
    if (d.ok) cargar();
  } catch (e) {
    msg.className = "msg err"; msg.textContent = "No se pudo conectar con la API.";
  }
  btn.disabled = false;
}
</script>
</body>
</html>
"""
