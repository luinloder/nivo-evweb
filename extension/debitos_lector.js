// Lee de EvWeb lo necesario para el seguimiento de débitos, con la sesión de Arturo y sin tocar nada:
//   1. «Mis Débitos» (/MisDebitos): la tabla «Débitos por intervención» completa, con las marcas
//      «Liquidado» y «Refacturado» de cada débito;
//   2. las intervenciones refacturadas, y la matrícula de cada intervención si hay alguna nueva;
//   3. la línea de tiempo de cada intervención debitada que el robot pide (desde la 0.5.7): dice con qué
//      intervención se refacturó;
//   4. el detalle de cada débito que el robot todavía no tiene (el motivo), de a uno.
// Todo con pedidos directos (fetch + DOMParser, sin marcos ni páginas dibujadas). Corre en una pestaña de
// EvWeb, cada 6 horas o cuando se pide desde la pantalla «Débitos», y le pasa todo al robot (127.0.0.1)
// por fondo.js.
// El 18/11/2026, entre las 17:17 y las 21:21, EvWeb cerró la página vieja (/Pages/Asociaciones/frmMisDebitos.aspx:
// «No tenés permisos para acceder a esta sección») y la reemplazó por /MisDebitos. Lo avisó el 19/11 a las 9:32
// («Rediseñamos Mi Facturación y Mis Débitos», en las notificaciones de EvWeb). La lista y el detalle son ahora pedidos GET que la
// propia página hace con X-Requested-With; el detalle va por n.º de intervención y de débito, sin postbacks.
(() => {
  if (window.top !== window) return;
  if (window.__nivoEvwebDebitos) return;

  const CLAVE = 'nivoevweb.debitosLeidos';
  // La pantalla «Débitos» (página de la extensión) no puede leer EvWeb: pide la lectura dejando
  // PEDIDO en el almacenamiento, y una pestaña de EvWeb la hace y va dejando el avance en PROGRESO.
  const PEDIDO = 'nivoevweb.debitosPedido';
  const PROGRESO = 'nivoevweb.debitosProgreso';
  const DUENO = 'nivoevweb.debitosDueno';
  const INTENTO = 'nivoevweb.debitosIntento'; // la última lectura automática que arrancó (bien o mal)
  const ESPERA_TRAS_FALLA = 30 * 60 * 1000;
  const VIGENCIA_PEDIDO = 10 * 60 * 1000;
  const CADA = 6 * 3600 * 1000;
  const RUTA_DEBITOS = '/MisDebitos/IntervencionesCard';
  const RUTA_LISTA = '/Pages/Asociaciones/frmIntervencionListar.aspx';
  // «Débitos por intervención» trae los últimos 6 meses si no se le da un rango: con éste trae todos (el 19/11,
  // 399, los mismos que la página vieja)
  const DESDE = '01/01/2000';
  const YO = Math.random().toString(36).slice(2);

  let corriendo = false;
  let estado = { etapa: 'quieto' };
  const oyentes = new Set();
  const avisar = (e) => {
    estado = e;
    oyentes.forEach((f) => { try { f(e); } catch (x) { /* */ } });
    try { chrome.storage.local.set({ [PROGRESO]: { ...e, cuando: Date.now() } }); } catch (x) { /* extensión recargada */ }
  };
  const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

  // Una sola pestaña lee a la vez. La que lee deja el avance cada pocos segundos; si deja de hacerlo
  // (la pestaña se recargó o se cerró: pasó el 17/11 a los 3 débitos), otra la retoma. La que lee
  // anota que es la dueña, y si otra le toma la posta, se baja en el próximo débito.
  const MUERTA = 90 * 1000;
  const leyendo = (p) => !!(p && /^(lista|detalle|refacturadas|matriculas|lineas)$/.test(p.etapa));
  async function otraLeyendo() {
    const p = (await chrome.storage.local.get(PROGRESO))[PROGRESO];
    return leyendo(p) && Date.now() - p.cuando < MUERTA;
  }
  async function tomar(tanda) {
    if (corriendo) return false;
    await dormir(Math.random() * 400);
    if (await otraLeyendo()) return false;
    await chrome.storage.local.set({ [DUENO]: { yo: YO, tanda } });
    await dormir(500);
    const d = (await chrome.storage.local.get(DUENO))[DUENO];
    return !!(d && d.yo === YO);
  }
  const sigoSiendoDueno = async () => ((await chrome.storage.local.get(DUENO))[DUENO] || {}).yo === YO;

  function robot(tipo, extra = {}) {
    return new Promise((ok, mal) => {
      try {
        chrome.runtime.sendMessage({ tipo, ...extra }, (r) => {
          if (chrome.runtime.lastError) return mal(new Error('La extensión no responde'));
          if (r && r.ok) ok(r.datos);
          else mal(new Error(r ? r.error : 'sin respuesta'));
        });
      } catch (e) {
        mal(new Error('La extensión se actualizó: recargá EvWeb'));
      }
    });
  }

  // ------------------------------------------------------------------ pedidos directos a EvWeb
  // Desde la 0.5.0 no se abre ni se dibuja ninguna página: se pide el HTML con fetch (la misma sesión) y se lee
  // con DOMParser. «Filtrar» en la lista de intervenciones es el mismo POST que mandaría el formulario; en
  // /MisDebitos, la lista y el detalle son GET. Medido el 18/11 (página vieja): el
  // detalle de un débito, de 0,2 a 0,7 s (antes, de 6 a 9 s recargando «Mis Débitos» en un marco); las 183
  // refacturadas, 0,8 s; la matrícula con 1127 intervenciones, 1,9 s. Y fetch no depende de los temporizadores
  // que Chrome frena en una pestaña oculta (el 17/11 eso llevó la lista de 30 segundos a 40 minutos).
  const texto = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  // `parcial`: un pedido como los que hace la propia página /MisDebitos (devuelve un pedazo de HTML)
  async function pedir(ruta, cuerpo, parcial = false) {
    const opciones = cuerpo
      ? { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: cuerpo }
      : { credentials: 'same-origin', headers: parcial ? { 'X-Requested-With': 'XMLHttpRequest' } : {} };
    const r = await fetch(ruta, opciones);
    if (!r.ok) throw new Error(`EvWeb respondió ${r.status}`);
    if (r.redirected && new URL(r.url).pathname.toLowerCase() !== new URL(ruta, location.origin).pathname.toLowerCase()) {
      // la misma página («usuario sin loguear») dice «No tenés permisos» con la sesión cerrada y con una sección que
      // EvWeb dio de baja, como pasó el 18/11 con la página vieja de débitos
      throw new Error('EvWeb no me deja ver la página: o se cerró tu sesión (iniciala y tocá «Actualizar desde EvWeb») o EvWeb la cambió');
    }
    return new DOMParser().parseFromString(await r.text(), 'text/html');
  }
  const dosDigitos = (n) => String(n).padStart(2, '0');
  const hoy = () => { const f = new Date(); return `${dosDigitos(f.getDate())}/${dosDigitos(f.getMonth() + 1)}/${f.getFullYear()}`; };
  // los campos del formulario, como los mandaría el navegador (sin botones)
  function campos(d) {
    if (!d.forms[0]) return [];
    return [...d.forms[0].elements]
      .filter((e) => e.name && !['submit', 'button', 'image', 'file', 'reset'].includes(e.type)
        && !((e.type === 'checkbox' || e.type === 'radio') && !e.checked))
      .map((e) => [e.name, e.tagName === 'SELECT' ? ((e.options[e.selectedIndex] || {}).value || '') : e.value]);
  }
  function postback(ruta, d, cambios = {}) {
    const cuerpo = new URLSearchParams(campos(d));
    cuerpo.set('__EVENTTARGET', '');
    cuerpo.set('__EVENTARGUMENT', '');
    for (const [k, v] of Object.entries(cambios)) cuerpo.set(k, v);
    return pedir(ruta, cuerpo);
  }
  const num = (s) => parseFloat(String(s || '').replace(/[^\d,.-]/g, '').replace(/\./g, '').replace(',', '.')) || 0;

  // ------------------------------------------------------------------ 1. «Mis Débitos»
  // «Débitos por intervención» (/MisDebitos/IntervencionesCard): el HTML trae todas las filas (DataTables pagina
  // en el navegador). Cada fila tiene el botón «Ver detalle» con la dirección del detalle (n.º de intervención y
  // de débito) y las marcas de EvWeb: «L» (liquidado) y «R» (refacturado). Las columnas se buscan por su título;
  // las fechas, por su rótulo («Fecha débito:», «Fecha prestación:»).
  const sinTildes = (s) => String(s || '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim();
  async function leerLista() {
    const d = await pedir(`${RUTA_DEBITOS}?${new URLSearchParams({ InterFechaDesde: DESDE, InterFechaHasta: hoy() })}`, null, true);
    const filas = new Map();
    for (const tabla of d.querySelectorAll('table')) {
      const titulos = [...tabla.querySelectorAll('thead th')].map((th) => sinTildes(texto(th)));
      const col = (t, otra) => (titulos.includes(t) ? titulos.indexOf(t) : otra);
      const iOS = col('razon social', 1);
      const iDetalle = col('detalle', 2);
      const iImporte = col('debito', 4);
      for (const tr of tabla.querySelectorAll('tbody tr')) {
        const b = tr.querySelector('button[data-url]');
        const c = tr.cells;
        if (!b || !c || c.length <= Math.max(iOS, iDetalle, iImporte)) continue;
        const u = new URL(b.dataset.url, location.origin);
        const idDebito = u.searchParams.get('idDebito');
        const idInterv = u.searchParams.get('idIntervencion');
        if (!/^\d+$/.test(idDebito || '') || !/^\d+$/.test(idInterv || '')) continue;
        // el nombre entero va en el title (el texto se corta con CSS)
        const entero = (el) => (el ? ((el.getAttribute('title') || '').replace(/\s+/g, ' ').trim() || texto(el)) : '');
        const rotulos = [...c[iDetalle].querySelectorAll('span')];
        const fecha = (rotulo) => {
          const i = rotulos.findIndex((s) => sinTildes(texto(s)).startsWith(rotulo));
          return i >= 0 && rotulos[i + 1] ? texto(rotulos[i + 1]) : '';
        };
        const marca = (nombre) => !!tr.querySelector(`[aria-label="${nombre}"]`);
        filas.set(idDebito, {
          id_debito: idDebito, id_intervencion: idInterv,
          fecha_debito: fecha('fecha debito'), fecha_intervencion: fecha('fecha prestacion'),
          paciente: entero(c[iDetalle].querySelector('[title]')),
          obra_social: entero(c[iOS].querySelector('[title]') || c[iOS]),
          importe: texto(c[iImporte]).replace(/[$\s]/g, ''),
          liquidado: b.dataset.isLiquidado != null ? b.dataset.isLiquidado === 'true' : marca('Liquidado'),
          refacturado: marca('Refacturado'),
          detalle: u.pathname + u.search,
        });
      }
    }
    if (!filas.size) throw new Error('No encontré la tabla de débitos en «Mis Débitos»: ¿está abierta tu sesión de EvWeb?');
    return { filas: [...filas.values()] };
  }

  // ------------------------------------------------------------------ 2. el detalle de un débito
  const palabras = (s) => String(s || '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()
    .replace(/[^a-z ]+/g, ' ').split(/\s+/).filter((w) => w.length > 1);
  function mismoPaciente(a, b) {
    const A = palabras(a);
    const B = palabras(b);
    if (!A.length || !B.length) return false;
    const [corta, larga] = A.length <= B.length ? [A, B] : [B, A];
    return corta.filter((w) => larga.includes(w)).length >= Math.min(2, corta.length);
  }
  // un <br> de EvWeb dentro del motivo cuenta como espacio (así quedaron guardados los 373 del 17/11)
  const enUnaLinea = (el) => {
    if (!el) return '';
    const c = el.cloneNode(true);
    c.querySelectorAll('br').forEach((b) => b.replaceWith(' '));
    return c.textContent.replace(/\s+/g, ' ').trim();
  };
  // El detalle («VER DÉBITO») se lee por los rótulos de EvWeb: «Motivo principal», «Dictamen auditoría»,
  // «Paciente», «Fecha débito», «Edad», «Total debitado» y la tabla de prácticas. Se pide por n.º de intervención
  // y de débito, y se acepta sólo si coincide con la fila: misma fecha del débito, mismo paciente y mismo importe
  // (con o sin IVA: en la página vieja, la lista lo mostraba con IVA y el detalle sin, ×1,105 en prepagas o ×1,21).
  // El motivo se guarda como antes: la primera línea es el motivo y la segunda, el dictamen de auditoría (el
  // 19/11, los 11 débitos comparados dieron el mismo texto que la página vieja).
  const CON_IVA = [1, 1.105, 1.21];
  async function leerDetalle(fila) {
    const d = await pedir(fila.detalle, null, true);
    const hojas = [...d.querySelectorAll('small, span, div, p, th, label')].filter((e) => !e.children.length);
    const rotulo = (t) => hojas.find((e) => sinTildes(e.textContent) === t);
    // el valor va al lado del rótulo, en la misma caja (un dictamen vacío es un valor vacío, no la caja de al lado)
    const despues = (t) => { const r = rotulo(t); return r ? r.nextElementSibling : null; };
    const antes = (t) => { const r = rotulo(t); return r ? r.previousElementSibling : null; };
    // un texto que EvWeb corta con CSS trae el entero en el title
    const entero = (el) => { const a = enUnaLinea(el); const t = el ? (el.getAttribute('title') || '').replace(/\s+/g, ' ').trim() : ''; return t.length > a.length ? t : a; };
    const motivo = despues('motivo principal');
    if (!motivo) return { fallo: 'EvWeb no mostró el detalle', sinDetalle: true };
    const importe = num(texto(antes('total debitado')));
    if (!importe || !CON_IVA.some((f) => Math.abs(importe * f - num(fila.importe)) <= 1 || Math.abs(num(fila.importe) * f - importe) <= 1)) {
      return { fallo: 'el importe no coincide con la lista' };
    }
    if (!mismoPaciente(texto(despues('paciente')), fila.paciente)) return { fallo: 'el paciente no coincide con la lista' };
    const fecha = texto(despues('fecha debito'));
    if (fecha && fila.fecha_debito && fecha !== fila.fecha_debito) return { fallo: 'la fecha del débito no coincide con la lista' };
    const dictamen = entero(despues('dictamen auditoria'));
    // «18 años»; un bebé figura en meses o días: tiene 0 años
    const edadTexto = sinTildes(texto(despues('edad')));
    const edad = /\d+\s*ano/.test(edadTexto) ? edadTexto.match(/\d+/)[0] : (/\d+\s*(mes|dia)/.test(edadTexto) ? '0' : null);
    const practicas = [...d.querySelectorAll('table tbody tr')]
      .filter((tr) => tr.cells.length >= 2 && tr.cells[0].tagName === 'TD' && sinTildes(texto(tr.cells[0])) !== 'total')
      .map((tr) => ({ descripcion: entero(tr.cells[0].querySelector('[title]') || tr.cells[0]), honorario: texto(tr.cells[1]).replace(/[$\s.]/g, '') }))
      .filter((p) => p.descripcion);
    return { motivo: (entero(motivo) + (dictamen ? `\n${dictamen}` : '')).trim(), edad, practicas, verificado: true };
  }

  // ------------------------------------------------------------------ 3. la lista de intervenciones
  // «Filtrar» y, si quedó en más de una página, «Todas»: no es un tamaño fijo (su valor es el total de la
  // búsqueda) y cada «Filtrar» vuelve a poner 10 por página.
  const opcion = (d, id, rotulo) => {
    const s = d.getElementById(id);
    const o = s && [...s.options].find((x) => x.text.trim() === rotulo);
    return o ? o.value : null;
  };
  const paginas = (d) => parseInt(texto(d.getElementById('body_lblTotalPages')), 10) || 1;
  const idsDeLista = (d) => [...d.getElementById('body_grdIntervencion').rows].slice(1)
    .map((tr) => texto(tr.cells[2])).filter((x) => /^\d+$/.test(x));
  // los filtros en blanco: la opción vacía de cada desplegable que la tenga (de entrada viene «Facturado: NO»,
  // que deja sólo las del período), salvo la matrícula y el tamaño de página
  function enBlanco(d) {
    const out = {};
    for (const s of d.querySelectorAll('select')) {
      if (!s.name || s.id === 'body_cboMatricula' || s.id === 'body_cboPageSize') continue;
      const v = [...s.options].find((o) => !o.text.trim());
      if (v) out[s.name] = v.value;
    }
    return out;
  }
  async function filtrarLista(d, cambios) {
    const boton = d.getElementById('body_btnFiltro');
    if (!boton) throw new Error('La lista de intervenciones cambió: no encontré «Filtrar»');
    let r = await postback(RUTA_LISTA, d, { ...cambios, [boton.name]: boton.value });
    if (paginas(r) > 1) {
      const tam = r.getElementById('body_cboPageSize');
      const todas = opcion(r, 'body_cboPageSize', 'Todas');
      if (!tam || !todas) throw new Error('La lista de intervenciones no tiene «Todas»');
      r = await postback(RUTA_LISTA, r, { __EVENTTARGET: tam.name, [tam.name]: todas });
    }
    if (paginas(r) > 1 || !r.getElementById('body_grdIntervencion')) throw new Error('La lista de intervenciones quedó paginada');
    return r;
  }

  async function leerRefacturadas() {
    const d = await pedir(RUTA_LISTA);
    const sel = d.getElementById('body_cboRefacturada');
    const si = opcion(d, 'body_cboRefacturada', 'SI');
    if (!sel || si == null) return null;
    const r = await filtrarLista(d, { ...enBlanco(d), [sel.name]: si });
    // una celda que EvWeb corta con «...» trae el texto entero en el title
    const completo = (c) => ((c.getAttribute('title') || (c.querySelector('[title]') || {}).title || c.textContent) + '')
      .replace(/\.\.\.$/, '').replace(/\s+/g, ' ').trim();
    return [...r.getElementById('body_grdIntervencion').rows].slice(1).filter((tr) => /^\d+$/.test(texto(tr.cells[2]))).map((tr) => {
      const paciente = completo(tr.cells[3]);
      return {
        id: texto(tr.cells[2]), paciente, fecha: texto(tr.cells[4]), obra_social: completo(tr.cells[5]),
        importe: texto(tr.cells[6]), facturada: /^SI/i.test(texto(tr.cells[7])), auditoria: texto(tr.cells[9]),
        cobrada: /^SI/i.test(texto(tr.cells[10])),
      };
    });
  }

  // ------------------------------------------------------------------ 4. la matrícula de cada intervención
  // Ninguna lista la trae. Regla: una intervención es de la matrícula bajo la que EvWeb la lista con su propio
  // filtro «Matrícula». Las matrículas salen de ese desplegable (ningún nombre escrito acá): si aparece una
  // nueva, entra sola. EvWeb filtra por un campo oculto (body_hfidMatricula) que su código llena al cambiar el
  // desplegable: acá se mandan los dos. El 17/11: 6 matrículas, 3584 intervenciones, ninguna en dos, sobre 4212
  // de la lista sin filtro (las otras 628 no figuran bajo ninguna). El robot descarta la lectura si una
  // intervención aparece en dos matrículas.
  async function leerMatriculas() {
    const d = await pedir(RUTA_LISTA);
    const sel = d.getElementById('body_cboMatricula');
    const hf = d.getElementById('body_hfidMatricula');
    if (!sel || !hf) return null;
    const vacia = [...sel.options].find((o) => !o.text.trim());
    const matriculas = [...sel.options].filter((o) => o !== vacia && o.value && o.value !== '-1')
      .map((o) => ({ id: o.value, texto: o.text.replace(/\s+/g, ' ').trim() }));
    const blancos = enBlanco(d);
    // el total sin filtro de matrícula, para el control
    const boton = d.getElementById('body_btnFiltro');
    const sinFiltro = await postback(RUTA_LISTA, d, { ...blancos, [sel.name]: vacia ? vacia.value : '', [hf.name]: vacia ? vacia.value : '', [boton.name]: boton.value });
    const total = Number(opcion(sinFiltro, 'body_cboPageSize', 'Todas')) || null;
    const salida = [];
    for (const [i, mat] of matriculas.entries()) {
      avisar({ etapa: 'matriculas', texto: `Leyendo la matrícula de cada intervención: ${i + 1} de ${matriculas.length}` });
      const r = await filtrarLista(d, { ...blancos, [sel.name]: mat.id, [hf.name]: mat.id });
      salida.push({ ...mat, intervenciones: idsDeLista(r) });
    }
    return { matriculas: salida, total };
  }

  // ------------------------------------------------------------------ 5. la línea de tiempo de una intervención
  // El botón «Línea de tiempo» de «Mi Facturación» (/Timeline/Get?id=<n.º>): cada evento con su fecha y hora
  // (realizada, facturada, débito, liquidada, pago) y «La intervención se refacturó - ID nueva: <n.º>», el enlace
  // exacto con la refacturación. Se leen de a una: con 4 a la vez, el 19/11, EvWeb tardó lo mismo (386 en 173 s,
  // 0,45 s cada una), porque atiende de a un pedido por sesión, y de a una no le demora las páginas a Arturo.
  const RUTA_LINEA = '/Timeline/Get';
  const TANDA_LINEAS = 25;
  async function leerLinea(id) {
    const d = await pedir(`${RUTA_LINEA}?id=${encodeURIComponent(id)}`, null, true);
    return [...d.querySelectorAll('li')]
      .map((li) => ({ titulo: texto(li.querySelector('.timeline-title')), fecha: texto(li.querySelector('small')) }))
      .filter((e) => e.titulo);
  }

  // ------------------------------------------------------------------ todo junto
  // Orden: la lista, las refacturadas (con eso ya se ven los enlaces y los estados), la matrícula si hay
  // intervenciones nuevas, y el motivo de cada débito que todavía no lo tiene. Los detalles, de a uno (con dos
  // a la vez la página vieja mezcló uno el 17/11; en la nueva no se probó y no hace falta). Lo que se lee queda en el
  // robot; si se corta, la próxima sigue. Un débito cuyo detalle no se puede verificar 3 veces deja de pedirse
  // por una semana (el robot anota por qué); un detalle que no aparece es la sesión y corta la lectura.
  async function actualizar(opciones = {}) {
    if (corriendo) return estado;
    if (navigator.locks && navigator.locks.request) {
      return navigator.locks.request('nivoevweb-debitos', { ifAvailable: true },
        (candado) => (candado ? correr(opciones) : estado));
    }
    return correr(opciones);
  }
  async function correr({ forzar = false } = {}) {
    if (corriendo) return estado;
    corriendo = true;
    if (!forzar) chrome.storage.local.set({ [INTENTO]: Date.now() }).catch(() => {});
    let cedida = false;
    try {
      avisar({ etapa: 'lista', texto: 'Leyendo «Mis Débitos»…' });
      const { filas } = await leerLista();
      const { faltan_detalle: faltan, faltan_matricula: faltanMat1, faltan_linea: faltanLinea = [] } = await robot('debitosLista', { datos: { debitos: filas } });

      avisar({ etapa: 'refacturadas', texto: 'Leyendo las intervenciones refacturadas…' });
      const refacturadas = await leerRefacturadas();
      const r2 = refacturadas ? await robot('refacturadas', { datos: { refacturadas } }) : null;
      const faltanMat = r2 && r2.faltan_matricula != null ? r2.faltan_matricula : faltanMat1;
      if (faltanMat) {
        try {
          avisar({ etapa: 'matriculas', texto: 'Leyendo la matrícula de cada intervención…' });
          const leidas = await leerMatriculas();
          if (leidas) await robot('matriculas', { datos: leidas });
        } catch (e) { /* sin matrícula esta vez: sigue con los motivos y la próxima vuelve a probar */ }
      }

      // la línea de tiempo de las intervenciones que pide el robot (la primera vez, las ~390: unos 3 minutos); se manda
      // de a TANDA_LINEAS, así lo leído queda aunque se corte
      if (faltanLinea.length) {
        let hechas = 0;
        let tanda = [];
        const contarLineas = () => avisar({ etapa: 'lineas', texto: `Leyendo la línea de tiempo de cada intervención: ${hechas}/${faltanLinea.length}`, hechos: hechas, total: faltanLinea.length });
        contarLineas();
        for (const id of faltanLinea) {
          if (!(await sigoSiendoDueno())) { cedida = true; break; }
          const eventos = await leerLinea(id); // si se cerró la sesión, corta todo
          if (eventos.length) tanda.push({ id, eventos });
          hechas++;
          if (tanda.length >= TANDA_LINEAS) { await robot('lineas', { datos: { lineas: tanda } }); tanda = []; }
          contarLineas();
        }
        if (tanda.length) await robot('lineas', { datos: { lineas: tanda } });
        if (cedida) return estado;
      }

      const porId = new Map(filas.map((f) => [f.id_debito, f]));
      const pendientes = faltan.map((k) => porId.get(k)).filter((f) => f && f.detalle);
      let hechos = 0;
      let sinDetalleSeguidos = 0;
      const contar = () => avisar({ etapa: 'detalle', texto: `Leyendo el motivo de cada débito: ${hechos}/${pendientes.length}`, hechos, total: pendientes.length });
      if (pendientes.length) contar();
      for (const f of pendientes) {
        if (!(await sigoSiendoDueno())) { cedida = true; break; } // otra pestaña tomó la posta
        const det = await leerDetalle(f); // si se cerró la sesión, corta todo (no es culpa del débito)
        sinDetalleSeguidos = det.sinDetalle ? sinDetalleSeguidos + 1 : 0;
        if (sinDetalleSeguidos >= 3) throw new Error('EvWeb dejó de mostrar los detalles: ¿se cerró tu sesión?');
        if (!det.sinDetalle) {
          try { await robot('debitoDetalle', { datos: { id_debito: f.id_debito, ...det } }); } catch (e) { /* sigue */ }
        }
        hechos++;
        contar();
      }
      if (cedida) return estado;

      await chrome.storage.local.set({ [CLAVE]: Date.now() });
      await chrome.storage.local.remove(PEDIDO);
      avisar({ etapa: 'listo', texto: 'Débitos al día' });
    } catch (e) {
      avisar({ etapa: 'error', texto: e.message });
    } finally {
      corriendo = false;
    }
    return estado;
  }

  window.__nivoEvwebDebitos = {
    actualizar: async (o) => ((await tomar('a mano')) ? actualizar(o) : estado),
    estado: () => estado,
    escuchar: (f) => { oyentes.add(f); return () => oyentes.delete(f); },
  };

  // Un pedido de la pantalla «Débitos»: si hay varias pestañas de EvWeb abiertas, lo toma una sola.
  async function atenderPedido(pedido) {
    if (!pedido || Date.now() - pedido.cuando > VIGENCIA_PEDIDO) return;
    if (await tomar(pedido.cuando)) actualizar({ forzar: true });
  }

  const enCarga = /frmCargaDeIntervencion/i.test(location.pathname);
  if (!enCarga) {
    chrome.storage.onChanged.addListener((cambios, area) => {
      if (area === 'local' && cambios[PEDIDO] && cambios[PEDIDO].newValue) atenderPedido(cambios[PEDIDO].newValue);
    });
  }

  // solo: cada 6 horas, un rato después de abrir EvWeb (no en la carga de intervención), o
  // enseguida si la pantalla «Débitos» lo pidió y no había EvWeb abierto
  (async () => {
    if (enCarga) return;
    const pedido = (await chrome.storage.local.get(PEDIDO))[PEDIDO];
    if (pedido && Date.now() - pedido.cuando < VIGENCIA_PEDIDO) {
      await dormir(3000);
      atenderPedido(pedido);
      return;
    }
    const g = await chrome.storage.local.get([CLAVE, INTENTO]);
    const ultima = g[CLAVE] || 0;
    if (Date.now() - ultima < CADA) return;
    if (Date.now() - (g[INTENTO] || 0) < ESPERA_TRAS_FALLA) return; // la última falló hace poco: no en cada página
    await dormir(8000);
    if (await tomar(`auto-${ultima}`)) actualizar();
  })();

  // si la pestaña que leía se recargó o se cerró a mitad de camino, la retoma otra (lo ya leído
  // queda en el robot: sigue con lo que falta)
  if (!enCarga) {
    setInterval(async () => {
      try {
        if (corriendo) return;
        const p = (await chrome.storage.local.get(PROGRESO))[PROGRESO];
        const hace = p ? Date.now() - p.cuando : Infinity;
        if (leyendo(p) && hace > MUERTA && hace < CADA && (await tomar('retomar'))) actualizar({ forzar: true });
      } catch (e) { /* extensión recargada: esta pestaña ya no lee */ }
    }, 30000 + Math.random() * 30000);
  }
})();
