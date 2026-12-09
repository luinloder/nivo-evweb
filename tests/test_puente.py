"""El puente local con la extensión: quién puede hablarle, qué entrega y qué aprende.
Con PDF sintéticos y un servidor real en 127.0.0.1 (puerto libre). Datos inventados."""
import base64
import http.client
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nivoevweb.casos import Almacen, corto  # noqa: E402
from nivoevweb import puente  # noqa: E402
from nivoevweb.puente import Puente  # noqa: E402
from test_robot import pdf_combinado, pdf_pre, pdf_protocolo  # noqa: E402

CLAVE = 'clave-de-prueba'


def puerto_libre():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Puente_(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))
        self.alm.ingresar_pdf(pdf_pre(), 'pre.pdf', 'prueba')
        self.alm.ingresar_pdf(pdf_protocolo(), 'proto.pdf', 'prueba')
        self.cid = next(iter(self.alm.casos))
        self.id = corto(self.cid)
        self.cargados = []
        self.puerto = puerto_libre()
        self.p = Puente(self.alm, threading.RLock(), CLAVE, self.puerto, al_cargar=self.cargados.append)
        self.assertTrue(self.p.arrancar())

    def tearDown(self):
        self.p.parar()
        self.tmp.cleanup()

    def pedir(self, ruta, metodo='GET', cuerpo=None, clave=CLAVE, origen='chrome-extension://abc', host=None):
        c = http.client.HTTPConnection('127.0.0.1', self.puerto, timeout=10)
        enc = {'Host': host or f'127.0.0.1:{self.puerto}', 'Content-Type': 'application/json'}
        if clave is not None:
            enc['X-Clave'] = clave
        if origen:
            enc['Origin'] = origen
        c.request(metodo, ruta, body=json.dumps(cuerpo) if cuerpo is not None else None, headers=enc)
        r = c.getresponse()
        datos = json.loads(r.read() or b'{}')
        cors = r.getheader('Access-Control-Allow-Origin')
        c.close()
        return r.status, datos, cors

    # --------------------------------------------------------------- quién puede hablarle
    def test_sin_clave_o_con_otra_no(self):
        self.assertEqual(self.pedir('/casos', clave=None)[0], 403)
        self.assertEqual(self.pedir('/casos', clave='otra')[0], 403)

    def test_una_pagina_web_no(self):
        status, _, cors = self.pedir('/casos', origen='https://sitio-cualquiera.com')
        self.assertEqual(status, 403)
        self.assertIsNone(cors)
        self.assertEqual(self.pedir('/casos', metodo='OPTIONS')[0], 403)

    def test_host_ajeno_no(self):  # DNS rebinding
        self.assertEqual(self.pedir('/casos', host=f'evil.example:{self.puerto}')[0], 403)

    def test_sin_cors(self):
        status, _, cors = self.pedir('/casos')
        self.assertEqual(status, 200)
        self.assertIsNone(cors)

    # --------------------------------------------------------------- qué entrega
    def test_lista_y_detalle(self):
        _, datos, _ = self.pedir('/casos')
        self.assertEqual([c['id'] for c in datos['casos']], [self.id])
        self.assertNotIn(self.cid, json.dumps(datos))  # el id real lleva el DNI
        _, c, _ = self.pedir(f'/casos/{self.id}')
        self.assertEqual(c['fecha_evweb'], '16/11/2026')
        self.assertEqual(c['documento'], '30111222')
        self.assertEqual((c['inicio'], c['fin']), ('14:05', '19:30'))
        self.assertTrue(c['mas_de_5_horas'])  # 5 h 25 min
        self.assertEqual(c['edad_unidad'], 'Anio')
        self.assertEqual(c['matricula'], '12345')
        self.assertEqual([x['codigo'] for x in c['codigos']], ['12.01.03', '12.01.04'])
        self.assertEqual([a['tipos'] for a in c['archivos']], [['preanestesico'], ['protocolo']])
        self.assertIsNone(c['sugerido']['obra_social'])

    def test_pdf_en_base64(self):
        _, a, _ = self.pedir(f'/casos/{self.id}/archivos/1')
        self.assertEqual(a['nombre'], 'NIVO_protocolo_2026-11-16.pdf')
        with fitz.open(stream=base64.b64decode(a['base64']), filetype='pdf') as d:
            self.assertIn('Protocolo', d[0].get_text())
        self.assertEqual(self.pedir(f'/casos/{self.id}/archivos/9')[0], 404)
        self.assertEqual(self.pedir('/casos/noexiste')[0], 404)

    def test_pdf_combinado_se_separa_por_documento(self):
        """NIVO exporta pre + protocolo en un solo PDF; a EvWeb van separados, como los carga Arturo."""
        tmp = tempfile.TemporaryDirectory()
        try:
            alm = Almacen(Path(tmp.name))
            alm.ingresar_pdf(pdf_combinado(), 'todo.pdf', 'prueba')
            cid = next(iter(alm.casos))
            self.assertEqual([a['tipos'] for a in alm.archivos(cid)], [['preanestesico'], ['protocolo']])
            for n, tipo, texto in ((0, 'preanestesico', 'Evaluaci'), (1, 'protocolo', 'Protocolo')):
                nombre, datos = alm.pdf_para_evweb(cid, n)
                self.assertEqual(nombre, f'NIVO_{tipo}_2026-11-16.pdf')
                with fitz.open(stream=datos, filetype='pdf') as d:
                    self.assertEqual(d.page_count, 1)
                    self.assertTrue(d[0].get_text().startswith(texto))
        finally:
            tmp.cleanup()

    # --------------------------------------------------------------- qué aprende
    def test_aprende_y_sugiere(self):
        os_ = {'id': '2', 'texto': '5710 - OSEP - Efectores Externos'}
        self.assertEqual(self.pedir(f'/casos/{self.id}/aprender', 'POST', {'tipo': 'obra_social', 'valor': os_})[0], 200)
        self.pedir(f'/casos/{self.id}/aprender', 'POST',
                   {'tipo': 'practica', 'valor': {'id': '6913', 'texto': 'EV - Evaluacion'}, 'codigo': '12.01.03', 'os_id': '2'})
        _, c, _ = self.pedir(f'/casos/{self.id}')
        self.assertEqual(c['sugerido']['obra_social'], os_)
        self.assertEqual(c['sugerido']['practicas']['12.01.03'], [{'id': '6913', 'texto': 'EV - Evaluacion', 'os_id': '2'}])
        self.assertEqual(c['sugerido']['practicas']['12.01.04'], [])
        # otro caso de la misma obra social y la misma institución hereda la sugerencia
        self.alm.ingresar_pdf(pdf_protocolo(fecha='17/11/2026', dni='27000111'), 'otro.pdf', 'prueba')
        otro = next(corto(k) for k in self.alm.casos if k != self.cid)
        self.assertEqual(self.pedir(f'/casos/{otro}')[1]['sugerido']['obra_social'], os_)
        self.assertEqual(self.pedir(f'/casos/{self.id}/aprender', 'POST', {'tipo': 'cualquiera', 'valor': os_})[0], 400)

    def test_aprende_practicas_por_texto_cuando_nivo_no_trae_codigos(self):
        sin = Almacen(Path(self.tmp.name) / 'sin')
        sin.ingresar_pdf(pdf_protocolo(con_codigos=False), 'p.pdf', 'prueba')
        cid = next(iter(sin.casos))
        p = Puente(sin, threading.RLock(), CLAVE, puerto_libre())
        self.assertTrue(p.arrancar())
        try:
            self.p, viejo = p, self.p
            self.puerto, puerto_viejo = p.puerto, self.puerto
            practicas = [{'codigo': '090211', 'descripcion': 'Turbinectomía', 'porcentaje': '50'},
                         {'codigo': '090105', 'descripcion': 'Septoplastia', 'porcentaje': '100'}]
            ev = {'codigo': 'EV', 'descripcion': 'Evaluación Anestesiológica', 'porcentaje': '100'}
            s, r, _ = self.pedir(f'/casos/{corto(cid)}/cargado', 'POST', {'os_id': '33', 'practicas': [ev] + practicas})
            self.assertEqual((s, r['aprendidas']), (200, 2))  # la EV no se aprende: la decide el preanestésico
            # otro caso con la misma práctica realizada las recibe sugeridas
            sin.ingresar_pdf(pdf_protocolo(fecha='18/11/2026', dni='27000111', con_codigos=False), 'q.pdf', 'prueba')
            otro = next(k for k in sin.casos if k != cid)
            _, d, _ = self.pedir(f'/casos/{corto(otro)}')
            self.assertEqual(d['sugerido']['practicas_texto'], [{'os_id': '33', 'practicas': practicas}])
            self.assertEqual((d['preanestesico'], d['ev']), (False, 'EV'))  # sólo protocolo: sin EV
            # lo aprendido antes de la regla, con EV adentro, sale sin la EV
            sin.e['equivalencias']['practicas_texto'] = {k: [ev] + v for k, v in sin.e['equivalencias']['practicas_texto'].items()}
            _, d, _ = self.pedir(f'/casos/{corto(otro)}')
            self.assertEqual(d['sugerido']['practicas_texto'][0]['practicas'], practicas)
        finally:
            p.parar()
            self.p, self.puerto = viejo, puerto_viejo

    def test_descartar_no_se_factura(self):
        s, r, _ = self.pedir(f'/casos/{self.id}/ignorar', 'POST', {})
        self.assertEqual((s, self.alm.casos[self.cid]['estado']), (200, 'ignorado'))
        self.assertEqual(self.cargados, [self.cid])  # la tarjeta de Telegram se actualiza
        self.assertEqual(self.pedir('/tablero')[1]['para_cargar'], [])

    def test_borrar_un_caso_de_prueba_y_que_pueda_volver(self):
        pdfs = {d['archivo'] for d in self.alm.casos[self.cid]['documentos']}
        s, r, _ = self.pedir(f'/casos/{self.id}/borrar', 'POST', {})
        self.assertEqual(s, 200)
        self.assertNotIn(self.cid, self.alm.casos)
        for archivo in pdfs:
            self.assertFalse((self.alm.carpeta / 'pdfs' / archivo).exists())  # sin PDF con datos del paciente
        self.assertEqual(self.pedir('/tablero')[1]['para_cargar'], [])
        # el mismo PDF exportado de nuevo vuelve a entrar
        self.alm.ingresar_pdf(pdf_protocolo(), 'proto.pdf', 'prueba')
        self.assertIn(self.cid, self.alm.casos)

    def test_no_se_borra_lo_que_ya_esta_en_evweb(self):
        self.alm.cambiar_estado(self.cid, 'cargado')
        s, r, _ = self.pedir(f'/casos/{self.id}/borrar', 'POST', {})
        self.assertEqual(s, 409)
        self.assertIn(self.cid, self.alm.casos)

    def test_el_sanatorio_de_las_cargadas_a_mano(self):
        s, r, _ = self.pedir('/evweb/listado', 'POST', {'intervenciones': [
            {'id': '700001', 'fecha': '10/11/2026', 'paciente': 'Otro Paciente', 'obra_social': 'OSDE',
             'estado': 'SIN ENVIAR'}]})
        self.assertEqual((s, r['faltan_sanatorio']), (200, ['700001']))
        s, r, _ = self.pedir('/evweb/sanatorios', 'POST', {'sanatorios': {'700001': {'id': '70', 'texto': '70 - CLINICA ORL'}}})
        self.assertEqual((s, r['guardados']), (200, 1))
        self.assertEqual(self.alm.institucion_de(evweb_id='700001'), 'CLINICA ORL')

    def test_el_listado_de_faltantes_para_el_panel(self):
        s, r, _ = self.pedir('/faltantes')
        self.assertEqual((s, r['cantidad']), (200, 1))
        self.assertTrue(r['nombre'].endswith('.xlsx'))
        self.assertEqual(r['tipo'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(r['xlsx']))) as z:
            hoja = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
        self.assertIn('Juana', hoja)  # el panel es local: va el nombre completo
        self.assertNotIn('30111222', hoja)  # pero nunca el DNI

    def test_con_preanestesico_va_la_ev(self):
        _, d, _ = self.pedir(f'/casos/{self.id}')
        self.assertEqual((d['preanestesico'], d['ev']), (True, 'EV'))

    def test_con_codigos_no_aprende_por_texto(self):
        s, r, _ = self.pedir(f'/casos/{self.id}/cargado', 'POST',
                             {'os_id': '2', 'practicas': [{'codigo': 'EV', 'porcentaje': '100'}]})
        self.assertEqual(r['aprendidas'], 0)
        self.assertNotIn('practicas_texto', self.alm.e['equivalencias'])

    def test_editar_buscar_subidos_y_enviado(self):
        self.pedir(f'/casos/{self.id}/cargado', 'POST', {})
        s, d, _ = self.pedir('/buscar', 'POST', {'documento': '30111222', 'fecha': '16/11/2026'})
        self.assertEqual((s, d['id']), (200, self.id))
        self.assertEqual(self.pedir('/buscar', 'POST', {'documento': '1', 'fecha': ''})[0], 404)
        self.assertIn('protocolo quirúrgico', d['documentacion']['falta'])
        self.assertTrue(d['osep'])
        # un nombre combinado de la versión anterior marca los dos documentos
        s, r, _ = self.pedir(f'/casos/{self.id}/subidos', 'POST', {'nombres': ['NIVO_preanestesico-protocolo_2026-11-16_0.pdf']})
        self.assertEqual(r['marcados'], 2)
        self.assertTrue(all(a['subido'] for a in self.pedir(f'/casos/{self.id}')[1]['archivos']))
        self.assertEqual(self.pedir(f'/casos/{self.id}/enviado', 'POST', {})[0], 200)
        self.assertEqual(self.alm.casos[self.cid]['estado'], 'enviado')
        self.pedir(f'/casos/{self.id}/cargado', 'POST', {})  # no vuelve atrás
        self.assertEqual(self.alm.casos[self.cid]['estado'], 'enviado')

    def test_tablero_pone_lo_pendiente_arriba(self):
        # otro caso, ya en EvWeb sin enviar
        self.alm.ingresar_pdf(pdf_protocolo(fecha='10/11/2026', dni='27000111'), 'otro.pdf', 'prueba')
        otro = next(k for k in self.alm.casos if k != self.cid)
        self.alm.cambiar_estado(otro, 'cargado')
        self.alm.registrar_listado([
            {'id': '700002', 'fecha': '09/11/2026', 'obra_social': 'OSDE', 'importe': '715.991,00',
             'estado': 'SIN ENVIAR', 'apellido': 'otro', 'iniciales': 'O. P.', 'paciente': 'Otro Paciente'}])
        s, t, _ = self.pedir('/tablero')
        self.assertEqual(s, 200)
        self.assertEqual([f['id'] for f in t['para_cargar']], [self.id])
        self.assertEqual(t['para_cargar'][0]['paciente'], 'Prueba Gómez, Juana Ana')
        self.assertEqual([f['id'] for f in t['sin_enviar']], [corto(otro)])
        self.assertIn('protocolo quirúrgico', t['sin_enviar'][0]['documentacion']['falta'])
        self.assertEqual([(m['evweb_id'], m['paciente']) for m in t['cargadas_a_mano']], [('700002', 'Otro Paciente')])
        self.assertEqual(t['enviadas'], [])
        self.assertTrue(t['lista_leida'])

    def test_debitos_por_el_puente(self):
        filas = [{'id_debito': '74583', 'id_intervencion': '571102', 'fecha_debito': '23/10/2026', 'paciente': 'PEREZ ANA',
                  'fecha_intervencion': '20/08/2026', 'obra_social': 'OSEP - EFECTORES', 'importe': '23.383,00'}]
        s, r, _ = self.pedir('/evweb/debitos', 'POST', {'debitos': filas})
        self.assertEqual((s, r['faltan_detalle'], r['faltan_linea']), (200, ['74583'], ['571102']))
        s, r, _ = self.pedir('/evweb/lineas', 'POST', {'lineas': [{'id': '571102', 'eventos': [
            {'titulo': 'La intervención fue realizada por el profesional.', 'fecha': '20/08/2026 a las 08:00'}]}]})
        self.assertEqual((s, r['guardadas']), (200, 1))
        self.assertEqual(self.pedir('/evweb/debitos', 'POST', {'debitos': filas})[1]['faltan_linea'], [])
        # la línea leída no nombra refacturación: lo que sigue la desmiente si EvWeb la nombra
        self.pedir('/evweb/lineas', 'POST', {'lineas': [{'id': '571102', 'eventos': [
            {'titulo': 'La intervención se refacturó - ID nueva: 590000', 'fecha': '01/10/2026 a las 10:00'}]}]})
        self.assertEqual(self.pedir('/evweb/debitos/detalle', 'POST', {'id_debito': '74583', 'motivo': 'EV SIN FIRMA - RELACIONADOS A ERRORES ADMINISTRATIVOS',
                                                                       'practicas': [], 'edad': '10'})[0], 200)
        self.assertEqual(self.pedir('/evweb/debitos/detalle', 'POST', {'id_debito': '1', 'motivo': 'x'})[0], 404)
        self.pedir('/evweb/refacturadas', 'POST', {'refacturadas': [
            {'id': '590000', 'paciente': 'ANA PEREZ', 'fecha': '20/08/2026', 'obra_social': 'OSEP', 'importe': '23.383,00',
             'facturada': True, 'cobrada': True}]})
        s, t, _ = self.pedir('/debitos')
        self.assertEqual((t['items'][0]['estado'], t['items'][0]['categoria'], t['items'][0]['texto_motivo']),
                         ('recuperado', 'Errores administrativos', 'Ev sin firma'))
        self.pedir('/debitos/74583/enlace', 'POST', {'refacturadas': []})
        self.assertEqual(self.pedir('/debitos')[1]['items'][0]['estado'], 'pendiente')
        self.pedir('/debitos/74583/estado', 'POST', {'estado': 'aceptado'})
        self.assertEqual(self.pedir('/debitos')[1]['items'][0]['estado'], 'aceptado')
        # el historial de la obra social llega al caso, para avisar al cargar
        self.assertEqual(self.pedir(f'/casos/{self.id}')[1]['sugerido']['historial_os'][0]['categoria'], 'Ev sin firma')

    def test_el_tablero_de_debitos_se_recalcula_solo_si_algo_cambio(self):
        filas = [{'id_debito': '74583', 'id_intervencion': '571102', 'fecha_debito': '23/10/2026', 'paciente': 'PEREZ ANA',
                  'fecha_intervencion': '20/08/2026', 'obra_social': 'OSEP', 'importe': '23.383,00'}]
        self.pedir('/evweb/debitos', 'POST', {'debitos': filas})
        t1 = self.pedir('/debitos')[1]
        self.assertIs(puente.tablero_debitos(self.alm), puente.tablero_debitos(self.alm))
        self.pedir('/debitos/74583/estado', 'POST', {'estado': 'aceptado'})
        self.assertEqual(self.pedir('/debitos')[1]['items'][0]['estado'], 'aceptado')
        self.assertEqual(t1['items'][0]['estado'], 'pendiente')

    def test_matriculas_con_una_intervencion_repetida_se_descartan(self):
        s, r, _ = self.pedir('/evweb/matriculas', 'POST', {'matriculas': [
            {'id': '650', 'texto': '1111PRUEBA', 'intervenciones': ['1', '2']},
            {'id': '651', 'texto': '2222EJEMPLO', 'intervenciones': ['1', '2']}], 'total': 2})
        self.assertEqual((s, r['ok']), (200, False))
        self.assertFalse(self.alm.e.get('evweb_debitos', {}).get('matriculas'))
        s, r, _ = self.pedir('/evweb/matriculas', 'POST', {'matriculas': [
            {'id': '650', 'texto': '1111PRUEBA', 'intervenciones': ['1']},
            {'id': '651', 'texto': '2222EJEMPLO', 'intervenciones': ['2']}], 'total': 3})
        self.assertTrue(r['ok'])
        self.assertEqual(self.alm.e['evweb_debitos']['matriculas'], {'1': '650', '2': '651'})

    def test_cargado(self):
        status, _, _ = self.pedir(f'/casos/{self.id}/cargado', 'POST', {})
        self.assertEqual(status, 200)
        self.assertEqual(self.alm.casos[self.cid]['estado'], 'cargado')
        self.assertEqual(self.cargados, [self.cid])
        self.assertEqual(self.pedir('/casos')[1]['casos'], [])  # ya no está pendiente


if __name__ == '__main__':
    unittest.main()
