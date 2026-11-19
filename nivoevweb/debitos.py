"""Seguimiento de débitos y refacturación de EvWeb.

EvWeb guarda cada débito (n.º, intervención, fecha, paciente, obra social, importe y un motivo
en texto libre), pero cuando se refactura crea **otra intervención** que no dice de qué
débito viene: se pierde la trazabilidad de lo cobrado y lo no cobrado.

Este módulo vuelve a unir las dos cosas (mismo paciente y misma fecha de cirugía), le da a cada
débito un estado, deduce qué práctica se debitó y clasifica los motivos. Los datos los lee la
extensión de EvWeb con la sesión de Arturo y quedan sólo en la PC.

Estados de un débito:
- recuperado: tiene refacturación y está cobrada (si cubre menos del 99 %, «recuperado en parte»);
- sin_cobrar: tiene refacturación todavía sin cobrar;
- pendiente: no tiene refacturación;
- aceptado: no se va a refacturar (lo dice la auditoría o lo marcó Arturo).
"""
from __future__ import annotations

import datetime as dt
import functools
import re
import unicodedata

# NAM (Nomenclador Anestesiológico de Mendoza, AMA, noviembre de 2026), Generalidades §4 «Edades extremas»:
# «Las prestaciones anestesiológicas que se practiquen en pacientes entre 29 días y 14 años de edad, llevarán un
# recargo del 30% sobre el arancel correspondiente» (hasta 28 días y prematuros, 50 %; mayores de 65, 20 %, y en PAMI
# mayores de 80). Lo había dicho Arturo el 17/11; el 18/11 pasó el nomenclador.
EDAD_MAXIMA_PEDIATRICA = 14
# Un importe con y sin IVA (10,5 % en prepagas, 21 % el general): la lista de débitos de EvWeb los muestra con IVA y
# el detalle sin (verificado el 18/11 en los 23 débitos de prepagas, todos a 0,905).
FACTORES_IVA = (1.0, 1.105, 1.21)



def normalizar(s: str | None) -> str:
    t = unicodedata.normalize('NFD', s or '')
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', t).strip().lower()


def importe(s) -> float:
    """«23.383,00» o «23383,00» -> 23383.0"""
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s or '').replace('$', '').replace(' ', '')
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    try:
        return float(t)
    except ValueError:
        return 0.0


def fecha_iso(s: str | None) -> str | None:
    try:
        return dt.datetime.strptime((s or '').strip(), '%d/%m/%Y').date().isoformat()
    except ValueError:
        return None


@functools.lru_cache(maxsize=8192)
def _palabras(s: str) -> tuple[str, ...]:
    return tuple(w for w in re.sub(r'[^a-z ]+', ' ', normalizar(s)).split() if len(w) > 1)


def palabras_nombre(s: str | None) -> list[str]:
    return list(_palabras(s or ''))


def mismo_paciente(a: str | None, b: str | None) -> bool:
    """EvWeb a veces abrevia o invierte: alcanza con dos palabras en común (o todas, si hay una)."""
    A, B = palabras_nombre(a), palabras_nombre(b)
    if not A or not B:
        return False
    corta, larga = (A, B) if len(A) <= len(B) else (B, A)
    return sum(w in larga for w in corta) >= min(2, len(corta))


@functools.lru_cache(maxsize=2048)
def _palabras_os(s: str) -> tuple[str, ...]:
    """Las palabras de un nombre de obra social. Si viene cortado («Galeno Argentina S...», como en la lista de
    intervenciones), la última no cuenta: puede estar incompleta."""
    cortado = s.rstrip().endswith('...')
    p = re.sub(r'[^a-z0-9]+', ' ', normalizar(s.rstrip().rstrip('.'))).split()
    return tuple(p[:-1] if cortado and len(p) > 1 else p)


def misma_os(a: str | None, b: str | None) -> bool:
    """Regla determinista, sin lista de palabras: las palabras del nombre más corto están todas en el otro.
    «OSEP» y «OSEP - EFECTORES EXTERNOS» sí; «OBRA SOCIAL PERSONAL DE FARMACIA (OSPF)» y «OBRA SOCIAL DE
    PETROLEROS(OSPE)» no (antes, por la primera palabra, quedaban juntas)."""
    A, B = set(_palabras_os(a or '')), set(_palabras_os(b or ''))
    if not A or not B:
        return False
    corta, larga = (A, B) if len(A) <= len(B) else (B, A)
    return corta <= larga


def nombre_os(s: str | None) -> str:
    """Para agrupar: el nombre entero normalizado."""
    return ' '.join(_palabras_os(s or ''))




def etiqueta_matricula(texto: str | None) -> str | None:
    """El texto de la opción de EvWeb con un espacio entre número y nombre: «1111PRUEBA» -> «1111 PRUEBA»
    («0123» y «2222-1 EJEMPLO HU» quedan igual)."""
    t = re.sub(r'\s+', ' ', str(texto or '')).strip()
    return re.sub(r'^([\d-]+)(?=[^\d\s-])', r'\1 ', t) or None


def matricula_de(datos: dict, id_intervencion) -> str | None:
    """La matrícula de una intervención: la del filtro «Matrícula» de EvWeb bajo la que aparece listada
    (la lee la extensión; ver `Almacen.registrar_matriculas`). None si todavía no se leyó o si EvWeb no la
    lista bajo ninguna matrícula del filtro."""
    valor = (datos.get('matriculas') or {}).get(str(id_intervencion or ''))
    return etiqueta_matricula((datos.get('catalogo_matriculas') or {}).get(valor)) if valor else None


# ---------------------------------------------------------------- el motivo
# La primera línea del motivo de EvWeb tiene dos partes: el texto de la obra social y, después de
# « - RELACIONADOS …», la categoría que le pone el propio EvWeb. Al 17/11/2026 eran tres, en los 373 motivos
# leídos: acuerdo vigente / actualización de valores, criterios de carga o auditoría médica del financiador, y
# errores administrativos. La clasificación sale de ahí y no de patrones escritos acá: si EvWeb agrega una
# categoría, aparece sola. El texto de la obra social se agrupa por igualdad (sin tildes, mayúsculas ni signos).
SIN_MOTIVO = 'Sin motivo leído'  # todavía no se leyó el detalle (la pantalla usa el mismo nombre)
SIN_CATEGORIA = 'Sin categoría de EvWeb'  # el motivo no trae « - RELACIONADOS …»
_CATEGORIA_EVWEB = re.compile(r'\s+-\s+(RELACIONAD[OA]S?\s+.*)$', re.I)


def a_frase(t: str | None) -> str:
    """«DIFERENCIA DE VALORES.» -> «Diferencia de valores»."""
    t = re.sub(r'\s+', ' ', t or '').strip().rstrip('.,;: ').strip()
    return t[:1].upper() + t[1:].lower() if t else ''


def partes_motivo(motivo: str | None) -> tuple[str | None, str | None]:
    """(texto de la obra social, categoría de EvWeb), de la primera línea del motivo."""
    if motivo is None:
        return None, None
    primera = str(motivo).split('\n')[0].strip()
    m = _CATEGORIA_EVWEB.search(primera)
    if not m:
        return primera, None
    cat = re.sub(r'^RELACIONAD[OA]S?\s+(A\s+LOS|A\s+LAS|A\s+LA|AL|A)\s+', '', m.group(1), flags=re.I)
    return primera[:m.start()].strip(), a_frase(cat) or None


def categoria(motivo: str | None) -> str:
    if motivo is None:
        return SIN_MOTIVO
    return partes_motivo(motivo)[1] or SIN_CATEGORIA


def clave_texto(motivo: str | None) -> str | None:
    """El texto de la obra social, para agrupar: sin tildes, en minúsculas y sin signos."""
    texto = partes_motivo(motivo)[0]
    clave = re.sub(r'[^a-z0-9]+', ' ', normalizar(texto)).strip() if texto else ''
    return clave or None


def nombres_de_textos(motivos) -> dict[str, str]:
    """clave -> cómo se muestra: la forma más repetida de ese texto (a igualdad, la primera en orden alfabético)."""
    formas: dict[str, dict[str, int]] = {}
    for m in motivos:
        k = clave_texto(m)
        if k:
            t = partes_motivo(m)[0]
            f = formas.setdefault(k, {})
            f[t] = f.get(t, 0) + 1
    return {k: a_frase(sorted(f.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]) for k, f in formas.items()}


# Las formas de aceptar un débito en los textos de auditoría de EvWeb (relevadas el 19/11/2026 sobre 399): «se acepta
# (el) débito», «acepta débito» (sin «se»: 17 que antes no se sugerían), «débito aceptado», «débito acordado»,
# «acordado en aud. compartida» (también «acordardo») y «se acepta en aud.». Una negación («no se acepta débito»,
# «no aceptado») no cuenta, ni «valores acordados» (es el motivo del débito, no lo que dice la auditoría).
_ACEPTA = re.compile(r'(?<!no )(?<!no se )\b(?:se )?acepta (?:el )?debito|(?<!no )\bdebito aceptado|\bdebito acordado'
                     r'|\bacorda?r?do en aud|(?<!no )\bse acepta en aud')


def dictamen(motivo: str | None) -> str | None:
    """Lo que dice la auditoría en el motivo, si lo dice. Una negación («no se acepta debito», 3 casos el 18/11) no es
    un dictamen de aceptación."""
    m = normalizar(motivo)
    if _ACEPTA.search(m):
        return 'aceptado'
    if re.search(r'se rechaza (el )?debito', m):
        return 'rechazado'
    if re.search(r'se (sostiene|ratifica|mantiene)', m):
        return 'sostenido'
    if re.search(r'se refactura', m):
        return 'refacturar'
    return None


# ---------------------------------------------------------------- qué se hace con cada motivo
# Si un débito sin refacturación es pérdida («se acepta») o sigue pendiente lo decide Arturo, una vez por cada
# texto exacto: el de la obra social más la respuesta de auditoría (la segunda línea del motivo, donde casi siempre
# está el «se acepta»: 17 de 25 el 18/11). Ya no lo decide un patrón: lo que dice el texto queda como sugerencia
# y se aplica sólo si Arturo lo elige. Mientras un texto no esté definido, sus débitos quedan pendientes.
DECISIONES = {'refacturar': 'Se refactura', 'aceptado': 'Se acepta (pérdida)', 'segun_caso': 'Según el caso'}


def respuesta_auditoria(motivo: str | None) -> str:
    """La segunda línea del motivo: la descripción de auditoría de EvWeb (body_lblDescripcionAudit)."""
    partes = str(motivo or '').split('\n', 1)
    return partes[1].strip() if len(partes) > 1 else ''


def clave_dictamen(motivo: str | None) -> str | None:
    """El texto exacto que se define una vez: el de la obra social y la respuesta de auditoría, sin tildes,
    mayúsculas ni signos."""
    if motivo is None:
        return None
    aud = re.sub(r'[^a-z0-9]+', ' ', normalizar(respuesta_auditoria(motivo))).strip()
    return f"{clave_texto(motivo) or ''}|{aud}"


def sugerencia_dictamen(motivo: str | None) -> str | None:
    """Lo que dice el texto, sólo como sugerencia: «se acepta el débito» o «se refactura»."""
    s = dictamen(motivo)
    return s if s in ('aceptado', 'refacturar') else None


def codigos_en(motivo: str | None) -> list[str]:
    """Códigos de práctica mencionados: «090211», «90211» (sin el cero), «09.02.11»."""
    out = []
    for c in re.findall(r'(?<![\d.])(\d{2}[.\s]?\d{2}[.\s]?\d{2}|\d{5})(?![\d.])', motivo or ''):
        c = re.sub(r'\D', '', c)
        c = c.zfill(6) if len(c) == 5 else c
        if c not in out:
            out.append(c)
    return out


def practica_debitada(d: dict) -> tuple[str | None, str | None]:
    """(práctica, cómo se dedujo). EvWeb no lo dice: se deduce del motivo o del importe."""
    motivo = normalizar(d.get('motivo'))
    practicas = d.get('practicas') or []
    nombre = lambda p: (p.get('descripcion') or '').strip()  # noqa: E731
    if re.search(r'\bev\b|evaluacion anest', motivo):
        p = next((p for p in practicas if 'evaluacion anest' in normalizar(nombre(p))), None)
        return (nombre(p) if p else 'Evaluación anestesiológica'), 'motivo'
    if 'pediat' in motivo:
        p = next((p for p in practicas if 'pediat' in normalizar(nombre(p))), None)
        return (nombre(p) if p else 'Paciente pediátrico'), 'motivo'
    for palabra in ('turbin', 'amigdal', 'adenoid', 'septum', 'septo', 'palato', 'uvulo', 'sinus', 'rino'):
        if palabra in motivo:
            p = next((p for p in practicas if palabra in normalizar(nombre(p))), None)
            if p:
                return nombre(p), 'motivo'
    # por el importe: una práctica cuyo honorario (con 7 % o IVA) da el débito
    monto = importe(d.get('importe'))
    for factor in (1.0, 1.07, 1.21):
        coinciden = [p for p in practicas if monto and abs(importe(p.get('honorario')) * factor - monto) <= max(1, monto * 0.005)]
        if len(coinciden) == 1:
            return nombre(coinciden[0]), 'importe'
    return None, None


# ------------------------------------------------------------------ el cruce
def es_refacturacion_de(r: dict, d: dict) -> bool:
    """Una refacturación es otra intervención, cargada después: su n.º es mayor que el de la debitada. El 18/11,
    19 débitos ($1,19 M) estaban enlazados a su propia intervención (que también figura como refacturada) y se
    mostraban «recuperados»; los 132 enlaces genuinos cumplen esta regla."""
    rid, iid = str(r.get('id') or ''), str(d.get('id_intervencion') or '')
    if not rid or rid == iid:
        return False
    return int(rid) > int(iid) if rid.isdigit() and iid.isdigit() else True


def mismo_importe(a: float, b: float) -> bool:
    """a y b son el mismo importe, con o sin IVA."""
    return bool(a and b) and any(abs(a * f - b) <= max(1, b * 0.01) or abs(b * f - a) <= max(1, a * 0.01) for f in FACTORES_IVA)


def enlazar(debitos: list[dict], refacturadas: list[dict], manuales: dict[str, list[str] | None],
            lineas: dict[str, dict] | None = None) -> dict[str, dict]:
    """{idDebito: {'refacturadas': [ids], 'confianza': 'manual'|'evweb'|'segura'|'probable'|None}}.
    «EvWeb»: la línea de tiempo de la intervención debitada dice «La intervención se refacturó - ID nueva: <n.º>»
    (`lineas`, desde la 0.5.7). Es el enlace exacto: el 19/11/2026 coincidió con el deducido en 124 de 131 débitos,
    agregó 3 que no se veían y eligió en 4 donde había dos candidatas. Si la línea se leyó y no nombra ninguna, el
    débito no se refacturó (ese día no hubo ningún caso en que se dedujera una refacturación que EvWeb no tuviera).
    Si la línea no se leyó todavía, se deduce por paciente y fecha. «Segura»: una sola refacturación, de la misma obra
    social, con el mismo importe (con o sin IVA) y que no comparte con otro débito."""
    lineas = lineas or {}
    out = {}
    for d in debitos:
        k = d['id_debito']
        if k in manuales:
            out[k] = {'refacturadas': list(manuales[k] or []), 'confianza': 'manual'}
            continue
        linea = lineas.get(str(d.get('id_intervencion') or ''))
        if linea is not None:
            nuevas = [str(n) for n in linea.get('nuevas') or []]
            out[k] = {'refacturadas': nuevas, 'confianza': 'evweb' if nuevas else None}
            continue
        candidatas = [r for r in refacturadas
                      if r.get('fecha') == d.get('fecha_intervencion') and es_refacturacion_de(r, d)
                      and mismo_paciente(r.get('paciente'), d.get('paciente'))]
        if not candidatas:
            out[k] = {'refacturadas': [], 'confianza': None}
            continue
        de_la_os = [r for r in candidatas if misma_os(r.get('obra_social'), d.get('obra_social'))]
        elegidas = de_la_os or candidatas
        segura = (len(elegidas) == 1 and bool(de_la_os)
                  and mismo_importe(importe(elegidas[0].get('importe')), importe(d.get('importe'))))
        out[k] = {'refacturadas': [r['id'] for r in elegidas], 'confianza': 'segura' if segura else 'probable'}
    # una refacturación que quedó enlazada a más de un débito no es un enlace seguro para ninguno
    uso: dict[str, int] = {}
    for e in out.values():
        for r in e['refacturadas']:
            uso[r] = uso.get(r, 0) + 1
    for e in out.values():
        if e['confianza'] == 'segura' and any(uso[r] > 1 for r in e['refacturadas']):
            e['confianza'] = 'probable'
    return out


def reparto(enlaces: dict[str, dict], monto_de: dict[str, float]) -> dict[tuple[str, str], float]:
    """Qué parte de cada refacturación le toca a cada débito. Si una refacturación está enlazada a varios débitos
    (el 18/11, 8 refacturaciones con 16 débitos), se reparte en proporción al importe de cada débito; antes se
    contaba entera para cada uno y lo recuperado quedaba inflado."""
    por_ref: dict[str, list[str]] = {}
    for k, e in enlaces.items():
        for r in e['refacturadas']:
            por_ref.setdefault(r, []).append(k)
    out = {}
    for r, ks in por_ref.items():
        total = sum(monto_de.get(k, 0) for k in ks)
        for k in ks:
            out[(k, r)] = (monto_de.get(k, 0) / total) if total else 1 / len(ks)
    return out


def refacturada_el(linea: dict | None) -> str | None:
    """La fecha en que EvWeb registró la refacturación («24/02/2026 a las 10:01» -> «24/02/2026»)."""
    for e in (linea or {}).get('eventos') or []:
        if 'refactur' in normalizar(e.get('titulo')):
            return (e.get('fecha') or '')[:10] or None
    return None


def neto_de_refacturacion(r: dict, debitado: float) -> float:
    """Lo que dejó una refacturación después de sus propios débitos: si la debitaron entera (el mismo importe, con
    o sin IVA), nada."""
    monto = importe(r.get('importe'))
    if debitado and (mismo_importe(monto, debitado) or debitado >= monto):
        return 0.0
    return max(0.0, monto - debitado)


def estado_de(d: dict, enlace: dict, refact_por_id: dict[str, dict], manual: str | None,
              partes: dict[tuple[str, str], float] | None = None, decision: str | None = None,
              debitado_sobre: dict[str, float] | None = None) -> tuple[str, float]:
    """(estado, importe recuperado: la parte de cada refacturación cobrada que le toca a este débito, menos lo que
    le debitaron a esa refacturación). `debitado_sobre`: {n.º de intervención: suma de sus débitos}.

    Una refacturación también puede ser debitada: es lo que EvWeb marca «Refacturado» en un débito (el 19/11, 21
    débitos; en 19 la intervención era la refacturación de un débito anterior, y en 13 la debitaron entera). Antes se
    contaba como cobrada y el débito original figuraba «recuperado». Si lo que quedó no llega al 1 % del débito,
    el estado es «redebitado»: la plata sigue perdida y lo que hay que pelear es el débito de la refacturación."""
    k = d.get('id_debito')
    sobre = debitado_sobre or {}
    parte = lambda r: (partes or {}).get((k, r), 1.0)  # noqa: E731
    netos = {r: neto_de_refacturacion(refact_por_id[r], sobre.get(r, 0.0)) for r in enlace['refacturadas'] if r in refact_por_id}
    recuperado = round(sum(netos[r] * parte(r) for r in netos if refact_por_id[r].get('cobrada')), 2)
    if manual in ('aceptado', 'pendiente'):
        return manual, recuperado
    if enlace['refacturadas']:
        redebitada = any(sobre.get(r) for r in netos)
        if redebitada and sum(netos[r] * parte(r) for r in netos) <= max(1, importe(d.get('importe')) * 0.01):
            return 'redebitado', 0.0
        todas = [refact_por_id[r] for r in enlace['refacturadas'] if r in refact_por_id]
        if todas and all(r.get('cobrada') for r in todas):
            return 'recuperado', recuperado
        return 'sin_cobrar', recuperado
    if decision == 'aceptado':  # Arturo definió que ese texto de motivo no se refactura
        return 'aceptado', 0.0
    return 'pendiente', 0.0


def tablero(datos: dict) -> dict:
    """Lo que muestra la pantalla «Débitos». `datos` es lo guardado por el robot:
    {'debitos': {id: {...}}, 'refacturadas': [...], 'enlaces': {id: [ids]|None},
     'estados': {id: 'aceptado'|'pendiente'}, 'leido': {...}}"""
    # los que ya no figuran en la lista de EvWeb (anulados) no se muestran
    debitos = [d for d in (datos.get('debitos') or {}).values() if d.get('en_lista', True)]
    refacturadas = [{**r, 'matricula': matricula_de(datos, r.get('id'))} for r in datos.get('refacturadas') or []]
    refact_por_id = {r['id']: r for r in refacturadas}
    enlaces = enlazar(debitos, refacturadas, datos.get('enlaces') or {}, datos.get('lineas'))
    partes = reparto(enlaces, {d['id_debito']: importe(d.get('importe')) for d in debitos})
    estados_manual = datos.get('estados') or {}
    decisiones = datos.get('dictamenes') or {}
    nombres = nombres_de_textos(d.get('motivo') for d in debitos)
    # los débitos de cada intervención: si la intervención es una refacturación, son débitos de la refacturación
    debitos_de: dict[str, list[dict]] = {}
    for d in debitos:
        debitos_de.setdefault(str(d.get('id_intervencion') or ''), []).append(d)
    debitado_sobre = {i: round(sum(importe(x.get('importe')) for x in ds), 2) for i, ds in debitos_de.items()}
    # de qué débito es refacturación cada intervención (para mostrarlo en el débito de la refacturación)
    origen_de: dict[str, list[str]] = {}
    for k, e in enlaces.items():
        for r in e['refacturadas']:
            origen_de.setdefault(r, []).append(k)
    por_id = {d['id_debito']: d for d in debitos}
    lineas = datos.get('lineas') or {}
    breve = lambda x: {c: x.get(c) for c in ('id_debito', 'id_intervencion', 'fecha_debito')} | {'importe': importe(x.get('importe'))}  # noqa: E731
    items, usadas = [], set()
    for d in debitos:
        k = d['id_debito']
        e = enlaces[k]
        usadas.update(e['refacturadas'])
        cd = clave_dictamen(d.get('motivo'))
        estado, recuperado = estado_de(d, e, refact_por_id, estados_manual.get(k), partes, decisiones.get(cd), debitado_sobre)
        iid = str(d.get('id_intervencion') or '')
        practica, como = practica_debitada(d)
        monto = importe(d.get('importe'))
        nota = None
        if 'pediat' in normalizar(d.get('motivo')) and d.get('edad') is not None:
            try:
                if int(d['edad']) <= EDAD_MAXIMA_PEDIATRICA:
                    # NAM §12: «Toda prestación debitada [...] sin justa causa o incorrectamente, sufrirá un
                    # recargo del cincuenta por ciento (50%) del importe debitado»
                    nota = (f"Paciente de {d['edad']} años: el NAM (Generalidades §4) da el recargo pediátrico desde "
                            f"los 29 días hasta los {EDAD_MAXIMA_PEDIATRICA} años. Podría reclamarse, con el recargo "
                            f"del 50 % por débito incorrecto (§12).")
            except (TypeError, ValueError):
                pass
        items.append({
            **{c: d.get(c) for c in ('id_debito', 'id_intervencion', 'fecha_debito', 'fecha_intervencion',
                                     'paciente', 'obra_social', 'motivo', 'edad')},
            'importe': monto, 'estado': estado, 'recuperado': recuperado,
            'diferencia': round(monto - recuperado, 2) if estado in ('recuperado', 'sin_cobrar') else None,
            'categoria': categoria(d.get('motivo')),
            'clave_texto': clave_texto(d.get('motivo')),
            'texto_motivo': nombres.get(clave_texto(d.get('motivo'))),
            'dictamen': dictamen(d.get('motivo')),  # con la regla de hoy, no con la de cuando se leyó
            'liquidado': d.get('liquidado'),  # la marca de EvWeb; None si se leyó antes del 19/11
            'refacturado_evweb': bool(d.get('refacturado_evweb')),
            # un débito de una refacturación: EvWeb lo marca «Refacturado» (o su intervención figura como refacturada)
            'sobre_refacturacion': bool(d.get('refacturado_evweb')) or iid in refact_por_id,
            'origen': [breve(por_id[o]) for o in origen_de.get(iid, []) if o != k and o in por_id],
            'redebitos': [breve(x) for r in e['refacturadas'] for x in debitos_de.get(r, [])],
            'clave_dictamen': cd, 'decision': decisiones.get(cd), 'sugerencia': sugerencia_dictamen(d.get('motivo')),
            'practica': practica, 'practica_como': como, 'nota': nota,
            'motivo_leido': d.get('motivo') is not None,
            'no_se_pudo_leer': d.get('ultimo_fallo') if d.get('motivo') is None and d.get('fallos') else None,
            'matricula': matricula_de(datos, d.get('id_intervencion')),
            # una que EvWeb nombra en la línea de tiempo pero todavía no figura entre las refacturadas va igual
            'refacturadas': [{**(refact_por_id.get(r) or {'id': r, 'importe': '', 'facturada': None, 'cobrada': False,
                                                         'en_lista': False}),
                              'debitado': debitado_sobre.get(r, 0.0)} for r in e['refacturadas']],
            'refacturada_el': refacturada_el(lineas.get(iid)),
            'confianza': e['confianza'],
            'marca': estados_manual.get(k),  # lo que marcó Arturo a mano, si marcó algo
            'candidatas': [r for r in refacturadas if r['id'] not in e['refacturadas'] and es_refacturacion_de(r, d)
                           and mismo_paciente(r.get('paciente'), d.get('paciente'))][:8],
        })
    orden = {'pendiente': 0, 'sin_cobrar': 1, 'redebitado': 2, 'recuperado': 3, 'aceptado': 4}
    # lo pendiente arriba; dentro de cada estado, lo más reciente primero
    items.sort(key=lambda x: (orden[x['estado']], -int((fecha_iso(x['fecha_debito']) or '0000-00-00').replace('-', ''))))

    def suma(f, estados=None):
        return round(sum(f(x) for x in items if estados is None or x['estado'] in estados), 2)

    anios = sorted({(fecha_iso(x['fecha_debito']) or '????')[:4] for x in items}, reverse=True)
    motivos = {}
    for x in items:
        m = motivos.setdefault(x['categoria'], {'categoria': x['categoria'], 'cantidad': 0, 'importe': 0.0})
        m['cantidad'] += 1
        m['importe'] = round(m['importe'] + x['importe'], 2)
    return {
        'items': items,
        'dictamenes': tabla_dictamenes(items, decisiones),
        'totales': {
            'debitos': len(items),
            'debitado': suma(lambda x: x['importe']),
            'recuperado': suma(lambda x: x['recuperado']),
            'sin_cobrar': suma(lambda x: x['importe'], ('sin_cobrar',)),
            'pendiente': suma(lambda x: x['importe'], ('pendiente',)),
            'aceptado': suma(lambda x: x['importe'], ('aceptado',)),
            # la misma plata que el débito de su refacturación: no se suma a lo pendiente
            'redebitado': suma(lambda x: x['importe'], ('redebitado',)),
        },
        'anios': anios,
        'motivos': sorted(motivos.values(), key=lambda m: (m['categoria'] == SIN_MOTIVO, m['categoria'] == SIN_CATEGORIA,
                                                           -m['importe'])),
        'refacturadas_sin_debito': [r for r in refacturadas if r['id'] not in usadas],
        'sin_motivo': sum(1 for x in items if not x['motivo_leido']),
        'sin_matricula': sum(1 for x in items if not x['matricula']),
        'matriculas_leidas': bool((datos.get('leido') or {}).get('matriculas')),
        'leido': datos.get('leido') or {},
    }


def tabla_dictamenes(items: list[dict], decisiones: dict[str, str]) -> list[dict]:
    """Un renglón por texto exacto de motivo con débitos sin refacturación (los únicos a los que la decisión les
    cambia algo), de más a menos plata."""
    grupos: dict[str, dict] = {}
    for x in items:
        if not x['motivo_leido'] or x['refacturadas'] or not x['clave_dictamen']:
            continue
        g = grupos.setdefault(x['clave_dictamen'], {
            'clave': x['clave_dictamen'], 'texto': x['texto_motivo'], 'categoria': x['categoria'],
            'auditorias': {}, 'sugerencias': {}, 'cantidad': 0, 'importe': 0.0, 'valor': decisiones.get(x['clave_dictamen'])})
        g['cantidad'] += 1
        g['importe'] = round(g['importe'] + x['importe'], 2)
        aud = respuesta_auditoria(x['motivo'])
        if aud:
            g['auditorias'][aud] = g['auditorias'].get(aud, 0) + 1
        if x['sugerencia']:
            g['sugerencias'][x['sugerencia']] = g['sugerencias'].get(x['sugerencia'], 0) + 1
    out = []
    for g in grupos.values():
        mas = lambda c: sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if c else None  # noqa: E731
        out.append({**{k: v for k, v in g.items() if k not in ('auditorias', 'sugerencias')},
                    'auditoria': a_frase(mas(g['auditorias'])) or None, 'sugerencia': mas(g['sugerencias'])})
    return sorted(out, key=lambda g: (-g['importe'], g['clave']))


def historial_os(datos: dict, obra_social: str | None, anios: int = 2) -> list[dict]:
    """Para avisar al cargar: por qué te debitó esta obra social en los últimos años, agrupado por el texto del
    motivo (`categoria` es ese texto, para el aviso; `categoria_evweb`, la de EvWeb). `obra_social`: mejor el nombre
    de EvWeb (la equivalencia aprendida) que el del protocolo."""
    nombres = nombres_de_textos(d.get('motivo') for d in (datos.get('debitos') or {}).values())
    if not _palabras_os(obra_social or ''):
        return []
    desde = (dt.date.today() - dt.timedelta(days=365 * anios)).isoformat()
    cuenta: dict[str, dict] = {}
    for d in (datos.get('debitos') or {}).values():
        if not misma_os(d.get('obra_social'), obra_social) or (fecha_iso(d.get('fecha_debito')) or '') < desde:
            continue
        if d.get('motivo') is None:
            continue
        k = clave_texto(d.get('motivo'))
        if not k:
            continue
        c = cuenta.setdefault(k, {'categoria': nombres[k], 'categoria_evweb': categoria(d.get('motivo')), 'cantidad': 0, 'importe': 0.0})
        c['cantidad'] += 1
        c['importe'] = round(c['importe'] + importe(d.get('importe')), 2)
    return sorted(cuenta.values(), key=lambda c: -c['cantidad'])


def resumen(datos: dict, t: dict | None = None) -> dict | None:
    """Lo que muestra el tablero de EvWeb: cuánto queda por hacer con los débitos (`t`: el tablero ya calculado)."""
    if not (datos or {}).get('debitos'):
        return None
    t = t or tablero(datos)
    cuenta = lambda e: sum(1 for x in t['items'] if x['estado'] == e)  # noqa: E731
    return {
        'pendientes': cuenta('pendiente'), 'pendiente': t['totales']['pendiente'],
        'sin_cobrar_n': cuenta('sin_cobrar'), 'sin_cobrar': t['totales']['sin_cobrar'],
        'reclamables': sum(1 for x in t['items'] if x['nota'] and x['estado'] == 'pendiente'),
        'leido': t['leido'],
    }
