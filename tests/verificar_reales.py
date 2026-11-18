"""Corre el lector sobre PDF reales y muestra SÓLO qué campos encontró, sin valores.

    python -I tests\\verificar_reales.py <carpeta>

No guarda nada: usa una carpeta temporal que se borra al terminar.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nivoevweb import tarjeta  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402

CAMPOS = ['fecha', 'institucion', 'paciente', 'documento', 'edad', 'obra_social', 'afiliado', 'practica',
          'cirujanos', 'inicio_anestesia', 'fin_anestesia', 'matricula']


def main(carpeta):
    pdfs = [p for p in Path(carpeta).glob('*.pdf')
            if p.name.lower().startswith(('protocoloanestesico', 'preanestesico', 'postanestesico'))]
    with tempfile.TemporaryDirectory() as tmp:
        alm = Almacen(Path(tmp))
        no_nivo = 0
        for p in pdfs:
            antes = len(alm.e['procesados'])
            alm.ingresar_pdf(p.read_bytes(), p.name, 'prueba')
            ult = list(alm.e['procesados'].values())[-1] if len(alm.e['procesados']) > antes else None
            if ult and not ult['nivo']:
                no_nivo += 1
        print(f'PDF leídos: {len(pdfs)} · no reconocidos como NIVO: {no_nivo} · casos: {len(alm.casos)} · '
              f'documentos sin protocolo: {len(alm.e["sueltos"])}')
        for i, (cid, caso) in enumerate(sorted(alm.casos.items()), 1):
            v = alm.vista(cid)
            presentes = ' '.join(('✓' if v.get(c) not in (None, '', []) else '✗') + c for c in CAMPOS)
            dur = tarjeta.duracion(v.get('inicio_anestesia'), v.get('fin_anestesia'))
            docs = '+'.join(sorted(d['tipo'][:4] for d in caso['documentos']))
            print(f'\nCaso {i} [{docs}] dni_numérico={tarjeta.documento_numerico(v.get("documento"))} '
                  f'códigos={len(v.get("codigos") or [])} duración_ok={dur is not None}')
            print('  ' + presentes)
            print('  falta: ' + ' · '.join(tarjeta.faltantes(v, caso['documentos'])))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1])
