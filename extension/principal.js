// Corre en el mundo de la página de EvWeb (world: MAIN) para usar lo que la página ya
// tiene: jQuery, bootstrap-select, el datepicker y los postbacks de ASP.NET. No guarda ni
// envía nada por su cuenta: sólo ejecuta los pedidos de relleno.js, que es el que decide.
// El botón «Finalizar carga de intervención» no se toca nunca desde acá.
(() => {
  if (window.__nivoEvwebPrincipal) return;
  if (!document.getElementById('body_cboObraSocial')) return; // no es el formulario de carga
  window.__nivoEvwebPrincipal = true;

  const $ = window.jQuery;
  const PROHIBIDO = 'body_btnAgregar';

  const prm = () => window.Sys && Sys.WebForms && Sys.WebForms.PageRequestManager.getInstance();

  function marcarAvisosViejos() {
    document.querySelectorAll('[data-notify="container"]').forEach((n) => { n.dataset.nivoVisto = '1'; });
  }
  function avisosNuevos() {
    return [...document.querySelectorAll('[data-notify="container"]')]
      .filter((n) => !n.dataset.nivoVisto)
      .map((n) => n.textContent.replace('×', '').replace(/\s+/g, ' ').trim())
      .filter(Boolean);
  }

  // Dispara un postback asincrónico y espera a que EvWeb termine de redibujar el panel.
  function conPostback(disparar, ms = 45000) {
    return new Promise((resolver, rechazar) => {
      const p = prm();
      if (!p) return rechazar(new Error('EvWeb no tiene el administrador de postbacks'));
      marcarAvisosViejos();
      let hecho = false;
      const fin = (_s, args) => {
        if (hecho) return;
        hecho = true;
        p.remove_endRequest(fin);
        clearTimeout(reloj);
        const error = args && args.get_error && args.get_error();
        // los avisos de EvWeb («Debe ingresar…») aparecen con una animación
        setTimeout(() => resolver({ avisos: avisosNuevos(), error: error ? String(error.message) : null }), 700);
      };
      const reloj = setTimeout(() => {
        if (hecho) return;
        hecho = true;
        p.remove_endRequest(fin);
        rechazar(new Error('EvWeb tardó demasiado en responder'));
      }, ms);
      p.add_endRequest(fin);
      try {
        disparar();
      } catch (e) {
        hecho = true;
        p.remove_endRequest(fin);
        clearTimeout(reloj);
        rechazar(e);
      }
    });
  }

  function poner({ campo, valor, marcar }) {
    if (campo === PROHIBIDO) throw new Error('acción no permitida');
    const el = document.getElementById(campo);
    if (!el) throw new Error(`No encontré el campo ${campo}`);
    const $el = $(el);
    if (el.type === 'checkbox') {
      $el.prop('checked', !!marcar);
    } else {
      let v = valor == null ? '' : String(valor);
      if (el.maxLength > 0 && v.length > el.maxLength) v = v.slice(0, el.maxLength);
      $el.val(v);
      if (el.tagName === 'SELECT' && v && $el.val() !== v) throw new Error(`${campo}: no existe la opción ${v}`);
    }
    if ($el.data('selectpicker')) $el.selectpicker('refresh');
    if ($el.data('datepicker') && valor) {
      $el.datepicker('update', String(valor));
      $el.datepicker('hide'); // si no, el calendario queda abierto
    }
    $el.trigger('change');
    return { ok: true };
  }

  // El porcentaje de una práctica ya agregada: lo mismo que elegirlo en la grilla.
  // (EvWeb ignora el porcentaje al agregar: siempre entra al 100 %.)
  function porcentaje({ indice, valor }) {
    const cbo = document.getElementById(`body_grdPracticas_cboPorcentajes_${indice}`);
    const boton = document.getElementById(`body_grdPracticas_btnActualizarPorcentaje_${indice}`);
    if (!cbo || !boton) throw new Error('No encontré la fila de la práctica');
    if (![...cbo.options].some((o) => o.value === String(valor))) {
      throw new Error(`EvWeb no ofrece ${valor} % (tiene ${[...cbo.options].map((o) => o.value).join(', ')})`);
    }
    return conPostback(() => {
      $(cbo).val(String(valor));
      const txt = document.getElementById(`body_grdPracticas_txtPorcentaje_${indice}`);
      if (txt) txt.value = String(valor);
      boton.click();
    });
  }

  function practicasCargadas() {
    const grilla = document.getElementById('body_grdPracticas');
    if (!grilla) return [];
    const out = [];
    for (let i = 0; i < 100; i++) {
      const cod = document.getElementById(`body_grdPracticas_CodigoPractica_${i}`);
      if (!cod) break;
      const desc = document.getElementById(`body_grdPracticas_txtDescripcionPractica_${i}`);
      const pct = document.getElementById(`body_grdPracticas_txtPorcentaje_${i}`);
      out.push({ codigo: cod.value, descripcion: desc ? desc.value : '', porcentaje: pct ? pct.value : '' });
    }
    return out;
  }

  async function buscarPractica({ texto, idObraSocial }) {
    const r = await fetch('/Pages/Asociaciones/WSautocomplete.asmx/GetAvaliableTags3', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
      body: JSON.stringify({ DescripcionConCodigo: texto, idObraSocial }),
    });
    if (!r.ok) throw new Error(`EvWeb respondió ${r.status} al buscar la práctica`);
    const j = await r.json();
    // cada resultado viene como «CÓDIGO - Descripción&idNomenclador&nivel»
    return (j.d || []).map((s) => {
      const [texto, id] = String(s).split('&');
      return { id, texto };
    }).filter((x) => x.id);
  }

  function agregarPractica({ id, texto, porcentaje }) {
    return conPostback(() => {
      document.getElementById('body_txtCodigoPractica').value = texto || '';
      document.getElementById('body_hfIdNomenclador').value = id;
      document.getElementById('body_hfNomencladorPorcentaje').value = porcentaje || '';
      document.getElementById('body_hfNomencladorCantidad').value = '';
      window.__doPostBack('ctl00$body$ImageButton1', '');
    });
  }

  // Espera el próximo postback que dispare la página (por ejemplo, el de «Finalizar», que toca
  // Arturo). Sin disparar nada.
  function esperarPostback({ ms = 120000 }) {
    return new Promise((resolver) => {
      const p = prm();
      if (!p) return resolver({ timeout: true });
      marcarAvisosViejos();
      let hecho = false;
      const fin = (_s, args) => {
        if (hecho) return;
        hecho = true;
        p.remove_endRequest(fin);
        clearTimeout(reloj);
        const error = args && args.get_error && args.get_error();
        setTimeout(() => resolver({ avisos: avisosNuevos(), error: error ? String(error.message) : null }), 900);
      };
      const reloj = setTimeout(() => {
        if (hecho) return;
        hecho = true;
        p.remove_endRequest(fin);
        resolver({ timeout: true });
      }, ms);
      p.add_endRequest(fin);
    });
  }

  function estadoFormulario() {
    const os = document.getElementById('body_cboObraSocial');
    const pac = document.getElementById('body_txtNombreApellido');
    return {
      obraSocial: os ? os.value : '',
      paciente: !!(pac && pac.value.trim()),
      practicas: practicasCargadas().length,
    };
  }

  function subirArchivos() {
    // Lo mismo que el botón «Cargar» de «Documentación electrónica»: recarga la página.
    if (typeof window.Cargando === 'function') window.Cargando();
    window.__doPostBack('ctl00$body$btnUploadArchivo', '');
    return { ok: true };
  }

  // Los archivos ya subidos: EvWeb pone el nombre en un campo de la grilla (con «_0» al final).
  function archivosSubidos() {
    const out = [];
    for (let i = 0; i < 50; i++) {
      const nombre = document.getElementById(`body_GridView1_txtDocumento_${i}`);
      if (!nombre) break;
      const cbo = document.getElementById(`body_GridView1_cboTipoDocumento_${i}`);
      out.push({ i, nombre: nombre.value, clase: cbo && cbo.value ? cbo.selectedOptions[0].text.trim() : '' });
    }
    return { archivos: out };
  }

  // Clasifica los PDF que subió la extensión (NIVO_<tipo>_…), como lo hace Arturo a mano.
  const CLASE_POR_TIPO = {
    preanestesico: 'evaluacion anestesiologica',
    protocolo: 'protocolo anestesico',
    quirurgico: 'protocolo quirurgico',
    sisao: 'sisao',
  };
  const normal = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  async function clasificarArchivos() {
    const resultado = [];
    for (const a of archivosSubidos().archivos) {
      const m = /^NIVO_([a-z]+)_/.exec(a.nombre);
      if (!m || a.clase) continue; // no es de la extensión, o ya está clasificado
      const buscada = CLASE_POR_TIPO[m[1]];
      const cbo = document.getElementById(`body_GridView1_cboTipoDocumento_${a.i}`);
      const opcion = buscada && cbo && [...cbo.options].find((o) => normal(o.text) === buscada);
      if (!opcion) {
        resultado.push({ nombre: a.nombre, clase: null });
        continue;
      }
      const r = await conPostback(() => {
        $(cbo).val(opcion.value).trigger('change'); // su onchange hace el postback
      });
      const ahora = archivosSubidos().archivos.find((x) => x.nombre === a.nombre);
      resultado.push({ nombre: a.nombre, clase: ahora && ahora.clase ? ahora.clase : null, avisos: r.avisos });
    }
    return resultado;
  }

  const ACCIONES = {
    poner: async (d) => poner(d),
    ponerConPostback: (d) => conPostback(() => poner(d)),
    practicasCargadas: async () => practicasCargadas(),
    buscarPractica,
    agregarPractica,
    porcentaje,
    esperarPostback,
    estadoFormulario: async () => estadoFormulario(),
    subirArchivos: async () => subirArchivos(),
    archivosSubidos: async () => archivosSubidos(),
    clasificarArchivos,
  };

  window.addEventListener('message', async (ev) => {
    if (ev.source !== window || !ev.data || ev.data.nivoevweb !== 'pedido') return;
    const { n, accion, datos } = ev.data;
    const responder = (r) => window.postMessage({ nivoevweb: 'respuesta', n, ...r }, location.origin);
    const f = ACCIONES[accion];
    if (!f) return responder({ ok: false, error: `acción desconocida: ${accion}` });
    try {
      responder({ ok: true, resultado: await f(datos || {}) });
    } catch (e) {
      responder({ ok: false, error: String((e && e.message) || e) });
    }
  });
  window.postMessage({ nivoevweb: 'listo' }, location.origin);
})();
