"""Lo que cambia entre Windows y Mac: el arranque automático y el OCR del sistema."""
import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf as fitz  # noqa: E402

from nivoevweb import arranque, documentos  # noqa: E402


class Arranque(unittest.TestCase):
    def test_el_launchagent_arranca_el_robot_con_el_python_del_paquete(self):
        p = arranque.plist()
        python, robot = p['ProgramArguments']
        self.assertIn('.venv', python)
        self.assertTrue(robot.endswith('robot.py'))
        self.assertEqual(p['Label'], arranque.ETIQUETA)
        self.assertTrue(p['RunAtLoad'])
        self.assertEqual(p['KeepAlive'], {'SuccessfulExit': False})  # vuelve si se cae, no si se lo para
        plistlib.loads(plistlib.dumps(p))  # se puede escribir como plist

    def test_el_python_del_paquete_segun_el_sistema(self):
        ruta = arranque.python_del_paquete()
        self.assertEqual(ruta.parts[-3], '.venv')
        self.assertEqual(ruta.parent.name, 'Scripts' if sys.platform == 'win32' else 'bin')


class OCR(unittest.TestCase):
    """OCR de verdad con el del sistema (Windows u macOS). En otros sistemas se saltea."""

    def setUp(self):
        if documentos.orden_ocr(Path('x.png')) is None:
            self.skipTest('sin OCR en este sistema')

    def test_lee_un_texto_dibujado(self):
        doc = fitz.open()
        pagina = doc.new_page(width=600, height=200)
        pagina.insert_text((30, 90), 'PROTOCOLO QUIRURGICO', fontsize=40)
        png = pagina.get_pixmap(dpi=150).tobytes('png')
        doc.close()
        try:
            texto = documentos.ocr_imagen(png)
        except documentos.SinTexto as e:
            if sys.platform == 'win32' and 'devolvió 2' in str(e):
                self.skipTest('este Windows no tiene motor de OCR instalado')
            raise
        self.assertIn('PROTOCOLO', texto.upper())


if __name__ == '__main__':
    unittest.main()
