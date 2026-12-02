"""Un .xlsx de una hoja, con formato (colores, bordes, anchos, fila fija, filtro e impresión), sin librerías.

Es el formato Office Open XML (ECMA-376) armado a mano con `zipfile`: así no hace falta bajar nada más para instalar el
robot, en Windows ni en Mac. Alcanza para un listado: textos, números y fechas, estilos por celda, celdas
combinadas, la fila de títulos fija, el filtro y la hoja apaisada en A4.

    libro = Libro('Hoja')
    libro.celda(1, 1, 'Título', negrita=True, tam=16)
    libro.celda(2, 1, dt.date.today(), formato='dd/mm/yyyy')
    datos = libro.bytes()
"""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from xml.sax.saxutils import escape

_PRINCIPAL = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_RELS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_INVALIDOS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f]')


def columna(n: int) -> str:
    """1 -> A, 27 -> AA."""
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _texto(v) -> str:
    return escape(_INVALIDOS.sub('', str(v)))


def _color(c: str) -> str:
    return 'FF' + c.lstrip('#').upper()


class _Estilos:
    """Fuentes, rellenos, bordes y formatos, sin repetir: cada combinación es un índice de `cellXfs`."""

    def __init__(self):
        self.fuentes = [('Calibri', 11, False, False, '000000')]
        self.rellenos = [None, 'gray125']
        self.bordes = [None]
        self.formatos = {}
        self.xfs = [(0, 0, 0, 0, None)]

    def indice(self, negrita=False, cursiva=False, tam=11, color='1F2933', fondo=None, borde=None,
               alinear=None, vertical='center', ajustar=False, formato=None, sangria=0) -> int:
        fuente = ('Calibri', tam, negrita, cursiva, color.lstrip('#').upper())
        if fuente not in self.fuentes:
            self.fuentes.append(fuente)
        relleno = fondo.lstrip('#').upper() if fondo else None
        if relleno and relleno not in self.rellenos:
            self.rellenos.append(relleno)
        b = borde.lstrip('#').upper() if borde else None
        if b not in self.bordes:
            self.bordes.append(b)
        num = 0
        if formato:
            num = self.formatos.setdefault(formato, 164 + len(self.formatos))
        alineacion = (alinear, vertical, ajustar, sangria)
        xf = (num, self.fuentes.index(fuente), self.rellenos.index(relleno) if relleno else 0, self.bordes.index(b),
              alineacion)
        if xf not in self.xfs:
            self.xfs.append(xf)
        return self.xfs.index(xf)

    def xml(self) -> str:
        partes = [f'<styleSheet xmlns="{_PRINCIPAL}">']
        if self.formatos:
            partes.append(f'<numFmts count="{len(self.formatos)}">'
                          + ''.join(f'<numFmt numFmtId="{i}" formatCode="{_texto(f)}"/>' for f, i in self.formatos.items())
                          + '</numFmts>')
        partes.append(f'<fonts count="{len(self.fuentes)}">')
        for nombre, tam, negrita, cursiva, color in self.fuentes:
            partes.append('<font>' + ('<b/>' if negrita else '') + ('<i/>' if cursiva else '')
                          + f'<sz val="{tam}"/><color rgb="{_color(color)}"/><name val="{nombre}"/><family val="2"/></font>')
        partes.append('</fonts>')
        partes.append(f'<fills count="{len(self.rellenos)}">')
        for r in self.rellenos:
            if r is None:
                partes.append('<fill><patternFill patternType="none"/></fill>')
            elif r == 'gray125':
                partes.append('<fill><patternFill patternType="gray125"/></fill>')
            else:
                partes.append(f'<fill><patternFill patternType="solid"><fgColor rgb="{_color(r)}"/>'
                              '<bgColor indexed="64"/></patternFill></fill>')
        partes.append('</fills>')
        partes.append(f'<borders count="{len(self.bordes)}">')
        for b in self.bordes:
            if b is None:
                partes.append('<border><left/><right/><top/><bottom/><diagonal/></border>')
            else:
                lado = f'style="thin"><color rgb="{_color(b)}"/>'
                partes.append(f'<border><left {lado}</left><right {lado}</right><top {lado}</top>'
                              f'<bottom {lado}</bottom><diagonal/></border>')
        partes.append('</borders>')
        partes.append('<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>')
        partes.append(f'<cellXfs count="{len(self.xfs)}">')
        for num, fuente, relleno, borde, alineacion in self.xfs:
            atributos = (f'numFmtId="{num}" fontId="{fuente}" fillId="{relleno}" borderId="{borde}" xfId="0"'
                         ' applyFont="1" applyFill="1" applyBorder="1" applyNumberFormat="1"')
            if alineacion is None:
                partes.append(f'<xf {atributos}/>')
                continue
            alinear, vertical, ajustar, sangria = alineacion
            a = (f' horizontal="{alinear}"' if alinear else '') + (f' vertical="{vertical}"' if vertical else '') \
                + (' wrapText="1"' if ajustar else '') + (f' indent="{sangria}"' if sangria else '')
            partes.append(f'<xf {atributos} applyAlignment="1"><alignment{a}/></xf>')
        partes.append('</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                      '</styleSheet>')
        return ''.join(partes)


class Libro:
    """Una hoja. Filas y columnas desde 1."""

    def __init__(self, nombre_hoja: str):
        self.nombre = _INVALIDOS.sub('', nombre_hoja)[:31] or 'Hoja1'
        self.celdas: dict[int, dict[int, tuple]] = {}
        self.anchos: dict[int, float] = {}
        self.alturas: dict[int, float] = {}
        self.combinadas: list[str] = []
        self.estilos = _Estilos()
        self.fija = 0  # filas fijas arriba (la de títulos de la tabla)
        self.filtro: str | None = None  # 'A5:J20'
        self.titulos_impresion: tuple[int, int] | None = None
        self.titulo_documento = ''

    def celda(self, fila: int, col: int, valor, **estilo):
        """`valor`: texto, número, fecha (`dt.date`) o None (celda vacía con estilo)."""
        self.celdas.setdefault(fila, {})[col] = (valor, self.estilos.indice(**estilo))

    def combinar(self, fila: int, col1: int, col2: int, fila2: int | None = None):
        self.combinadas.append(f'{columna(col1)}{fila}:{columna(col2)}{fila2 or fila}')

    # ------------------------------------------------------------------ el archivo
    def _hoja(self) -> str:
        filas = sorted(self.celdas) or [1]
        ultima_col = max((max(c) for c in self.celdas.values() if c), default=1)
        p = [f'<worksheet xmlns="{_PRINCIPAL}" xmlns:r="{_RELS}">',
             '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
             f'<dimension ref="A1:{columna(ultima_col)}{filas[-1]}"/>',
             '<sheetViews><sheetView workbookViewId="0" showGridLines="0" zoomScale="110">']
        if self.fija:
            arriba = f'A{self.fija + 1}'
            p.append(f'<pane ySplit="{self.fija}" topLeftCell="{arriba}" activePane="bottomLeft" state="frozen"/>'
                     f'<selection pane="bottomLeft" activeCell="{arriba}" sqref="{arriba}"/>')
        p.append('</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>')
        if self.anchos:
            p.append('<cols>' + ''.join(f'<col min="{c}" max="{c}" width="{w}" customWidth="1"/>'
                                        for c, w in sorted(self.anchos.items())) + '</cols>')
        p.append('<sheetData>')
        for f in filas:
            alto = self.alturas.get(f)
            p.append(f'<row r="{f}"' + (f' ht="{alto}" customHeight="1"' if alto else '') + '>')
            for c, (valor, s) in sorted(self.celdas.get(f, {}).items()):
                ref = f'{columna(c)}{f}'
                if valor is None or valor == '':
                    p.append(f'<c r="{ref}" s="{s}"/>')
                elif isinstance(valor, bool):
                    p.append(f'<c r="{ref}" s="{s}" t="b"><v>{int(valor)}</v></c>')
                elif isinstance(valor, (int, float)):
                    p.append(f'<c r="{ref}" s="{s}"><v>{valor}</v></c>')
                elif isinstance(valor, dt.date):
                    p.append(f'<c r="{ref}" s="{s}"><v>{(valor - dt.date(1899, 12, 30)).days}</v></c>')
                else:
                    p.append(f'<c r="{ref}" s="{s}" t="inlineStr"><is><t xml:space="preserve">{_texto(valor)}</t></is></c>')
            p.append('</row>')
        p.append('</sheetData>')
        if self.filtro:
            p.append(f'<autoFilter ref="{self.filtro}"/>')
        if self.combinadas:
            p.append(f'<mergeCells count="{len(self.combinadas)}">'
                     + ''.join(f'<mergeCell ref="{m}"/>' for m in self.combinadas) + '</mergeCells>')
        p.append('<printOptions horizontalCentered="1"/>'
                 '<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>'
                 '<pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
                 '<headerFooter><oddFooter>&amp;C&amp;8Página &amp;P de &amp;N</oddFooter></headerFooter>'
                 '</worksheet>')
        return ''.join(p)

    def _libro(self) -> str:
        hoja = "'" + _texto(self.nombre).replace("'", "''") + "'"
        nombres = []
        if self.filtro:
            a, b = self.filtro.split(':')
            abs_ = lambda r: re.sub(r'([A-Z]+)(\d+)', r'$\1$\2', r)  # noqa: E731
            nombres.append(f'<definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
                           f'{hoja}!{abs_(a)}:{abs_(b)}</definedName>')
        if self.titulos_impresion:
            desde, hasta = self.titulos_impresion
            nombres.append(f'<definedName name="_xlnm.Print_Titles" localSheetId="0">{hoja}!${desde}:${hasta}'
                           '</definedName>')
        return (f'<workbook xmlns="{_PRINCIPAL}" xmlns:r="{_RELS}"><bookViews><workbookView/></bookViews>'
                f'<sheets><sheet name="{_texto(self.nombre)}" sheetId="1" r:id="rId1"/></sheets>'
                + (f'<definedNames>{"".join(nombres)}</definedNames>' if nombres else '') + '</workbook>')

    def bytes(self) -> bytes:
        cabecera = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        ahora = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        archivos = {
            '[Content_Types].xml': (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                '</Types>'),
            '_rels/.rels': (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{_RELS}/officeDocument" Target="xl/workbook.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                f'<Relationship Id="rId3" Type="{_RELS}/extended-properties" Target="docProps/app.xml"/>'
                '</Relationships>'),
            'docProps/core.xml': (
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{_texto(self.titulo_documento)}</dc:title><dc:creator>Robot NIVO EvWeb</dc:creator>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{ahora}</dcterms:created></cp:coreProperties>'),
            'docProps/app.xml': (
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                '<Application>Robot NIVO EvWeb</Application></Properties>'),
            'xl/workbook.xml': self._libro(),
            'xl/_rels/workbook.xml.rels': (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{_RELS}/worksheet" Target="worksheets/sheet1.xml"/>'
                f'<Relationship Id="rId2" Type="{_RELS}/styles" Target="styles.xml"/>'
                '</Relationships>'),
            'xl/worksheets/sheet1.xml': self._hoja(),
            'xl/styles.xml': self.estilos.xml(),
        }
        salida = io.BytesIO()
        with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
            for nombre, contenido in archivos.items():
                z.writestr(nombre, cabecera + contenido)
        return salida.getvalue()
