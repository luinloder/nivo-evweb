# Seguridad del robot NIVO → EvWeb

Revisión del 17/11/2026. Hay **63 pruebas**; las de esta revisión están en `tests/test_seguridad.py`.

## Qué se protege y de quién

El sistema maneja **datos de salud de pacientes**: nombre, DNI, afiliado, prácticas y los PDF de NIVO, del
protocolo quirúrgico y del SISAO. En la Ley 25.326 son datos sensibles.

Cada profesional los guarda en su propia PC. No hay ningún servidor central.

| Pieza | Dónde corre | Qué ve |
|---|---|---|
| Robot (Python) | La PC del profesional, con su usuario y sin permisos de administrador | Los PDF de NIVO, los documentos, los casos y las equivalencias |
| Puente (HTTP) | Dentro del robot, **sólo en 127.0.0.1** | Lo mismo, para la extensión |
| Extensión de Chrome | El Chrome del profesional, sólo en `ama.evweb.com.ar` y en `127.0.0.1` | Lo que ya muestra EvWeb y los casos del robot |
| Bot de Telegram | Servidores de Telegram | Las tarjetas (con el nombre) y los PDF y fotos que se le mandan |

## Lo que está bien hecho

- **El puente no se puede usar desde una página web:**
  - escucha sólo en 127.0.0.1;
  - exige una clave en `X-Clave`, que se compara en tiempo constante;
  - rechaza los `Origin` que no son de una extensión y los `Host` ajenos, lo que frena el «DNS rebinding»;
  - no manda CORS, y el `OPTIONS` devuelve 403;
  - limita el tamaño de cada pedido.
- **Los secretos** (el token del bot, la contraseña del mail y la clave del puente) están en el almacén del sistema:
  el Administrador de credenciales en Windows y el Llavero en Mac. No hay archivos de configuración con secretos.
  El token nunca aparece en el registro ni en los errores.
- **El bot sólo atiende al chat vinculado.** Los botones llevan identificadores opacos, nunca el DNI.
- **La extensión** sólo pide `storage` y acceso a `127.0.0.1`. No guarda la contraseña de EvWeb y usa la sesión
  abierta. **Nunca toca «Finalizar»** ni el envío a la asociación. Los datos se muestran como texto, sin
  `innerHTML`.
- **Archivos:**
  - los PDF se guardan con el nombre de su huella (sha256), así que no hay rutas armadas con datos de afuera;
  - los temporales del OCR se borran;
  - el `estado.json` se escribe de forma atómica.

## Lo que se corrigió en esta revisión

| # | Gravedad | Problema | Arreglo |
|---|---|---|---|
| 1 | **Alta** | El mail (IMAP) usaba TLS **sin verificar el certificado**, que es lo que hace `imaplib` por defecto. En una red hostil, alguien podía hacerse pasar por Gmail y robar la contraseña de aplicación | Se pasa `ssl.create_default_context()` en el robot y en el configurador |
| 2 | Media | El robot abría **cualquier PDF que apareciera en Descargas**. Un PDF bajado de internet pasaba por el lector sin que nadie lo pidiera (superficie de ataque), y dos documentos que no eran de NIVO se tomaron como si lo fueran | En Descargas sólo se abren los PDF con nombre de exportación de NIVO (la hora de 12 cifras). Los documentos sin datos se descartan, y los falsos positivos se limpiaron |
| 3 | Media | **Retención:** los datos personales de los casos quedaban para siempre en `estado.json`, y **el identificador del caso lleva el DNI** | A los 90 días (`dias_de_datos`), un caso enviado o ignorado se queda sólo con la fecha, la obra social y la institución, y cambia de identificador. Los PDF ya se borraban a los 60 días |
| 4 | Baja | **Vinculación del bot:** antes de vincularlo, alguien que adivinara el nombre del bot podía probar códigos de `/start` sin límite | A los 5 intentos fallidos se cambia el código. No se vincula desde grupos |
| 5 | Baja | Los nombres que vienen del PDF iban sin escapar en mensajes con HTML. Un «&» o un «<» rompía el mensaje | Se escapan |

## Lo que queda (riesgos residuales) y qué hacer

| Riesgo | Por qué | Qué hacer |
|---|---|---|
| **Disco sin cifrar** | En `UNGOLIATH`, C: no está cifrado (Windows 11 Home no trae BitLocker). Si se pierde o roban la PC, los datos y los PDF se leen | Prender **Cifrado de dispositivo** (Configuración → Privacidad y seguridad), si el equipo lo admite. Si no, que el robot cifre sus datos con una clave guardada en el almacén del sistema (previsto para el paquete). En Mac, **FileVault** |
| **Telegram no cifra de punta a punta los chats con bots** | Por decisión de Arturo, la tarjeta lleva el nombre, y los PDF y las fotos que se mandan quedan en los servidores de Telegram | Verificación en dos pasos y código de bloqueo en Telegram, y el celular con bloqueo. En el paquete, **el nombre va a venir apagado** y cada uno decide si lo prende |
| **El token del bot es la llave de los mensajes** | Quien tenga el token puede leer lo que llega al bot y bajar los archivos | No compartirlo nunca. Si se filtra, `/revoke` en @BotFather y `configurar.py` de nuevo (ya pasó una vez y se hizo así) |
| **Dependencias desactualizadas** | PyMuPDF 1.27 (hay 2.1), `certifi`, `requests` y `urllib3`. PyMuPDF abre PDF y fotos | Actualizar y fijar versiones en el paquete. PyMuPDF 2.x hay que probarlo antes, porque es una versión mayor |
| **Mail de cualquier remitente** (si se configura) | El robot abre los PDF de cualquier mail no leído | Filtrar por el remitente de NIVO cuando se conozca |
| **Mensajes dentro de la página de EvWeb** | La extensión se comunica con su parte que corre en la página por `postMessage`. Un script de la misma página podría falsear respuestas | Sólo afecta si EvWeb mismo está comprometido. Riesgo aceptado |
| **Malware en la PC** | Cualquier programa que corra con el usuario lee lo que lee el robot (secretos incluidos). Es inherente a todo programa local | Antivirus y sistema al día, y no usar una cuenta de administrador para el día a día |

## Para cada instalación (lista corta)

1. Disco cifrado: Cifrado de dispositivo o BitLocker en Windows, FileVault en Mac.
2. Telegram con verificación en dos pasos y código de bloqueo.
3. Un bot propio por profesional, creado en @BotFather, que nunca se agrega a grupos.
4. El token se carga con el configurador, que lo toma del portapapeles. Nunca pegarlo en la terminal.
5. Chrome y el sistema operativo al día.
