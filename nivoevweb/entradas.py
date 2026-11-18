"""Por dónde entran los PDF de NIVO: una carpeta vigilada y una casilla de mail (IMAP).

- **Carpeta:** Descargas (donde cae el «Exportar» de NIVO en esta PC) y la carpeta de
  entrada del robot. Se toman sólo los PDF nuevos desde que el robot arrancó por
  primera vez, y sólo cuando el archivo terminó de bajarse (el tamaño no cambia entre
  dos vueltas).
- **Mail:** los mensajes que NIVO manda con «Enviar por email». Se leen sin marcarlos
  como leídos; sólo se marcan los que traían un PDF de NIVO.

Que un PDF sea de NIVO lo decide el lector (por el encabezado de la página), no el
nombre del archivo: el mail puede traerlo con el nombre del paciente.
"""
from __future__ import annotations

import datetime as dt
import email
import imaplib
import logging
import re
import ssl
from email.header import decode_header
from pathlib import Path

log = logging.getLogger('nivoevweb.entradas')

TAMANIO_MAXIMO = 15 * 1024 * 1024


# NIVO exporta con la hora de la descarga en el nombre: «Preanestesico-202611171428-….pdf» o
# «202611171652-….pdf». En Descargas sólo se abren esos: cualquier otro PDF bajado de internet
# no pasa por el lector (menos superficie de ataque y sin falsos positivos).
PATRON_NOMBRE_NIVO = re.compile(r'(^|[-_ ])\d{12}([-_ .]|$)')


def nombre_de_nivo(nombre: str) -> bool:
    return bool(PATRON_NOMBRE_NIVO.search(nombre))


class Carpetas:
    def __init__(self, carpetas: list[Path], desde: float, sin_filtro: list[Path] | None = None):
        """`sin_filtro`: carpetas donde se lee cualquier PDF (la carpeta de entrada del robot)."""
        self.sin_filtro = {Path(c).resolve() for c in sin_filtro or []}
        self.carpetas = [Path(c) for c in carpetas]
        self.desde = desde          # timestamp: no se miran PDF anteriores
        self.vistos: dict[Path, tuple[int, float]] = {}
        self.listos: set[Path] = set()

    def nuevos(self) -> list[tuple[bytes, str, str]]:
        """[(bytes, nombre, origen)] de los PDF nuevos y completos."""
        out = []
        for carpeta in self.carpetas:
            if not carpeta.exists():
                continue
            filtrar = carpeta.resolve() not in self.sin_filtro
            for f in carpeta.glob('*.pdf'):
                if filtrar and not nombre_de_nivo(f.name):
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                if f in self.listos or st.st_mtime < self.desde or st.st_size == 0 or st.st_size > TAMANIO_MAXIMO:
                    continue
                firma = (st.st_size, st.st_mtime)
                if self.vistos.get(f) != firma:  # primera vez o todavía se está escribiendo
                    self.vistos[f] = firma
                    continue
                try:
                    datos = f.read_bytes()
                except OSError:
                    continue
                self.listos.add(f)
                out.append((datos, f.name, f'carpeta:{carpeta.name}'))
        return out


def _texto_header(valor) -> str:
    partes = []
    for t, cod in decode_header(valor or ''):
        partes.append(t.decode(cod or 'utf-8', 'replace') if isinstance(t, bytes) else t)
    return ''.join(partes)


class Casilla:
    """IMAP con SSL. La contraseña (de aplicación, en Gmail) vive en el Administrador
    de credenciales de Windows, no en un archivo."""

    def __init__(self, servidor: str, usuario: str, clave: str, carpeta: str = 'INBOX', desde: dt.date | None = None):
        self.servidor, self.usuario, self.clave, self.carpeta = servidor, usuario, clave, carpeta
        self.desde = desde or dt.date.today()
        self.vistos: set[bytes] = set()  # UID ya revisados que no eran de NIVO: no se vuelven a bajar

    def _buscar(self, m) -> list[bytes]:
        if 'gmail' in self.servidor:
            # Gmail filtra en el servidor: sólo no leídos con un PDF adjunto.
            desde = self.desde.strftime('%Y/%m/%d')
            consulta = f'"is:unread has:attachment filename:pdf after:{desde}"'
            typ, data = m.uid('search', None, 'X-GM-RAW', consulta)
        else:
            typ, data = m.uid('search', None, f'(UNSEEN SINCE {self.desde.strftime("%d-%b-%Y")})')
        return data[0].split() if typ == 'OK' and data and data[0] else []

    def nuevos(self, es_de_nivo) -> list[tuple[bytes, str, str]]:
        """Baja los adjuntos PDF de los mensajes no leídos. `es_de_nivo(bytes) -> bool`
        decide cuáles marcar como leídos."""
        out = []
        # imaplib, sin contexto, NO verifica el certificado: alguien en la misma red podría
        # hacerse pasar por Gmail y quedarse con la contraseña. Se verifica siempre.
        m = imaplib.IMAP4_SSL(self.servidor, timeout=30, ssl_context=ssl.create_default_context())
        try:
            m.login(self.usuario, self.clave)
            m.select(f'"{self.carpeta}"')
            for uid in self._buscar(m):
                if uid in self.vistos:
                    continue
                typ, partes = m.uid('fetch', uid, '(BODY.PEEK[])')
                if typ != 'OK' or not partes or not isinstance(partes[0], tuple):
                    continue
                msg = email.message_from_bytes(partes[0][1])
                de_nivo = False
                for parte in msg.walk():
                    nombre = _texto_header(parte.get_filename())
                    tipo = parte.get_content_type()
                    if not (nombre.lower().endswith('.pdf') or tipo == 'application/pdf'):
                        continue
                    datos = parte.get_payload(decode=True) or b''
                    if not datos or len(datos) > TAMANIO_MAXIMO:
                        continue
                    if es_de_nivo(datos):
                        de_nivo = True
                        out.append((datos, nombre or 'adjunto.pdf', 'mail'))
                if de_nivo:
                    m.uid('store', uid, '+FLAGS', r'\Seen')
                else:
                    self.vistos.add(uid)
        finally:
            try:
                m.logout()
            except Exception:
                pass
        return out
