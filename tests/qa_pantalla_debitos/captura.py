import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

AQUI = Path(__file__).parent
ancho = int(sys.argv[1]) if len(sys.argv) > 1 else 1280
with sync_playwright() as p:
    b = p.chromium.launch()
    try:
        pg = b.new_page(viewport={'width': ancho, 'height': 900})
        errores = []
        pg.on('pageerror', lambda e: errores.append(str(e)))
        pg.on('console', lambda m: errores.append(m.text) if m.type == 'error' else None)
        pg.goto((AQUI / 'sitio' / 'debitos.html').as_uri())
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(AQUI / f'arriba_{ancho}.png'))
        pg.screenshot(path=str(AQUI / f'entera_{ancho}.png'), full_page=True)
        pg.locator('section.graficos').screenshot(path=str(AQUI / f'graficos_{ancho}.png'))
        pg.locator('#g-textos .pista').first.click()
        pg.wait_for_timeout(300)
        print('texto:', pg.locator('#titulo-lista').inner_text())
        pg.locator('#g-textos .pista').first.click()
        pg.fill('#f-paciente', 'firma')
        pg.wait_for_timeout(500)
        print('buscar «firma»:', pg.locator('#titulo-lista').inner_text())
        pg.fill('#f-paciente', '')
        pg.wait_for_timeout(500)
        # abrir el detalle del primero y filtrar por motivo
        pg.locator('details summary').first.click()
        pg.wait_for_timeout(200)
        pg.locator('article.debito').first.screenshot(path=str(AQUI / f'tarjeta_{ancho}.png'))
        pg.locator('#g-motivos .pista').nth(1).click()
        pg.wait_for_timeout(300)
        print('tras filtrar por motivo:', pg.locator('#titulo-lista').inner_text())
        pg.locator('#f-reclamables').check()
        pg.wait_for_timeout(300)
        print('reclamables:', pg.locator('#titulo-lista').inner_text())
        pg.locator('#f-reclamables').uncheck()
        pg.locator('#g-motivos .pista').nth(1).click()  # saca el filtro de motivo
        pg.wait_for_timeout(200)
        pg.locator('#f-matricula .chip').nth(2).click()
        pg.wait_for_timeout(300)
        print('matrícula:', pg.locator('#f-matricula [aria-pressed=true]').inner_text(), '->', pg.locator('#titulo-lista').inner_text())
        pg.locator('section.filtros').screenshot(path=str(AQUI / f'filtros_{ancho}.png'))
        pg.locator('#fichas').screenshot(path=str(AQUI / f'fichas_matricula_{ancho}.png'))
        pg.locator('#f-matricula .chip').first.click()
        pg.wait_for_timeout(200)
        pg.locator('#aviso button').click()
        pg.wait_for_timeout(400)
        print('ver cuáles:', pg.locator('#f-motivo').input_value(), '->', pg.locator('#titulo-lista').inner_text())
        pg.locator('#g-motivos').screenshot(path=str(AQUI / f'motivos_{ancho}.png'))
        pg.locator('article.debito').first.screenshot(path=str(AQUI / f'tarjeta2_{ancho}.png'))
        pg.evaluate("document.querySelector('#dictamenes details').open = true")
        pg.wait_for_timeout(200)
        pg.locator('#dictamenes').screenshot(path=str(AQUI / f'dictamenes_{ancho}.png'))
        print('dictámenes:', pg.locator('#dict-resumen').inner_text(), '·', pg.locator('#dict-sugerencias').inner_text())
        print('errores:', errores or 'ninguno')
    finally:
        b.close()
