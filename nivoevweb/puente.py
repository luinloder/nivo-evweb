"""Puente local entre el robot y la extensión de Chrome que rellena EvWeb.

Un servidor HTTP en 127.0.0.1 (nunca en la red) que le da a la extensión los casos
pendientes, sus PDF, y guarda lo que Arturo elige (las equivalencias) y los casos que ya
guardó en EvWeb.

Quién puede hablarle: sólo la extensión. Cualquier página que abras en el navegador
podría intentar pedirle algo a 127.0.0.1, así que el puente:
- exige la clave compartida en el encabezado `X-Clave` (la escribe `instalar_extension.py`
  en la carpeta de la extensión; ninguna página la ve);
- rechaza los pedidos que traen un `Origin` que no sea de una extensión;
- rechaza un `Host` que no sea 127.0.0.1 o localhost (contra el «DNS rebinding»);
- no manda encabezados CORS, así que una página no puede leer las respuestas.
"""
from __future__ import annotations

import base64
import datetime as dt
import hmac
import json
import logging
import re
import threading
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Servidor(ThreadingHTTPServer):
    """El de la biblioteca averigua el nombre de red de 127.0.0.1 al abrir el puerto (socket.getfqdn): en algunas
    Mac esa consulta tarda ~30 s hasta rendirse (en las de GitHub, el robot tardaba 35 s en abrir el puente, 18/11).
    Al puente no le sirve: se saltea."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = '127.0.0.1', self.server_address[1]

from . import debitos as deb
from . import faltantes, tarjeta
from .casos import CODIGO_EV, TIPOS_EQUIVALENCIA, Almacen, corto

log = logging.getLogger('nivoevweb.puente')

VERSION = 1
TAMANIO_MAXIMO_PEDIDO = 512 * 1024  # la lista de EvWeb entera
ESTADOS_PENDIENTES = ('nuevo', 'listo')
UNIDAD_EVWEB = {'Años': 'Anio', 'Meses': 'Meses', 'Días': 'Dias'}


def _fecha_evweb(iso: str | None) -> str | None:
    try:
        return dt.date.fromisoformat(iso).strftime('%d/%m/%Y') if iso else None
    except ValueError:
        return None


def resumen_caso(alm: Almacen, cid: str) -> dict:
    caso, v = alm.casos[cid], alm.vista(cid)
    return {
        'id': corto(cid),
        'estado': caso['estado'],
        'fecha': v.get('fecha'),
        'fecha_evweb': _fecha_evweb(v.get('fecha')),
        'paciente': v.get('paciente'),
        'iniciales': tarjeta.iniciales_de(v),
        'obra_social': v.get('obra_social'),
        'institucion': v.get('institucion'),
        'practica': v.get('practica'),
        'documentos': sorted({d['tipo'] for d in caso['documentos']}),
        'faltan': tarjeta.faltantes(v, caso['documentos']),
    }


def detalle_caso(alm: Almacen, cid: str) -> dict:
    caso, v = alm.casos[cid], alm.vista(cid)
    dur = tarjeta.duracion(v.get('inicio_anestesia'), v.get('fin_anestesia'))
    doc = re.sub(r'[.\s]', '', v.get('documento') or '')
    d = resumen_caso(alm, cid)
    d.update({
        'documento': doc if tarjeta.documento_numerico(doc) else None,
        'documento_nivo': v.get('documento'),
        'edad': v.get('edad'),
        'edad_unidad': UNIDAD_EVWEB.get(v.get('edad_unidad') or 'Años', 'Anio'),
        'afiliado': v.get('afiliado'),
        'autorizacion': v.get('autorizacion'),
        'cirujanos': v.get('cirujanos'),
        'inicio': v.get('inicio_anestesia'),
        'fin': v.get('fin_anestesia'),
        'mas_de_5_horas': bool(dur and dur > 300),
        'matricula': v.get('matricula'),
        'nota': v.get('nota'),
        'codigos': [{'codigo': c.get('codigo'), 'descripcion': c.get('descripcion'),
                     'porcentaje': c.get('porcentaje')} for c in (v.get('codigos') or [])],
        'archivos': [{'n': a['n'], 'tipos': a['tipos'],
                      'subido': any(d.get('subido') for d in caso['documentos'] if d['archivo'] == a['archivo']
                                    and d['tipo'] in a['tipos'])}
                     for a in alm.archivos(cid)],
        'documentacion': alm.documentacion(cid),
        # la EV va si el caso trae el preanestésico (regla de Arturo, 18/11)
        'preanestesico': alm.tiene_preanestesico(cid),
        'ev': CODIGO_EV,
        'osep': tarjeta.es_osep(v.get('obra_social')),
        'sugerido': {
            'obra_social': alm.sugerencia(cid, 'obra_social'),
            'sanatorio': alm.sugerencia(cid, 'sanatorio'),
            'matricula': alm.sugerencia(cid, 'matricula'),
            'practicas': {c.get('codigo'): alm.practicas_aprendidas(c.get('codigo'))
                          for c in (v.get('codigos') or []) if c.get('codigo')},
            'practicas_texto': alm.practicas_por_texto(cid),
            # por qué debitó esta obra social antes: se avisa al cargar
            'historial_os': deb.historial_os(alm.e.get('evweb_debitos') or {},
                                             (alm.sugerencia(cid, 'obra_social') or {}).get('texto') or v.get('obra_social')),
        },
    })
    return d


def _dias(iso: str | None) -> int | None:
    try:
        return (dt.date.today() - dt.date.fromisoformat(iso)).days if iso else None
    except ValueError:
        return None


_cache_debitos: dict = {}


def tablero_debitos(alm: Almacen) -> dict:
    """El tablero de débitos, recalculado sólo cuando cambió algo guardado (tarda ~0,7 s con 400 débitos y lo pide
    cada página de EvWeb)."""
    clave = (id(alm), getattr(alm, 'rev', 0))
    if _cache_debitos.get('clave') != clave:
        _cache_debitos.update(clave=clave, t=deb.tablero(alm.e.get('evweb_debitos') or {}))
    return _cache_debitos['t']


def tablero(alm: Almacen) -> dict:
    """Todo lo que muestra el tablero NIVO en EvWeb, con lo pendiente primero:
    para cargar -> en EvWeb sin enviar (lo incompleto y lo más viejo arriba) -> cargadas a mano
    sin enviar (de la lista de EvWeb) -> las últimas enviadas."""
    def fila(cid: str) -> dict:
        caso, v = alm.casos[cid], alm.vista(cid)
        manual = bool(caso.get('manual'))
        return {
            'id': corto(cid), 'estado': caso['estado'], 'fecha': v.get('fecha'),
            'fecha_evweb': _fecha_evweb(v.get('fecha')), 'dias': _dias(v.get('fecha')),
            'paciente': tarjeta.nombre_de(v), 'obra_social': v.get('obra_social'),
            'institucion': v.get('institucion'), 'practica': v.get('practica'),
            'evweb_id': caso.get('evweb_id'), 'manual': manual,
            'documentacion': alm.documentacion(cid),
            'faltan': [] if manual else tarjeta.faltantes(v, caso['documentos']),
        }

    def ids(*estados):
        return [cid for cid, c in alm.casos.items() if c['estado'] in estados]

    fecha = lambda cid: alm.casos[cid]['datos'].get('fecha') or ''  # noqa: E731
    para_cargar = sorted(ids('nuevo', 'listo'), key=fecha, reverse=True)
    sin_enviar = [fila(cid) for cid in ids('cargado')]
    # primero lo que tiene algo para hacer (falta o hay que subir), y dentro de eso lo más viejo
    sin_enviar.sort(key=lambda f: (not (f['documentacion']['falta'] or f['documentacion']['por_subir']),
                                   f['fecha'] or ''))
    enviadas = sorted(ids('enviado'), key=lambda cid: alm.casos[cid].get('actualizado') or '', reverse=True)[:10]
    otras, leida = alm.sin_enviar_en_evweb()
    a_mano = []
    for i in otras:
        try:
            iso = dt.datetime.strptime(i.get('fecha') or '', '%d/%m/%Y').date().isoformat()
        except ValueError:
            iso = None
        a_mano.append({'evweb_id': i.get('id'), 'fecha_evweb': i.get('fecha'), 'dias': _dias(iso), 'fecha': iso,
                       'paciente': i.get('paciente') or i.get('iniciales') or '¿?',
                       'obra_social': i.get('obra_social'), 'importe': i.get('importe')})
    a_mano.sort(key=lambda x: x['fecha'] or '')
    return {
        'para_cargar': [fila(cid) for cid in para_cargar],
        'sin_enviar': sin_enviar,
        'cargadas_a_mano': a_mano,
        'enviadas': [fila(cid) for cid in enviadas],
        'lista_leida': leida,
        'debitos': deb.resumen(alm.e.get('evweb_debitos') or {}, tablero_debitos(alm)) if (alm.e.get('evweb_debitos') or {}).get('debitos') else None,
    }


class Puente:
    """Corre en un hilo aparte. `cerrojo` es el mismo que usa el robot para el estado."""

    def __init__(self, alm: Almacen, cerrojo: threading.RLock, clave: str, puerto: int,
                 al_cargar=None, al_listado=None, al_borrar=None):
        self.alm, self.cerrojo, self.clave, self.puerto = alm, cerrojo, clave, puerto
        self.al_cargar = al_cargar or (lambda cid: None)
        self.al_listado = al_listado or (lambda: None)
        self.al_borrar = al_borrar or (lambda caso: None)
        self.servidor: ThreadingHTTPServer | None = None

    def arrancar(self) -> bool:
        try:
            self.servidor = _Servidor(('127.0.0.1', self.puerto), _manejador(self))
        except OSError as ex:
            log.error('puente: no pude abrir el puerto %s (%s). La extensión no va a encontrar al robot.',
                      self.puerto, ex)
            return False
        self.servidor.daemon_threads = True
        threading.Thread(target=self.servidor.serve_forever, name='puente', daemon=True).start()
        log.info('puente escuchando en 127.0.0.1:%s', self.puerto)
        return True

    def parar(self):
        if self.servidor:
            self.servidor.shutdown()
            self.servidor.server_close()

    # ------------------------------------------------------------------ rutas
    def atender(self, metodo: str, ruta: str, cuerpo: dict | None) -> tuple[int, dict]:
        partes = [p for p in ruta.split('?', 1)[0].split('/') if p]
        with self.cerrojo:
            if metodo == 'GET' and partes == ['estado']:
                return 200, {'ok': True, 'version': VERSION}
            # ---- débitos: lo que lee la extensión de EvWeb y lo que corrige Arturo
            if metodo == 'POST' and partes == ['evweb', 'debitos']:
                faltan = self.alm.registrar_debitos((cuerpo or {}).get('debitos'))
                log.info('puente: débitos de EvWeb leídos (%s; %s sin motivo)',
                         len(self.alm.e['evweb_debitos']['debitos']), len(faltan))
                return 200, {'ok': True, 'faltan_detalle': faltan, 'faltan_matricula': self.alm.faltan_matricula(),
                             'faltan_linea': self.alm.faltan_linea()}
            if metodo == 'POST' and partes == ['evweb', 'debitos', 'detalle']:
                c = cuerpo or {}
                if c.get('fallo'):
                    ok = self.alm.fallo_detalle(c.get('id_debito'), c.get('fallo'))
                    return (200 if ok else 404), {'ok': ok}
                ok = self.alm.registrar_detalle_debito(c.get('id_debito'), c.get('motivo'), c.get('practicas'), c.get('edad'),
                                                      c.get('verificado') is True)
                return (200 if ok else 404), {'ok': ok}
            if metodo == 'POST' and partes == ['evweb', 'refacturadas']:
                self.alm.registrar_refacturadas((cuerpo or {}).get('refacturadas'))
                log.info('puente: %s refacturadas leídas de EvWeb', len(self.alm.e['evweb_debitos']['refacturadas']))
                return 200, {'ok': True, 'faltan_matricula': self.alm.faltan_matricula()}
            if metodo == 'POST' and partes == ['evweb', 'lineas']:
                n = self.alm.registrar_lineas((cuerpo or {}).get('lineas'))
                lineas = self.alm.e['evweb_debitos'].get('lineas') or {}
                log.info('puente: %s líneas de tiempo leídas de EvWeb (%s guardadas; %s con refacturación)',
                         len((cuerpo or {}).get('lineas') or []), len(lineas), sum(1 for x in lineas.values() if x.get('nuevas')))
                return 200, {'ok': True, 'guardadas': n}
            if metodo == 'POST' and partes == ['evweb', 'matriculas']:
                c = cuerpo or {}
                suma = sum(len(m.get('intervenciones') or []) for m in c.get('matriculas') or [])
                unicas = len({i for m in c.get('matriculas') or [] for i in m.get('intervenciones') or []})
                if suma != unicas:  # una intervención bajo dos matrículas: el filtro no se aplicó (pasó con la 0.4.3)
                    log.warning('puente: lectura de matrículas descartada: %s intervenciones, %s distintas', suma, unicas)
                    return 200, {'ok': False, 'error': 'una intervención aparece bajo dos matrículas'}
                self.alm.registrar_matriculas(c.get('matriculas'))
                # control: cada intervención en una sola matrícula, y todas las de la lista en alguna
                log.info('puente: matrícula leída de EvWeb: %s intervenciones en %s matrículas (%s distintas; total de '
                         'la lista sin filtro: %s); %s intervenciones de débitos o refacturadas sin matrícula',
                         suma, len(c.get('matriculas') or []), unicas, c.get('total'), self.alm.faltan_matricula())
                return 200, {'ok': True}
            if metodo == 'GET' and partes == ['debitos']:
                return 200, tablero_debitos(self.alm)
            if metodo == 'POST' and len(partes) == 3 and partes[0] == 'debitos' and partes[2] == 'enlace':
                refs = (cuerpo or {}).get('refacturadas')
                self.alm.enlazar_debito(partes[1], None if refs is None else [str(r) for r in refs])
                return 200, {'ok': True}
            if metodo == 'POST' and partes == ['debitos', 'dictamenes']:
                return 200, {'ok': True, 'cambiados': self.alm.definir_dictamenes((cuerpo or {}).get('cambios'))}
            if metodo == 'POST' and len(partes) == 3 and partes[0] == 'debitos' and partes[2] == 'estado':
                self.alm.marcar_debito(partes[1], (cuerpo or {}).get('estado'))
                return 200, {'ok': True}
            if metodo == 'GET' and partes == ['faltantes']:
                # el panel de EvWeb es local: el listado va con el nombre completo
                filas = faltantes.filas(self.alm, con_nombre=True)
                return 200, {'nombre': faltantes.nombre_archivo(), 'cantidad': len(filas), 'tipo': faltantes.MIME,
                             'xlsx': base64.b64encode(faltantes.xlsx_de(filas)).decode('ascii')}
            if metodo == 'GET' and partes == ['tablero']:
                return 200, tablero(self.alm)
            if metodo == 'GET' and partes == ['casos']:
                ids = [cid for cid, c in self.alm.casos.items() if c['estado'] in ESTADOS_PENDIENTES]
                ids.sort(key=lambda cid: self.alm.casos[cid]['datos'].get('fecha') or '', reverse=True)
                return 200, {'casos': [resumen_caso(self.alm, cid) for cid in ids]}
            if metodo == 'POST' and partes == ['evweb', 'listado']:
                cambios = self.alm.registrar_listado((cuerpo or {}).get('intervenciones'))
                sin_enviar = sum(1 for i in self.alm.e['evweb']['intervenciones'] if 'SIN ENVIAR' in i['estado'].upper())
                ids = cambios.pop('ids')
                log.info('puente: lista de EvWeb leída (%s intervenciones, %s sin enviar; %s)',
                         len(self.alm.e['evweb']['intervenciones']), sin_enviar, cambios)
                for cid in ids:  # las tarjetas que cambiaron de estado
                    try:
                        self.al_cargar(cid)
                    except Exception:
                        log.exception('puente: no pude actualizar la tarjeta')
                try:  # los PQ y SISAO que esperaban: ahora se conocen las cargadas a mano
                    self.al_listado()
                except Exception:
                    log.exception('puente: no pude reintentar los documentos que esperaban')
                return 200, {'ok': True, **cambios, 'faltan_sanatorio': self.alm.faltan_sanatorio()}
            if metodo == 'POST' and partes == ['evweb', 'sanatorios']:
                n = self.alm.registrar_sanatorios((cuerpo or {}).get('sanatorios'))
                log.info('puente: sanatorio leído de EvWeb en %s intervenciones (%s con dato)',
                         len((cuerpo or {}).get('sanatorios') or {}), n)
                return 200, {'ok': True, 'guardados': n}
            if metodo == 'POST' and partes == ['buscar']:
                # La intervención abierta en «Editar»: por DNI y fecha (van en el cuerpo, no en la URL).
                cid = self.alm.buscar((cuerpo or {}).get('documento'), (cuerpo or {}).get('fecha'),
                                      (cuerpo or {}).get('evweb_id'))
                if not cid:
                    return 404, {'error': 'no es un caso del robot'}
                return 200, detalle_caso(self.alm, cid)
            if len(partes) < 2 or partes[0] != 'casos':
                return 404, {'error': 'ruta desconocida'}
            cid = self.alm.por_corto(partes[1])
            if not cid:
                return 404, {'error': 'ese caso ya no está en el robot'}
            if metodo == 'GET' and len(partes) == 2:
                return 200, detalle_caso(self.alm, cid)
            if metodo == 'GET' and len(partes) == 4 and partes[2] == 'archivos' and partes[3].isdigit():
                n = int(partes[3])
                if n >= len(self.alm.archivos(cid)):
                    return 404, {'error': 'no hay ese archivo'}
                try:
                    nombre, datos = self.alm.pdf_para_evweb(cid, n)
                except FileNotFoundError:
                    return 410, {'error': 'el PDF ya se borró del robot (pasaron más de 60 días)'}
                return 200, {'nombre': nombre, 'base64': base64.b64encode(datos).decode('ascii')}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'aprender':
                tipo = (cuerpo or {}).get('tipo')
                valor = (cuerpo or {}).get('valor') or {}
                if tipo not in TIPOS_EQUIVALENCIA or not valor.get('id'):
                    return 400, {'error': 'equivalencia inválida'}
                self.alm.aprender(cid, tipo, valor, codigo=cuerpo.get('codigo'), os_id=cuerpo.get('os_id'))
                return 200, {'ok': True}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'cargado':
                # Si NIVO no traía códigos, las prácticas que quedaron en EvWeb se aprenden para
                # ese texto de práctica y esa obra social.
                aprendidas = 0
                if cuerpo and not self.alm.vista(cid).get('codigos'):
                    aprendidas = self.alm.aprender_practicas_texto(cid, cuerpo.get('os_id'), cuerpo.get('practicas'))
                if self.alm.casos[cid]['estado'] != 'enviado':
                    self.alm.cambiar_estado(cid, 'cargado')
                log.info('puente: caso %s guardado en EvWeb (%s prácticas aprendidas)', corto(cid), aprendidas)
                try:
                    self.al_cargar(cid)
                except Exception:
                    log.exception('puente: no pude avisar por Telegram')
                return 200, {'ok': True, 'aprendidas': aprendidas}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'subidos':
                n = self.alm.marcar_subidos(cid, (cuerpo or {}).get('nombres') or [])
                return 200, {'ok': True, 'marcados': n, 'documentacion': self.alm.documentacion(cid)}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'ignorar':
                # «No se factura por AMA»: lo mismo que «🗑 Ignorar» en Telegram (queda en el historial)
                self.alm.cambiar_estado(cid, 'ignorado')
                log.info('puente: caso %s descartado (no se factura por AMA)', corto(cid))
                try:
                    self.al_cargar(cid)
                except Exception:
                    log.exception('puente: no pude avisar por Telegram')
                return 200, {'ok': True}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'borrar':
                # «Borrar: era una prueba»: sólo para lo que todavía no se cargó en EvWeb
                if self.alm.casos[cid]['estado'] not in ESTADOS_PENDIENTES:
                    return 409, {'error': 'Sólo se borra lo que todavía no se cargó en EvWeb'}
                caso = self.alm.borrar_caso(cid)
                log.info('puente: caso %s borrado (era una prueba)', corto(cid))
                try:
                    self.al_borrar(caso)
                except Exception:
                    log.exception('puente: no pude avisar por Telegram')
                return 200, {'ok': True}
            if metodo == 'POST' and len(partes) == 3 and partes[2] == 'enviado':
                self.alm.cambiar_estado(cid, 'enviado')
                log.info('puente: caso %s enviado a la asociación', corto(cid))
                try:
                    self.al_cargar(cid)
                except Exception:
                    log.exception('puente: no pude avisar por Telegram')
                return 200, {'ok': True}
        return 404, {'error': 'ruta desconocida'}


def _manejador(puente: Puente):
    hosts = {f'127.0.0.1:{puente.puerto}', f'localhost:{puente.puerto}'}

    class Manejador(BaseHTTPRequestHandler):
        server_version = 'NivoEvweb'
        sys_version = ''

        def log_message(self, formato, *args):  # sin registro de accesos: las rutas no dicen nada útil
            pass

        def _autorizado(self) -> bool:
            if self.headers.get('Host', '') not in hosts:
                return False
            origen = self.headers.get('Origin')
            if origen and not origen.startswith('chrome-extension://'):
                return False
            clave = self.headers.get('X-Clave', '')
            return hmac.compare_digest(clave.encode('utf-8'), puente.clave.encode('utf-8'))

        def _responder(self, codigo: int, cuerpo: dict):
            datos = json.dumps(cuerpo, ensure_ascii=False).encode('utf-8')
            self.send_response(codigo)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(datos)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(datos)

        def _atender(self, metodo: str):
            if not self._autorizado():
                return self._responder(403, {'error': 'no autorizado'})
            cuerpo = None
            if metodo == 'POST':
                largo = int(self.headers.get('Content-Length') or 0)
                if largo > TAMANIO_MAXIMO_PEDIDO:
                    return self._responder(413, {'error': 'pedido demasiado grande'})
                try:
                    cuerpo = json.loads(self.rfile.read(largo) or b'{}')
                except ValueError:
                    return self._responder(400, {'error': 'JSON inválido'})
            try:
                codigo, respuesta = puente.atender(metodo, self.path, cuerpo)
            except Exception:
                log.exception('puente: error atendiendo un pedido')
                codigo, respuesta = 500, {'error': 'error del robot (ver robot.log)'}
            self._responder(codigo, respuesta)

        def do_GET(self):
            self._atender('GET')

        def do_POST(self):
            self._atender('POST')

        def do_OPTIONS(self):  # sin CORS: una página no puede hablarle al puente
            self._responder(403, {'error': 'no autorizado'})

    return Manejador
