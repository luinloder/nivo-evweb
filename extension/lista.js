// Qué quedó sin enviar en EvWeb, según EvWeb mismo (no sólo lo que pasó por el robot).
//
// En la pestaña de EvWeb (marco principal): cada vez que se abre, como mucho cada 2 minutos,
// abre la lista de intervenciones en un marco oculto. Ese marco pone «Todas», lee la tabla y le
// pasa al robot id, fecha, obra social, importe, estado y el paciente (el nombre se muestra en
// Telegram: Arturo, 17/11/2026). No toca la lista que Arturo tiene a la vista.
(() => {
  const RUTA_LISTA = '/Pages/Asociaciones/frmIntervencionListar.aspx';
  const NOMBRE = 'nivoevweb-lector';
  const CLAVE = 'nivoevweb.ultimaLectura';

  if (window.top === window) {
    (async () => {
      const ultima = (await chrome.storage.local.get(CLAVE))[CLAVE] || 0;
      if (Date.now() - ultima < 2 * 60 * 1000) return;
      await chrome.storage.local.set({ [CLAVE]: Date.now() });
      const marco = document.createElement('iframe');
      marco.name = NOMBRE;
      marco.src = RUTA_LISTA;
      marco.tabIndex = -1;
      marco.setAttribute('aria-hidden', 'true');
      marco.style.cssText = 'position:absolute;width:1px;height:1px;left:-9999px;top:0;border:0;visibility:hidden';
      document.documentElement.appendChild(marco);
      const quitar = () => marco.remove();
      setTimeout(quitar, 120000); // por si algo falla
      window.addEventListener('message', (ev) => {
        if (ev.source === marco.contentWindow && ev.data && ev.data.nivoevweb === 'lista-leida') quitar();
      });
    })();
    return;
  }

  if (window.name !== NOMBRE || location.pathname !== RUTA_LISTA) return;

  const norm = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^0-9a-z]+/g, ' ').trim();
  const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
  const terminar = () => window.parent.postMessage({ nivoevweb: 'lista-leida' }, location.origin);

  async function verTodas() {
    const ps = document.getElementById('body_cboPageSize');
    const todas = ps && [...ps.options].find((o) => /todas/i.test(o.text));
    if (!todas || ps.value === todas.value) return;
    const antes = document.getElementById('body_grdIntervencion');
    ps.value = todas.value;
    ps.dispatchEvent(new Event('change', { bubbles: true })); // su onchange hace el postback
    // Si el postback recarga la página, este script vuelve a correr y ya encuentra «Todas».
    for (let i = 0; i < 60; i++) {
      await dormir(500);
      const ahora = document.getElementById('body_grdIntervencion');
      if (ahora && ahora !== antes) return;
    }
  }

  function leer() {
    const grilla = document.getElementById('body_grdIntervencion');
    if (!grilla) return null;
    const cab = [...grilla.rows[0].cells].map((c) => norm(c.textContent));
    const col = (n) => cab.indexOf(n);
    const [cId, cPac, cFecha, cOs, cImp, cEst] = ['id', 'paciente', 'fecha', 'obra social', 'importe', 'auditoria'].map(col);
    if ([cId, cPac, cFecha, cEst].some((i) => i < 0)) return null;
    const out = [];
    for (const tr of [...grilla.rows].slice(1)) {
      const celda = (i) => (i >= 0 && tr.cells[i] ? tr.cells[i].textContent.trim() : '');
      const id = celda(cId);
      if (!/^\d+$/.test(id)) continue; // la fila del paginador
      const pc = tr.cells[cPac];
      const paciente = ((pc.getAttribute('title') || (pc.querySelector('[title]') || {}).title || pc.textContent) + '')
        .replace(/\.\.\.$/, '').trim();
      const palabras = norm(paciente).split(' ').filter(Boolean);
      out.push({
        id,
        fecha: celda(cFecha),
        obra_social: celda(cOs),
        importe: celda(cImp),
        estado: celda(cEst),
        // EvWeb muestra «Apellido Nombre»: sólo el primer apellido (para cruzar con el robot) e iniciales
        apellido: palabras[0] || '',
        iniciales: palabras.slice(0, 3).map((w) => w[0].toUpperCase() + '.').join(' '),
        paciente: paciente.slice(0, 80),
      });
    }
    return out;
  }

  // El sanatorio de las intervenciones «SIN ENVIAR» de las que el robot no lo sabe (las cargadas a mano: la lista no
  // lo trae). Se lee en el modo «ver» de cada una, sólo leyendo, como mucho 10 por vuelta. Si EvWeb manda al login
  // (sesión cerrada), no se anota nada y se vuelve a probar en la próxima vuelta.
  const MAX_SANATORIOS = 10;
  async function leerSanatorios(ids) {
    const usuario = (await chrome.storage.local.get('nivoevweb.idUsuario'))['nivoevweb.idUsuario'];
    if (!usuario || !ids.length) return;
    const leidos = {};
    for (const id of ids.slice(0, MAX_SANATORIOS)) {
      const ruta = `/Pages/Asociaciones/frmCargaDeIntervencion.aspx?accion=ver&id=${encodeURIComponent(id)}`
        + `&idUsuario=${encodeURIComponent(usuario)}`;
      const r = await fetch(ruta, { credentials: 'same-origin' });
      if (!r.ok || (r.redirected && new URL(r.url).pathname !== new URL(ruta, location.origin).pathname)) break;
      const d = new DOMParser().parseFromString(await r.text(), 'text/html');
      const s = d.getElementById('body_cboSanatorios');
      const o = s && [...s.options].find((x) => x.value && x.hasAttribute('selected'));
      leidos[id] = o ? { id: o.value, texto: o.textContent.trim() } : null;
    }
    if (Object.keys(leidos).length) {
      await new Promise((r) => chrome.runtime.sendMessage({ tipo: 'sanatorios', datos: { sanatorios: leidos } }, () => r()));
    }
  }

  (async () => {
    try {
      await verTodas();
      const intervenciones = leer();
      if (intervenciones) {
        const r = await new Promise((ok) => chrome.runtime.sendMessage({ tipo: 'listado', datos: { intervenciones } }, (x) => ok(x)));
        const faltan = (r && r.ok && r.datos && r.datos.faltan_sanatorio) || [];
        try { await leerSanatorios(faltan); } catch (e) { /* la próxima vez */ }
      }
    } catch (e) {
      /* la próxima vez */
    } finally {
      terminar();
    }
  })();
})();
