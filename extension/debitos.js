// Pantalla «Débitos»: el seguimiento lineal de cada débito (cirugía -> débito -> refacturación -> cobro).
// Los datos los arma el robot (GET /debitos) con lo que la extensión leyó de EvWeb. Esta página no
// puede leer EvWeb: para actualizar deja un pedido en el almacenamiento y una pestaña de EvWeb lo hace
// (debitos_lector.js), dejando el avance en PROGRESO.
(() => {
  const PEDIDO = 'nivoevweb.debitosPedido';
  const PROGRESO = 'nivoevweb.debitosProgreso';
  const CLAVE_USUARIO = 'nivoevweb.idUsuario';
  const EVWEB = 'https://ama.evweb.com.ar/';
  const POR_PAGINA = 60;

  const ESTADOS = {
    pendiente: 'Pendiente de refacturar',
    sin_cobrar: 'Refacturado, sin cobrar',
    redebitado: 'Refacturado y debitado otra vez',
    recuperado: 'Recuperado',
    aceptado: 'Aceptado (no se refactura)',
  };
  const ORDEN_ESTADOS = ['pendiente', 'sin_cobrar', 'redebitado', 'recuperado', 'aceptado'];

  let datos = null;
  let idUsuario = null;
  let visibles = POR_PAGINA;
  const abiertos = new Set();
  const filtro = { anio: '', os: '', motivo: '', texto: '', paciente: '', estado: '', matricula: '', reclamables: false };
  const SIN_MATRICULA = 'Sin matrícula en el filtro';
  const matriculaDe = (x) => x.matricula || SIN_MATRICULA;
  const SIN_MOTIVO = 'Sin motivo leído'; // la misma categoría que arma el robot (debitos.py)

  const $ = (id) => document.getElementById(id);
  const fmt = new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 });
  const pesos = (n) => `$ ${fmt.format(Math.round(n || 0))}`;
  const norm = (s) => String(s || '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase().trim();
  // la obra social por su nombre entero (como `nombre_os` en el robot): por la primera palabra se juntaban
  // OSPF y OSPE («obra»)
  const familia = (s) => norm(String(s || '').replace(/\.\.\.$/, '')).replace(/[^a-z0-9]+/g, ' ').trim();
  const anioDe = (f) => (/(\d{4})$/.exec(f || '') || [])[1] || '';

  function h(tag, attrs = {}, ...hijos) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'class') el.className = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const hijo of hijos.flat(Infinity)) {
      if (hijo == null || hijo === false) continue;
      el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
    }
    return el;
  }

  function robot(tipo, extra = {}) {
    return new Promise((ok, mal) => {
      chrome.runtime.sendMessage({ tipo, ...extra }, (r) => {
        if (chrome.runtime.lastError) return mal(new Error('La extensión no responde: recargala en chrome://extensions'));
        if (r && r.ok) ok(r.datos);
        else mal(new Error(r ? r.error : 'sin respuesta'));
      });
    });
  }

  function verEnEvweb(id) {
    if (!id) return null;
    const href = idUsuario
      ? `${EVWEB}frmCargaDeIntervencion.aspx?accion=ver&id=${encodeURIComponent(id)}&idUsuario=${encodeURIComponent(idUsuario)}`
      : EVWEB;
    return h('a', { href, target: '_blank', rel: 'noopener', title: idUsuario ? 'Abrir en EvWeb (sólo ver)' : 'Abrí una vez «Cargar intervención» en EvWeb para que la extensión aprenda tu usuario' }, `n.º ${id}`);
  }

  // ---------------------------------------------------------------- globo (hover)
  const globo = $('globo');
  function conGlobo(el, texto) {
    el.setAttribute('aria-label', texto.replace(/\n/g, ' · '));
    el.addEventListener('mousemove', (ev) => {
      globo.textContent = '';
      texto.split('\n').forEach((l, i) => globo.append(i ? h('div', {}, l) : h('strong', {}, l)));
      globo.hidden = false;
      const x = Math.min(ev.clientX + 14, window.innerWidth - globo.offsetWidth - 8);
      globo.style.left = `${x}px`;
      globo.style.top = `${ev.clientY + 16}px`;
    });
    el.addEventListener('mouseleave', () => { globo.hidden = true; });
  }

  // ---------------------------------------------------------------- filtros
  function pasa(x, sin = '') {
    if (sin !== 'anio' && filtro.anio && anioDe(x.fecha_debito) !== filtro.anio) return false;
    if (sin !== 'os' && filtro.os && familia(x.obra_social) !== filtro.os) return false;
    if (sin !== 'motivo' && filtro.motivo && x.categoria !== filtro.motivo) return false;
    if (sin !== 'texto' && filtro.texto && x.clave_texto !== filtro.texto) return false;
    if (sin !== 'estado' && filtro.estado && x.estado !== filtro.estado) return false;
    if (sin !== 'matricula' && filtro.matricula && matriculaDe(x) !== filtro.matricula) return false;
    if (filtro.reclamables && !x.nota) return false;
    if (filtro.paciente) { // busca en el paciente y en el texto del motivo
      const p = norm(`${x.paciente || ''} ${x.motivo || ''}`);
      if (!norm(filtro.paciente).split(/\s+/).every((w) => p.includes(w))) return false;
    }
    return true;
  }

  function nombresOS(items) {
    const porFam = new Map();
    for (const x of items) {
      const f = familia(x.obra_social);
      if (!f) continue;
      const m = porFam.get(f) || new Map();
      m.set(x.obra_social, (m.get(x.obra_social) || 0) + 1);
      porFam.set(f, m);
    }
    const out = new Map();
    for (const [f, m] of porFam) out.set(f, [...m.entries()].sort((a, b) => b[1] - a[1])[0][0]);
    return out;
  }

  function opciones(sel, lista, actual, todos) {
    sel.replaceChildren(h('option', { value: '' }, todos),
      ...lista.map(([v, t]) => h('option', { value: v, selected: v === actual }, t)));
  }

  function armarFiltros() {
    const items = datos.items;
    opciones($('f-anio'), datos.anios.filter((a) => /^\d{4}$/.test(a)).map((a) => [a, a]), filtro.anio, 'Todos');
    const os = nombresOS(items);
    opciones($('f-os'), [...os.entries()].sort((a, b) => a[1].localeCompare(b[1])), filtro.os, 'Todas');
    opciones($('f-motivo'), datos.motivos.map((m) => [m.categoria, `${m.categoria} · ${m.cantidad}`]), filtro.motivo, 'Todas');
    $('f-paciente').value = filtro.paciente;
    $('f-reclamables').checked = filtro.reclamables;
  }

  function chipsEstado() {
    const base = datos.items.filter((x) => pasa(x, 'estado'));
    const cuenta = (e) => base.filter((x) => !e || x.estado === e).length;
    $('f-estado').replaceChildren(...['', ...ORDEN_ESTADOS].map((e) => h('button', {
      class: 'chip', 'aria-pressed': String(filtro.estado === e),
      onclick: () => { filtro.estado = e; visibles = POR_PAGINA; pintar(); },
    }, e ? h('span', { class: `punto p-${e}`, 'aria-hidden': 'true' }) : null,
    `${e ? ESTADOS[e].replace(' (no se refactura)', '') : 'Todos'} · ${cuenta(e)}`)));
  }

  function chipsMatricula() {
    const fila = $('f-matricula');
    // hasta que se lea la matrícula de alguna intervención, la fila no aparece
    fila.hidden = !datos.items.some((x) => x.matricula);
    if (fila.hidden) return;
    const grupos = agrupar(datos.items.filter((x) => pasa(x, 'matricula')), matriculaDe, (x, k) => k)
      .sort((a, b) => (a.clave === SIN_MATRICULA) - (b.clave === SIN_MATRICULA) || b.cantidad - a.cantidad);
    if (filtro.matricula && !grupos.some((g) => g.clave === filtro.matricula)) grupos.push({ clave: filtro.matricula, nombre: filtro.matricula, cantidad: 0, importe: 0, pendiente: 0 });
    const total = grupos.reduce((s, g) => s + g.cantidad, 0);
    const chip = (clave, rotulo, g) => {
      const b = h('button', {
        class: 'chip', 'aria-pressed': String(filtro.matricula === clave),
        onclick: () => { filtro.matricula = clave; visibles = POR_PAGINA; pintar(); },
      }, rotulo);
      if (g) conGlobo(b, `${g.nombre}\n${pesos(g.importe)} debitados en ${g.cantidad} ${g.cantidad === 1 ? 'débito' : 'débitos'}${g.pendiente ? `\n${pesos(g.pendiente)} pendiente de refacturar` : ''}${clave === SIN_MATRICULA ? '\nEvWeb lista estas intervenciones, pero bajo ninguna opción de su filtro «Matrícula»' : ''}`);
      return b;
    };
    fila.replaceChildren(h('span', { class: 'rotulo-fila' }, 'Matrícula'), chip('', `Todas · ${total}`, null),
      ...grupos.map((g) => chip(g.clave, `${g.nombre} · ${g.cantidad}`, g)));
  }

  // ---------------------------------------------------------------- resumen
  function ficha(rotulo, valor, pie, estado, principal) {
    return h('div', { class: `ficha${principal ? ' principal' : ''}` },
      h('div', { class: 'rotulo' }, estado ? h('span', { class: `punto p-${estado}`, 'aria-hidden': 'true' }) : null, rotulo),
      h('div', { class: 'valor' }, valor),
      pie ? h('div', { class: 'pie' }, pie) : null);
  }

  function pintarResumen(items) {
    const suma = (lista) => lista.reduce((s, x) => s + (x.importe || 0), 0);
    const de = (e) => items.filter((x) => x.estado === e);
    // lo cobrado lo calcula el robot por débito: la parte de cada refacturación cobrada que le toca (una que cubre
    // dos débitos se reparte) menos lo que le debitaron a esa refacturación
    const cobrado = items.reduce((s, x) => s + (x.recuperado || 0), 0);
    const reclamables = de('pendiente').filter((x) => x.nota).length;
    const n = (lista) => `${lista.length} ${lista.length === 1 ? 'débito' : 'débitos'}`;
    $('fichas').replaceChildren(
      ficha('Debitado', pesos(suma(items)), n(items), null, true),
      ficha('Pendiente de refacturar', pesos(suma(de('pendiente'))),
        n(de('pendiente')) + (reclamables ? ` · ${reclamables} pediátricos reclamables` : ''), 'pendiente'),
      ficha('Refacturado, sin cobrar', pesos(suma(de('sin_cobrar'))), n(de('sin_cobrar')), 'sin_cobrar'),
      de('redebitado').length
        ? ficha('Refacturado y debitado otra vez', pesos(suma(de('redebitado'))),
          `${n(de('redebitado'))} · la refacturación también se debitó`, 'redebitado') : '',
      ficha('Cobrado al refacturar', pesos(cobrado), `${n(de('recuperado'))} recuperados`, 'recuperado'),
      ficha('Aceptado (pérdida)', pesos(suma(de('aceptado'))), n(de('aceptado')), 'aceptado'));

    const total = suma(items);
    const barra = $('barra');
    if (!total) { barra.replaceChildren(); return; }
    const segs = h('div', { class: 'segmentos', role: 'img', 'aria-label': 'Debitado según en qué quedó cada débito' });
    for (const e of ORDEN_ESTADOS) {
      const v = suma(de(e));
      if (!v) continue;
      const parte = v / total;
      const s = h('div', { class: `segmento s-${e}`, style: `flex: ${parte} 1 0` }, parte >= 0.07 ? `${Math.round(parte * 100)} %` : '');
      conGlobo(s, `${ESTADOS[e]}\n${pesos(v)} · ${de(e).length} débitos · ${Math.round(parte * 100)} % de lo debitado`);
      segs.append(s);
    }
    barra.replaceChildren(segs, h('div', { class: 'leyenda' },
      ORDEN_ESTADOS.filter((e) => suma(de(e))).map((e) => h('span', {}, h('span', { class: `punto p-${e}` }), ESTADOS[e]))));
  }

  function importeDe(s) {
    if (typeof s === 'number') return s;
    const t = String(s || '').replace(/[$\s]/g, '');
    return parseFloat(t.includes(',') ? t.replace(/\./g, '').replace(',', '.') : t) || 0;
  }

  // ---------------------------------------------------------------- gráficos de barras
  function barras(cont, filas, activo, alTocar) {
    if (!filas.length) { cont.replaceChildren(h('div', { class: 'vacio tenue' }, 'Sin débitos con estos filtros.')); return; }
    const max = Math.max(...filas.map((f) => f.importe)) || 1;
    const grilla = h('div', { class: 'barras' });
    for (const f of filas) {
      const pista = h('div', { class: `pista${activo === f.clave ? ' activa' : ''}`, role: 'button', tabindex: '0' },
        h('div', { class: `relleno${f.clave === SIN_MOTIVO ? ' sin-dato' : ''}`, style: `width: calc((100% - 120px) * ${f.importe / max})` }),
        h('span', { class: 'cifra' }, `${pesos(f.importe)} · ${f.cantidad}`));
      const tocar = () => alTocar(activo === f.clave ? '' : f.clave);
      pista.addEventListener('click', tocar);
      pista.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); tocar(); } });
      conGlobo(pista, `${f.nombre}\n${pesos(f.importe)} en ${f.cantidad} ${f.cantidad === 1 ? 'débito' : 'débitos'}${f.extra ? '\n' + f.extra : ''}`);
      grilla.append(h('div', { class: 'nombre', title: f.nombre }, f.nombre), pista);
    }
    cont.replaceChildren(grilla);
  }

  function agrupar(items, clave, nombre) {
    const m = new Map();
    for (const x of items) {
      const k = clave(x);
      const g = m.get(k) || { clave: k, nombre: nombre(x, k), importe: 0, cantidad: 0, pendiente: 0 };
      g.importe += x.importe || 0;
      g.cantidad += 1;
      if (x.estado === 'pendiente') g.pendiente += x.importe || 0;
      m.set(k, g);
    }
    return [...m.values()].sort((a, b) => b.importe - a.importe);
  }

  function pintarGraficos() {
    const conPend = (g) => ({ ...g, extra: g.pendiente ? `${pesos(g.pendiente)} todavía pendiente de refacturar` : null });
    const motivos = agrupar(datos.items.filter((x) => pasa(x, 'motivo')), (x) => x.categoria, (x) => x.categoria).map(conPend)
      .sort((a, b) => (a.clave === SIN_MOTIVO) - (b.clave === SIN_MOTIVO));
    barras($('g-motivos'), motivos, filtro.motivo, (k) => { filtro.motivo = k; visibles = POR_PAGINA; pintar(); });

    // el texto de la obra social, agrupado por igualdad: los 10 de más importe y el resto junto
    let textos = agrupar(datos.items.filter((x) => x.clave_texto && pasa(x, 'texto')), (x) => x.clave_texto, (x) => x.texto_motivo).map(conPend);
    if (textos.length > 11) {
      const resto = textos.slice(10);
      textos = textos.slice(0, 10).concat([{ clave: '__otros', nombre: `Otros ${resto.length} textos`, importe: resto.reduce((s, g) => s + g.importe, 0), cantidad: resto.reduce((s, g) => s + g.cantidad, 0), pendiente: resto.reduce((s, g) => s + g.pendiente, 0) }].map(conPend));
    }
    barras($('g-textos'), textos, filtro.texto, (k) => { if (k === '__otros') return; filtro.texto = k; visibles = POR_PAGINA; pintar(); });

    const nombres = nombresOS(datos.items);
    let os = agrupar(datos.items.filter((x) => pasa(x, 'os')), (x) => familia(x.obra_social), (x, k) => nombres.get(k) || x.obra_social).map(conPend);
    if (os.length > 8) { // más de 8: el resto va junto en «Otras»
      const resto = os.slice(7);
      os = os.slice(0, 7).concat([{ clave: '__otras', nombre: `Otras (${resto.length})`, importe: resto.reduce((s, g) => s + g.importe, 0), cantidad: resto.reduce((s, g) => s + g.cantidad, 0), pendiente: resto.reduce((s, g) => s + g.pendiente, 0) }].map(conPend));
    }
    barras($('g-os'), os, filtro.os, (k) => { if (k === '__otras') return; filtro.os = k; visibles = POR_PAGINA; pintar(); });
  }

  // ---------------------------------------------------------------- qué motivos se refacturan
  const DECISIONES = [['refacturar', 'Se refactura'], ['aceptado', 'Se acepta (pérdida)'], ['segun_caso', 'Según el caso']];
  const DICE = { aceptado: 'se acepta el débito', refacturar: 'se refactura' };
  function pintarDictamenes() {
    const filas = datos.dictamenes || [];
    $('dictamenes').hidden = !filas.length;
    if (!filas.length) return;
    const definidos = filas.filter((f) => f.valor).length;
    const sinDefinir = filas.filter((f) => !f.valor).reduce((s, f) => s + f.importe, 0);
    $('dict-resumen').textContent = ` · ${definidos} de ${filas.length} textos definidos · ${pesos(sinDefinir)} en textos sin definir`;
    const sugeribles = filas.filter((f) => !f.valor && f.sugerencia);
    $('dict-sugerencias').hidden = !sugeribles.length;
    $('dict-sugerencias').textContent = `Usar lo que dice el texto en ${sugeribles.length} ${sugeribles.length === 1 ? 'renglón' : 'renglones'}`;
    $('dict-tabla').replaceChildren(...filas.map((f) => h('div', { class: `dict-fila${f.valor ? ' hecha' : ''}` },
      h('div', { class: 'dict-texto' },
        h('div', {}, f.texto || '(sin texto de la obra social)'),
        f.auditoria ? h('div', { class: 'tenue' }, `Auditoría: ${f.auditoria}`) : null,
        h('div', { class: 'tenue' }, `${f.cantidad} ${f.cantidad === 1 ? 'débito' : 'débitos'} sin refacturar · ${pesos(f.importe)}`
          + (f.sugerencia ? ` · el texto dice: ${DICE[f.sugerencia]}` : ''))),
      h('div', { class: 'dict-opciones', role: 'group', 'aria-label': 'Qué hacer con este motivo' },
        ...DECISIONES.map(([v, t]) => {
          const b = h('button', { class: 'chip', 'aria-pressed': String(f.valor === v) }, t);
          // tocar la opción elegida la borra
          b.addEventListener('click', () => accion(b, () => robot('dictamenes', { datos: { cambios: { [f.clave]: f.valor === v ? null : v } } })));
          return b;
        })))));
  }
  $('dict-sugerencias').addEventListener('click', () => {
    const cambios = Object.fromEntries((datos.dictamenes || []).filter((f) => !f.valor && f.sugerencia).map((f) => [f.clave, f.sugerencia]));
    accion($('dict-sugerencias'), () => robot('dictamenes', { datos: { cambios } }));
  });

  // ---------------------------------------------------------------- un débito
  async function accion(boton, fn) {
    boton.disabled = true;
    try {
      await fn();
      await cargar();
    } catch (e) {
      boton.disabled = false;
      boton.after(h('span', { class: 'tenue', style: 'color: var(--critico)' }, ` ${e.message}`));
    }
  }
  const boton = (texto, clase, fn) => { const b = h('button', { class: clase }, texto); b.addEventListener('click', () => accion(b, fn)); return b; };

  const CONFIANZA = { evweb: 'EvWeb', segura: 'seguro', probable: 'probable', manual: 'a mano' };
  const CONFIANZA_TEXTO = {
    evweb: 'Enlace de EvWeb: la línea de tiempo de la intervención dice que se refacturó en ésta.',
    segura: 'Enlace seguro: mismo paciente, fecha, obra social e importe (o importe con IVA).',
    probable: 'Enlace probable: mismo paciente y misma fecha de cirugía; revisalo.',
    manual: 'Enlace hecho a mano.',
  };
  const DICTAMEN = { aceptado: 'se acepta el débito', rechazado: 'se rechaza el débito', sostenido: 'se sostiene el débito', refacturar: 'se refactura' };

  function lineaDeTiempo(x) {
    const refs = x.refacturadas || [];
    const cirugia = h('li', { class: 'trazo-lleno' }, h('span', { class: 'nodo', 'aria-hidden': 'true' }),
      h('b', {}, 'Cirugía'), h('span', { class: 'dato' }, x.fecha_intervencion || '¿fecha?'),
      h('span', { class: 'dato' }, verEnEvweb(x.id_intervencion)),
      x.matricula ? h('span', { class: 'dato' }, `matrícula ${x.matricula}`) : null);

    const debito = h('li', { class: refs.length ? 'trazo-lleno' : 'trazo-cortado' }, h('span', { class: 'nodo n-debito', 'aria-hidden': 'true' }),
      h('b', {}, 'Débito'), h('span', { class: 'dato' }, `${x.fecha_debito || ''} · ${pesos(x.importe)}`),
      h('span', { class: 'dato', title: x.motivo_leido ? x.categoria : '' }, x.motivo_leido ? (x.texto_motivo || x.categoria) : 'motivo sin leer todavía'),
      x.practica ? h('span', { class: 'dato' }, `${x.practica}${x.practica_como === 'importe' ? ' (deducida del importe)' : ''}`) : null,
      x.sobre_refacturacion ? h('span', { class: 'dato cuidado', title: 'EvWeb marca este débito «Refacturado»: la intervención debitada es una refacturación' },
        'débito de una refacturación',
        (x.origen || []).length ? ` (del débito n.º ${x.origen.map((o) => `${o.id_debito} del ${o.fecha_debito}`).join(', ')})` : '') : null);

    let refact;
    if (refs.length) {
      refact = h('li', { class: refs.every((r) => r.cobrada) ? 'trazo-lleno' : 'trazo-cortado' },
        h('span', { class: 'nodo n-refacturada', 'aria-hidden': 'true' }),
        h('b', {}, 'Refacturada', h('span', { class: `confianza ${x.confianza || ''}`, title: CONFIANZA_TEXTO[x.confianza] || '' }, CONFIANZA[x.confianza] || '')),
        x.refacturada_el ? h('span', { class: 'dato' }, `el ${x.refacturada_el}`) : null,
        refs.map((r) => h('span', { class: 'dato' }, verEnEvweb(r.id),
          r.en_lista === false ? ' · todavía no figura entre las refacturadas'
            : ` · ${pesos(importeDe(r.importe))}${r.facturada ? '' : ' · sin facturar'}`,
          r.debitado ? h('span', { class: 'cuidado' }, ` · debitada ${pesos(r.debitado)}`) : null)));
    } else if (x.estado === 'aceptado') {
      refact = h('li', {}, h('span', { class: 'nodo n-aceptado', 'aria-hidden': 'true' }),
        h('b', {}, 'No se refactura'), h('span', { class: 'dato' }, x.marca === 'aceptado' ? 'lo marcaste vos' : 'la auditoría aceptó el débito'));
    } else {
      refact = h('li', {}, h('span', { class: 'nodo n-falta', 'aria-hidden': 'true' }),
        h('b', {}, 'Refacturación'), h('span', { class: 'dato falta' }, 'Sin refacturar'));
    }

    let cobro;
    if (x.estado === 'recuperado') {
      const falta = x.diferencia != null && x.diferencia > Math.max(1, x.importe * 0.01) ? x.diferencia : 0;
      const conIva = x.recuperado > x.importe * 1.15;
      cobro = h('li', {}, h('span', { class: 'nodo n-cobrada', 'aria-hidden': 'true' }), h('b', {}, 'Cobro'),
        h('span', { class: 'dato bien' }, `Cobrada · ${pesos(x.recuperado)}`),
        conIva ? h('span', { class: 'dato' }, 'incluye IVA') : null,
        falta ? h('span', { class: 'dato cuidado' }, `en parte: faltan ${pesos(falta)}`) : null);
    } else if (x.estado === 'redebitado') {
      cobro = h('li', {}, h('span', { class: 'nodo n-redebitado', 'aria-hidden': 'true' }), h('b', {}, 'Cobro'),
        h('span', { class: 'dato falta' }, 'Nada: la refacturación también se debitó'),
        (x.redebitos || []).map((y) => h('span', { class: 'dato' }, `débito n.º ${y.id_debito} del ${y.fecha_debito} · ${pesos(y.importe)}`)));
    } else if (x.estado === 'sin_cobrar') {
      cobro = h('li', {}, h('span', { class: 'nodo n-sin_cobrar', 'aria-hidden': 'true' }), h('b', {}, 'Cobro'),
        h('span', { class: 'dato cuidado' }, 'Sin cobrar todavía'),
        x.recuperado ? h('span', { class: 'dato' }, `cobrado hasta ahora ${pesos(x.recuperado)}`) : null);
    } else if (x.estado === 'aceptado') {
      cobro = h('li', {}, h('span', { class: 'nodo n-nada', 'aria-hidden': 'true' }), h('b', {}, 'Cobro'),
        h('span', { class: 'dato' }, `Pérdida: ${pesos(x.importe)}`));
    } else {
      cobro = h('li', {}, h('span', { class: 'nodo n-nada', 'aria-hidden': 'true' }), h('b', {}, 'Cobro'), h('span', { class: 'dato' }, '—'));
    }
    return h('ol', { class: 'linea', 'aria-label': 'Recorrido del débito' }, cirugia, debito, refact, cobro);
  }

  function detalle(x) {
    const refs = x.refacturadas || [];
    const ids = refs.map((r) => r.id);
    const d = h('details', { ontoggle: (ev) => { if (ev.target.open) abiertos.add(x.id_debito); else abiertos.delete(x.id_debito); } },
      h('summary', {}, 'Motivo, enlace y acciones'),
      x.motivo_leido ? h('div', { class: 'motivo' }, x.motivo)
        : h('div', { class: 'tenue' }, x.no_se_pudo_leer
          ? `No pude leer el motivo: ${x.no_se_pudo_leer}. Vuelvo a probar en una semana, o antes si cambia en EvWeb.`
          : 'Todavía no leí el motivo: se lee en la próxima actualización.'),
      x.motivo_leido ? h('div', { class: 'tenue' }, `Categoría de EvWeb: ${x.categoria}.`) : null,
      x.dictamen ? h('div', { class: 'tenue' }, `El texto dice: ${DICTAMEN[x.dictamen] || x.dictamen}.`) : null,
      x.decision ? h('div', { class: 'tenue' }, `Para este texto de motivo definiste: ${(DECISIONES.find(([v]) => v === x.decision) || [])[1] || x.decision}.`) : null,
      x.edad != null ? h('div', { class: 'tenue' }, `Edad del paciente según EvWeb: ${x.edad} años.`) : null,
      refs.length ? h('div', { class: 'tenue' }, CONFIANZA_TEXTO[x.confianza] || '') : null,
      (x.candidatas || []).length ? [
        h('div', { class: 'sub' }, 'Otras refacturaciones del mismo paciente'),
        x.candidatas.map((r) => h('div', { class: 'candidata' },
          h('span', {}, verEnEvweb(r.id), ` · ${r.fecha} · ${r.obra_social} · ${pesos(importeDe(r.importe))} · ${r.cobrada ? 'cobrada' : 'sin cobrar'}`),
          boton('Enlazar', 'secundario', () => robot('debitoEnlace', { id: x.id_debito, datos: { refacturadas: [...ids, r.id] } })))),
      ] : null,
      h('div', { class: 'acciones' },
        refs.length && x.confianza !== 'manual'
          ? boton(refs.length > 1 ? 'No son estas refacturaciones' : 'No es esta refacturación', 'secundario',
            () => robot('debitoEnlace', { id: x.id_debito, datos: { refacturadas: [] } })) : null,
        x.confianza === 'manual'
          ? boton('Volver al enlace automático', 'secundario', () => robot('debitoEnlace', { id: x.id_debito, datos: { refacturadas: null } })) : null,
        x.marca
          ? boton('Quitar la marca', 'secundario', () => robot('debitoEstado', { id: x.id_debito, datos: { estado: null } }))
          : x.estado === 'aceptado'
            ? boton('Marcar pendiente (lo voy a pelear)', 'secundario', () => robot('debitoEstado', { id: x.id_debito, datos: { estado: 'pendiente' } }))
            : x.estado === 'pendiente'
              ? boton('Marcar aceptado (no se refactura)', 'secundario', () => robot('debitoEstado', { id: x.id_debito, datos: { estado: 'aceptado' } }))
              : null));
    if (abiertos.has(x.id_debito)) d.open = true;
    return d;
  }

  function tarjeta(x) {
    return h('article', { class: `debito e-${x.estado}` },
      h('div', { class: 'cab' },
        h('div', { class: 'quien' }, h('strong', {}, x.paciente || '¿paciente?'),
          h('div', { class: 'tenue' }, [x.obra_social, `débito n.º ${x.id_debito}`, x.edad != null ? `${x.edad} años` : null,
            x.liquidado === false ? 'EvWeb todavía no lo liquidó' : null].filter(Boolean).join(' · '))),
        h('span', { class: 'monto' }, pesos(x.importe)),
        h('span', { class: 'estado' }, h('span', { class: `punto p-${x.estado}`, 'aria-hidden': 'true' }), ESTADOS[x.estado])),
      lineaDeTiempo(x),
      x.nota ? h('div', { class: 'nota' }, x.nota) : null,
      sugerencia(x),
      detalle(x));
  }

  // EvWeb no tiene un estado «aceptado»: la aceptación está sólo en el texto de la auditoría. Si el texto lo dice y
  // nadie definió todavía ese texto, se ofrece definirlo desde la tarjeta (vale para todos los débitos con el mismo
  // texto, como en la tabla «¿Qué motivos se refacturan?»).
  function sugerencia(x) {
    if (x.estado !== 'pendiente' || x.marca || x.decision || x.sugerencia !== 'aceptado' || !x.clave_dictamen) return null;
    const mismos = datos.items.filter((y) => y.clave_dictamen === x.clave_dictamen && !(y.refacturadas || []).length).length;
    return h('div', { class: 'sugerencia' },
      h('span', {}, 'La auditoría dice que se acepta el débito, pero ese texto todavía no lo definiste. '),
      boton(mismos > 1 ? `Tomarlo como aceptado (${mismos} débitos con este texto)` : 'Tomarlo como aceptado', 'secundario',
        () => robot('dictamenes', { datos: { cambios: { [x.clave_dictamen]: 'aceptado' } } })));
  }

  // ---------------------------------------------------------------- todo
  function pintar() {
    if (!datos) return;
    armarFiltros();
    chipsEstado();
    chipsMatricula();
    pintarDictamenes();
    const base = datos.items.filter((x) => pasa(x, 'estado'));
    pintarResumen(base);
    pintarGraficos();
    const lista = datos.items.filter((x) => pasa(x));
    $('titulo-lista').textContent = lista.length === datos.items.length
      ? `${lista.length} débitos · lo pendiente arriba`
      : `${lista.length} de ${datos.items.length} débitos`;
    $('lista').replaceChildren(...(lista.length ? lista.slice(0, visibles).map(tarjeta)
      : [h('div', { class: 'vacio' }, 'Ningún débito con estos filtros.')]));
    $('mas').hidden = lista.length <= visibles;
    $('mas').textContent = `Mostrar más (${lista.length - visibles} restantes)`;

    const sueltas = datos.refacturadas_sin_debito || [];
    $('sueltas').hidden = !sueltas.length;
    $('sueltas-titulo').textContent = sueltas.length === 1 ? '1 refacturación sin débito enlazado' : `${sueltas.length} refacturaciones sin débito enlazado`;
    $('sueltas-lista').replaceChildren(...sueltas.map((r) => h('div', { class: 'suelta' },
      h('span', {}, h('strong', {}, r.paciente), ` · ${r.fecha} · ${r.obra_social} · ${pesos(importeDe(r.importe))}`),
      h('span', {}, r.cobrada ? 'cobrada' : 'sin cobrar', ' · ', verEnEvweb(r.id)))));

    const aviso = $('aviso');
    const avisos = [];
    if (!datos.items.length) avisos.push('Todavía no leí tus débitos. Tocá «Actualizar desde EvWeb»: la primera vez lee el motivo de cada débito (unos 2 minutos para 400) y podés seguir usando EvWeb mientras tanto.');
    else if (datos.sin_motivo) avisos.push(`A ${datos.sin_motivo === 1 ? '1 débito le falta' : `${datos.sin_motivo} débitos les falta`} el motivo: se ${datos.sin_motivo === 1 ? 'lee' : 'leen'} en la próxima actualización.`);
    aviso.hidden = !avisos.length;
    aviso.replaceChildren(avisos.join(' '));
    if (datos.items.length && datos.sin_motivo && filtro.motivo !== SIN_MOTIVO) {
      aviso.append(' ', h('button', { class: 'enlace', type: 'button', onclick: () => {
        filtro.motivo = SIN_MOTIVO; visibles = POR_PAGINA; pintar();
        $('lista').scrollIntoView({ behavior: 'smooth', block: 'start' });
      } }, datos.sin_motivo === 1 ? 'Ver cuál' : 'Ver cuáles'));
    }
  }

  function leidoTexto() {
    const l = (datos && datos.leido) || {};
    if (!l.debitos) return 'Nunca se leyó de EvWeb.';
    const d = new Date(l.debitos);
    return `Leído de EvWeb el ${d.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit' })} a las ${d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false })}.`;
  }

  async function cargar() {
    const y = window.scrollY;
    try {
      datos = await robot('debitos');
    } catch (e) {
      $('aviso').hidden = false;
      $('aviso').textContent = e.message;
      return;
    }
    pintar();
    window.scrollTo(0, y);
    if (!corriendo()) mostrarProgreso(null);
  }

  // ---------------------------------------------------------------- actualizar desde EvWeb
  let ultimoProgreso = null;
  let ritmo = null;
  let esperaPedido = null;
  const corriendo = () => ultimoProgreso && /^(lista|detalle|refacturadas|matriculas|lineas)$/.test(ultimoProgreso.etapa) && Date.now() - ultimoProgreso.cuando < 90000;

  function mostrarProgreso(p) {
    const el = $('progreso');
    el.classList.remove('error');
    if (!p) { el.textContent = leidoTexto(); $('actualizar').disabled = false; return; }
    $('actualizar').disabled = corriendo();
    if ((p.etapa === 'detalle' || p.etapa === 'lineas') && p.total) {
      // el ritmo real de EvWeb, medido desde que empezó esta etapa (el 19/11: 0,07 s por línea, 0,4 s por detalle)
      if (!ritmo || ritmo.etapa !== p.etapa || p.hechos < ritmo.hechos) ritmo = { etapa: p.etapa, hechos: p.hechos, cuando: p.cuando };
      const porPedido = p.hechos - ritmo.hechos >= 3 ? (p.cuando - ritmo.cuando) / 1000 / (p.hechos - ritmo.hechos) : (p.etapa === 'lineas' ? 0.1 : 0.4);
      const min = Math.ceil(((p.total - p.hechos) * porPedido) / 60);
      const que = p.etapa === 'lineas' ? 'la línea de tiempo de cada intervención' : 'el motivo de cada débito';
      el.textContent = `Leyendo ${que}: ${p.hechos} de ${p.total} (falta ${min <= 1 ? 'menos de un minuto' : `unos ${min} minutos`}). Podés seguir usando EvWeb; si recargás o cerrás esa pestaña, la retoma otra.`;
    } else if (p.etapa === 'error') {
      el.classList.add('error');
      el.textContent = `No pude leer EvWeb: ${p.texto}`;
    } else if (p.etapa === 'listo') {
      el.textContent = leidoTexto();
    } else {
      el.textContent = p.texto || '';
    }
  }

  // si la pestaña que leía se cerró y nadie la retomó, el botón no queda trabado
  setInterval(() => { if (ultimoProgreso && !corriendo() && $('actualizar').disabled) mostrarProgreso(null); }, 5000);

  $('actualizar').addEventListener('click', async () => {
    const cuando = Date.now();
    $('actualizar').disabled = true;
    $('progreso').classList.remove('error');
    $('progreso').textContent = 'Pidiéndole la lectura a la pestaña de EvWeb…';
    await chrome.storage.local.set({ [PEDIDO]: { cuando } });
    clearTimeout(esperaPedido);
    esperaPedido = setTimeout(async () => {
      if (ultimoProgreso && ultimoProgreso.cuando > cuando) return; // alguna pestaña lo tomó
      await chrome.tabs.create({ url: EVWEB, active: true });
      $('progreso').textContent = 'No había EvWeb abierto: lo abrí en otra pestaña. Si te pide iniciar sesión, iniciala y la lectura arranca sola.';
      $('actualizar').disabled = false;
    }, 6000);
  });

  chrome.storage.onChanged.addListener((cambios, area) => {
    if (area !== 'local') return;
    if (cambios[CLAVE_USUARIO]) idUsuario = cambios[CLAVE_USUARIO].newValue || null;
    if (!cambios[PROGRESO] || !cambios[PROGRESO].newValue) return;
    const p = cambios[PROGRESO].newValue;
    const antes = ultimoProgreso;
    ultimoProgreso = p;
    mostrarProgreso(p);
    // se ven los débitos nuevos apenas se leyó la lista, y después de a tandas
    if (p.etapa === 'listo' || p.etapa === 'error'
      || (p.etapa === 'detalle' && (!antes || antes.etapa !== 'detalle' || (p.hechos && p.hechos % 40 === 0)))) cargar();
  });

  // ---------------------------------------------------------------- filtros: eventos
  $('f-anio').addEventListener('change', (e) => { filtro.anio = e.target.value; visibles = POR_PAGINA; pintar(); });
  $('f-os').addEventListener('change', (e) => { filtro.os = e.target.value; visibles = POR_PAGINA; pintar(); });
  $('f-motivo').addEventListener('change', (e) => { filtro.motivo = e.target.value; visibles = POR_PAGINA; pintar(); });
  $('f-reclamables').addEventListener('change', (e) => { filtro.reclamables = e.target.checked; visibles = POR_PAGINA; pintar(); });
  let espera = null;
  $('f-paciente').addEventListener('input', (e) => {
    clearTimeout(espera);
    espera = setTimeout(() => { filtro.paciente = e.target.value; visibles = POR_PAGINA; pintar(); $('f-paciente').focus(); }, 250);
  });
  $('mas').addEventListener('click', () => { visibles += POR_PAGINA; pintar(); });

  (async () => {
    const g = await chrome.storage.local.get([CLAVE_USUARIO, PROGRESO]);
    idUsuario = g[CLAVE_USUARIO] || null;
    ultimoProgreso = g[PROGRESO] || null;
    await cargar();
    if (corriendo()) mostrarProgreso(ultimoProgreso);
  })();
})();
