"""Seguimiento de débitos: cruce con las refacturadas, estados, motivos y práctica deducida.
Datos inventados que imitan la forma de los de EvWeb."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nivoevweb import debitos as deb  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402

DEBITOS = [
    {'id_debito': '74583', 'id_intervencion': '571102', 'fecha_debito': '23/10/2026', 'paciente': 'PEREZ GOMEZ ANA MARIA',
     'fecha_intervencion': '20/08/2026', 'obra_social': 'OSEP - EFECTORES EXTERNOS', 'importe': '23.383,00'},
    {'id_debito': '74100', 'id_intervencion': '560001', 'fecha_debito': '10/10/2026', 'paciente': 'LOPEZ JUAN',
     'fecha_intervencion': '01/08/2026', 'obra_social': 'OSEP - EFECTORES EXTERNOS', 'importe': '90.947,85'},
    {'id_debito': '73000', 'id_intervencion': '550000', 'fecha_debito': '01/09/2026', 'paciente': 'RIOS PEDRO',
     'fecha_intervencion': '05/06/2026', 'obra_social': 'Galeno Argentina SA', 'importe': '100.000,00'},
    {'id_debito': '72000', 'id_intervencion': '540000', 'fecha_debito': '01/08/2026', 'paciente': 'SOSA LUIS',
     'fecha_intervencion': '01/05/2026', 'obra_social': 'OSDE', 'importe': '50.000,00'},
    {'id_debito': '71000', 'id_intervencion': '530000', 'fecha_debito': '01/07/2026', 'paciente': 'VERA ROSA',
     'fecha_intervencion': '01/04/2026', 'obra_social': 'OSPRERA', 'importe': '40.000,00'},
]
DETALLES = {
    '74583': ('DEBITO / EV SIN FIRMA NI ACLARACION DEL AFILIADO - RELACIONADOS A ERRORES ADMINISTRATIVOS EN LA CARGA O FACTURACIÓN DE LA PRESTACION', 10,
              [{'descripcion': 'Amigdalectomía o adenoidectomía', 'honorario': '173234,00'},
               {'descripcion': 'Evaluación Anestesiológica', 'honorario': '21853,00'}]),
    '74100': ('NO CORRESP. ARANCEL PEDIATRICO. SOCIO DE 11 AÑOS. NOMENCLADOR VIGENTE (2020) CONTEMPLA HASTA LOS 3 AÑOS - RELACIONADOS A LOS CRITERIOS DE LA CARGA DE PRESTACON O DE LA AUDITORIÍA MÉDICA DEL AGENTE FINANCIADOR', 11,
              [{'descripcion': 'Paciente Pediatrico', 'honorario': '90947,85'}]),
    '73000': ('AFILIADO VOLUNTARIO. SE REFACTURA CON IVA - RELACIONADOS A ERRORES ADMINISTRATIVOS EN LA CARGA O FACTURACIÓN DE LA PRESTACION', 40, []),
    '72000': ('FACTURAN: 90211 - TURBINECTOMÍA ... CORRESPONDE AL 50% SE ACEPTA DEBITO. CODIGO 090211 CORRESPONDE AL 50% - RELACIONADOS AL ACUERDO VIGENTE, ACTUALIZACION DE VALORES, NAF, ETC.\nAUDITORIA: SE ACEPTA', 30,
              [{'descripcion': 'TURBINECTOMÍA PARCIAL O COMPLETA SIMPLE', 'honorario': '100000,00'}]),
}
REFACTURADAS = [
    # la del débito con IVA: mismo paciente y fecha, importe +21 %, cobrada
    {'id': '567659', 'paciente': 'RIOS PEDRO', 'fecha': '05/06/2026', 'obra_social': 'Galeno Argentina...',
     'importe': '121.000,00', 'facturada': True, 'cobrada': True},
    # la del 74583: mismo paciente (con el nombre invertido) y fecha, sin cobrar
    {'id': '590000', 'paciente': 'ANA PEREZ', 'fecha': '20/08/2026', 'obra_social': 'OSEP - Efectores...',
     'importe': '23.383,00', 'facturada': True, 'cobrada': False},
    # una refacturada que no corresponde a ningún débito de la lista
    {'id': '500000', 'paciente': 'OTRA PERSONA', 'fecha': '01/01/2024', 'obra_social': 'OSDE',
     'importe': '1.000,00', 'facturada': True, 'cobrada': True},
]


ADM = ' - RELACIONADOS A ERRORES ADMINISTRATIVOS EN LA CARGA O FACTURACIÓN DE LA PRESTACION'
ACU = ' - RELACIONADOS AL ACUERDO VIGENTE, ACTUALIZACION DE VALORES, NAF, ETC.'


class Funciones(unittest.TestCase):
    def test_importe_y_categorias(self):
        self.assertEqual(deb.importe('23.383,00'), 23383.0)
        self.assertEqual(deb.importe('19886,00'), 19886.0)
        # la categoría es la que pone EvWeb después de « - RELACIONADOS …»
        self.assertEqual(deb.categoria(DETALLES['74583'][0]),
                         'Errores administrativos en la carga o facturación de la prestacion')
        self.assertEqual(deb.categoria(DETALLES['74100'][0]),
                         'Criterios de la carga de prestacon o de la auditoriía médica del agente financiador')
        self.assertEqual(deb.categoria(DETALLES['72000'][0]), 'Acuerdo vigente, actualizacion de valores, naf, etc')
        self.assertEqual(deb.categoria('NO ES AFILIADO DE NUESTRA OBRA SOCIAL'), deb.SIN_CATEGORIA)
        self.assertEqual(deb.categoria(None), deb.SIN_MOTIVO)
        # el texto de la obra social, sin la categoría; con « - » propios adentro
        self.assertEqual(deb.partes_motivo(DETALLES['72000'][0])[0][:23], 'FACTURAN: 90211 - TURBI')
        self.assertTrue(deb.partes_motivo(DETALLES['72000'][0])[0].endswith('CORRESPONDE AL 50%'))
        # se agrupa por igualdad, sin tildes ni signos, y se muestra la forma más repetida
        motivos = ['DIFERENCIA DE VALORES' + ACU, 'DIFERENCIA DE VALORES.' + ACU, 'Diferencia de valóres' + ADM,
                   'DIFERENCIA DE VALOR' + ACU]
        self.assertEqual(len({deb.clave_texto(m) for m in motivos}), 2)
        self.assertEqual(set(deb.nombres_de_textos(motivos).values()), {'Diferencia de valores', 'Diferencia de valor'})
        self.assertEqual(deb.dictamen(DETALLES['72000'][0]), 'aceptado')
        self.assertEqual(deb.codigos_en(DETALLES['72000'][0]), ['090211'])

    def test_dictamen_con_negacion(self):
        self.assertIsNone(deb.dictamen('SE RECLAMA; NO SE ACEPTA DEBITO'))
        self.assertEqual(deb.dictamen('CORRESPONDE AL 50%. SE ACEPTA DEBITO'), 'aceptado')

    def test_dictamen_otras_formas_de_aceptar(self):
        # las formas que aparecían en los textos de auditoría el 19/11 y no se sugerían
        for texto in ('DIF DE VALOR ACEPTA DEBITO - RELACIONADOS AL ACUERDO VIGENTE',
                      'X\nNO SE RECLAMA; DEBITO ACEPTADO; AUD.COMPARTIDA',
                      'X\nDEBITO ACORDADO EN AUD COMPARTIDA',
                      'X\nCODIGO CORRECTO ACORDARDO EN AUD COMPARTIDA',
                      'X\nEL AGENTE FINANCIADOR SE ACEPTA EN AUD.COMAPRTIDA'):
            self.assertEqual(deb.dictamen(texto), 'aceptado', texto)
        for texto in ('X\nSE RECLAMA; NO SE ACEPTA DEBITO. SEGUN LO ACORDADO',
                      'NOMENCLADOR 2025 NO ACEPTADO, DEBITO',
                      'DIFERENCIA DE VALORES ACORDADOS - RELACIONADOS AL ACUERDO VIGENTE',
                      'X\nNO ACEPTA DEBITO'):
            self.assertIsNone(deb.dictamen(texto), texto)

    def test_misma_obra_social_por_palabras(self):
        self.assertTrue(deb.misma_os('OSEP', 'OSEP - EFECTORES EXTERNOS'))
        self.assertTrue(deb.misma_os('OSEP - Efectores...', 'OSEP - EFECTORES EXTERNOS'))  # cortado: la última no cuenta
        self.assertTrue(deb.misma_os('Galeno Argentina S...', 'Galeno Argentina SA'))
        self.assertFalse(deb.misma_os('OBRA SOCIAL PERSONAL DE FARMACIA (OSPF)', 'OBRA SOCIAL DE PETROLEROS(OSPE)'))
        self.assertFalse(deb.misma_os('', 'OSDE'))
        self.assertEqual(deb.nombre_os('OSEP - Efectores Externos'), deb.nombre_os('OSEP - EFECTORES EXTERNOS'))

    def test_practica_deducida(self):
        d = {'motivo': DETALLES['74583'][0], 'importe': '23.383,00', 'practicas': DETALLES['74583'][2]}
        self.assertEqual(deb.practica_debitada(d), ('Evaluación Anestesiológica', 'motivo'))
        # sin pistas en el motivo: por el importe (honorario + 7 %)
        d = {'motivo': 'ADMINISTRATIVO', 'importe': '23.382,71', 'practicas': DETALLES['74583'][2]}
        self.assertEqual(deb.practica_debitada(d), ('Evaluación Anestesiológica', 'importe'))

    def test_mismo_paciente(self):
        self.assertTrue(deb.mismo_paciente('PEREZ GOMEZ ANA MARIA', 'Ana Pérez'))
        self.assertFalse(deb.mismo_paciente('PEREZ GOMEZ ANA', 'PEREZ LUIS'))


class Tablero(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))
        faltan = self.alm.registrar_debitos(DEBITOS)
        self.assertEqual(sorted(faltan), sorted(d['id_debito'] for d in DEBITOS))
        for k, (motivo, edad, practicas) in DETALLES.items():
            self.assertTrue(self.alm.registrar_detalle_debito(k, motivo, practicas, edad, verificado=True))
        self.alm.registrar_refacturadas(REFACTURADAS)

    def tearDown(self):
        self.tmp.cleanup()

    def definir_72000_aceptado(self):
        self.alm.definir_dictamenes({deb.clave_dictamen(DETALLES['72000'][0]): 'aceptado'})

    def tablero(self):
        t = deb.tablero(self.alm.e['evweb_debitos'])
        return t, {x['id_debito']: x for x in t['items']}

    def test_estados_y_enlaces(self):
        self.definir_72000_aceptado()
        t, por_id = self.tablero()
        self.assertEqual(por_id['73000']['estado'], 'recuperado')  # refacturado con IVA y cobrado
        self.assertEqual(por_id['73000']['confianza'], 'segura')
        self.assertEqual(por_id['74583']['estado'], 'sin_cobrar')
        self.assertEqual(por_id['72000']['estado'], 'aceptado')  # Arturo definió ese texto como pérdida
        self.assertEqual(por_id['74100']['estado'], 'pendiente')
        self.assertEqual(por_id['71000']['estado'], 'pendiente')
        self.assertFalse(por_id['71000']['motivo_leido'])
        self.assertEqual(t['sin_motivo'], 1)
        self.assertEqual([r['id'] for r in t['refacturadas_sin_debito']], ['500000'])
        # lo pendiente primero
        self.assertEqual(t['items'][0]['estado'], 'pendiente')
        self.assertEqual(t['totales']['pendiente'], 90947.85 + 40000.0)
        self.assertEqual(t['totales']['recuperado'], 121000.0)

    def test_nota_pediatrico_segun_la_regla_de_arturo(self):
        _, por_id = self.tablero()
        self.assertIn('hasta los 14 años', por_id['74100']['nota'])
        self.assertIn('NAM', por_id['74100']['nota'])
        self.assertIsNone(por_id['74583']['nota'])

    def test_correcciones_manuales(self):
        self.alm.enlazar_debito('71000', ['500000'])
        self.alm.marcar_debito('74100', 'aceptado')
        _, por_id = self.tablero()
        self.assertEqual(por_id['71000']['confianza'], 'manual')
        self.assertEqual(por_id['71000']['estado'], 'recuperado')
        self.assertEqual(por_id['74100']['estado'], 'aceptado')
        self.alm.enlazar_debito('71000', None)  # vuelve a lo automático
        self.alm.marcar_debito('74100', None)
        _, por_id = self.tablero()
        self.assertEqual(por_id['71000']['estado'], 'pendiente')
        self.assertEqual(por_id['74100']['estado'], 'pendiente')

    def test_resumen_para_el_tablero(self):
        self.definir_72000_aceptado()
        r = deb.resumen(self.alm.e['evweb_debitos'])
        self.assertEqual(r['pendientes'], 2)
        self.assertEqual(r['pendiente'], 90947.85 + 40000.0)
        self.assertEqual((r['sin_cobrar_n'], r['sin_cobrar']), (1, 23383.0))
        self.assertEqual(r['reclamables'], 1)  # el de 11 años
        self.assertIsNone(deb.resumen({}))

    def test_el_texto_solo_sugiere_y_decide_arturo(self):
        t, por_id = self.tablero()
        self.assertEqual(por_id['72000']['estado'], 'pendiente')  # dice «se acepta», pero nadie lo definió
        self.assertEqual(por_id['72000']['sugerencia'], 'aceptado')
        fila = next(f for f in t['dictamenes'] if f['clave'] == por_id['72000']['clave_dictamen'])
        self.assertEqual((fila['sugerencia'], fila['valor'], fila['auditoria']), ('aceptado', None, 'Auditoria: se acepta'))
        # sólo los débitos sin refacturación tienen renglón
        self.assertNotIn(por_id['73000']['clave_dictamen'], [f['clave'] for f in t['dictamenes']])
        self.assertEqual(self.alm.definir_dictamenes({fila['clave']: 'aceptado', 'sin-separador': 'aceptado', 'x|y': 'cualquiera'}), 1)
        _, por_id = self.tablero()
        self.assertEqual((por_id['72000']['estado'], por_id['72000']['decision']), ('aceptado', 'aceptado'))
        self.alm.definir_dictamenes({fila['clave']: None})  # se borra la definición
        self.assertEqual(self.tablero()[1]['72000']['estado'], 'pendiente')

    def test_la_auditoria_distingue_el_texto(self):
        a = 'DIFERENCIA DE VALORES - RELACIONADOS AL ACUERDO VIGENTE'
        self.assertNotEqual(deb.clave_dictamen(a), deb.clave_dictamen(a + '\nAUDITORIA: SE ACEPTA'))
        self.assertEqual(deb.clave_dictamen(a + '\nAuditoría: se acepta.'), deb.clave_dictamen(a + '\nAUDITORIA: SE ACEPTA'))
        self.assertIsNone(deb.clave_dictamen(None))

    def test_la_marca_manual_se_ve(self):
        self.definir_72000_aceptado()
        self.alm.marcar_debito('74100', 'aceptado')
        _, por_id = self.tablero()
        self.assertEqual(por_id['74100']['marca'], 'aceptado')
        self.assertIsNone(por_id['72000']['marca'])  # aceptado por la definición del texto, no marcado a mano

    def test_volver_a_leer_no_borra_el_motivo(self):
        self.assertEqual(self.alm.registrar_debitos(DEBITOS), ['71000'])

    def test_sin_motivo_es_su_propia_categoria_y_va_al_final(self):
        t = deb.tablero(self.alm.e['evweb_debitos'])
        sin = [x for x in t['items'] if not x['motivo_leido']]
        self.assertTrue(sin)
        self.assertTrue(all(x['categoria'] == deb.SIN_MOTIVO for x in sin))
        self.assertTrue(all(x['categoria'] != deb.SIN_MOTIVO for x in t['items'] if x['motivo_leido']))
        self.assertEqual(t['motivos'][-1]['categoria'], deb.SIN_MOTIVO)
        self.assertEqual(t['motivos'][-1]['cantidad'], len(sin))

    def test_matricula_por_intervencion_segun_el_filtro_de_evweb(self):
        ev = self.alm.e['evweb_debitos']
        ids = sorted({d['id_intervencion'] for d in ev['debitos'].values()})
        antes = self.alm.faltan_matricula()
        self.assertGreaterEqual(antes, len(ids))
        self.alm.registrar_matriculas([
            {'id': '650', 'texto': '1111PRUEBA', 'intervenciones': ids[:1]},
            {'id': '651', 'texto': '2222EJEMPLO', 'intervenciones': ids[1:] + ['no-es-un-id']},
            {'id': '', 'texto': '', 'intervenciones': ids},  # la opción vacía no cuenta
        ])
        self.assertEqual(self.alm.faltan_matricula(), 0)  # las refacturadas que no figuran quedan anotadas como buscadas
        t = deb.tablero(ev)
        por_interv = {x['id_intervencion']: x['matricula'] for x in t['items']}
        self.assertEqual(por_interv[ids[0]], '1111 PRUEBA')
        self.assertTrue(all(por_interv[i] == '2222 EJEMPLO' for i in ids[1:]))
        self.assertEqual(t['sin_matricula'], 0)

    def test_las_que_no_figuran_en_el_filtro_no_se_vuelven_a_buscar(self):
        ev = self.alm.e['evweb_debitos']
        ids = sorted({d['id_intervencion'] for d in ev['debitos'].values()})
        self.alm.registrar_matriculas([{'id': '650', 'texto': '1111PRUEBA', 'intervenciones': ids[:1]}])
        self.assertEqual(self.alm.faltan_matricula(), 0)
        t = deb.tablero(ev)
        self.assertEqual(t['sin_matricula'], len(t['items']) - sum(1 for d in ev['debitos'].values() if d['id_intervencion'] == ids[0]))
        self.assertTrue(t['matriculas_leidas'])
        self.alm.registrar_debitos(DEBITOS + [{**DEBITOS[0], 'id_debito': '79999', 'id_intervencion': '599999'}])
        self.assertEqual(self.alm.faltan_matricula(), 1)  # una intervención nueva sí

    def test_etiqueta_de_matricula(self):
        self.assertEqual(deb.etiqueta_matricula('1111PRUEBA'), '1111 PRUEBA')
        self.assertEqual(deb.etiqueta_matricula('0123'), '0123')
        self.assertEqual(deb.etiqueta_matricula('2222-1 EJEMPLO HU'), '2222-1 EJEMPLO HU')
        self.assertIsNone(deb.etiqueta_matricula(''))

    def test_un_detalle_que_falla_tres_veces_deja_de_pedirse(self):
        self.assertIn('71000', self.alm.registrar_debitos(DEBITOS))
        for _ in range(3):
            self.assertTrue(self.alm.fallo_detalle('71000', 'el importe no coincide con la lista'))
        self.assertNotIn('71000', self.alm.registrar_debitos(DEBITOS))
        self.assertEqual(self.alm.e['evweb_debitos']['debitos']['71000']['ultimo_fallo'], 'el importe no coincide con la lista')
        # si después se lee bien, se borra la cuenta
        self.alm.registrar_detalle_debito('71000', 'X - RELACIONADOS A ERRORES ADMINISTRATIVOS', [], 40, verificado=True)
        self.assertNotIn('fallos', self.alm.e['evweb_debitos']['debitos']['71000'])

    def test_no_se_enlaza_a_su_propia_intervencion(self):
        # la intervención debitada también figura como refacturada (pasa en EvWeb): no es su refacturación
        ev = self.alm.e['evweb_debitos']
        propia = {'id': '540000', 'paciente': 'SOSA LUIS', 'fecha': '01/05/2026', 'obra_social': 'OSDE',
                  'importe': '50.000,00', 'facturada': True, 'cobrada': True}
        anterior = {**propia, 'id': '539999'}
        self.alm.registrar_refacturadas(REFACTURADAS + [propia, anterior])
        _, por_id = self.tablero()
        self.assertEqual(por_id['72000']['refacturadas'], [])
        self.assertNotEqual(por_id['72000']['estado'], 'recuperado')
        self.assertNotIn('540000', [r['id'] for r in por_id['72000']['candidatas']])
        self.assertTrue(ev['refacturadas'])

    def test_las_marcas_de_evweb_se_guardan(self):
        filas = [{**d, 'detalle': f"/MisDebitos/Detalle?idIntervencion={d['id_intervencion']}&idDebito={d['id_debito']}",
                  'liquidado': d['id_debito'] != '74583', 'refacturado': False} for d in DEBITOS]
        self.alm.e['evweb_debitos']['debitos']['72000']['control'] = 'ctl00$body$grdGrilla$ctl02$imgVer'
        self.alm.registrar_debitos(filas)
        guardado = self.alm.e['evweb_debitos']['debitos']['72000']
        self.assertEqual((guardado['refacturado_evweb'], guardado['liquidado']), (False, True))
        self.assertNotIn('control', guardado)  # el botón de la página vieja ya no sirve
        self.assertTrue(guardado['detalle'].startswith('/MisDebitos/Detalle?'))
        _, por_id = self.tablero()
        self.assertFalse(por_id['74583']['liquidado'])
        self.assertIsNone(deb.tablero({'debitos': {'1': {'id_debito': '1', 'id_intervencion': '2'}}})['items'][0]['liquidado'])

    @staticmethod
    def linea(*titulos):
        base = [{'titulo': 'La intervención fue realizada por el profesional.', 'fecha': '01/06/2026 a las 08:00'},
                {'titulo': 'La intervención fue facturada. [A 0031-00000863]', 'fecha': '03/07/2026 a las 00:00'}]
        return base + [{'titulo': t, 'fecha': '24/09/2026 a las 10:01'} for t in titulos]

    def test_la_linea_de_tiempo_de_evweb_manda(self):
        n = self.alm.registrar_lineas([
            # el 73000: EvWeb confirma la refacturación que se deducía
            {'id': '550000', 'eventos': self.linea('La intervención se refacturó - ID nueva: 567659')},
            # el 74583: el robot deducía la 590000, pero EvWeb no registra ninguna refacturación
            {'id': '571102', 'eventos': self.linea('Se cargó un débito en la intervención.')},
            # el 74100: EvWeb nombra una refacturación que todavía no figura en la lista
            {'id': '560001', 'eventos': self.linea('La intervención se refacturó - ID nueva: 600000')},
            {'id': '540000', 'eventos': []},  # sin eventos: lectura fallida, no se guarda
            {'id': 'x', 'eventos': self.linea()},
        ])
        self.assertEqual(n, 3)
        _, por_id = self.tablero()
        self.assertEqual((por_id['73000']['confianza'], [r['id'] for r in por_id['73000']['refacturadas']]), ('evweb', ['567659']))
        self.assertEqual(por_id['73000']['refacturada_el'], '24/09/2026')
        self.assertEqual((por_id['74583']['refacturadas'], por_id['74583']['estado']), ([], 'pendiente'))
        x = por_id['74100']
        self.assertEqual((x['estado'], x['confianza']), ('sin_cobrar', 'evweb'))
        self.assertEqual((x['refacturadas'][0]['id'], x['refacturadas'][0]['en_lista']), ('600000', False))
        # sin línea leída, se sigue deduciendo
        self.assertNotIn('540000', self.alm.e['evweb_debitos']['lineas'])
        # un enlace a mano manda sobre EvWeb
        self.alm.enlazar_debito('73000', [])
        self.assertEqual(self.tablero()[1]['73000']['confianza'], 'manual')

    def test_que_lineas_faltan_leer(self):
        todas = sorted({d['id_intervencion'] for d in DEBITOS}, key=int, reverse=True)
        self.assertEqual(self.alm.faltan_linea(), todas)
        self.alm.registrar_lineas([
            {'id': '550000', 'eventos': self.linea('La intervención se refacturó - ID nueva: 567659')},
            {'id': '571102', 'eventos': self.linea()}, {'id': '530000', 'eventos': self.linea()}])
        self.assertEqual(self.alm.faltan_linea(), ['560001', '540000'])
        # a la semana se vuelve a mirar la que no tenía refacturación, si el débito es del último año
        lineas = self.alm.e['evweb_debitos']['lineas']
        for i in ('550000', '571102', '530000'):
            lineas[i]['leida'] = '2026-01-01T00:00:00'
        self.alm.e['evweb_debitos']['debitos']['71000']['fecha_debito'] = '01/07/2020'  # débito viejo: no
        self.assertEqual(self.alm.faltan_linea(), ['571102', '560001', '540000'])

    def test_una_refacturacion_debitada_entera_no_es_un_recupero(self):
        # el 73000 se refacturó en la 567659 (121.000, con IVA, cobrada); después le debitaron esa refacturación
        # entera: es lo que EvWeb marca «Refacturado» en el débito nuevo
        de_la_refact = {'id_debito': '76000', 'id_intervencion': '567659', 'fecha_debito': '01/11/2026',
                        'paciente': 'RIOS PEDRO', 'fecha_intervencion': '05/06/2026', 'obra_social': 'Galeno Argentina SA',
                        'importe': '121.000,00', 'refacturado': True, 'liquidado': True}
        self.alm.registrar_debitos(DEBITOS + [de_la_refact])
        t, por_id = self.tablero()
        a, b = por_id['73000'], por_id['76000']
        self.assertEqual((a['estado'], a['recuperado']), ('redebitado', 0.0))
        self.assertEqual([x['id_debito'] for x in a['redebitos']], ['76000'])
        self.assertEqual(a['refacturadas'][0]['debitado'], 121000.0)
        self.assertEqual(b['estado'], 'pendiente')  # lo que hay que pelear es el débito de la refacturación
        self.assertTrue(b['sobre_refacturacion'])
        self.assertEqual([x['id_debito'] for x in b['origen']], ['73000'])
        self.assertEqual(t['totales']['redebitado'], 100000.0)
        self.assertEqual(t['totales']['recuperado'], 0.0)
        # si la refacturación se debitó sólo en parte, el resto sí se recuperó
        self.alm.registrar_debitos(DEBITOS + [{**de_la_refact, 'importe': '21.000,00'}])
        _, por_id = self.tablero()
        self.assertEqual((por_id['73000']['estado'], por_id['73000']['recuperado']), ('recuperado', 100000.0))
        # una marca a mano manda
        self.alm.marcar_debito('73000', 'pendiente')
        self.assertEqual(self.tablero()[1]['73000']['estado'], 'pendiente')

    def test_una_refacturacion_compartida_se_reparte(self):
        # dos débitos del mismo paciente y la misma cirugía, una sola refacturación cobrada
        gemelo = {**DEBITOS[2], 'id_debito': '73001', 'importe': '50.000,00'}
        self.alm.registrar_debitos(DEBITOS + [gemelo])
        t, por_id = self.tablero()
        a, b = por_id['73000'], por_id['73001']
        self.assertEqual(a['refacturadas'][0]['id'], b['refacturadas'][0]['id'])
        self.assertAlmostEqual(a['recuperado'] + b['recuperado'], 121000, places=0)  # la refacturación, una sola vez
        self.assertAlmostEqual(a['recuperado'] / b['recuperado'], 2, places=2)  # en proporción a cada débito
        self.assertEqual({a['confianza'], b['confianza']}, {'probable'})  # compartida: no es segura

    def test_los_que_ya_no_figuran_en_evweb_no_se_muestran(self):
        otros = [{**DEBITOS[0], 'id_debito': str(80000 + i), 'id_intervencion': str(600000 + i)} for i in range(10)]
        todos = DEBITOS + otros
        self.alm.registrar_debitos(todos)
        sin_uno = [f for f in todos if f['id_debito'] != '71000']  # anulado: ya no está en la lista
        self.alm.registrar_debitos(sin_uno)
        self.assertNotIn('71000', self.tablero()[1])
        self.assertNotIn('71000', self.alm.registrar_debitos(sin_uno))
        self.alm.registrar_debitos(todos)  # vuelve a figurar
        self.assertIn('71000', self.tablero()[1])

    def test_una_lista_incompleta_no_esconde_nada(self):
        self.alm.registrar_debitos(DEBITOS[:2])
        self.assertEqual(len(self.tablero()[1]), len(DEBITOS))

    def test_un_debito_que_fallo_se_reintenta_a_la_semana(self):
        for _ in range(3):
            self.alm.fallo_detalle('71000', 'el importe no coincide con la lista')
        self.assertNotIn('71000', self.alm.registrar_debitos(DEBITOS))
        self.alm.e['evweb_debitos']['debitos']['71000']['fallo_cuando'] = '2020-01-01T00:00:00'
        self.assertIn('71000', self.alm.registrar_debitos(DEBITOS))
        _, por_id = self.tablero()
        self.assertEqual(por_id['71000']['no_se_pudo_leer'], 'el importe no coincide con la lista')

    def test_un_detalle_sin_verificar_se_vuelve_a_pedir(self):
        self.alm.registrar_detalle_debito('74583', 'EV SIN FIRMA', [], 10)  # como lo mandaba la versión anterior
        self.assertEqual(sorted(self.alm.registrar_debitos(DEBITOS)), ['71000', '74583'])
        _, por_id = self.tablero()
        self.assertTrue(por_id['74583']['motivo_leido'])  # mientras tanto se sigue viendo

    def test_historial_de_la_obra_social(self):
        h = deb.historial_os(self.alm.e['evweb_debitos'], 'OSEP - Efectores Externos', anios=5)
        self.assertEqual({c['categoria'] for c in h}, {'Debito / ev sin firma ni aclaracion del afiliado',
                                                        'No corresp. arancel pediatrico. socio de 11 años. nomenclador '
                                                        'vigente (2020) contempla hasta los 3 años'})


if __name__ == '__main__':
    unittest.main()
