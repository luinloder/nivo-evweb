"""Robot NIVO -> EvWeb: lee los PDF de NIVO, avisa por Telegram y le pasa los casos a la
extensión de Chrome que rellena EvWeb.

    python robot.py                 corre el robot (Ctrl+C para cortar)
    python robot.py --probar a.pdf  lee PDF y muestra la tarjeta en la consola, sin Telegram
    python robot.py --sin-telegram  corre el robot mostrando las tarjetas en la consola

El robot nunca entra a EvWeb: la extensión rellena el formulario en tu sesión, y el que
toca «Finalizar carga de intervención» sos vos.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import logging
import re
import secrets
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from nivoevweb import config, documentos, faltantes, tarjeta
from nivoevweb import pdf as nivo
from nivoevweb.casos import CAMPOS_CORREGIBLES, Almacen, corto, sha256
from nivoevweb.entradas import Carpetas, Casilla
from nivoevweb.puente import Puente
from nivoevweb.telegram import Bot, ErrorTelegram

log = logging.getLogger('nivoevweb')

AYUDA = (
    '<b>Robot NIVO → EvWeb</b>\n\n'
    '• <b>Mandame el PDF de NIVO</b> (desde el celular, «Compartir» → Telegram) o exportalo a Descargas: '
    'te devuelvo la tarjeta y queda en el botón <b>NIVO</b> de EvWeb.\n'
    '• <b>Mandame la foto (o el PDF) del protocolo quirúrgico o del SISAO</b>: lo agrego a su caso. Del SISAO '
    'saco el número de autorización.\n'
    '• <b>✏️ Corregir</b>: elegís el dato y me lo escribís. <b>🗑 Ignorar</b>: no se factura por AMA.\n'
    '• <b>📤 Ya la envié</b>: cuando la enviaste a la asociación desde EvWeb.\n\n'
    'Todas las mañanas te recuerdo lo que quedó en EvWeb sin enviar y qué le falta.\n\n'
    'Los lunes te mando el listado de lo que le falta documentación (para abrir en Excel).\n\n'
    '/sinenviar: lo que está en EvWeb sin enviar\n/pendientes: casos sin cargar en EvWeb\n'
    '/faltantes: el listado de la documentación faltante, para Excel\n'
    '/resumen: cuántos hay en cada estado\n/ayuda: esto'
)


def es_de_nivo(datos: bytes) -> bool:
    try:
        return bool(nivo.leer_pdf(datos))
    except Exception:
        return False


class Robot:
    def __init__(self, sin_telegram: bool = False):
        self.cfg = config.cargar()
        self.alm = Almacen(config.DATOS)
        self.cerrojo = threading.RLock()  # el puente de la extensión corre en otro hilo
        cfg_e = self.alm.e['config']
        if 'desde' not in cfg_e:  # primera vez: no mirar los PDF viejos de Descargas
            cfg_e['desde'] = time.time()
            self.alm.guardar()
        self.carpetas = Carpetas([Path(c) for c in self.cfg['carpetas']], cfg_e['desde'], sin_filtro=[config.ENTRADA])
        self.casilla = None
        imap = self.cfg.get('imap')
        if imap:
            clave = config.secreto('imap_clave')
            if clave:
                self.casilla = Casilla(imap['servidor'], imap['usuario'], clave, imap.get('carpeta', 'INBOX'),
                                       dt.date.fromtimestamp(cfg_e['desde']))
            else:
                log.warning('Hay casilla configurada pero falta la contraseña: correr configurar.py')
        t0 = time.monotonic()
        token = None if sin_telegram else config.secreto('telegram_token')
        avisar_si_tarda('el token', t0)
        self.bot = Bot(token) if token else None
        self.tg = self.alm.e['telegram']
        tarjeta.NOMBRE_EN_TELEGRAM = bool(self.cfg.get('nombre_en_telegram'))
        self.codigo = None
        if self.bot and not self.tg.get('chat_id'):
            self.codigo = f'{secrets.randbelow(10**6):06d}'
        self._anotar_codigo()

    def _anotar_codigo(self):
        """El código de vinculación también queda en un archivo: con el robot sin ventana, verificar.py lo muestra."""
        try:
            ruta = config.ruta_vincular()
            if self.codigo:
                ruta.write_text(self.codigo, encoding='utf-8')
            elif ruta.exists():
                ruta.unlink()
        except OSError:
            pass

    # --------------------------------------------------------------- arranque
    def presentarse(self):
        if not self.bot:
            print('Sin Telegram: las tarjetas se muestran en esta consola.')
            return
        while True:
            try:
                yo = self.bot.quien_soy()
                break
            except ErrorTelegram as ex:
                print(f'Sin conexión con Telegram ({ex}). Reintento en 30 s…')
                time.sleep(30)
        print(f"Bot conectado: @{yo.get('username')}")
        if self.codigo:
            print('\n  Para vincular tu Telegram, mandale al bot este mensaje:\n')
            print(f'      /start {self.codigo}\n')
        else:
            print('Vinculado a tu chat. Esperando PDF de NIVO…')

    # --------------------------------------------------------------- publicar
    def publicar(self, cid: str, nuevo_mensaje: bool = False):
        caso = self.alm.casos[cid]
        if caso.get('manual'):  # cargada a mano en EvWeb: no hay tarjeta de NIVO; está en /sinenviar
            return
        v = self.alm.vista(cid)
        texto, botones = tarjeta.texto(caso, v), tarjeta.botones(caso)
        log.info('caso %s (%s): %s', cid[:10], tarjeta.iniciales_de(v), caso['estado'])
        chat = self.tg.get('chat_id')
        if not (self.bot and chat):
            print('\n' + re.sub(r'<[^>]+>', '', texto) + '\n')
            return
        if caso.get('mensaje_id') and not nuevo_mensaje:
            try:
                self.bot.editar(chat, caso['mensaje_id'], texto, botones)
                return
            except ErrorTelegram as ex:
                log.info('no se pudo editar la tarjeta (%s): se manda de nuevo', ex)
        msg = self.bot.enviar(chat, texto, botones)
        caso['mensaje_id'] = msg['message_id']
        self.alm.guardar()

    def avisar(self, texto: str):
        if self.bot and self.tg.get('chat_id'):
            try:
                self.bot.enviar(self.tg['chat_id'], texto)
            except ErrorTelegram as ex:
                log.warning('aviso no enviado: %s', ex)
        else:
            print(texto)

    # --------------------------------------------------------------- entradas
    def ingresar(self, lote):
        for datos, nombre, origen in lote:
            try:
                cambiados = self.alm.ingresar_pdf(datos, nombre, origen)
            except Exception:
                log.exception('no se pudo leer un PDF de %s', origen)
                continue
            for cid in cambiados:
                self.publicar(cid)

    def revisar_entradas(self, ahora: float, ultimo: dict):
        if ahora - ultimo.get('carpetas', 0) >= self.cfg['cada_cuanto_carpetas']:
            ultimo['carpetas'] = ahora
            self.ingresar(self.carpetas.nuevos())
        if self.casilla and ahora - ultimo.get('mail', 0) >= self.cfg['cada_cuanto_mail']:
            ultimo['mail'] = ahora
            try:
                self.ingresar(self.casilla.nuevos(es_de_nivo))
            except Exception as ex:
                log.warning('casilla de mail: %s', type(ex).__name__)

    # --------------------------------------------------------------- Telegram
    def atender(self, u: dict):
        if 'callback_query' in u:
            return self.atender_boton(u['callback_query'])
        msg = u.get('message') or {}
        chat = (msg.get('chat') or {}).get('id')
        texto = (msg.get('text') or '').strip()
        if not self.tg.get('chat_id'):
            if self.codigo and texto == f'/start {self.codigo}' and (msg.get('chat') or {}).get('type', 'private') == 'private':
                self.tg['chat_id'] = chat
                self.codigo = None
                self._anotar_codigo()
                self.alm.guardar()
                self.bot.enviar(chat, '¡Listo! Quedé vinculado a este chat.\n\n' + AYUDA)
                print('Vinculado a tu chat.')
            elif texto.startswith('/start') and self.codigo:
                # El bot es público: alguien podría probar códigos. A los 5 intentos fallidos se
                # cambia el código (se ve sólo en la consola de quien lo instala y en verificar.py).
                self.intentos = getattr(self, 'intentos', 0) + 1
                if self.intentos >= 5:
                    self.codigo = f'{secrets.randbelow(10**6):06d}'
                    self.intentos = 0
                    self._anotar_codigo()
                    log.warning('vinculación: 5 códigos equivocados; se generó otro')
                    print(f'\n  Hubo intentos con códigos equivocados. Código nuevo: /start {self.codigo}\n')
            return
        if chat != self.tg['chat_id']:
            log.warning('mensaje de un chat desconocido: ignorado')
            return

        if msg.get('document') or msg.get('photo'):
            if msg.get('photo'):
                datos = self.bot.bajar_archivo(msg['photo'][-1]['file_id'])  # la de más resolución
                nombre = 'foto.jpg'
            else:
                doc = msg['document']
                nombre = doc.get('file_name') or 'telegram'
                tipo = (doc.get('mime_type') or '').lower()
                if not (nombre.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png')) or tipo == 'application/pdf'
                        or tipo.startswith('image/')):
                    return self.bot.enviar(chat, 'Leo el PDF de NIVO y la foto o el PDF del protocolo quirúrgico y del SISAO.')
                datos = self.bot.bajar_archivo(doc['file_id'])
            if datos[:5] == b'%PDF-' and es_de_nivo(datos):
                antes = len(self.alm.casos)
                self.ingresar([(datos, nombre, 'telegram')])
                if len(self.alm.casos) == antes:
                    self.bot.enviar(chat, 'Leído. Si no aparece una tarjeta, es un preanestésico o un post que espera '
                                          'a su protocolo, o un PDF que ya había leído.')
                return
            return self.recibir_extra(chat, datos)
        if msg.get('voice') or msg.get('audio'):
            return self.bot.enviar(chat, 'Las notas de voz llegan en la fase 3. Por ahora, escribilo.')

        esperando = self.tg.get('esperando')
        if texto.startswith('/'):
            self.tg.pop('esperando', None)
            self.alm.guardar()
            comando = texto.split()[0].lower()
            if comando == '/pendientes':
                return self.pendientes(chat)
            if comando == '/resumen':
                return self.resumen(chat)
            if comando == '/sinenviar':
                return self.sin_enviar(chat)
            if comando == '/faltantes':
                return self.reporte_faltantes(chat)
            return self.bot.enviar(chat, AYUDA)
        if esperando and esperando.get('caso') in self.alm.casos:
            cid, campo = esperando['caso'], esperando['campo']
            self.alm.corregir(cid, campo, texto)
            self.tg.pop('esperando', None)
            self.alm.guardar()
            self.bot.enviar(chat, f'Anotado: {CAMPOS_CORREGIBLES.get(campo, campo)}.')
            return self.publicar(cid)
        self.bot.enviar(chat, 'Para corregir un dato, tocá ✏️ Corregir en la tarjeta. /ayuda')

    def atender_boton(self, q: dict):
        chat = ((q.get('message') or {}).get('chat') or {}).get('id')
        if chat != self.tg.get('chat_id'):
            return
        partes = (q.get('data') or '').split('|')
        accion = partes[0]
        if accion == 'adj':  # un PQ o SISAO que espera saber qué es o de qué caso es
            return self.atender_adjunto(q, partes)
        cid = self.alm.por_corto(partes[1]) if len(partes) > 1 else None
        if not cid:
            return self.bot.responder_boton(q['id'], 'Ese caso ya no está.')
        caso = self.alm.casos[cid]
        if accion in ('adjo', 'adjq') and len(partes) == 3:
            return self.deshacer_adjunto(q, cid, partes[2], otro_caso=accion == 'adjo')
        if accion == 'envr':  # desde el recordatorio: se actualizan la tarjeta y el recordatorio
            self.alm.cambiar_estado(cid, 'enviado')
            self.bot.responder_boton(q['id'], 'Enviada ✓')
            self.publicar(cid)
            return self.sin_enviar(chat, editar=q['message']['message_id'])
        if accion in ('ok', 'ign', 'rev', 'env'):
            if accion == 'rev':
                estado = 'cargado' if caso['estado'] == 'enviado' else 'nuevo'
            else:
                estado = {'ok': 'listo', 'ign': 'ignorado', 'env': 'enviado'}[accion]
            self.alm.cambiar_estado(cid, estado)
            self.bot.responder_boton(q['id'], tarjeta.NOMBRE_ESTADO[estado])
            if caso.get('mensaje_id') != q['message']['message_id']:
                caso['mensaje_id'] = q['message']['message_id']
            return self.publicar(cid)
        if accion == 'cor':
            self.bot.responder_boton(q['id'])
            return self.bot.editar(chat, q['message']['message_id'], tarjeta.texto(caso, self.alm.vista(cid))
                                   + '\n\n<b>¿Qué dato corregís?</b>', tarjeta.botones_campos(cid))
        if accion == 'volver':
            self.bot.responder_boton(q['id'])
            return self.publicar(cid)
        if accion == 'ver':
            self.bot.responder_boton(q['id'])
            return self.publicar(cid, nuevo_mensaje=True)
        if accion == 'campo' and len(partes) == 3:
            campo = partes[2]
            self.tg['esperando'] = {'caso': cid, 'campo': campo}
            self.alm.guardar()
            self.bot.responder_boton(q['id'])
            pista = ('Uno por línea, como «12.01.03 - Amigdalectomía».' if campo == 'codigos'
                     else 'Formato 14:35.' if 'anestesia' in campo else '')
            self.bot.enviar(chat, f'Escribí: <b>{CAMPOS_CORREGIBLES.get(campo, campo)}</b> '
                                  f'({html.escape(tarjeta.nombre_tg(self.alm.vista(cid)))}). {pista}')
            return
        self.bot.responder_boton(q['id'])

    def pendientes(self, chat):
        nuevos = [c for c in self.alm.casos.values() if c['estado'] == 'nuevo']
        if not nuevos:
            return self.bot.enviar(chat, 'No hay casos sin revisar. 👌')
        nuevos.sort(key=lambda c: c['datos'].get('fecha') or '')
        filas = []
        for c in nuevos[-20:]:
            v = self.alm.vista(c['id'])
            filas.append([{'text': f"{v.get('fecha') or '¿?'} · {tarjeta.nombre_tg(v)} · "
                                   f"{(v.get('obra_social') or '¿OS?')[:18]}", 'callback_data': f"ver|{corto(c['id'])}"}])
        self.bot.enviar(chat, f'<b>{len(nuevos)} sin revisar</b>. Tocá uno para ver la tarjeta.',
                        {'inline_keyboard': filas})

    def resumen(self, chat):
        cuenta: dict[str, int] = {}
        for c in self.alm.casos.values():
            cuenta[c['estado']] = cuenta.get(c['estado'], 0) + 1
        lineas = [f"{tarjeta.ICONO_ESTADO.get(k, '')} {tarjeta.NOMBRE_ESTADO.get(k, k)}: {n}" for k, n in sorted(cuenta.items())]
        sueltos = len(self.alm.e['sueltos'])
        if sueltos:
            lineas.append(f'⏳ Documentos esperando su protocolo: {sueltos}')
        self.bot.enviar(chat, '<b>Resumen</b>\n' + ('\n'.join(lineas) or 'Todavía no llegó ningún caso.'))

    # --------------------------------------------------------------- PQ y SISAO por Telegram
    def _rotulo(self, cid: str) -> str:
        v = self.alm.vista(cid)
        try:
            fecha = dt.date.fromisoformat(v.get('fecha')).strftime('%d/%m')
        except (TypeError, ValueError):
            fecha = '¿?'
        return f"{fecha} · {tarjeta.nombre_tg(v)} · {(v.get('obra_social') or '¿OS?')[:18]}"

    def recibir_extra(self, chat, datos: bytes):
        """Una foto o un PDF que no es de NIVO: protocolo quirúrgico o SISAO."""
        try:
            pdf = documentos.a_pdf(datos)
        except Exception:
            return self.bot.enviar(chat, 'No pude abrir ese archivo.')
        try:
            a = documentos.analizar(documentos.texto_de(datos))
        except documentos.SinTexto as ex:
            log.warning('OCR: %s', ex)
            a = documentos.analizar('')
        huella = sha256(pdf)
        archivo = self.alm.carpeta / 'pdfs' / f'{huella}.pdf'
        if not archivo.exists():
            archivo.write_bytes(pdf)
        clave = huella[:12]
        puntajes = self._candidatos(a)
        self.tg.setdefault('adjuntos', {})[clave] = {
            'archivo': archivo.name, 'tipo': a['tipo'], 'autorizacion': a['autorizacion'],
            'cuando': dt.datetime.now().isoformat(timespec='seconds'),
            'sugeridos': [k for _, k in puntajes[:8]],
        }
        self.alm.guardar()
        log.info('documento recibido por Telegram: %s', a['tipo'] or 'sin reconocer')
        return self.resolver_adjunto(chat, clave, self._caso_de_clave(documentos.elegir_caso(puntajes)))

    def _candidatos(self, a: dict) -> list[tuple[float, str]]:
        """De qué caso puede ser un documento, de más a menos probable. Claves: el caso del robot
        (`corto`) o «m:<n.º>» para una intervención que Arturo cargó a mano en EvWeb y el robot
        conoce por la lista que lee la extensión."""
        out = []
        for cid, c in self.alm.casos.items():
            # los cargados a mano entran abajo, por la lista de EvWeb (sólo se sabe apellido y fecha)
            if c['estado'] not in ('nuevo', 'listo', 'cargado') or c.get('manual'):
                continue
            v = self.alm.vista(cid)
            p = documentos.puntaje(v, a)
            if a['tipo'] == 'sisao':  # el SISAO es de OSEP
                p += 1 if tarjeta.es_osep(v.get('obra_social')) else -1
            out.append((p, corto(cid), v.get('fecha') or ''))
        for i in self.alm.intervenciones_evweb():
            if i.get('id') and not any(c.get('evweb_id') == i['id'] and not c.get('manual') for c in self.alm.casos.values()):
                p = documentos.puntaje_evweb(i, a)
                if a['tipo'] == 'sisao':
                    p += 1 if tarjeta.es_osep(i.get('obra_social')) else -1
                try:
                    fecha = dt.datetime.strptime(i.get('fecha') or '', '%d/%m/%Y').date().isoformat()
                except ValueError:
                    fecha = ''
                out.append((p, f"m:{i['id']}", fecha))
        out.sort(key=lambda x: (x[0], x[2]), reverse=True)
        return [(p, k) for p, k, _ in out]

    def _caso_de_clave(self, k: str | None) -> str | None:
        if not k:
            return None
        if k.startswith('m:'):
            return self.alm.caso_de_evweb(k[2:])
        return self.alm.por_corto(k)

    def _rotulo_clave(self, k: str) -> str | None:
        if k.startswith('m:'):
            i = next((x for x in self.alm.intervenciones_evweb(False) if x.get('id') == k[2:]), None)
            return i and f"{(i.get('fecha') or '¿?')[:5]} · {tarjeta.paciente_tg(i)} · {(i.get('obra_social') or '')[:16]} · n.º {i['id']}"
        cid = self.alm.por_corto(k)
        return cid and self._rotulo(cid)

    def reintentar_adjuntos(self):
        """Llegó la lista de EvWeb: los documentos que esperaban de qué caso son se vuelven a mirar,
        porque ahora el robot conoce las intervenciones cargadas a mano."""
        chat = self.tg.get('chat_id')
        if not (self.bot and chat):
            return
        for clave, adj in list(self.tg.get('adjuntos', {}).items()):
            if not adj.get('tipo'):
                continue
            ruta = self.alm.carpeta / 'pdfs' / adj['archivo']
            if not ruta.exists():
                continue
            try:
                a = documentos.analizar(documentos.texto_de(ruta.read_bytes()))
            except documentos.SinTexto:
                continue
            a['tipo'] = adj['tipo']
            puntajes = self._candidatos(a)
            nuevos = [k for _, k in puntajes[:8]]
            cid = self._caso_de_clave(documentos.elegir_caso(puntajes))
            if cid:
                log.info('documento que esperaba: encontré su caso con la lista de EvWeb')
                self.resolver_adjunto(chat, clave, cid)
            elif nuevos and nuevos != adj.get('sugeridos'):
                adj['sugeridos'] = nuevos
                self.alm.guardar()
                self.resolver_adjunto(chat, clave)

    def resolver_adjunto(self, chat, clave: str, cid: str | None = None):
        adj = self.tg['adjuntos'][clave]
        if not adj.get('tipo'):
            return self.bot.enviar(chat, 'Recibí un documento y no reconocí qué es. ¿Qué es?', {'inline_keyboard': [
                [{'text': '📄 Protocolo quirúrgico', 'callback_data': f'adj|{clave}|t|quirurgico'}],
                [{'text': '🧾 SISAO (OSEP)', 'callback_data': f'adj|{clave}|t|sisao'}],
                [{'text': '✖ No es para EvWeb', 'callback_data': f'adj|{clave}|x'}]]})
        nombre = documentos.TIPOS[adj['tipo']]
        if not cid:
            filas = [[{'text': r, 'callback_data': f'adj|{clave}|c|{k}'}]
                     for k in adj.get('sugeridos', []) if (r := self._rotulo_clave(k))]
            filas.append([{'text': '✖ No es de ninguno', 'callback_data': f'adj|{clave}|x'}])
            aut = f" (autorización {adj['autorizacion']})" if adj.get('autorizacion') else ''
            texto = f'Recibí un <b>{nombre}</b>{aut}. ¿De qué caso es?'
            if len(filas) == 1:
                texto = (f'Recibí un <b>{nombre}</b>{aut} y no encuentro de qué caso es. Si la intervención la '
                         'cargaste a mano en EvWeb, abrí EvWeb: la extensión le pasa la lista al robot y te lo '
                         'vuelvo a ofrecer solo.')
            return self.bot.enviar(chat, texto, {'inline_keyboard': filas})
        datos = (self.alm.carpeta / 'pdfs' / adj['archivo']).read_bytes()
        self.alm.agregar_extra(cid, adj['tipo'], datos, 'telegram', adj.get('autorizacion'))
        del self.tg['adjuntos'][clave]
        self.alm.guardar()
        caso, v = self.alm.casos[cid], self.alm.vista(cid)
        partes = [f'📎 <b>{nombre}</b> agregado a {html.escape(self._rotulo(cid))}.']
        if adj['tipo'] == 'sisao' and adj.get('autorizacion'):
            if v.get('autorizacion') == adj['autorizacion']:
                partes.append(f"Autorización: <b>{adj['autorizacion']}</b> (va a EvWeb con el botón).")
            else:
                partes.append(f"El SISAO dice {html.escape(adj['autorizacion'])}, pero el caso ya tenía la autorización "
                              f"{html.escape(str(v.get('autorizacion')))}. Dejé la que estaba; corregila si hace falta.")
        doc = self.alm.documentacion(cid)
        partes.append('Falta: ' + ', '.join(doc['falta']) + '.' if doc['falta'] else 'Con esto, la documentación está completa ✓.')
        if caso['estado'] == 'cargado':
            n = f" (n.º {caso['evweb_id']})" if caso.get('evweb_id') else ''
            partes.append(f'Esa intervención{n} ya está en EvWeb: abrila con <b>Editar</b> y tocá <b>NIVO</b> → '
                          '<b>Subir y clasificar</b>.')
        k = corto(cid)
        self.bot.enviar(chat, '\n'.join(partes), {'inline_keyboard': [[
            {'text': '↩️ Era de otro caso', 'callback_data': f'adjo|{k}|{clave}'},
            {'text': '🗑 Quitar', 'callback_data': f'adjq|{k}|{clave}'}]]})
        self.publicar(cid)

    def atender_adjunto(self, q: dict, partes: list[str]):
        chat = q['message']['chat']['id']
        clave = partes[1] if len(partes) > 1 else ''
        if clave not in self.tg.get('adjuntos', {}):
            return self.bot.responder_boton(q['id'], 'Ese documento ya se resolvió.')
        self.bot.responder_boton(q['id'])
        if len(partes) == 3 and partes[2] == 'x':
            archivo = self.tg['adjuntos'].pop(clave)['archivo']
            self.alm.guardar()
            self._borrar_si_huerfano(archivo)
            return self.bot.editar(chat, q['message']['message_id'], 'Listo: ese documento no se usa (lo borré).')
        if len(partes) == 4 and partes[2] == 't' and partes[3] in documentos.TIPOS:
            self.tg['adjuntos'][clave]['tipo'] = partes[3]
            self.alm.guardar()
            self.bot.editar(chat, q['message']['message_id'], f'Es un {documentos.TIPOS[partes[3]]}.')
            return self.resolver_adjunto(chat, clave)
        if len(partes) == 4 and partes[2] == 'c' and (cid := self._caso_de_clave(partes[3])):
            self.bot.editar(chat, q['message']['message_id'], f'Es de {html.escape(self._rotulo(cid))}.')
            return self.resolver_adjunto(chat, clave, cid)

    def _borrar_si_huerfano(self, archivo: str):
        """Un documento que no quedó en ningún caso no se guarda: trae datos del paciente."""
        en_uso = any(d['archivo'] == archivo for c in self.alm.casos.values() for d in c['documentos'])
        en_uso |= any(a['archivo'] == archivo for a in self.tg.get('adjuntos', {}).values())
        if not en_uso:
            (self.alm.carpeta / 'pdfs' / archivo).unlink(missing_ok=True)

    def deshacer_adjunto(self, q: dict, cid: str, clave: str, otro_caso: bool):
        chat = q['message']['chat']['id']
        caso = self.alm.casos[cid]
        doc = next((d for d in caso['documentos'] if d['archivo'].startswith(clave)), None)
        if not doc:
            return self.bot.responder_boton(q['id'], 'Ese documento ya no está en el caso.')
        self.bot.responder_boton(q['id'])
        # La autorización que puso este SISAO se va con él.
        aut = caso.get('correcciones', {}).get('autorizacion') if doc['tipo'] == 'sisao' else None
        sugeridos = [corto(c) for c, x in self.alm.casos.items() if x['estado'] in ('nuevo', 'listo', 'cargado') and c != cid]
        self.alm.quitar_extra(cid, doc['archivo'])
        if aut:
            caso['correcciones'].pop('autorizacion', None)
            self.alm.guardar()
        self.publicar(cid)
        if not otro_caso:
            self._borrar_si_huerfano(doc['archivo'])
            return self.bot.editar(chat, q['message']['message_id'], f'Quitado de {html.escape(self._rotulo(cid))}.')
        sugeridos.sort(key=lambda k: self.alm.vista(self.alm.por_corto(k)).get('fecha') or '', reverse=True)
        self.tg.setdefault('adjuntos', {})[clave] = {'archivo': doc['archivo'], 'tipo': doc['tipo'], 'autorizacion': aut,
                                                    'cuando': dt.datetime.now().isoformat(timespec='seconds'),
                                                    'sugeridos': sugeridos[:8]}
        self.alm.guardar()
        self.bot.editar(chat, q['message']['message_id'], f'Quitado de {html.escape(self._rotulo(cid))}.')
        return self.resolver_adjunto(chat, clave)

    # --------------------------------------------------------------- lo que quedó sin enviar
    def sin_enviar(self, chat, recordatorio: bool = False, editar: int | None = None):
        casos = sorted((c for c in self.alm.casos.values() if c['estado'] == 'cargado'),
                       key=lambda c: c['datos'].get('fecha') or '')
        # Las que están «SIN ENVIAR» en EvWeb y no pasaron por el robot (cargadas a mano).
        otras, leida = self.alm.sin_enviar_en_evweb()
        if leida:
            try:
                leida = dt.datetime.fromisoformat(leida).strftime('%d/%m %H:%M')
            except ValueError:
                pass
        pie = (f'\n<i>Según la lista de EvWeb del {leida}: se actualiza sola cada vez que abrís EvWeb.</i>' if leida
               else '\n<i>Todavía no leí la lista de EvWeb: abrí EvWeb una vez y la leo sola.</i>')
        if not casos and not otras:
            vacio = '📋 No queda nada en EvWeb sin enviar. 👌' + pie
            if editar:
                return self.bot.editar(chat, editar, vacio)
            if not recordatorio or not leida:
                self.bot.enviar(chat, vacio)
            return
        docs = {c['id']: self.alm.documentacion(c['id']) for c in casos}
        completas = sum(1 for d in docs.values() if not d['falta'] and not d['por_subir'])
        lineas = [tarjeta.linea_sin_enviar(c, self.alm.vista(c['id']), docs[c['id']]) for c in casos[-25:]]
        if otras:
            otras.sort(key=lambda i: (i.get('fecha') or '')[6:] + (i.get('fecha') or '')[3:5] + (i.get('fecha') or '')[:2])
            if casos:
                lineas.append('<b>Cargadas a mano</b> (no sé qué documentación tienen):')
            for i in otras[-30:]:
                lineas.append(tarjeta.linea_evweb(i))
        total = len(casos) + len(otras)
        texto = (f"📋 <b>En EvWeb sin enviar: {total}</b>"
                 + (f" · {completas} completa{'s' if completas > 1 else ''}" if completas else '') + '\n'
                 + '\n'.join(lineas)
                 + ('\n\nMandame la foto del PQ o del SISAO cuando lo tengas. Cuando la envíes desde EvWeb, tocá «Ya la envié».'
                    if casos else '') + pie)
        botones = {'inline_keyboard': [[{'text': f"📤 Ya la envié · {self._rotulo(c['id'])}",
                                         'callback_data': f"envr|{corto(c['id'])}"}] for c in casos[-10:]]}
        if editar:
            return self.bot.editar(chat, editar, texto, botones)
        self.bot.enviar(chat, texto, botones)

    def reporte_faltantes(self, chat, automatico: bool = False):
        """El listado de la documentación faltante: una línea de resumen y el Excel con formato. El automático (los
        lunes) no se manda si no hay nada."""
        filas = faltantes.filas(self.alm, con_nombre=tarjeta.NOMBRE_EN_TELEGRAM)
        if not filas:
            if not automatico:
                self.bot.enviar(chat, faltantes.resumen(filas))
            return
        self.bot.enviar_documento(chat, faltantes.nombre_archivo(), faltantes.xlsx_de(filas), faltantes.resumen(filas),
                                  faltantes.MIME)

    def reportar_faltantes_si_toca(self):
        """Una vez por semana, el día configurado («dia_reporte_faltantes», por defecto el lunes: 0) desde la hora del
        recordatorio. Si la PC estaba apagada ese día, sale al prenderla en la misma semana."""
        chat = self.tg.get('chat_id')
        if not (self.bot and chat):
            return
        hoy = dt.date.today()
        semana = '%d-%02d' % hoy.isocalendar()[:2]
        dia = int(self.cfg.get('dia_reporte_faltantes', 0))
        if (self.tg.get('reporte_faltantes') == semana or hoy.weekday() < dia
                or dt.datetime.now().strftime('%H:%M') < self.cfg.get('hora_recordatorio', '08:30')):
            return
        self.tg['reporte_faltantes'] = semana
        self.alm.guardar()
        self.reporte_faltantes(chat, automatico=True)

    def recordar_si_toca(self):
        """Una vez por día, desde la hora configurada (o al prender la PC, si estaba apagada)."""
        chat = self.tg.get('chat_id')
        if not (self.bot and chat):
            return
        hoy = dt.date.today().isoformat()
        if self.tg.get('recordado') == hoy or dt.datetime.now().strftime('%H:%M') < self.cfg.get('hora_recordatorio', '08:30'):
            return
        self.tg['recordado'] = hoy
        self.alm.guardar()
        self.sin_enviar(chat, recordatorio=True)

    # --------------------------------------------------------------- bucle
    def al_borrar(self, caso: dict):
        """Se borró un caso desde el panel de EvWeb (era una prueba): su tarjeta de Telegram lo dice."""
        chat = self.tg.get('chat_id')
        if self.bot and chat and caso and caso.get('mensaje_id'):
            self.bot.editar(chat, caso['mensaje_id'], '🗑 <i>Caso borrado desde EvWeb (era una prueba).</i>')

    def al_cargar(self, cid: str):
        """La extensión avisa que el caso quedó guardado en EvWeb: se actualiza la tarjeta."""
        self.publicar(cid)

    def correr(self):
        self.presentarse()
        with self.cerrojo:
            if (n := self.alm.limpiar_sueltos_vacios()):
                log.info('limpieza: %s documentos sin datos (no eran de NIVO) quitados', n)
        t0 = time.monotonic()
        clave = config.clave_puente()
        avisar_si_tarda('la clave del puente', t0)
        Puente(self.alm, self.cerrojo, clave, int(self.cfg['puerto_puente']),
               al_cargar=self.al_cargar, al_listado=self.reintentar_adjuntos, al_borrar=self.al_borrar).arrancar()
        ultimo: dict = {}
        ultima_limpieza = 0.0
        espera_error = 5
        while True:
            try:
                if self.bot:
                    ups = self.bot.novedades(self.tg.get('offset'), espera=10)
                    for u in ups:
                        with self.cerrojo:
                            self.tg['offset'] = u['update_id'] + 1
                            self.alm.guardar()
                            try:
                                self.atender(u)
                            except ErrorTelegram as ex:
                                log.warning('Telegram: %s', ex)
                            except Exception:
                                log.exception('error atendiendo un mensaje (el robot sigue)')
                else:
                    time.sleep(5)
                ahora = time.time()
                with self.cerrojo:
                    self.revisar_entradas(ahora, ultimo)
                    self.recordar_si_toca()
                    self.reportar_faltantes_si_toca()
                    if ahora - ultima_limpieza > 6 * 3600:
                        ultima_limpieza = ahora
                        self.alm.borrar_pdfs_viejos(self.cfg['dias_de_pdf'])
                        n = self.alm.anonimizar_viejos(int(self.cfg.get('dias_de_datos', 90)))
                        if n:
                            log.info('retención: %s casos viejos quedaron sin datos personales', n)
                espera_error = 5
            except ErrorTelegram as ex:
                log.warning('Telegram: %s — reintento en %s s', ex, espera_error)
                time.sleep(espera_error)
                espera_error = min(espera_error * 2, 60)
            except Exception:
                log.exception('error inesperado (el robot sigue)')
                time.sleep(espera_error)
                espera_error = min(espera_error * 2, 60)


def probar(rutas: list[str]):
    """Lee PDF sueltos y muestra la tarjeta en la consola. No guarda nada."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        alm = Almacen(Path(tmp))
        for r in rutas:
            p = Path(r)
            alm.ingresar_pdf(p.read_bytes(), p.name, 'prueba')
        for cid in alm.casos:
            print('\n' + re.sub(r'<[^>]+>', '', tarjeta.texto(alm.casos[cid], alm.vista(cid))) + '\n')
        if alm.e['sueltos']:
            print(f"(+ {len(alm.e['sueltos'])} documento(s) sin protocolo)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--probar', nargs='+', metavar='PDF')
    ap.add_argument('--sin-telegram', action='store_true')
    a = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if a.probar:
        return probar(a.probar)
    config.DATOS.mkdir(parents=True, exist_ok=True)
    cerrojo = tomar_cerrojo()
    if cerrojo is None:
        print('Ya hay un robot corriendo (probablemente el que arranca con Windows). No arranco otro.')
        return
    handlers = [RotatingFileHandler(config.DATOS / 'robot.log', maxBytes=1_000_000, backupCount=3, encoding='utf-8')]
    if sys.stderr is not None:  # con pythonw (arranque con Windows) no hay consola
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    log.info('robot iniciado')
    try:
        Robot(sin_telegram=a.sin_telegram).correr()
    except KeyboardInterrupt:
        print('\nRobot detenido.')
    except Exception:
        log.exception('el robot se cayó')
        raise


def avisar_si_tarda(que: str, desde: float):
    """El almacén de credenciales debería contestar en el acto: si tarda, queda en el registro. (El 18/11/2026 se
    sospechó del Llavero por un arranque de 35 s en las Mac de GitHub; no era: era el getfqdn del puente, ver
    puente._Servidor. Este aviso quedó como control.)"""
    s = time.monotonic() - desde
    if s > 3:
        log.warning('el almacén de credenciales tardó %.0f s en dar %s', s, que)


def tomar_cerrojo():
    """Un solo robot a la vez: dos robots se pisarían en Telegram y en el estado."""
    f = open(config.DATOS / 'robot.lock', 'a+')
    try:
        f.seek(0)
        try:
            import msvcrt  # Windows
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except ImportError:
            import fcntl  # Mac
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f  # queda abierto (y tomado) mientras viva el proceso


if __name__ == '__main__':
    main()
