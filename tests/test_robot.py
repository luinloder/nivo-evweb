"""Pruebas con PDF sintéticos que imitan la forma de los de NIVO. Datos inventados.

    python -m unittest discover -s tests -v
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nivoevweb import pdf as nivo  # noqa: E402
from nivoevweb import tarjeta  # noqa: E402
from nivoevweb.casos import Almacen, corto  # noqa: E402

# Arial de Windows o de Mac; si no hay, la Helvetica que trae PyMuPDF (alcanza para las tildes y la ñ)
FUENTE = next((f for f in (r'C:\Windows\Fonts\arial.ttf', '/System/Library/Fonts/Supplemental/Arial.ttf',
                           '/Library/Fonts/Arial.ttf') if Path(f).exists()), None)
LETRA = {'fontname': 'arial', 'fontfile': FUENTE} if FUENTE else {'fontname': 'helv'}


def pagina(doc, filas):
    """filas: lista de listas de celdas; cada celda en una columna fija."""
    p = doc.new_page(width=595, height=842)
    y = 40
    for celdas in filas:
        x = 30
        for c in celdas:
            p.insert_text((x, y), c, fontsize=9, **LETRA)
            x += 190
        y += 14
    return p


def encabezado(titulo, fecha, dni='30111222', afiliado='Nro de afiliado: 998877'):
    return [
        [titulo, f'Fecha: {fecha}', 'Institución: Clínica Prueba'],
        ['Paciente: Prueba Gómez, Juana Ana', f'Documento: {dni}'],
        ['Edad: 45 años', 'Género: Femenino'],
        ['Peso: 70 kg', 'ASA: 2'],
        ['Obra Social: OSEP', afiliado],
    ]


def pdf_pre(fecha='14/11/2026', dni='30111222'):
    d = fitz.open()
    pagina(d, encabezado('Evaluación Pre - Anestésica', fecha, dni) + [
        ['Interrogatorio general'], ['Alergias:', 'No refiere'], ['Página 1 de 1']])
    return d.tobytes()


def filas_protocolo(fecha='16/11/2026', dni='30111222', con_codigos=True):
    filas = encabezado('Protocolo Anestésico', fecha, dni, 'Nro Afiliado: 998877') + [
        ['Práctica realizada: Amigdalectomía + adenoidectomía'],
        ['Urgencia: No', 'Cirujanos: Pérez', 'Anestesiólogos: Ejemplo'],
        ['Ingreso a quirófano: 13:50 hs.', 'Inicio de anestesia: 14:05 hs.', 'Inicio de cirugía: 14:20 hs.'],
        ['Egreso de quirófano: 19:40 hs.', 'Fin de anestesia: 19:30 hs.', 'Fin de cirugía: 19:10 hs.'],
        ['Técnicas Anestésicas'], ['Anestesia general: balanceada.'],
    ]
    if con_codigos:
        filas += [['Prácticas nomencladas'], ['12.01.03 - Amigdalectomía (C3) — 100 %'],
                  ['12.01.04 - Adenoidectomía (C2) — 50 %']]
    filas += [['Matriculas: 12345'], ['Página 1 de 1']]
    return filas


def pdf_protocolo(**kw):
    d = fitz.open()
    pagina(d, filas_protocolo(**kw))
    return d.tobytes()


def pdf_combinado():
    d = fitz.open()
    pagina(d, encabezado('Evaluación Pre - Anestésica', '14/11/2026') + [['Página 1 de 1']])
    pagina(d, filas_protocolo())
    return d.tobytes()


class Lector(unittest.TestCase):
    def test_protocolo(self):
        docs = nivo.leer_pdf(pdf_protocolo())
        self.assertEqual([d.tipo for d in docs], ['protocolo'])
        v = nivo.datos_del_caso(docs)
        self.assertEqual(v['fecha'], '2026-11-16')
        self.assertEqual(v['documento'], '30111222')
        self.assertEqual((v['edad'], v['edad_unidad']), (45, 'Años'))
        self.assertEqual(v['obra_social'], 'OSEP')
        self.assertEqual(v['afiliado'], '998877')
        self.assertEqual(v['cirujanos'], 'Pérez')
        self.assertEqual((v['inicio_anestesia'], v['fin_anestesia']), ('14:05', '19:30'))
        self.assertEqual(v['matricula'], '12345')
        self.assertEqual([c['codigo'] for c in v['codigos']], ['12.01.03', '12.01.04'])
        self.assertEqual(v['codigos'][0]['complejidad'], '3')
        self.assertEqual(v['codigos'][1]['porcentaje'], '50')

    def test_combinado_separa_documentos(self):
        docs = nivo.leer_pdf(pdf_combinado())
        self.assertEqual([d.tipo for d in docs], ['preanestesico', 'protocolo'])

    def test_no_nivo(self):
        d = fitz.open()
        pagina(d, [['Factura B'], ['Total: 1000']])
        self.assertEqual(nivo.leer_pdf(d.tobytes()), [])


class Casos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_pre_antes_que_el_protocolo(self):
        self.assertEqual(self.alm.ingresar_pdf(pdf_pre(), 'Preanestesico-1.pdf', 'prueba'), [])
        self.assertEqual(len(self.alm.e['sueltos']), 1)
        cambiados = self.alm.ingresar_pdf(pdf_protocolo(), 'Protocoloanestesico-2.pdf', 'prueba')
        self.assertEqual(len(cambiados), 1)
        caso = self.alm.casos[cambiados[0]]
        self.assertEqual(sorted(d['tipo'] for d in caso['documentos']), ['preanestesico', 'protocolo'])
        self.assertEqual(self.alm.e['sueltos'], [])

    def test_pre_de_otro_paciente_no_se_pega(self):
        self.alm.ingresar_pdf(pdf_pre(dni='40999888'), 'a.pdf', 'prueba')
        cid = self.alm.ingresar_pdf(pdf_protocolo(), 'b.pdf', 'prueba')[0]
        self.assertEqual([d['tipo'] for d in self.alm.casos[cid]['documentos']], ['protocolo'])
        self.assertEqual(len(self.alm.e['sueltos']), 1)

    def test_mismo_pdf_dos_veces(self):
        b = pdf_protocolo()
        self.assertEqual(len(self.alm.ingresar_pdf(b, 'x.pdf', 'prueba')), 1)
        self.assertEqual(self.alm.ingresar_pdf(b, 'x.pdf', 'prueba'), [])

    def test_procesados_no_guardan_el_nombre_del_paciente(self):
        self.alm.ingresar_pdf(pdf_protocolo(), 'Protocoloanestesico-202611161200-Prueba_Juana.pdf', 'prueba')
        texto = json.dumps(self.alm.e['procesados'])
        self.assertNotIn('Prueba_Juana', texto)

    def test_corregir_codigos_y_autorizacion(self):
        cid = self.alm.ingresar_pdf(pdf_protocolo(con_codigos=False), 'x.pdf', 'prueba')[0]
        self.assertEqual(self.alm.vista(cid)['codigos'], [])
        self.alm.corregir(cid, 'codigos', '12.01.03 - Amigdalectomía\n12.01.04 - Adenoidectomía')
        self.alm.corregir(cid, 'autorizacion', ' 556677 ')
        v = self.alm.vista(cid)
        self.assertEqual([c['codigo'] for c in v['codigos']], ['12.01.03', '12.01.04'])
        self.assertEqual(v['autorizacion'], '556677')


class Tarjeta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))
        self.cid = self.alm.ingresar_pdf(pdf_combinado(), 'x.pdf', 'prueba')[0]
        self.caso = self.alm.casos[self.cid]

    def tearDown(self):
        self.tmp.cleanup()

    def test_por_defecto_iniciales_en_telegram(self):
        # el paquete viene con el nombre apagado: Telegram no cifra los chats con bots
        self.assertFalse(tarjeta.NOMBRE_EN_TELEGRAM)
        t = tarjeta.texto(self.caso, self.alm.vista(self.cid))
        self.assertNotIn('Juana', t)
        self.assertIn('J. A. P. G.', t)

    def test_nombre_si_dni_y_afiliado_no(self):
        # Arturo, 17/11/2026: «me sirve más poder ver el nombre concreto». El DNI y el afiliado siguen fuera.
        # (Es su ajuste: «nombre_en_telegram» prendido en su config.json.)
        tarjeta.NOMBRE_EN_TELEGRAM = True
        self.addCleanup(setattr, tarjeta, 'NOMBRE_EN_TELEGRAM', False)
        t = tarjeta.texto(self.caso, self.alm.vista(self.cid))
        for prohibido in ('30111222', '998877'):
            self.assertNotIn(prohibido, t)
        self.assertIn('Prueba Gómez, Juana Ana', t)
        self.assertEqual(tarjeta.nombre_de({'paciente': None, 'iniciales': 'O. P.'}), 'O. P.')  # cargada a mano
        self.assertIn('más de 5 h', t)  # 14:05 -> 19:30
        self.assertIn('12.01.03', t)

    def test_botones_sin_dni_y_cortos(self):
        for teclado in (tarjeta.botones(self.caso), tarjeta.botones_campos(self.cid)):
            for fila in teclado['inline_keyboard']:
                for b in fila:
                    self.assertNotIn('30111222', b['callback_data'])
                    self.assertLessEqual(len(b['callback_data'].encode('utf-8')), 64)
        self.assertEqual(self.alm.por_corto(corto(self.cid)), self.cid)

    def test_faltantes(self):
        v = self.alm.vista(self.cid)
        f = tarjeta.faltantes(v, self.caso['documentos'])
        self.assertTrue(any('autorización' in x for x in f))  # el caso sintético es de OSEP
        self.assertTrue(any('SISAO' in x for x in f))
        self.assertFalse(any('DNI' in x for x in f))
        # La autorización y el SISAO sólo los pide OSEP (Arturo, 17/11/2026).
        otra = dict(v, obra_social='OSPRERA')
        self.assertFalse(any('autorización' in x or 'SISAO' in x for x in tarjeta.faltantes(otra, self.caso['documentos'])))
        self.assertTrue(tarjeta.es_osep('OSEP - Efectores Externos') and tarjeta.es_osep('osep'))
        self.assertFalse(tarjeta.es_osep('OSEPJUB') or tarjeta.es_osep(None))
        v['documento'] = 'HC 595941'
        self.assertTrue(any('DNI' in x for x in tarjeta.faltantes(v, self.caso['documentos'])))

    def test_iniciales(self):
        self.assertEqual(tarjeta.iniciales('Paez Arce, Gonzalo Ivan'), 'G. I. P. A.')
        self.assertEqual(tarjeta.iniciales(None), '¿?')

    def test_duracion_cruza_medianoche(self):
        self.assertEqual(tarjeta.duracion('23:30', '01:00'), 90)


if __name__ == '__main__':
    unittest.main()
