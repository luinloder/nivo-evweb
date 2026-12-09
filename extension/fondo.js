// Habla con el robot en 127.0.0.1. Es lo único de la extensión que conoce la clave del
// puente (clave.json, que escribe instalar_extension.py y que ninguna página puede leer).
let config = null;

async function leerConfig() {
  if (!config) {
    const r = await fetch(chrome.runtime.getURL('clave.json'));
    if (!r.ok) throw new Error('Falta clave.json: corré «python instalar_extension.py» y recargá la extensión');
    config = await r.json();
  }
  return config;
}

async function robot(ruta, metodo = 'GET', cuerpo) {
  const c = await leerConfig();
  let r;
  try {
    r = await fetch(`http://127.0.0.1:${c.puerto}${ruta}`, {
      method: metodo,
      headers: { 'X-Clave': c.clave, 'Content-Type': 'application/json' },
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      cache: 'no-store',
    });
  } catch (e) {
    throw new Error('El robot no responde. ¿Está prendido? (en PowerShell: Start-ScheduledTask "Robot NIVO EvWeb")');
  }
  let j = {};
  try { j = await r.json(); } catch (e) { /* sin cuerpo */ }
  if (r.status === 403) throw new Error('El robot no reconoce la clave de la extensión: corré «python instalar_extension.py» y recargá la extensión');
  if (!r.ok) throw new Error(j.error || `El robot respondió ${r.status}`);
  return j;
}

const id = (x) => encodeURIComponent(String(x || ''));

const PEDIDOS = {
  casos: () => robot('/casos'),
  caso: (m) => robot(`/casos/${id(m.id)}`),
  archivo: (m) => robot(`/casos/${id(m.id)}/archivos/${Number(m.n) || 0}`),
  aprender: (m) => robot(`/casos/${id(m.id)}/aprender`, 'POST', m.datos),
  cargado: (m) => robot(`/casos/${id(m.id)}/cargado`, 'POST', m.datos || {}),
  subidos: (m) => robot(`/casos/${id(m.id)}/subidos`, 'POST', m.datos || {}),
  enviado: (m) => robot(`/casos/${id(m.id)}/enviado`, 'POST', {}),
  ignorar: (m) => robot(`/casos/${id(m.id)}/ignorar`, 'POST', {}),
  borrar: (m) => robot(`/casos/${id(m.id)}/borrar`, 'POST', {}),
  buscar: (m) => robot('/buscar', 'POST', m.datos || {}),
  listado: (m) => robot('/evweb/listado', 'POST', m.datos || {}),
  sanatorios: (m) => robot('/evweb/sanatorios', 'POST', m.datos || {}),
  tablero: () => robot('/tablero'),
  faltantes: () => robot('/faltantes'),
  debitosLista: (m) => robot('/evweb/debitos', 'POST', m.datos || {}),
  debitoDetalle: (m) => robot('/evweb/debitos/detalle', 'POST', m.datos || {}),
  refacturadas: (m) => robot('/evweb/refacturadas', 'POST', m.datos || {}),
  matriculas: (m) => robot('/evweb/matriculas', 'POST', m.datos || {}),
  lineas: (m) => robot('/evweb/lineas', 'POST', m.datos || {}),
  debitos: () => robot('/debitos'),
  debitoEnlace: (m) => robot(`/debitos/${id(m.id)}/enlace`, 'POST', m.datos || {}),
  debitoEstado: (m) => robot(`/debitos/${id(m.id)}/estado`, 'POST', m.datos || {}),
  dictamenes: (m) => robot('/debitos/dictamenes', 'POST', m.datos || {}),
  // la pantalla «Débitos» es una página de la extensión: se abre en una pestaña nueva
  abrirDebitos: async () => { await chrome.tabs.create({ url: chrome.runtime.getURL('debitos.html') }); return { ok: true }; },
};

chrome.runtime.onMessage.addListener((m, remitente, responder) => {
  if (remitente.id !== chrome.runtime.id || !m || !PEDIDOS[m.tipo]) return false;
  PEDIDOS[m.tipo](m)
    .then((datos) => responder({ ok: true, datos }))
    .catch((e) => responder({ ok: false, error: String((e && e.message) || e) }));
  return true; // respuesta asincrónica
});
