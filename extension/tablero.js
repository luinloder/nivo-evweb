// Dos botones en cualquier pantalla de EvWeb: NIVO (la carga de protocolos) y Débitos (el seguimiento).
// El tablero NIVO en cualquier pantalla de EvWeb (salvo «Cargar intervención», que tiene su panel
// de relleno). Muestra los casos con lo pendiente arriba:
//   para cargar -> en EvWeb sin enviar -> cargadas a mano sin enviar -> últimas enviadas.
// «Cargar» abre el formulario y lo rellena solo; «Abrir» va a «Editar» de esa intervención.
(() => {
  if (window.top !== window) return; // sólo en la ventana principal
  if (/frmCargaDeIntervencion/i.test(location.pathname)) return; // ahí está el panel de relleno
  if (window.__nivoEvwebTablero) return;
  window.__nivoEvwebTablero = true;

  const CLAVE_ABRIR = 'nivoevweb.rellenarAlAbrir';
  const CLAVE_USUARIO = 'nivoevweb.idUsuario';

  function robot(tipo, extra = {}) {
    return new Promise((ok, mal) => {
      try {
        chrome.runtime.sendMessage({ tipo, ...extra }, (r) => {
          if (chrome.runtime.lastError) return mal(new Error('La extensión no responde: recargala en chrome://extensions'));
          if (r && r.ok) ok(r.datos);
          else mal(new Error(r ? r.error : 'sin respuesta'));
        });
      } catch (e) {
        mal(new Error('La extensión se actualizó: recargá esta página'));
      }
    });
  }

  // El usuario de EvWeb va en las direcciones de «Cargar intervención» (idUsuario=…).
  async function idUsuario() {
    const enPagina = [...document.querySelectorAll('a[href], [onclick]')]
      .map((a) => (a.getAttribute('href') || '') + ' ' + (a.getAttribute('onclick') || ''))
      .map((s) => /idUsuario=(\d+)/i.exec(s))
      .find(Boolean);
    if (enPagina) {
      await chrome.storage.local.set({ [CLAVE_USUARIO]: enPagina[1] });
      return enPagina[1];
    }
    return (await chrome.storage.local.get(CLAVE_USUARIO))[CLAVE_USUARIO] || null;
  }

  async function ir(accion, extra = '') {
    const u = await idUsuario();
    if (!u) throw new Error('Abrí una vez «Cargar intervención» desde el menú: así aprendo tu usuario de EvWeb');
    location.href = `/frmCargaDeIntervencion.aspx?accion=${accion}${extra}&idUsuario=${encodeURIComponent(u)}`;
  }

  // ------------------------------------------------------------------ panel
  const anfitrion = document.createElement('div');
  anfitrion.id = 'nivoevweb-tablero';
  const raiz = anfitrion.attachShadow({ mode: 'closed' });
  raiz.innerHTML = `
    <style>
      :host { all: initial; }
      [hidden] { display: none !important; }
      * { box-sizing: border-box; font-family: system-ui, "Segoe UI", Roboto, sans-serif; }
      .pastillas { position: fixed; right: 16px; bottom: 16px; z-index: 2147483000; display: flex; gap: 8px; align-items: center; }
      .pastilla { border: 0; border-radius: 999px;
        padding: 9px 14px; background: #1565c0; color: #fff; font-size: 13px; font-weight: 600; cursor: pointer;
        box-shadow: 0 2px 10px rgba(0,0,0,.25); }
      .pastilla.alerta { background: #b26a00; }
      .pastilla.debitos { background: #3d4451; }
      .panel { position: fixed; right: 16px; bottom: 16px; z-index: 2147483001; width: 420px; max-height: 82vh;
        display: flex; flex-direction: column; background: #fff; color: #1f2933; border-radius: 10px;
        box-shadow: 0 6px 28px rgba(0,0,0,.28); font-size: 13px; line-height: 1.4; overflow: hidden; }
      .cabeza { display: flex; align-items: center; justify-content: space-between; padding: 10px 14px;
        background: #1565c0; color: #fff; font-weight: 600; }
      .cabeza button { background: transparent; border: 0; color: #fff; font-size: 18px; cursor: pointer; line-height: 1; }
      .cuerpo { padding: 10px 14px 12px; overflow-y: auto; }
      h3 { margin: 12px 0 6px; font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: #52606d; }
      h3:first-child { margin-top: 2px; }
      .caso { border: 1px solid #e4e7eb; border-radius: 8px; padding: 8px 10px; margin-bottom: 7px; }
      .linea1 { font-weight: 600; }
      .tenue { color: #616e7c; font-size: 12px; }
      .aviso { color: #8a5300; font-size: 12px; margin-top: 3px; }
      .ok { color: #1b7a3a; font-size: 12px; margin-top: 3px; }
      .curso { color: #1565c0; font-size: 12px; margin-top: 3px; }
      .error { color: #b3261e; }
      .acciones { margin-top: 6px; display: flex; gap: 6px; flex-wrap: wrap; }
      button.primario, button.secundario { font-size: 12.5px; border-radius: 6px; cursor: pointer; }
      button.primario { background: #1565c0; color: #fff; border: 0; padding: 5px 11px; }
      button.secundario { background: #fff; color: #1565c0; border: 1px solid #1565c0; padding: 4px 10px; }
      button:disabled { opacity: .55; cursor: default; }
      .vacio { color: #616e7c; font-size: 12px; margin: 2px 0 6px; }
      .pie { margin-top: 10px; display: flex; justify-content: space-between; align-items: center; }
      .mano { padding: 6px 0; border-bottom: 1px solid #f0f2f4; display: flex; justify-content: space-between; gap: 8px; align-items: center; }
    </style>
    <div class="pastillas" hidden>
      <button class="pastilla debitos" title="Seguimiento de débitos: se abre en otra pestaña">💸 Débitos</button>
      <button class="pastilla nivo" title="Carga de protocolos de NIVO">NIVO</button>
    </div>
    <div class="panel" hidden>
      <div class="cabeza"><span>NIVO → EvWeb</span><button title="Cerrar">×</button></div>
      <div class="cuerpo"></div>
    </div>`;
  document.documentElement.appendChild(anfitrion);
  const pastillas = raiz.querySelector('.pastillas');
  const pastilla = raiz.querySelector('.pastilla.nivo');
  const pastillaDebitos = raiz.querySelector('.pastilla.debitos');
  const panel = raiz.querySelector('.panel');
  const cuerpo = raiz.querySelector('.cuerpo');

  function h(tag, attrs = {}, ...hijos) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'class') el.className = v;
      else el.setAttribute(k, v);
    }
    for (const hijo of hijos.flat()) {
      if (hijo == null || hijo === false) continue;
      el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
    }
    return el;
  }

  const abrir = () => { panel.hidden = false; pastillas.hidden = true; };
  const cerrar = () => { panel.hidden = true; pastillas.hidden = false; };
  pastilla.addEventListener('click', () => { abrir(); mostrar(); });
  raiz.querySelector('.cabeza button').addEventListener('click', cerrar);

  const NOMBRES = { quirurgico: 'PQ', sisao: 'SISAO', preanestesico: 'pre', protocolo: 'protocolo', post: 'post' };
  const dias = (d) => (d == null ? '' : ` · ${d} d`);

  function botonAccion(texto, clase, accion) {
    const b = h('button', { class: clase }, texto);
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await accion();
      } catch (e) {
        b.disabled = false;
        b.after(h('div', { class: 'aviso error' }, e.message));
      }
    });
    return b;
  }

  function filaParaCargar(c) {
    return h('div', { class: 'caso' },
      h('div', { class: 'linea1' }, `${c.fecha_evweb || '¿fecha?'} · ${c.paciente}`),
      h('div', { class: 'tenue' }, [c.obra_social, c.institucion, c.practica].filter(Boolean).join(' · ')),
      c.faltan.length ? h('div', { class: 'aviso' }, 'Falta: ' + c.faltan.join(' · ')) : null,
      h('div', { class: 'acciones' },
        botonAccion('Cargar en EvWeb', 'primario', async () => {
          await chrome.storage.local.set({ [CLAVE_ABRIR]: { id: c.id, cuando: Date.now() } });
          await ir('agregar');
        }),
        botonDescartar(c)));
  }

  // Descartar una propuesta de carga: o no se factura por AMA (queda en el historial, como «Ignorar» en Telegram)
  // o era una prueba y se borra del todo (el caso y sus PDF).
  function botonDescartar(c) {
    const b = h('button', { class: 'secundario', title: 'No cargar este caso' }, '🗑 Descartar');
    b.addEventListener('click', () => {
      const fila = b.parentElement;
      const pregunta = h('div', { class: 'descartar' },
        h('div', { class: 'tenue' }, '¿Qué hacemos con este caso?'),
        h('div', { class: 'acciones' },
          botonAccion('No se factura por AMA', 'secundario', async () => {
            await robot('ignorar', { id: c.id });
            await mostrar();
          }),
          botonAccion('Borrar: era una prueba', 'secundario', async () => {
            await robot('borrar', { id: c.id });
            await mostrar();
          }),
          botonAccion('Cancelar', 'secundario', async () => { pregunta.replaceWith(fila); })));
      fila.replaceWith(pregunta);
    });
    return b;
  }

  function estadoDocumentacion(d) {
    if (d.falta.length) return h('div', { class: 'aviso' }, 'Falta: ' + d.falta.join(', '));
    if (d.por_subir.length) {
      return h('div', { class: 'curso' }, `Llegó ${d.por_subir.map((t) => NOMBRES[t] || t).join(' y ')}: falta subirlo (Abrir → NIVO)`);
    }
    return h('div', { class: 'ok' }, 'Documentación completa ✓ — lista para enviar');
  }

  function filaSinEnviar(c) {
    return h('div', { class: 'caso' },
      h('div', { class: 'linea1' }, `${c.fecha_evweb || '¿fecha?'} · ${c.paciente}`),
      h('div', { class: 'tenue' }, [c.obra_social, c.evweb_id ? `n.º ${c.evweb_id}` : null,
        c.manual ? 'cargada a mano' : null].filter(Boolean).join(' · ') + dias(c.dias)),
      estadoDocumentacion(c.documentacion),
      h('div', { class: 'acciones' },
        c.evweb_id ? botonAccion('Abrir', 'secundario', () => ir('editar', `&id=${encodeURIComponent(c.evweb_id)}`)) : null,
        botonAccion('📤 Ya la envié', 'secundario', async () => {
          await robot('enviado', { id: c.id });
          await mostrar();
        })));
  }

  function filaAMano(i) {
    return h('div', { class: 'mano' },
      h('div', {},
        h('div', {}, `${i.fecha_evweb || '¿fecha?'} · ${i.paciente}`),
        h('div', { class: 'tenue' }, [i.obra_social, i.importe ? `$${i.importe}` : null, `n.º ${i.evweb_id}`]
          .filter(Boolean).join(' · ') + dias(i.dias))),
      botonAccion('Abrir', 'secundario', () => ir('editar', `&id=${encodeURIComponent(i.evweb_id)}`)));
  }

  function filaEnviada(c) {
    return h('div', { class: 'mano' },
      h('div', {}, h('div', {}, `${c.fecha_evweb || '¿fecha?'} · ${c.paciente}`),
        h('div', { class: 'tenue' }, [c.obra_social, c.evweb_id ? `n.º ${c.evweb_id}` : null].filter(Boolean).join(' · '))));
  }

  // Débitos: un botón aparte, al lado de NIVO, que abre la pantalla de seguimiento (debitos.html) en otra
  // pestaña. Dice cuánto queda pendiente y, si se están leyendo de EvWeb, cómo va.
  const pesos = (n) => `$ ${new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 }).format(Math.round(n || 0))}`;
  let resumenDebitos = null;
  let lecturaDebitos = null;
  function pintarDebitos() {
    const r = resumenDebitos;
    let texto = '💸 Débitos';
    let titulo = 'Seguimiento de débitos: se abre en otra pestaña';
    if (lecturaDebitos && lecturaDebitos.etapa === 'detalle' && lecturaDebitos.total) {
      texto += ` · leyendo ${lecturaDebitos.hechos}/${lecturaDebitos.total}`;
    } else if (lecturaDebitos && /^(lista|refacturadas|matriculas)$/.test(lecturaDebitos.etapa)) {
      texto += ' · leyendo…';
    } else if (r) {
      texto += r.pendientes ? ` · ${r.pendientes} pendientes` : ' ✓';
      const partes = [];
      if (r.pendientes) partes.push(`${r.pendientes} pendientes de refacturar (${pesos(r.pendiente)})`);
      if (r.sin_cobrar_n) partes.push(`${r.sin_cobrar_n} refacturados sin cobrar (${pesos(r.sin_cobrar)})`);
      if (r.reclamables) partes.push(`${r.reclamables} pediátricos que podrían reclamarse`);
      if (partes.length) titulo = partes.join('\n');
    }
    pastillaDebitos.textContent = texto;
    pastillaDebitos.title = titulo;
  }
  pastillaDebitos.addEventListener('click', () => {
    robot('abrirDebitos').catch((e) => { pastillaDebitos.title = e.message; pastillaDebitos.classList.add('alerta'); });
  });
  // el avance lo deja el lector en el almacenamiento: se ve aunque la lectura corra en otra pestaña
  const PROGRESO = 'nivoevweb.debitosProgreso';
  const verLectura = (e) => {
    lecturaDebitos = e && /^(lista|detalle|refacturadas|matriculas|lineas)$/.test(e.etapa) && Date.now() - e.cuando < 90000 ? e : null;
    pintarDebitos();
    if (e && e.etapa === 'listo') traer().catch(() => {});
  };
  chrome.storage.local.get(PROGRESO).then((g) => verLectura(g[PROGRESO])).catch(() => {});
  chrome.storage.onChanged.addListener((cambios, area) => {
    if (area === 'local' && cambios[PROGRESO]) verLectura(cambios[PROGRESO].newValue);
  });

  function seccion(titulo, items, render, vacio) {
    // plano: replaceChildren convierte en texto cualquier lista anidada
    return [h('h3', {}, `${titulo} (${items.length})`),
      ...(items.length ? items.map(render) : [h('div', { class: 'vacio' }, vacio)])];
  }

  async function traer() {
    const t = await robot('tablero');
    const sinEnviar = t.sin_enviar.length + t.cargadas_a_mano.length;
    const partes = [];
    if (t.para_cargar.length) partes.push(`${t.para_cargar.length} para cargar`);
    if (sinEnviar) partes.push(`${sinEnviar} sin enviar`);
    pastilla.textContent = partes.length ? `NIVO · ${partes.join(' · ')}` : 'NIVO ✓';
    pastilla.classList.remove('alerta');
    resumenDebitos = t.debitos || null;
    pintarDebitos();
    return t;
  }

  async function mostrar() {
    cuerpo.replaceChildren(h('div', { class: 'vacio' }, 'Buscando los casos en el robot…'));
    let t;
    try {
      t = await traer();
    } catch (e) {
      pastilla.textContent = 'NIVO ⚠';
      pastilla.classList.add('alerta');
      cuerpo.replaceChildren(h('div', { class: 'aviso' }, e.message),
        h('div', { class: 'acciones' }, botonAccion('Reintentar', 'secundario', mostrar)));
      return;
    }
    const enviadas = h('div', { hidden: true }, t.enviadas.map(filaEnviada));
    const verEnviadas = h('button', { class: 'secundario' }, `Ver las últimas enviadas (${t.enviadas.length})`);
    verEnviadas.addEventListener('click', () => { enviadas.hidden = !enviadas.hidden; });
    let leida = 'todavía no leí la lista de EvWeb';
    if (t.lista_leida) {
      const d = new Date(t.lista_leida);
      leida = `lista de EvWeb: ${d.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit' })} ${d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })}`;
    }
    cuerpo.replaceChildren(
      ...seccion('🆕 Para cargar en EvWeb', t.para_cargar, filaParaCargar, 'Nada nuevo de NIVO.'),
      ...seccion('📥 En EvWeb sin enviar', t.sin_enviar, filaSinEnviar, 'Ninguna de las que pasaron por el robot.'),
      ...(t.cargadas_a_mano.length ? seccion('✍️ Cargadas a mano sin enviar', t.cargadas_a_mano, filaAMano, '') : []),
      t.enviadas.length ? h('div', { class: 'acciones' }, verEnviadas) : null,
      enviadas,
      h('div', { class: 'pie' }, h('span', { class: 'tenue' }, leida),
        h('span', {}, botonBajar(), ' ',
          botonAccion('Actualizar', 'secundario', mostrar))));
  }

  // un botón que se puede tocar de nuevo (botonAccion queda apagado: el panel se redibuja después de cada acción)
  function botonBajar() {
    const b = h('button', { class: 'secundario', title: 'Los casos a los que les falta documentación, para abrir en Excel' },
      '⬇ Documentación faltante');
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await bajarFaltantes();
      } catch (e) {
        b.after(h('div', { class: 'aviso error' }, e.message));
      } finally {
        b.disabled = false;
      }
    });
    return b;
  }

  // El listado de los casos con documentación faltante, en Excel con formato (lo arma el robot; llega en base64).
  // Un robot anterior a la 0.5.8 todavía manda CSV.
  async function bajarFaltantes() {
    const r = await robot('faltantes');
    if (!r.cantidad) throw new Error('No hay casos con documentación faltante');
    const contenido = r.xlsx ? Uint8Array.from(atob(r.xlsx), (c) => c.charCodeAt(0)) : r.csv;
    const tipo = r.xlsx ? (r.tipo || 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet') : 'text/csv;charset=utf-8';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([contenido], { type: tipo }));
    a.download = r.nombre;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }

  traer()
    .then(() => { pastillas.hidden = false; })
    .catch(() => { pastilla.textContent = 'NIVO ⚠'; pastilla.classList.add('alerta'); pastillas.hidden = false; });
})();
