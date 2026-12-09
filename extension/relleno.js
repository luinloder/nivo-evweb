// El botón «NIVO» en «Cargar intervención» de EvWeb. Pide los casos al robot (por fondo.js),
// rellena el formulario por medio de principal.js, adjunta los PDF y deja todo para que
// Arturo revise y toque «Finalizar carga de intervención». Nunca toca ese botón.
//
// Lo que no sabe resolver (obra social, sanatorio, matrícula o práctica nuevas) lo pregunta
// en el panel, y lo que Arturo elige se guarda en el robot: la próxima vez va solo.
(() => {
  if (window.__nivoEvwebRelleno) return;
  if (!document.getElementById('body_cboObraSocial')) return; // no es el formulario de carga

  // El sanatorio de una intervención que Arturo abre (ver o editar) se le pasa al robot: es la institución de las
  // cargadas a mano, que la lista de EvWeb no trae, para el listado de documentación faltante. Se lee de la página
  // que ya está abierta, sin pedirle nada a EvWeb: el 09/12/2026 pedir el modo «ver» por fetch dejó trabada la
  // sesión de Arturo unos 5 minutos (EvWeb atiende de a un pedido por sesión).
  (() => {
    const p = new URLSearchParams(location.search);
    const id = [...p.entries()].find(([k]) => /^(id|idintervencion)$/i.test(k));
    const s = document.getElementById('body_cboSanatorios');
    const o = s && s.selectedOptions && s.selectedOptions[0];
    if (!id || !/^\d+$/.test(id[1]) || !o || !o.value) return;
    try {
      chrome.runtime.sendMessage({ tipo: 'sanatorios', datos: { sanatorios: { [id[1]]: { id: o.value, texto: o.textContent.trim() } } } },
        () => void chrome.runtime.lastError);
    } catch (e) { /* extensión recargada */ }
  })();

  // «agregar»: rellenar una intervención nueva. «editar»: subir a una ya cargada los documentos
  // que llegaron después (protocolo quirúrgico, SISAO).
  const MODO = /accion=agregar/i.test(location.search) ? 'agregar' : /accion=editar/i.test(location.search) ? 'editar' : null;
  if (!MODO) return;
  window.__nivoEvwebRelleno = true;

  const SALTEAR = { saltear: true };
  const CLAVE_REANUDAR = 'nivoevweb.reanudar';
  const CLAVE_FINALIZADO = 'nivoevweb.finalizado';
  class Cancelado extends Error {}
  let activo = null; // el caso que se rellenó en esta página: {id, titulo, practica}
  let vigilando = false;

  // ------------------------------------------------------------------ comunicación
  let contador = 0;
  const esperando = new Map();
  window.addEventListener('message', (ev) => {
    if (ev.source !== window || !ev.data || ev.data.nivoevweb !== 'respuesta') return;
    const f = esperando.get(ev.data.n);
    if (f) {
      esperando.delete(ev.data.n);
      f(ev.data);
    }
  });

  function pagina(accion, datos, ms = 60000) {
    return new Promise((ok, mal) => {
      const n = ++contador;
      const reloj = setTimeout(() => {
        esperando.delete(n);
        mal(new Error(`EvWeb no respondió (${accion})`));
      }, ms);
      esperando.set(n, (r) => {
        clearTimeout(reloj);
        if (r.ok) ok(r.resultado);
        else mal(new Error(r.error));
      });
      window.postMessage({ nivoevweb: 'pedido', n, accion, datos }, location.origin);
    });
  }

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

  // ------------------------------------------------------------------ texto y parecido
  const norm = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase().replace(/[^0-9a-z]+/g, ' ').trim();
  const claveCodigo = (s) => String(s || '').replace(/[^0-9A-Za-z]/g, '').toUpperCase();
  const sinCodigo = (t) => String(t || '').replace(/^\s*[\w.-]+\s+-\s+/, '');
  // Palabras que no distinguen: «Clínica Prueba» no se parece a toda clínica por decir «clínica».
  const RUIDO = new Set(['de', 'del', 'la', 'el', 'los', 'las', 'y', 'sa', 'srl', 'obra', 'social', 'os',
    'clinica', 'cl', 'sanatorio', 'hospital', 'hosp', 'hsp', 'instituto', 'centro', 'privado', 'privada']);
  const fichas = (s) => norm(s).split(' ').filter((w) => w.length > 1 && !RUIDO.has(w));

  function parecido(a, b) {
    const A = fichas(a);
    const B = fichas(b);
    if (!A.length || !B.length) return 0;
    const coinciden = A.filter((x) => B.some((y) => y === x || y.startsWith(x) || x.startsWith(y))).length;
    return coinciden / Math.min(A.length, B.length) + (norm(b).includes(norm(a)) ? 0.5 : 0);
  }

  const elemento = (id) => document.getElementById(id); // el panel de EvWeb se redibuja: buscar siempre de nuevo
  const opciones = (id) => [...elemento(id).options].filter((o) => o.value)
    .map((o) => ({ id: o.value, texto: o.text.trim() }));
  const existe = (id, valor) => !!valor && opciones(id).some((o) => o.id === String(valor));

  function candidatos(id, principal, secundario) {
    return opciones(id)
      .map((o) => ({ ...o, p: parecido(principal, sinCodigo(o.texto)) + 0.3 * parecido(secundario, sinCodigo(o.texto)) }))
      .filter((o) => o.p > 0.3)
      .sort((a, b) => b.p - a.p)
      .slice(0, 6)
      .map(({ id: i, texto }) => ({ id: i, texto }));
  }

  // ------------------------------------------------------------------ panel
  const anfitrion = document.createElement('div');
  anfitrion.id = 'nivoevweb-panel';
  const raiz = anfitrion.attachShadow({ mode: 'closed' });
  raiz.innerHTML = `
    <style>
      :host { all: initial; }
      [hidden] { display: none !important; }
      * { box-sizing: border-box; font-family: system-ui, "Segoe UI", Roboto, sans-serif; }
      .pastilla { position: fixed; right: 16px; bottom: 16px; z-index: 2147483000; border: 0; border-radius: 999px;
        padding: 9px 14px; background: #1565c0; color: #fff; font-size: 13px; font-weight: 600; cursor: pointer;
        box-shadow: 0 2px 10px rgba(0,0,0,.25); }
      .pastilla.alerta { background: #b26a00; }
      .panel { position: fixed; right: 16px; bottom: 16px; z-index: 2147483001; width: 380px; max-height: 78vh;
        display: flex; flex-direction: column; background: #fff; color: #1f2933; border-radius: 10px;
        box-shadow: 0 6px 28px rgba(0,0,0,.28); font-size: 13px; line-height: 1.4; overflow: hidden; }
      .cabeza { display: flex; align-items: center; justify-content: space-between; padding: 10px 14px;
        background: #1565c0; color: #fff; font-weight: 600; }
      .cabeza button { background: transparent; border: 0; color: #fff; font-size: 18px; cursor: pointer; line-height: 1; }
      .cuerpo { padding: 12px 14px; overflow-y: auto; }
      h3 { margin: 10px 0 4px; font-size: 14px; }
      p { margin: 4px 0 8px; }
      .tenue { color: #616e7c; font-size: 12px; }
      .caso { border: 1px solid #e4e7eb; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; }
      .caso .linea1 { font-weight: 600; }
      .caso .falta { color: #8a5300; font-size: 12px; margin-top: 3px; }
      button.primario, button.secundario, button.opcion { font-size: 13px; border-radius: 6px; cursor: pointer; }
      button.primario { background: #1565c0; color: #fff; border: 0; padding: 6px 12px; margin-top: 6px; }
      button.primario:disabled { background: #9aa5b1; cursor: default; }
      button.secundario { background: #fff; color: #1565c0; border: 1px solid #1565c0; padding: 5px 11px; margin: 6px 6px 0 0; }
      button.opcion { display: block; width: 100%; text-align: left; background: #f5f7fa; border: 1px solid #e4e7eb;
        padding: 6px 9px; margin: 4px 0; color: #1f2933; }
      button.opcion:hover { background: #e3f0ff; border-color: #90c2ff; }
      input[type=search] { width: 100%; padding: 6px 8px; border: 1px solid #cbd2d9; border-radius: 6px; font-size: 13px; margin: 4px 0; }
      ul.registro { list-style: none; padding: 0; margin: 0 0 6px; }
      ul.registro li { padding: 2px 0; }
      .ok { color: #1b7a3a; } .aviso { color: #8a5300; } .error { color: #b3261e; } .curso { color: #1565c0; }
      .caja-aviso { background: #fff8e6; border: 1px solid #f3d38a; border-radius: 8px; padding: 8px 10px; margin: 8px 0; }
      .caja-ok { background: #ecf8ef; border: 1px solid #a6dcb6; border-radius: 8px; padding: 8px 10px; margin: 8px 0; }
    </style>
    <button class="pastilla" hidden>NIVO</button>
    <div class="panel" hidden>
      <div class="cabeza"><span>NIVO → EvWeb</span><button title="Cerrar">×</button></div>
      <div class="cuerpo"></div>
    </div>`;
  document.body.appendChild(anfitrion);
  const pastilla = raiz.querySelector('.pastilla');
  const panel = raiz.querySelector('.panel');
  const cuerpo = raiz.querySelector('.cuerpo');
  let ocupado = false;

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

  function abrir() { panel.hidden = false; pastilla.hidden = true; }
  function cerrar() { panel.hidden = true; pastilla.hidden = false; }
  let vistaPorDefecto = () => mostrarLista(); // en «Editar», el panel del caso abierto
  pastilla.addEventListener('click', () => { abrir(); if (!ocupado) vistaPorDefecto(); });
  raiz.querySelector('.cabeza button').addEventListener('click', cerrar);

  // ------------------------------------------------------------------ lista de casos
  async function actualizarPastilla() {
    try {
      const { casos } = await robot('casos');
      pastilla.textContent = casos.length ? `NIVO · ${casos.length}` : 'NIVO';
      pastilla.classList.remove('alerta');
      return casos;
    } catch (e) {
      pastilla.textContent = 'NIVO ⚠';
      pastilla.classList.add('alerta');
      throw e;
    } finally {
      if (panel.hidden) pastilla.hidden = false;
    }
  }

  async function mostrarLista() {
    cuerpo.replaceChildren(h('p', { class: 'tenue' }, 'Buscando casos en el robot…'));
    let casos;
    try {
      casos = await actualizarPastilla();
    } catch (e) {
      cuerpo.replaceChildren(
        h('div', { class: 'caja-aviso' }, e.message),
        h('button', { class: 'secundario', onclick: mostrarLista }, 'Reintentar'));
      return;
    }
    if (!casos.length) {
      cuerpo.replaceChildren(h('p', {}, 'No hay casos pendientes. Exportá el caso en NIVO (a Descargas) y en unos segundos aparece acá.'),
        h('button', { class: 'secundario', onclick: mostrarLista }, 'Actualizar'));
      return;
    }
    cuerpo.replaceChildren(
      h('p', { class: 'tenue' }, 'Elegí el caso. Relleno el formulario y adjunto los PDF; vos revisás y tocás «Finalizar carga de intervención».'),
      ...casos.map((c) => h('div', { class: 'caso' },
        h('div', { class: 'linea1' }, `${c.fecha_evweb || '¿fecha?'} · ${c.paciente || c.iniciales}`),
        h('div', { class: 'tenue' }, [c.obra_social || 'sin obra social', c.institucion, c.practica].filter(Boolean).join(' · ')),
        c.faltan.length ? h('div', { class: 'falta' }, 'Falta: ' + c.faltan.join(' · ')) : null,
        h('button', { class: 'primario', onclick: (ev) => rellenar(c, ev.target) }, 'Rellenar'))),
      h('button', { class: 'secundario', onclick: mostrarLista }, 'Actualizar'));
  }

  // ------------------------------------------------------------------ progreso
  let registro;
  let zona;
  let lineas = [];
  let notas = [];

  function prepararProgreso(titulo) {
    lineas = [];
    notas = [];
    registro = h('ul', { class: 'registro' });
    zona = h('div');
    cuerpo.replaceChildren(h('h3', {}, titulo), registro, zona);
  }
  function linea(texto, clase = 'ok', icono = '✓') {
    lineas.push({ texto, clase, icono });
    registro.append(h('li', { class: clase }, `${icono} ${texto}`));
    cuerpo.scrollTop = cuerpo.scrollHeight;
  }
  function enCurso(texto) {
    zona.replaceChildren(h('p', { class: 'curso' }, `… ${texto}`));
  }
  function nota(texto) {
    notas.push(texto);
    linea(texto, 'aviso', '⚠');
  }
  function avisosDeEvweb(r, que) {
    if (r && r.avisos && r.avisos.length) nota(`${que}: EvWeb dijo «${r.avisos.join(' ')}»`);
    if (r && r.error) nota(`${que}: ${r.error}`);
  }

  // Un selector en el panel. Devuelve {id, texto}, SALTEAR o null (cancelar).
  function elegir({ titulo, explicacion, sugeridas = [], todas = null, buscar = null, saltear = false }) {
    return new Promise((resolver) => {
      const lista = h('div');
      const pintar = (items, vacio) => {
        lista.replaceChildren(...items.slice(0, 40).map((o) => h('button', { class: 'opcion', onclick: () => resolver(o) }, o.texto)));
        if (!items.length) lista.append(h('p', { class: 'tenue' }, vacio || 'Sin resultados.'));
      };
      pintar(sugeridas, buscar ? 'Escribí el código o parte de la descripción.' : 'Escribí para buscar.');
      const filtro = h('input', { type: 'search', placeholder: buscar ? 'Buscar en EvWeb (código o descripción)' : 'Buscar…' });
      let reloj;
      filtro.addEventListener('input', () => {
        clearTimeout(reloj);
        const t = filtro.value.trim();
        if (!t) return pintar(sugeridas);
        reloj = setTimeout(async () => {
          if (buscar) {
            if (t.length < 2) return;
            try { pintar(await buscar(t)); } catch (e) { lista.replaceChildren(h('p', { class: 'error' }, e.message)); }
          } else {
            pintar((todas || []).filter((o) => norm(o.texto).includes(norm(t))));
          }
        }, buscar ? 350 : 60);
      });
      zona.replaceChildren(
        h('div', { class: 'caja-aviso' }, h('strong', {}, titulo), h('p', {}, explicacion), filtro, lista,
          h('div', {},
            saltear ? h('button', { class: 'secundario', onclick: () => resolver(SALTEAR) }, 'Saltear') : null,
            h('button', { class: 'secundario', onclick: () => resolver(null) }, 'Cancelar'))));
      filtro.focus();
    });
  }

  async function aprender(c, datos) {
    try { await robot('aprender', { id: c.id, datos }); } catch (e) { /* no frena el relleno */ }
  }

  // ------------------------------------------------------------------ el relleno
  async function rellenar(resumen, boton) {
    if (ocupado) return;
    ocupado = true;
    if (boton) boton.disabled = true;
    prepararProgreso(`${resumen.fecha_evweb || ''} · ${resumen.paciente || resumen.iniciales}`);
    try {
      enCurso('Pidiendo el caso al robot');
      const c = await robot('caso', { id: resumen.id });
      activo = { id: c.id, titulo: cuerpo.querySelector('h3').textContent, practica: c.practica || '' };
      const os = await ponerObraSocial(c);
      c.osEvweb = os.texto;
      activo.osep = esOsep(c);
      await ponerDatos(c);
      await ponerSanatorio(c);
      await ponerMatricula(c);
      await ponerPracticas(c, os);
      await ponerEV(c, os);
      await dejarSinEnviar();
      await avisosDeDebitos(c);
      avisosDeDocumentacion(c);
      if (c.archivos.length) {
        await adjuntarYSubir(c); // la página se recarga y el relleno sigue en reanudar()
        return;
      }
      nota('No hay PDF para adjuntar');
      mostrarFinal(c.id);
    } catch (e) {
      ocupado = false;
      if (e instanceof Cancelado) {
        zona.replaceChildren(h('p', {}, 'Relleno cancelado. Lo que ya puse quedó en el formulario.'),
          h('button', { class: 'secundario', onclick: mostrarLista }, 'Volver a la lista'));
      } else {
        linea(e.message, 'error', '✗');
        zona.replaceChildren(h('button', { class: 'secundario', onclick: mostrarLista }, 'Volver a la lista'));
      }
    }
  }

  async function ponerObraSocial(c) {
    enCurso('Obra social');
    const ID = 'body_cboObraSocial';
    let os = c.sugerido.obra_social;
    if (!existe(ID, os && os.id)) {
      os = await elegir({
        titulo: 'Obra social',
        explicacion: `En NIVO: «${c.obra_social || 'sin dato'}»${c.institucion ? ` · ${c.institucion}` : ''}. Elegí la de EvWeb; la próxima vez la pongo sola.`,
        sugeridas: candidatos(ID, c.obra_social, c.institucion),
        todas: opciones(ID),
      });
      if (!os) throw new Cancelado();
      await aprender(c, { tipo: 'obra_social', valor: os });
    }
    enCurso('Obra social (EvWeb recarga el formulario)');
    if (elemento(ID).value !== os.id) {
      avisosDeEvweb(await pagina('ponerConPostback', { campo: ID, valor: os.id }), 'Obra social');
    }
    if (elemento(ID).value !== os.id) throw new Error('EvWeb no tomó la obra social');
    linea(`Obra social: ${os.texto}`);
    return os;
  }

  async function poner(campo, valor) {
    if (valor == null || valor === '') return false;
    await pagina('poner', { campo, valor: String(valor) });
    return true;
  }

  async function ponerDatos(c) {
    enCurso('Fecha, horario y paciente');
    if (!(await poner('body_txtFecha_txtCalendario', c.fecha_evweb))) nota('Fecha: no la encontré en el protocolo');
    const [hi, mi] = (c.inicio || '').split(':');
    const [hf, mf] = (c.fin || '').split(':');
    if (hi && mi && hf && mf) {
      await poner('body_cboHora', hi.padStart(2, '0'));
      await poner('body_cboMinutos', mi.padStart(2, '0'));
      await poner('body_cboHoraFin', hf.padStart(2, '0'));
      await poner('body_cboMinutosFin', mf.padStart(2, '0'));
      linea(`Horario de anestesia: ${c.inicio} → ${c.fin}`);
      if (c.mas_de_5_horas) {
        await pagina('poner', { campo: 'body_chkMas5Horas', marcar: true });
        nota('Más de 5 horas: lo tildé por el horario de anestesia, y EvWeb suma la práctica M5H. Revisalo');
      }
    } else {
      nota('Horario: el protocolo no trae el de la anestesia completo');
    }
    await poner('body_txtNombreApellido', c.paciente);
    if (c.edad != null) {
      await poner('body_txtEdad', c.edad);
      await poner('body_cboTipoEdad', c.edad_unidad || 'Anio');
    } else {
      nota('Edad: no la encontré (EvWeb la pide antes de agregar prácticas)');
    }
    if (c.documento) {
      await poner('body_cboTipoDNI', 'DNI');
      await poner('body_txtDni', c.documento);
    } else {
      nota(c.documento_nivo ? 'DNI: NIVO trae una historia clínica, no un DNI. Completalo' : 'DNI: falta');
    }
    linea('Paciente, edad y documento');
    if (await poner('body_txtCirujano', c.cirujanos)) linea('Cirujano'); else nota('Cirujano: falta');
    if (await poner('body_txtAfiliado', c.afiliado)) linea('N.º de afiliado'); else nota('N.º de afiliado: falta');
    // Sólo OSEP pide autorización (y el documento SISAO): Arturo, 17/11.
    if (await poner('body_txtInternacion', c.autorizacion)) linea('N.º de autorización');
    else if (esOsep(c)) nota('OSEP: falta el n.º de autorización');
  }

  const esOsep = (c) => norm(`${c.obra_social || ''} ${c.osEvweb || ''}`).split(' ').includes('osep');

  // Arturo deja las intervenciones sin enviar hasta tener toda la documentación (suele faltar el
  // protocolo quirúrgico). EvWeb trae «¿Enviar a la asociación?» prendido: se apaga.
  async function dejarSinEnviar() {
    const el = elemento('body_on_off');
    if (!el) return;
    if (el.checked) await pagina('poner', { campo: 'body_on_off', marcar: false });
  }

  // Lo aprendido de los débitos: el recargo pediátrico (NAM, Generalidades §4: de los 29 días a los 14 años) y por
  // qué debitó antes esta obra social. Sólo avisa; no cambia nada de lo cargado.
  const EDAD_MAXIMA_PEDIATRICA = 14;
  async function avisosDeDebitos(c) {
    try {
      const anios = c.edad == null ? null : c.edad_unidad === 'Anio' ? Number(c.edad) : 0; // meses o días: menor de un año
      const pediatrica = (await pagina('practicasCargadas')).some((p) => /pediat/.test(norm(p.descripcion)));
      if (anios != null && !Number.isNaN(anios)) {
        if (pediatrica && anios > EDAD_MAXIMA_PEDIATRICA) {
          nota(`Está cargado el recargo pediátrico y el paciente tiene ${anios} años: el NAM lo da hasta los ${EDAD_MAXIMA_PEDIATRICA}, lo van a debitar`);
        } else if (!pediatrica && anios <= EDAD_MAXIMA_PEDIATRICA) {
          nota(`Paciente de ${anios < 1 ? 'menos de un año' : `${anios} años`}: ¿corresponde el recargo pediátrico (NAM: hasta los ${EDAD_MAXIMA_PEDIATRICA} años)? No lo veo cargado`);
        }
      }
      const h2 = (c.sugerido && c.sugerido.historial_os) || [];
      if (h2.length) {
        const top = h2.slice(0, 3).map((m) => `${m.categoria} (${m.cantidad})`).join(', ');
        linea(`Esta obra social te debitó en los últimos 2 años por: ${top}`, 'tenue', 'ℹ');
      }
    } catch (e) { /* los avisos no frenan el relleno */ }
  }

  function avisosDeDocumentacion(c) {
    const falta = (c.documentacion && c.documentacion.falta) || [];
    if (falta.length) {
      linea(`Queda sin enviar: falta ${falta.join(', ')}. Mandale la foto al bot cuando lo tengas`, 'tenue', 'ℹ');
    } else {
      linea('Llegó toda la documentación. Queda sin enviar: si está todo bien, prendé «¿Enviar a la asociación?»', 'tenue', 'ℹ');
    }
  }

  // Qué documentos ya están en EvWeb: por el nombre («NIVO_<tipo>_», también los combinados
  // «NIVO_preanestesico-protocolo_») o por cómo se clasificaron (los que subió Arturo a mano).
  const TIPO_POR_CLASE = { 'evaluacion anestesiologica': 'preanestesico', 'protocolo anestesico': 'protocolo',
    'protocolo quirurgico': 'quirurgico', sisao: 'sisao' };
  async function tiposEnEvweb() {
    const { archivos } = await pagina('archivosSubidos');
    const tipos = new Set();
    for (const a of archivos) {
      const m = /^NIVO_([a-z-]+)_/.exec(a.nombre);
      if (m) m[1].split('-').forEach((t) => tipos.add(t));
      const t = TIPO_POR_CLASE[norm(a.clase)];
      if (t) tipos.add(t);
    }
    return { tipos, archivos };
  }

  async function avisarSubidos(id, archivos) {
    const nombres = archivos.map((a) => a.nombre).filter((n) => /^NIVO_/.test(n));
    if (nombres.length) {
      try { await robot('subidos', { id, datos: { nombres } }); } catch (e) { /* no frena */ }
    }
  }

  async function ponerSanatorio(c) {
    enCurso('Sanatorio');
    const ID = 'body_cboSanatorios';
    let san = c.sugerido.sanatorio;
    if (!existe(ID, san && san.id)) {
      san = await elegir({
        titulo: 'Sanatorio',
        explicacion: `En NIVO: «${c.institucion || 'sin dato'}». Elegí el de EvWeb; la próxima vez lo pongo solo.`,
        sugeridas: candidatos(ID, c.institucion),
        todas: opciones(ID),
        saltear: true,
      });
      if (!san) throw new Cancelado();
      if (san !== SALTEAR) await aprender(c, { tipo: 'sanatorio', valor: san });
    }
    if (san === SALTEAR) return nota('Sanatorio: sin elegir');
    await poner(ID, san.id);
    linea(`Sanatorio: ${san.texto}`);
  }

  async function ponerMatricula(c) {
    enCurso('Matrícula');
    const ID = 'body_cboMatriculas';
    let mat = c.sugerido.matricula;
    if (!existe(ID, mat && mat.id) && c.matricula) {
      const exactas = opciones(ID).filter((o) => o.texto.split(' - ')[0].replace(/\D/g, '') === c.matricula);
      mat = exactas.length === 1 ? exactas[0] : null;
    }
    if (!existe(ID, mat && mat.id)) {
      mat = await elegir({
        titulo: 'Matrícula',
        explicacion: c.matricula ? `En el protocolo: ${c.matricula}. ¿Cuál es en EvWeb?` : 'El protocolo no trae la matrícula. ¿Cuál es en EvWeb?',
        sugeridas: opciones(ID),
        todas: opciones(ID),
        saltear: true,
      });
      if (!mat) throw new Cancelado();
      if (mat !== SALTEAR) await aprender(c, { tipo: 'matricula', valor: mat });
    }
    if (mat === SALTEAR) return nota('Matrícula: sin elegir');
    await poner(ID, mat.id);
    linea(`Matrícula: ${mat.texto}`);
  }

  function porcentajeEvweb(p) {
    if (p == null || p === '') return '';
    const n = parseFloat(String(p).replace(',', '.'));
    return Number.isFinite(n) ? String(Math.round(n)) : '';
  }

  // Sin códigos en NIVO (lo más común): las prácticas que Arturo cargó la vez anterior para el
  // mismo texto de «Práctica realizada» y la misma obra social.
  async function ponerPracticasAprendidas(c, os) {
    const todas = (c.sugerido && c.sugerido.practicas_texto) || [];
    let fuente = todas.find((a) => a.os_id === os.id);
    const deOtra = !fuente && todas.length > 0;
    if (deOtra) fuente = todas[0];
    if (!fuente) {
      nota(`Prácticas: NIVO no trae códigos. Agregalas en EvWeb; cuando la guardes, aprendo cuáles van con «${c.practica || 'esta práctica'}»`);
      return;
    }
    linea(`Prácticas para «${c.practica}»: las que cargaste la vez anterior${deOtra ? ' con otra obra social' : ''}`);
    for (const p of fuente.practicas) {
      enCurso(`Práctica ${p.codigo}`);
      const encontradas = await pagina('buscarPractica', { texto: p.codigo, idObraSocial: os.id });
      const exactas = encontradas.filter((r) => claveCodigo(r.texto.split(' - ')[0]) === claveCodigo(p.codigo));
      if (exactas.length !== 1) {
        nota(`Práctica ${p.codigo} (${p.descripcion}): no la encuentro para ${os.texto}. Agregala a mano`);
        continue;
      }
      await agregarPractica(exactas[0], p.codigo, porcentajeEvweb(p.porcentaje));
    }
    if (deOtra) nota('Prácticas: las tomé de un caso con otra obra social. Revisalas');
  }

  // Agrega una práctica de EvWeb ({id, texto}) y le pone el porcentaje.
  async function agregarPractica(pr, etiqueta, pct) {
    const codEvweb = claveCodigo(pr.texto.split(' - ')[0]);
    const enGrilla = (lista) => lista.map((p, i) => ({ ...p, i })).filter((p) => claveCodigo(p.codigo) === codEvweb);
    const antes = await pagina('practicasCargadas');
    if (enGrilla(antes).length) {
      linea(`Práctica ${pr.texto}: ya estaba en el formulario`);
      return;
    }
    const r = await pagina('agregarPractica', { id: pr.id, texto: pr.texto, porcentaje: pct });
    const fila = enGrilla(await pagina('practicasCargadas')).pop();
    if (!fila) {
      avisosDeEvweb(r, `Práctica ${etiqueta}`);
      if (!(r.avisos || []).length) nota(`Práctica ${etiqueta}: EvWeb no la agregó`);
      return;
    }
    let puesto = fila.porcentaje || '100';
    if (pct && puesto !== pct) {
      try {
        avisosDeEvweb(await pagina('porcentaje', { indice: fila.i, valor: pct }), `Porcentaje de ${etiqueta}`);
        const ahora = enGrilla(await pagina('practicasCargadas')).pop();
        puesto = (ahora && ahora.porcentaje) || puesto;
      } catch (e) {
        nota(`Práctica ${etiqueta}: ${e.message}`);
      }
      if (puesto !== pct) nota(`Práctica ${etiqueta}: debía ir al ${pct} % y quedó en ${puesto} %. Revisalo`);
    }
    linea(`Práctica: ${pr.texto} · ${puesto} %`);
  }

  async function ponerPracticas(c, os) {
    if (!c.codigos.length) return ponerPracticasAprendidas(c, os);
    for (const cod of c.codigos) {
      enCurso(`Práctica ${cod.codigo}`);
      const nc = claveCodigo(cod.codigo);
      let pr = (c.sugerido.practicas[cod.codigo] || []).find((p) => p.os_id === os.id) || null;
      if (!pr) {
        const porCodigo = await pagina('buscarPractica', { texto: cod.codigo, idObraSocial: os.id });
        const exactas = porCodigo.filter((r) => claveCodigo(r.texto.split(' - ')[0]) === nc);
        if (exactas.length === 1) {
          pr = exactas[0];
        } else {
          const palabras = norm(cod.descripcion).split(' ').filter((w) => w.length > 3).slice(0, 2).join(' ');
          const porDescripcion = palabras ? await pagina('buscarPractica', { texto: palabras, idObraSocial: os.id }) : [];
          const vistas = new Set();
          const sugeridas = [...exactas, ...porCodigo, ...porDescripcion].filter((r) => !vistas.has(r.id) && vistas.add(r.id));
          pr = await elegir({
            titulo: 'Práctica',
            explicacion: `En NIVO: ${cod.codigo} · ${cod.descripcion || ''}${cod.porcentaje ? ` (${cod.porcentaje} %)` : ''}. ¿Cuál es en EvWeb para ${os.texto}? La próxima vez la pongo sola.`,
            sugeridas: sugeridas.slice(0, 10),
            buscar: (t) => pagina('buscarPractica', { texto: t, idObraSocial: os.id }),
            saltear: true,
          });
          if (!pr) throw new Cancelado();
        }
        if (pr !== SALTEAR) await aprender(c, { tipo: 'practica', valor: pr, codigo: cod.codigo, os_id: os.id });
      }
      if (pr === SALTEAR) {
        nota(`Práctica ${cod.codigo}: salteada`);
        continue;
      }
      await agregarPractica(pr, cod.codigo, porcentajeEvweb(cod.porcentaje));
    }
  }

  // La EV (evaluación anestesiológica) va si el caso trae el preanestésico: regla de Arturo (18/11). El robot
  // manda el código (c.ev) y si hay preanestésico; acá sólo se aplica. Lo aprendido ya no la trae.
  async function ponerEV(c, os) {
    if (!c.ev) return;
    if (!c.preanestesico) {
      nota(`Sin preanestésico: no cargué la EV (${c.ev}). Si hubo evaluación, exportá el preanestésico de NIVO`);
      return;
    }
    enCurso(`Práctica ${c.ev}`);
    const encontradas = await pagina('buscarPractica', { texto: c.ev, idObraSocial: os.id });
    const exactas = encontradas.filter((r) => claveCodigo(r.texto.split(' - ')[0]) === claveCodigo(c.ev));
    if (exactas.length !== 1) {
      nota(`Hay preanestésico, pero no encuentro la práctica ${c.ev} para ${os.texto}. Agregala a mano`);
      return;
    }
    await agregarPractica(exactas[0], c.ev, '100');
  }

  function bytesDeBase64(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  async function adjuntarYSubir(c, elegidos = c.archivos, modo = 'agregar') {
    enCurso('Bajando los PDF del robot');
    const archivos = [];
    for (const a of elegidos) {
      const r = await robot('archivo', { id: c.id, n: a.n });
      archivos.push(new File([bytesDeBase64(r.base64)], r.nombre, { type: 'application/pdf' }));
    }
    const input = elemento('body_cargaArchivos');
    const dt = new DataTransfer();
    archivos.forEach((f) => dt.items.add(f));
    input.files = dt.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
    linea(`PDF adjuntados: ${archivos.map((f) => f.name).join(', ')}`);
    await chrome.storage.local.set({
      [CLAVE_REANUDAR]: { ...(activo || {}), id: c.id, titulo: cuerpo.querySelector('h3').textContent, modo,
        lineas, notas, archivos: archivos.map((f) => f.name), cuando: Date.now() },
    });
    enCurso('Subiendo los PDF a EvWeb (la página se recarga)');
    await pagina('subirArchivos');
  }

  // ------------------------------------------------------------------ al guardar en EvWeb
  // Lo que había en el formulario al tocar «Finalizar»: de ahí se aprenden las prácticas.
  function tomarInstantanea() {
    const practicas = [];
    for (let i = 0; i < 100; i++) {
      const cod = elemento(`body_grdPracticas_CodigoPractica_${i}`);
      if (!cod) break;
      const desc = elemento(`body_grdPracticas_txtDescripcionPractica_${i}`);
      const pct = elemento(`body_grdPracticas_txtPorcentaje_${i}`);
      practicas.push({ codigo: cod.value, descripcion: desc ? desc.value : '', porcentaje: pct ? pct.value : '' });
    }
    const os = elemento('body_cboObraSocial');
    const opcion = os && os.selectedOptions[0];
    return { ...activo, os_id: os ? os.value : '', os_texto: opcion ? opcion.text.trim() : '', practicas, cuando: Date.now() };
  }

  async function confirmarGuardado(inst) {
    // M5H la agrega EvWeb sola con «Más de 5 horas»: no es parte de la práctica.
    const practicas = (inst.practicas || []).filter((p) => claveCodigo(p.codigo) !== 'M5H');
    const r = await robot('cargado', { id: inst.id, datos: { os_id: inst.os_id, practicas } });
    await chrome.storage.local.remove(CLAVE_FINALIZADO);
    activo = null;
    ocupado = false;
    abrir();
    const aprendio = r && r.aprendidas
      ? h('p', {}, `Aprendí las prácticas para «${inst.practica}» con ${inst.os_texto}: `
        + practicas.map((p) => `${p.codigo} ${p.descripcion} (${p.porcentaje || '100'} %)`).join(' · ')
        + '. La próxima vez las pongo yo.')
      : null;
    cuerpo.replaceChildren(
      h('h3', {}, inst.titulo || 'Caso'),
      h('div', { class: 'caja-ok' }, h('strong', {}, 'Guardada en EvWeb ✓'),
        h('p', {}, 'El caso quedó como cargado en el robot y en Telegram.'), aprendio),
      h('button', { class: 'secundario', onclick: mostrarLista }, 'Ver los que quedan'));
    actualizarPastilla().catch(() => {});
  }

  // Al tocar «Finalizar» se espera la respuesta de EvWeb. Si el formulario queda vacío (o EvWeb
  // dice que guardó), se da por guardada. Si EvWeb recarga la página, se pregunta al volver.
  async function alFinalizar() {
    if (!activo || vigilando) return;
    const inst = tomarInstantanea();
    vigilando = true;
    const limite = Date.now() + 3 * 60 * 1000;
    const esperar = () => pagina('esperarPostback', { ms: limite - Date.now() }, limite - Date.now() + 10000);
    let espera = esperar(); // antes que nada: la respuesta de EvWeb puede llegar rápido
    try {
      await chrome.storage.local.set({ [CLAVE_FINALIZADO]: inst });
      while (true) {
        const r = await espera;
        if (r.timeout || Date.now() >= limite) break;
        const est = await pagina('estadoFormulario');
        const dijoQueGuardo = (r.avisos || []).some((a) => /correctamente|con [eé]xito|exitosamente/i.test(a)
          && !/duplic|ya existe|error|no se pudo/i.test(a));
        if (dijoQueGuardo || (!est.paciente && est.practicas === 0)) {
          await confirmarGuardado(inst);
          return;
        }
        if (registro && (r.avisos || []).length) nota(`EvWeb: ${r.avisos.join(' ')}`);
        espera = esperar();
      }
    } catch (e) {
      /* queda la instantánea: se pregunta al volver */
    } finally {
      vigilando = false;
    }
  }

  document.addEventListener('click', (ev) => {
    const t = ev.target;
    if (t && t.closest && t.closest('#body_btnAgregar')) alFinalizar();
  }, true);

  // Si EvWeb recargó la página al guardar, la instantánea quedó sin confirmar.
  async function preguntarPendiente() {
    const inst = (await chrome.storage.local.get(CLAVE_FINALIZADO))[CLAVE_FINALIZADO];
    if (!inst) return false;
    if (Date.now() - inst.cuando > 6 * 3600 * 1000) {
      await chrome.storage.local.remove(CLAVE_FINALIZADO);
      return false;
    }
    abrir();
    const si = h('button', { class: 'primario' }, 'Sí, quedó guardada');
    si.addEventListener('click', async () => {
      si.disabled = true;
      try { await confirmarGuardado(inst); } catch (e) { si.disabled = false; cuerpo.append(h('p', { class: 'error' }, e.message)); }
    });
    cuerpo.replaceChildren(
      h('h3', {}, inst.titulo || 'Caso'),
      h('div', { class: 'caja-aviso' }, h('p', {}, 'Tocaste «Finalizar carga de intervención» en este caso. ¿Quedó guardada en EvWeb?')),
      si,
      h('button', { class: 'secundario', onclick: async () => { await chrome.storage.local.remove(CLAVE_FINALIZADO); mostrarLista(); } }, 'No'));
    return true;
  }

  function mostrarFinal() {
    ocupado = false;
    const hayNotas = notas.length > 0;
    const boton = h('button', { class: 'primario' }, '✓ Ya la guardé en EvWeb');
    boton.addEventListener('click', async () => {
      boton.disabled = true;
      try {
        const guardada = (await chrome.storage.local.get(CLAVE_FINALIZADO))[CLAVE_FINALIZADO];
        await confirmarGuardado(guardada && activo && guardada.id === activo.id ? guardada : tomarInstantanea());
      } catch (e) {
        boton.disabled = false;
        zona.append(h('p', { class: 'error' }, e.message));
      }
    });
    zona.replaceChildren(
      h('div', { class: hayNotas ? 'caja-aviso' : 'caja-ok' },
        h('strong', {}, hayNotas ? `Listo, con ${notas.length} cosa${notas.length > 1 ? 's' : ''} para mirar (⚠).` : 'Listo.'),
        h('p', {}, 'Revisá el formulario y tocá «Finalizar carga de intervención». Cuando EvWeb la guarde, lo anoto solo '
          + '(y aprendo las prácticas). Si no me doy cuenta, tocá el botón.')),
      boton,
      h('button', { class: 'secundario', onclick: mostrarLista }, 'Volver a la lista'));
  }

  // ------------------------------------------------------------------ después de subir los PDF
  async function reanudar() {
    const guardado = (await chrome.storage.local.get(CLAVE_REANUDAR))[CLAVE_REANUDAR];
    if (!guardado) return false;
    await chrome.storage.local.remove(CLAVE_REANUDAR);
    if (Date.now() - guardado.cuando > 5 * 60 * 1000) return false;
    const edicion = guardado.modo === 'editar';
    // En «Editar» no se vigila «Aplicar cambios»: la intervención ya está cargada.
    if (!edicion) activo = { id: guardado.id, titulo: guardado.titulo, practica: guardado.practica || '', osep: !!guardado.osep };
    ocupado = true;
    abrir();
    prepararProgreso(guardado.titulo);
    guardado.lineas.forEach((l) => linea(l.texto, l.clase, l.icono));
    notas = [...guardado.notas];
    const { archivos: subidos } = await pagina('archivosSubidos');
    const base = (n) => n.replace(/\.pdf$/i, '');
    const faltan = guardado.archivos.filter((n) => !subidos.some((s) => s.nombre.startsWith(base(n))));
    if (!faltan.length) linea(`PDF subidos a EvWeb: ${guardado.archivos.length}`);
    else nota(`PDF: no veo ${faltan.join(', ')} en «Documentación electrónica». Si no está, tocá «Cargar»`);
    try {
      enCurso('Clasificando los PDF');
      for (const r of await pagina('clasificarArchivos', {}, 120000)) {
        if (r.clase) linea(`${r.nombre}: «${r.clase}»`);
        else nota(`${r.nombre}: clasificalo vos en «Documentación electrónica»`);
      }
    } catch (e) {
      nota(`No pude clasificar los PDF (${e.message}). Clasificalos en «Documentación electrónica»`);
    }
    await avisarSubidos(guardado.id, (await pagina('archivosSubidos')).archivos);
    if (edicion) {
      mostrarFinalEdicion(guardado.id);
      return true;
    }
    try {
      await dejarSinEnviar(); // la subida recargó la página: confirmar que siga apagado
    } catch (e) {
      nota('Fijate que «¿Enviar a la asociación?» esté apagado');
    }
    mostrarFinal();
    return true;
  }

  // ------------------------------------------------------------------ «Editar»: documentos que llegaron después
  let casoEdicion = null;

  function botonYaLaEnvie(id) {
    const b = h('button', { class: 'secundario' }, '📤 Ya la envié a la asociación');
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await robot('enviado', { id });
        zona.replaceChildren(h('div', { class: 'caja-ok' }, 'Anotado: enviada. Sale del recordatorio de Telegram.'));
      } catch (e) {
        b.disabled = false;
        zona.append(h('p', { class: 'error' }, e.message));
      }
    });
    return b;
  }

  function mostrarFinalEdicion(id) {
    ocupado = false;
    zona.replaceChildren(
      h('div', { class: notas.length ? 'caja-aviso' : 'caja-ok' },
        h('strong', {}, notas.length ? `Listo, con ${notas.length} cosa${notas.length > 1 ? 's' : ''} para mirar (⚠).` : 'Listo.'),
        h('p', {}, 'Revisá y tocá «Aplicar cambios». Si ya está toda la documentación, prendé antes «¿Enviar a la asociación?».')),
      botonYaLaEnvie(id));
  }

  // El caso de la intervención abierta, por DNI y fecha. Si no es del robot, no aparece nada.
  async function modoEdicion() {
    const dni = (elemento('body_txtDni') || {}).value;
    const fecha = (elemento('body_txtFecha_txtCalendario') || {}).value;
    if (!dni) return;
    try {
      const evwebId = new URLSearchParams(location.search).get('id'); // el n.º de intervención
      casoEdicion = await robot('buscar', { datos: { documento: dni, fecha, evweb_id: evwebId } });
    } catch (e) {
      return;
    }
    const { tipos, archivos } = await tiposEnEvweb();
    // Lo que ya está en EvWeb (subido a mano o con la extensión) queda anotado en el robot.
    await avisarSubidos(casoEdicion.id, [...archivos, ...[...tipos].map((t) => ({ nombre: `NIVO_${t}_` }))]);
    casoEdicion.porSubir = casoEdicion.archivos.filter((a) => !a.tipos.every((t) => tipos.has(t)));
    const autorizacionPendiente = casoEdicion.osep && casoEdicion.autorizacion
      && !(elemento('body_txtInternacion') || {}).value;
    casoEdicion.autorizacionPendiente = autorizacionPendiente;
    const hayAlgo = casoEdicion.porSubir.length || autorizacionPendiente;
    pastilla.textContent = hayAlgo ? `NIVO · ${casoEdicion.porSubir.length + (autorizacionPendiente ? 1 : 0)} para subir` : 'NIVO ✓';
    pastilla.classList.remove('alerta');
    pastilla.hidden = false;
    vistaPorDefecto = mostrarEdicion;
    if (hayAlgo) {
      abrir();
      mostrarEdicion();
    }
  }

  function mostrarEdicion() {
    const c = casoEdicion;
    if (!c) return mostrarLista();
    const NOMBRES = { preanestesico: 'Preanestésico', protocolo: 'Protocolo de anestesia', post: 'Post',
      quirurgico: 'Protocolo quirúrgico', sisao: 'SISAO' };
    prepararProgreso(`${c.fecha_evweb || ''} · ${c.paciente || c.iniciales}`);
    for (const a of c.archivos) {
      const pendiente = c.porSubir.includes(a);
      linea(`${a.tipos.map((t) => NOMBRES[t] || t).join(' + ')}: ${pendiente ? 'llegó, falta subirlo' : 'ya está en EvWeb'}`,
        pendiente ? 'curso' : 'ok', pendiente ? '⬆' : '✓');
    }
    if (c.autorizacionPendiente) linea(`Autorización ${c.autorizacion}: falta ponerla`, 'curso', '⬆');
    const falta = (c.documentacion && c.documentacion.falta) || [];
    if (falta.length) linea(`Todavía falta: ${falta.join(', ')}. Mandale la foto al bot cuando lo tengas`, 'aviso', '⚠');
    const subir = h('button', { class: 'primario' }, 'Subir y clasificar');
    subir.addEventListener('click', async () => {
      subir.disabled = true;
      ocupado = true;
      try {
        if (c.autorizacionPendiente) {
          await poner('body_txtInternacion', c.autorizacion);
          linea(`Autorización: ${c.autorizacion}`);
        }
        if (c.porSubir.length) {
          await adjuntarYSubir(c, c.porSubir, 'editar'); // la página se recarga y sigue en reanudar()
        } else {
          mostrarFinalEdicion(c.id);
        }
      } catch (e) {
        ocupado = false;
        linea(e.message, 'error', '✗');
      }
    });
    zona.replaceChildren(
      (c.porSubir.length || c.autorizacionPendiente) ? subir : h('p', {}, 'No hay nada nuevo para subir.'),
      botonYaLaEnvie(c.id));
  }

  // «Cargar en EvWeb» desde el tablero: abre este formulario y rellena ese caso solo.
  async function rellenarPedido() {
    const CLAVE_ABRIR = 'nivoevweb.rellenarAlAbrir';
    const pedido = (await chrome.storage.local.get(CLAVE_ABRIR))[CLAVE_ABRIR];
    if (!pedido) return false;
    await chrome.storage.local.remove(CLAVE_ABRIR);
    if (Date.now() - pedido.cuando > 2 * 60 * 1000) return false;
    const { casos } = await robot('casos');
    const c = casos.find((x) => x.id === pedido.id);
    if (!c) return false;
    abrir();
    rellenar(c);
    return true;
  }

  (async () => {
    // el tablero arma las direcciones de EvWeb con este usuario
    const usuario = new URLSearchParams(location.search).get('idUsuario');
    if (usuario) chrome.storage.local.set({ 'nivoevweb.idUsuario': usuario }).catch(() => {});
    try {
      if (await reanudar()) return;
      if (MODO === 'editar') return await modoEdicion();
      if (await preguntarPendiente()) return;
      if (await rellenarPedido()) return;
    } catch (e) { /* sigue con la pastilla */ }
    if (MODO === 'agregar') actualizarPastilla().catch(() => {});
  })();
})();
