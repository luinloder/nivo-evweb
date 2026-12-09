# Robot NIVO → EvWeb

Lee los PDF que exporta NIVO, arma el caso y te avisa por Telegram. En EvWeb, el botón **NIVO** de «Cargar
intervención» rellena el formulario con el caso, adjunta los PDF y agrega las prácticas. **Vos revisás y tocás
«Finalizar carga de intervención»**: ni el robot ni la extensión guardan nada en EvWeb.

Diseño y contexto: `Barad-dur/40 - Educación Médica/AMA Mendoza/Facturación en EvWeb - carga desde NIVO.md`.

> **Para instalarlo en otra PC: [INSTALAR.md](INSTALAR.md).** Es un solo comando, `instalar.ps1`, con `uv`, que
> trae Python 3.13 y las librerías con versiones fijas de `uv.lock`. Lo sigue `verificar.py`, que dice qué falta.
> Si la persona usa una IA con acceso a la consola, la IA sigue [AGENTS.md](AGENTS.md): corre los pasos y verifica,
> pero los secretos y los datos de pacientes no pasan por ella.
> Desarrollo: `uv sync` y después `uv run python -m unittest discover -s tests`. PyMuPDF queda en la rama 1.x: la 2.x
> obliga a instalar `onnxruntime` y otros paquetes que el robot no usa.

> **Documentación faltante (0.5.4):** `nivoevweb/faltantes.py` arma el listado de los casos no enviados a los que les
> falta algo (reglas de `Almacen.documentacion`), más las cargadas a mano sin enviar. Desde la 0.5.8 es un Excel con
> formato (`nivoevweb/xlsx.py`, sin librerías): fecha, días, paciente, qué falta y una columna coloreada por
> documento; sin obra social, práctica ni importes, y sin DNI ni afiliado. Desde la 0.5.9 va agrupado por
> institución: la del PDF de NIVO o, para las cargadas a mano, la que `relleno.js` lee cuando Arturo abre la
> intervención en EvWeb (`POST /evweb/sanatorios`), con el nombre de NIVO si hay equivalencia aprendida. No se le pide
> a EvWeb: el 09/12 pedir el modo «ver» por fetch dejó trabada su sesión unos 5 minutos. Llega por Telegram los lunes desde
> `hora_recordatorio` (el día lo cambia
> `dia_reporte_faltantes`, 0 = lunes) y con `/faltantes`. Sale también del botón del panel NIVO (`GET /faltantes`).

## Ponerlo en marcha (una sola vez)

1. **Crear el bot.** En Telegram, abrí **@BotFather** y mandá `/newbot`. Dale un nombre (por ejemplo, «NIVO EvWeb
   Arturo») y un usuario que termine en `bot`. Copiá el **token** que te devuelve.
2. **Configurar.** En una terminal:
   ```
   cd C:\Proyectos\NivoEvweb
   python configurar.py
   ```
   Antes, **copiá el token**: en Telegram Desktop, un clic sobre él. El configurador lo encuentra en el portapapeles,
   lo prueba con Telegram, lo guarda en el Administrador de credenciales de Windows y vacía el portapapeles. **No lo
   pegues en la línea de PowerShell**: quedaría a la vista y en el historial. Si pasa, regeneralo con `/revoke` en
   @BotFather.
   La casilla de mail es opcional (ver abajo).
3. **Arrancar.** `.\iniciar.ps1`. La primera vez muestra un código: mandale al bot `/start <código>`. Desde ese
   momento el bot sólo le contesta a tu chat.
4. **Probar.** Exportá un caso en NIVO a Descargas, o reenviale el PDF al bot. Te llega la tarjeta.

El robot mira sólo los PDF que aparecen **después** de la primera vez que arrancó. Lo que llegue con la PC apagada lo
toma al volver: los mails esperan en la casilla.

## Arranque con Windows

`.\instalar_inicio.ps1` crea la tarea **«Robot NIVO EvWeb»** en el Programador de tareas, sólo para tu usuario. Arranca
el robot sin ventana (`python.exe` dentro de `conhost --headless`; hasta el 02/12/2026 era `pythonw.exe`, que el
Control de aplicaciones de Windows empezó a bloquear) al iniciar sesión y lo reinicia si se cae (hasta 5 veces, cada
1 minuto). `python -m nivoevweb.arranque reiniciar` confirma que el puente responda antes de decir que arrancó. Si se corta
la conexión, el robot reintenta solo.

| Para… | Hacé |
|---|---|
| Saber si anda | Mandale `/resumen` al bot: si contesta, anda. Registro: `%LOCALAPPDATA%\NivoEvweb\robot.log` |
| Pararlo un rato | `Stop-ScheduledTask 'Robot NIVO EvWeb'` (vuelve en el próximo inicio de sesión) |
| Volver a arrancarlo | `Start-ScheduledTask 'Robot NIVO EvWeb'` |
| Sacar el arranque automático | `.\quitar_inicio.ps1` (no toca los datos ni el token) |

Nunca corren dos robots a la vez: si ya está el de la tarea, `python robot.py` avisa y no arranca otro.

## El tablero NIVO en todo EvWeb

En cualquier pantalla de EvWeb (salvo «Cargar intervención», que tiene su panel de relleno) aparece la pastilla
**NIVO · n para cargar · m sin enviar**. Abre un tablero con lo pendiente arriba:

| Sección | Qué muestra | Botones |
|---|---|---|
| 🆕 Para cargar en EvWeb | Lo que llegó de NIVO y no está en EvWeb, con lo que le falta | **Cargar en EvWeb**: abre el formulario y lo rellena solo |
| 📥 En EvWeb sin enviar | Lo que pasó por el robot: primero lo que tiene algo pendiente (falta PQ, SISAO, autorización, o llegó y falta subirlo), después lo completo | **Abrir** (va a «Editar»), **📤 Ya la envié** |
| ✍️ Cargadas a mano sin enviar | Lo que está «SIN ENVIAR» en la lista de EvWeb y no pasó por el robot | **Abrir** |
| ✅ Enviadas | Las últimas 10, plegadas | — |

Abajo dice de cuándo es la lista de EvWeb que leyó la extensión. El usuario de EvWeb para armar las direcciones
(`idUsuario`) lo toma de la portada.

## Seguimiento de débitos

EvWeb guarda cada débito (n.º, intervención, fecha, paciente, obra social, importe y un motivo en texto libre), pero
al refacturar crea **otra intervención** que no dice de qué débito viene: se pierde qué se cobró y qué no. La
pantalla **Débitos** (el botón **💸 Débitos**, al lado de la pastilla NIVO en cualquier pantalla de EvWeb; separado de la carga de protocolos a pedido de Arturo) vuelve a unir las dos cosas y
muestra cada débito como una línea: **cirugía → débito → refacturación → cobro**.

| Estado | Qué quiere decir |
|---|---|
| 🔴 Pendiente de refacturar | No tiene refacturación. Arriba de todo |
| 🟡 Refacturado, sin cobrar | Tiene refacturación y todavía no figura cobrada |
| 🟢 Recuperado | Refacturado y cobrado (si cubre menos del 99 %, dice cuánto falta; si es +21 %, «incluye IVA») |
| ⚪ Aceptado | No se va a refacturar: lo dice la auditoría («SE ACEPTA DEBITO») o lo marcaste vos |

- **Cómo se unen**: misma persona (dos palabras del nombre en común) y misma fecha de cirugía. «Seguro» si además
  coinciden la obra social y el importe (o el importe con IVA); si no, «probable». Si un enlace está mal: «No es
  esta refacturación»; si falta, «Enlazar» entre las otras refacturaciones del mismo paciente; «Volver al enlace
  automático» deshace lo manual.
- **Qué práctica se debitó**: EvWeb no lo dice. Se deduce del motivo («EV» → evaluación anestesiológica,
  «pediátrico» → recargo pediátrico, el nombre de la cirugía) o del importe (honorario, +7 % o +21 %).
- **Motivos** por la categoría que les pone EvWeb y por texto (ver «Motivo (0.4.5)» más abajo), por obra social y
  por matrícula, con filtros por año, obra social, categoría, estado y búsqueda.
- **Recargo pediátrico: de los 29 días a los 14 años, según el NAM** (Nomenclador Anestesiológico de Mendoza,
  noviembre de 2026, Generalidades §4: «entre 29 días y 14 años de edad, llevarán un recargo del 30%»). Un débito
  por arancel pediátrico de un paciente de 14 años o menos lleva la nota «Podría reclamarse». OSEP los debita citando
  un «nomenclador vigente (2020)» que lo contempla «hasta los 3 años»: no es el NAM. El NAM §12 agrega un recargo del
  50 % sobre todo débito incorrecto. Fuente: Drive `AMA/Nomenclador (NAM)/2026 11 NAM V3 Impr.xlsx`.
- **Al cargar** («Cargar en EvWeb»): avisa si está el recargo pediátrico y el paciente tiene más de 14 años, si no
  está y tiene 14 o menos, y por qué te debitó esa obra social en los últimos dos años.

**Cómo se lee EvWeb (0.5.0; débitos en la página nueva desde la 0.5.6).** `debitos_lector.js` lee con pedidos
directos, sin tocar nada: hace `fetch` a EvWeb con tu sesión y lee el HTML con `DOMParser`, sin marcos ni páginas
dibujadas. Orden de lectura:
- la tabla «Débitos por intervención» de `/MisDebitos` (`/MisDebitos/IntervencionesCard`, con un rango de fechas desde
  2000: sin rango trae sólo 6 meses), con las 399 filas en un solo pedido de 0,85 s y las marcas «Liquidado» y
  «Refacturado» de cada débito;
- las refacturadas: «Filtrar» y «Todas», que son dos POST;
- la matrícula, sólo si hay intervenciones nuevas;
- la línea de tiempo de cada intervención debitada que el robot pide (0.5.7): un GET a `/Timeline/Get?id=<n.º>`, el
  botón «Línea de tiempo» de «Mi Facturación». Trae cada evento con fecha (realizada, facturada, débito, liquidada,
  pago) y «La intervención se refacturó - ID nueva: <n.º>». La primera vez son unas 390, de a una: el 19/11, 386 en
  27 s.
  Después, sólo las nuevas, y una vez por semana las que no tenían refacturación y tienen un débito del último año;
- el detalle de cada débito que el robot todavía no tiene: un GET a `/MisDebitos/Detalle` por n.º de intervención y
  de débito, leído por sus rótulos («Motivo principal», «Dictamen auditoría», «Paciente», «Total debitado»…).

**El enlace con la refacturación lo da EvWeb (0.5.7).** La línea de tiempo nombra la refacturación de cada
intervención, y ése es el enlace («EvWeb» en la pantalla). Si la línea se leyó y no nombra ninguna, el débito no se
refacturó. El enlace por paciente y fecha («seguro» o «probable») queda sólo para las intervenciones cuya línea todavía
no se leyó. Comparados el 19/11, sobre 386 intervenciones: el mismo enlace en 124 de 131 débitos con refacturación
(52 de ellos «probables»), 3 que la deducción no veía y 4 en que proponía dos. No hubo ninguna refacturación deducida
que EvWeb no tuviera.

**«Cobrado» quiere decir liquidada.** En la lista de intervenciones, «Cobrado: SI» también aparece en refacturaciones
que no tuvieron ningún pago (5 el 19/11, debitadas enteras). El cobro real es el evento «Se cargó un pago» de la línea
de tiempo. Como lo recuperado descuenta los débitos de cada refacturación, la cuenta queda bien.

**El 18/11/2026, entre las 17:17 y las 21:21, EvWeb cerró la página vieja** (`/Pages/Asociaciones/frmMisDebitos.aspx`
responde «No tenés permisos para acceder a esta sección») y la reemplazó por `/MisDebitos`. La hora sale del
registro de la extensión: la última lectura buena fue a las 17:17, y a las 21:21 falló con la sesión abierta (el
robot había leído la lista de intervenciones 6 s antes). EvWeb lo avisó el 19/11 a las 9:32, en sus
notificaciones: «Rediseñamos Mi Facturación y Mis Débitos», con un video de cada pantalla. La 0.5.6 lee la nueva. Comparada con lo que había
leído la vieja, sobre 41 débitos: el mismo motivo, el mismo dictamen, la misma edad y las mismas prácticas.

**Qué marca EvWeb.** No hay un estado «aceptado»: la aceptación está sólo en el texto de la auditoría, y la decide
Arturo por texto en «¿Qué motivos se refacturan?» (la tarjeta lo ofrece cuando el texto lo dice). Sí marca
«Liquidado» y «Refacturado». «Refacturado» no quiere decir que el débito se refacturó: marca un **débito de una
refacturación**. El aviso de EvWeb lo dice así: «las refacturaciones aparecen identificadas con una R». El 19/11, los 21 marcados eran exactamente los débitos cuya intervención figura como refacturada;
en 19 esa intervención era la refacturación de un débito anterior, y en 13 la debitaron entera. Por eso, si a una
refacturación la debitaron, lo que dejó es su importe menos ese débito; si no queda nada, el débito original pasa a
«Refacturado y debitado otra vez» y no suma a lo pendiente, porque la plata que se pelea es la del débito nuevo.
Con los datos del 19/11: 15 débitos ($ 0,89 M) pasan a ese estado y lo recuperado baja de $ 14,97 M a $ 13,78 M.

Tiempos medidos el 18/11:

| Paso | Antes (marcos) | 0.5.0 |
|---|---|---|
| Lista | 30 s, y 40 min con la pestaña oculta | 1,2 s |
| Refacturadas | ~5 s | 0,8 s |
| Matrículas | 18 s | 6,9 s |
| Detalle | 6–9 s cada uno | 0,15–0,7 s |

Una vuelta sin débitos nuevos tarda unos 3 s, y leer 400 motivos desde cero, unos 2 minutos. El detalle se pide de
a uno: con dos a la vez, EvWeb mezcló uno el 17/11, porque el estado de la grilla vive en la sesión.

**Control de cada detalle:** mismo paciente y mismo importe, o el de la lista sin IVA. La lista muestra el débito con
IVA y el detalle sin él: ×1,105 en prepagas y ×1,21. Los 23 débitos que nunca se leían eran de prepagas, todos a
0,905. Si el detalle de un débito falla 3 veces, deja de pedirse, y el robot anota por qué (`fallos`,
`ultimo_fallo`).

**Revisión integral del 18/11.** Una revisión independiente del código encontró 15 problemas. Los que se
verificaron con los datos están corregidos:
- **Enlaces a la propia intervención.** La intervención debitada a veces también figura como refacturada: 19 débitos
  ($1,19 M) se mostraban «recuperados». Ahora una refacturación tiene que ser otra intervención, con n.º mayor. El
  19/11 se supo qué eran: débitos de refacturaciones, los que EvWeb marca «Refacturado» (ver «Qué marca EvWeb»).
- **Refacturaciones compartidas.** Una refacturación enlazada a varios débitos se contaba entera para cada uno. Ahora
  se reparte en proporción al importe y deja de ser «segura». Lo recuperado bajó de $20,0 M a $15,0 M, que coincide
  con la suma de cada refacturación cobrada contada una vez.
- **Negaciones en el dictamen.** «No se acepta débito» ya no se lee como aceptado (eran 3).
- **Control del detalle.** Suma la fecha del débito: había 20 gemelos por paciente, importe y fecha de cirugía.
- **Obras sociales.** Dos nombres son la misma si las palabras del más corto están todas en el otro; si viene
  cortado («…»), la última no cuenta. Antes, la primera palabra juntaba OSPF y OSPE («obra»). Las refacturadas se
  leen con el nombre completo (el `title` de la celda); antes llegaban cortadas 117 de 183.
- **Tablero.** Pasa de 0,71 s a 0,13 s, y el puente lo guarda hasta que algo cambie. Antes se recalculaba en cada
  página de EvWeb.
- **Reintentos.**
  - Un detalle que no aparece es la sesión: corta la lectura y no cuenta como fallo del débito.
  - Si la fila del débito cambia en EvWeb, el contador vuelve a cero, y a la semana se reintenta.
  - La lectura automática espera 30 minutos después de una falla, en vez de reintentar en cada página.
- **Anulados.** Los débitos que ya no figuran en la lista de EvWeb se dejan de mostrar, salvo que la lista llegue
  incompleta (menos del 90 %).
- **Un solo lector.** Lo garantiza un candado del navegador (`navigator.locks`), que se suelta solo si la pestaña se
  cierra.
- **Pantalla.** El botón no queda trabado si la pestaña que leía se cerró, y cada débito sin motivo dice por qué.

Prueba de punta a punta en EvWeb, sólo leyendo: los 396 detalles en 86 s, todos verificados. Los 373 motivos que ya
estaban guardados dan idénticos.

**Qué motivos se refacturan (0.5.1).** Si un débito sin refacturación es pérdida o sigue pendiente ya no lo
decide un patrón. Lo define Arturo una vez por texto exacto: el de la obra social más la respuesta de auditoría, que
es la segunda línea del motivo y donde casi siempre está el «se acepta». Se hace en la sección «¿Qué motivos se
refacturan?» de la pantalla, con tres opciones: se refactura, se acepta (pérdida) o según el caso. La decisión vale
para todos los débitos con ese texto, también los que vengan.
- Lo que dice el texto queda como sugerencia, y el botón «Usar lo que dice el texto» la aplica en bloque.
- Mientras un texto no esté definido, sus débitos quedan pendientes.
- Las definiciones están en `evweb_debitos.dictamenes`; la ruta es `POST /debitos/dictamenes`.
- El 18/11 eran 137 textos con 268 débitos ($11,0 M); 23 decían «se acepta» y 2 «se refactura».

**Pendiente de la revisión:**
- ~~El dictamen sale de un patrón~~: desde la 0.5.1 lo define Arturo por texto exacto. La práctica debitada
  todavía sale de patrones escritos a mano. La alternativa
  determinista es clasificar por el texto exacto de la respuesta de auditoría (`body_lblDescripcionAudit`), con una
  tabla que Arturo completa una vez. Para la práctica, la descripción o el honorario de las prácticas del propio
  detalle.
- Respuesta de `/debitos` de ~390 KB.
- 71 intervenciones con débito fuera del filtro de matrícula.

**Cuándo corre:** sola cada 6 horas, o cuando tocás «Actualizar desde EvWeb». Si no hay EvWeb abierto, lo abre.
Lee una sola pestaña a la vez: la que lee se anota como dueña y deja el avance a cada paso. Si esa pestaña se recarga
o se cierra, a los 90 s sin avance la retoma otra pestaña de EvWeb abierta.

**Matrícula de cada débito (0.4.5).** Ni la lista de débitos ni la de intervenciones traen la matrícula. La regla
es determinista: una intervención es de la matrícula bajo la que EvWeb la lista con su propio filtro «Matrícula».
- La extensión recorre las opciones de ese desplegable, con los demás filtros en blanco. De entrada viene
  «Facturado: NO», que deja sólo el período.
- EvWeb filtra por un campo oculto (`body_hfidMatricula`), que su propio código llena cuando cambia el desplegable.
  Por eso se elige con el evento de cambio: poner sólo el valor no filtra. Así falló la 0.4.3, que guardó todo bajo la
  última matrícula.
- «Todas» vale el total de cada búsqueda, y después de cada «Filtrar» la lista vuelve a 10 por página.
- **Control:** el robot descarta una lectura si una intervención aparece bajo dos matrículas.
- El 17/11 eran 6 matrículas con 3584 intervenciones, sobre 4212 de la lista sin filtro. Las otras 628 no figuran
  bajo ninguna, y entre ellas hay 71 con débito: quedan en «Sin matrícula en el filtro».
- Sólo se vuelve a leer cuando aparece una intervención nueva.

**Motivo (0.4.5).** La primera línea del motivo de EvWeb termina en « - RELACIONADOS A/AL …», que es la categoría que
le pone el propio EvWeb.
- Al 17/11 eran tres categorías, presentes en los 373 motivos leídos: acuerdo vigente o valores; criterios de carga o
  auditoría médica del financiador; errores administrativos.
- La pantalla clasifica por esa categoría. El texto de la obra social se agrupa por igualdad (sin tildes, mayúsculas ni
  signos) en el gráfico «Por texto del motivo».
- No hay patrones de clasificación escritos a mano. Lo que no trae la categoría va a «Sin categoría de EvWeb».
- El buscador busca en el paciente y en el texto del motivo.

**Pestañas ocultas.** Chrome frena los temporizadores encadenados de una pestaña oculta hace más de 5 minutos: como
mucho uno por minuto. El 17/11 la lista de «Mis Débitos», leída en un marco con una pausa por página, pasó de
30 segundos a 40 minutos. Desde la 0.5.0 la lectura no depende de temporizadores: son pedidos `fetch`, y la única
pausa (150 ms entre detalles) llega después de cada respuesta.

## El botón en EvWeb

**Instalar (una vez):**

1. `python instalar_extension.py`. Deja la extensión en `%LOCALAPPDATA%\NivoEvweb\extension`, con la clave que
   comparte con el robot.
2. En Chrome: `chrome://extensions` → activá **«Modo de desarrollador»** (arriba a la derecha) → **«Cargar
   descomprimida»** → elegí esa carpeta.
3. El robot tiene que estar corriendo, porque abre el puente en `127.0.0.1:8765`.

**Usarlo:** exportá el caso en NIVO a Descargas. En EvWeb, abrí «Cargar intervención» y tocá la pastilla
**NIVO · n** (abajo a la derecha) → **Rellenar**.

- Pone, en este orden:
  - la obra social (EvWeb recarga el formulario);
  - la fecha y el horario **de la anestesia**;
  - el paciente, la edad y el DNI;
  - el cirujano, el afiliado y la autorización;
  - el sanatorio y la matrícula;
  - las prácticas, con su porcentaje. EvWeb siempre las agrega al 100 %; después la extensión las cambia al
    porcentaje que corresponde.
- **Prácticas cuando NIVO no trae códigos**, que es lo más común. Cuando guardás, la extensión anota qué prácticas
  cargaste para ese texto de «Práctica realizada» con esa obra social, por ejemplo «Septoplastia + turbinectomía»
  con OSPRERA. La próxima vez las pone sola, con sus porcentajes.
- **La EV va con el preanestésico (0.5.2).** Regla de Arturo, del 18/11: *«Si se carga preanestésico deberiamos
  cargar automáticamente el código de EV»*.
  - Si el caso trae el preanestésico, la extensión agrega la práctica «EV» (Evaluación Anestesiológica) al 100 %.
  - Si no lo trae, no la agrega y lo avisa en las notas.
  - La EV no se aprende con las demás prácticas, ni sale de lo aprendido antes: así no aparece en un caso sin
    preanestésico. El código está en `casos.CODIGO_EV`.
- Al final sube **un PDF por documento** (preanestésico, protocolo, post), aunque NIVO los haya exportado juntos, y
  los sube con «Cargar», así que la página se recarga. Después los **clasifica**: el preanestésico como
  «evaluación anestesiológica» y el protocolo como «protocolo anestésico». El post lo clasificás vos.
- **La primera vez pregunta.** En el panel te pide elegir:
  - la obra social (en EvWeb hay varias OSEP y un PAMI por clínica);
  - el sanatorio;
  - la matrícula, si no la reconoce por el número;
  - cada práctica cuyo código no sea igual al de EvWeb.

  Lo que elegís queda en el robot y **la próxima vez va solo**.
- Lo que no pudo poner, o lo que conviene mirar, aparece con ⚠. Por ejemplo, «Más de 5 horas», que EvWeb convierte
  en la práctica M5H.
- **Queda sin enviar.** La extensión apaga «¿Enviar a la asociación?», porque hasta tener toda la documentación no
  se envía (suele faltar el protocolo quirúrgico). Cuando la tengas completa, la enviás vos desde EvWeb.
- **Autorización y SISAO, sólo con OSEP.** Si es OSEP, el panel avisa si falta la autorización y recuerda subir el
  documento SISAO, clasificado como «sisao». Con las demás obras sociales no los pide.
- **Al tocar «Finalizar carga de intervención»**, la extensión mira qué prácticas quedaron. Si EvWeb guarda y el
  formulario queda vacío, marca el caso como cargado, aprende las prácticas y actualiza la tarjeta de Telegram. Si
  EvWeb recarga la página, la próxima vez que abras el formulario te pregunta si quedó guardada. Si no se da cuenta,
  está el botón **«Ya la guardé»**.

## Desde el celular: Telegram

| Le mandás al bot | Qué hace |
|---|---|
| **El PDF de NIVO** (en el celular: Compartir → Telegram → el bot) | Arma el caso. Te devuelve la tarjeta y el caso aparece en el botón NIVO de EvWeb |
| **La foto o el PDF del protocolo quirúrgico (PQ) o del SISAO** | Lo lee con el OCR de Windows, sin instalar nada. Reconoce qué es, saca la autorización del SISAO (el «N° 0000007…» de arriba) y busca de qué caso es por DNI, afiliado, nombre y fecha. Si no está seguro, pregunta con botones. Si no era para EvWeb, se borra |

- Si el PQ o el SISAO llegan antes de cargar el caso en EvWeb, se suben con el resto al tocar Rellenar.
- Si llegan después, como es lo común, abrí la intervención con **Editar** en EvWeb. El panel NIVO muestra qué
  llegó y qué ya está. **Subir y clasificar** sube lo nuevo y pone la autorización. Después tocás «Aplicar
  cambios» y, si está toda la documentación, prendés «¿Enviar a la asociación?».
- **Recordatorio:** todas las mañanas desde las 8:30 (o al prender la PC), el bot manda la lista de lo que está en
  EvWeb sin enviar, con lo que le falta a cada caso (PQ; con OSEP, también SISAO y autorización) y los días que
  lleva esperando. Cada caso tiene un botón **📤 Ya la envié**. También lo pedís con `/sinenviar`. La hora se cambia en
  `config.json` (`hora_recordatorio`).
- **La lista sale de EvWeb, no sólo del robot.** Cada vez que abrís EvWeb (como mucho cada 2 minutos), la extensión
  (`lista.js`) abre la lista de intervenciones en un marco oculto, pone «Todas» y le pasa al robot el id, la fecha, la
  obra social, el importe, el estado y el paciente. Tu lista visible no cambia.
  - Las que cargaste a mano aparecen en el recordatorio como «Cargadas a mano».
  - Los casos del robot se ponen al día solos por fecha y primer apellido: si en EvWeb ya no dicen «SIN ENVIAR»,
    quedan enviados, y si las cargaste a mano, quedan cargados.
- Las fotos y los PDF que se mandan por Telegram pasan por sus servidores, que no tienen cifrado de punta a punta.
  La tarjeta sigue sin mostrar el nombre, el DNI ni el afiliado.

**Actualizar la extensión:** `python instalar_extension.py` y tocá ↻ en su tarjeta en `chrome://extensions`.

**Seguridad del puente:**
- Escucha sólo en 127.0.0.1.
- Exige la clave de la extensión.
- Rechaza los pedidos que vienen de páginas web y los `Host` ajenos.
- No manda CORS.

Verificado con `tests/test_puente.py` y contra el robot real.

## Entradas

| Entrada | Cómo |
|---|---|
| **Descargas** | El «Exportar» de NIVO en esta PC. Automático. Con el botón en EvWeb, alcanza con esta |
| **Mail** | Opcional, para exportar desde otra PC. En tu perfil de NIVO, activá «compartir reportes por email» y poné tu Gmail. En el cuadro Exportar, tildá «Enviar por email». Después creá una contraseña de aplicación en https://myaccount.google.com/apppasswords, **copiala** y corré `python configurar.py --mail`: la toma del portapapeles, la prueba con Gmail, la guarda sólo si anda y reinicia el robot. El robot lee sólo los no leídos con un PDF adjunto (Gmail los filtra) y marca como leídos sólo los de NIVO. Sirve para exportar desde cualquier PC |
| **Telegram** | Reenviale el PDF al bot. Respaldo: ese PDF sí queda en los servidores de Telegram |
| **Carpeta de entrada** | `%LOCALAPPDATA%\NivoEvweb\entrada`: cualquier PDF que dejes ahí |

## La tarjeta

- Lleva el **nombre del paciente** (desde el 17/11, a pedido tuyo), edad, obra social, institución, práctica,
  códigos, horario de anestesia (y si pasa de 5 h), cirujano y qué documentos llegaron. **No lleva** el DNI ni el n.º
  de afiliado: marca ✓/✗. El registro del robot, en disco, sigue con iniciales.
- **✅ Lista**: la revisaste. **✏️ Corregir**: elegís el dato y lo escribís; el botón de EvWeb usa la corrección.
  **🗑 Ignorar**: no se factura por acá y no aparece en el botón.
- `/pendientes`, `/resumen`, `/ayuda`.

## Dónde queda cada cosa

| Qué | Dónde |
|---|---|
| Código | `C:\Proyectos\NivoEvweb` |
| Casos, PDF y registro | `%LOCALAPPDATA%\NivoEvweb`: perfil local, fuera de Drive, OneDrive y el vault. Los PDF se borran a los 60 días si el caso ya no está pendiente |
| Token y contraseña | Administrador de credenciales de Windows, servicio `NivoEvweb`. `python configurar.py --borrar` los saca |
| Equivalencias aprendidas | En `estado.json` (`equivalencias`): obra social, sanatorio, matrícula y práctica de NIVO → opción de EvWeb |
| Extensión | Código en `extension\`. La copia que carga Chrome, con `clave.json`, está en `%LOCALAPPDATA%\NivoEvweb\extension`. La clave también está en el Administrador de credenciales (`puente_clave`) |

## Pruebas

```
python -m unittest discover -s tests -v          # PDF sintéticos, bot simulado y el puente de la extensión
python -I tests\verificar_reales.py <carpeta>     # PDF reales: muestra sólo qué campos encontró, sin valores
python robot.py --probar <pdf> [<pdf>…]           # la tarjeta en la consola, sin Telegram y sin guardar nada
```

## Fases

1. **Leer y avisar** (17/11/2026).
2. **El botón en EvWeb** (17/11/2026): rellena en tu sesión y aprende las equivalencias usándolo. Reemplazó al
   robot que iba a entrar solo a EvWeb (más frágil y, como dejaba todo «sin enviar», igual te sentabas a revisar).
3. **Seguimiento de débitos** (17/11/2026): cada débito de la cirugía al cobro, con la refacturación enlazada.
4. Si las equivalencias ya están aprendidas y lo querés: que cargue sin vos. Notas de voz, resumen diario.
