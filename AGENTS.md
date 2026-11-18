# Instrucciones para la IA

Este repositorio es el robot NIVO → EvWeb: un programa en Python más una extensión de Chrome, para anestesiólogos
de AMA (Mendoza). Lee los PDF de NIVO+, avisa por Telegram y rellena «Cargar intervención» en EvWeb. Maneja **datos
de pacientes**: todo queda en la PC de la persona.

Lo que te toque hacer depende de lo que te pidieron:
- **Instalar, configurar, actualizar o diagnosticar** → la parte A. Es lo más común.
- **Cambiar el código** → la parte B.

---

## A. Instalar y configurar

Guiás a la persona por `INSTALAR.md`, corriendo vos los comandos y verificando cada paso. Leé `INSTALAR.md` entero
antes de empezar.

### Reglas (no se negocian)

1. **Los secretos no pasan por vos.**
   - No pidas, no leas, no muestres ni pegues el token del bot, la contraseña de aplicación del mail ni la clave del
     puente.
   - El token lo copia la persona y `configurar.py` lo toma del portapapeles. No le pidas que te lo pegue en el chat.
     Si lo pega igual, decile que lo revoque en @BotFather (`/revoke`) y genere otro.
   - No leas el almacén de credenciales.
2. **Los datos de pacientes no se tocan.**
   - No abras, no copies ni resumas nada de la carpeta de datos (`%LOCALAPPDATA%\NivoEvweb` en Windows,
     `~/Library/Application Support/NivoEvweb` en Mac): ni `estado.json`, ni `pdfs/`, ni los PDF de Descargas.
   - Para diagnosticar alcanza con `verificar.py --json` y, si hace falta, las últimas 30 líneas de `robot.log`, que
     lleva iniciales y no DNI.
   - No mandes nada a internet.
3. **En EvWeb no hacés nada.** La carga la hace la extensión con la persona mirando. Nunca toques «Finalizar carga de
   intervención» ni «Aplicar cambios», ni nada que envíe a la asociación.
4. **No cambies código ni pruebas** en la parte A. Si una prueba falla o un script tira error, mostrale el error
   textual a la persona y frená.
5. **Pedí permiso antes de descargar.** El instalador baja `uv` de astral.sh si no está, y las librerías: avisale a
   la persona antes de correrlo por primera vez.
6. **Lo único que podés editar es `config.json`** de la carpeta de datos, y sólo las claves `carpetas` y
   `nombre_en_telegram`, cuando la persona te lo pida.

### Procedimiento

1. **Chequear lo básico:**
   - es Windows 10 u 11, o macOS 12 o más nuevo. En Mac avisale a la persona que es de las primeras instalaciones;
   - Chrome está instalado;
   - estás en la carpeta del repositorio (existe `instalar.ps1` o `instalar.command`);
   - la carpeta no está dentro de OneDrive, Drive ni iCloud.
2. **Correr el instalador.** En Windows, `powershell -ExecutionPolicy Bypass -File instalar.ps1`; en Mac,
   `bash instalar.command`. La primera vez tarda de 1 a 3 minutos.
3. **Repetir hasta que no falte nada.** Correr `uv run python verificar.py --json` y mirar el primer paso con
   `"ok": false` y `"obligatorio": true`. Según su `clave`:

   | `clave` | Qué hacer |
   |---|---|
   | `entorno` | Volver a correr `instalar.ps1`. Si `uv sync` falla, mostrar el error |
   | `datos` | Revisar permisos de la carpeta que dice `detalle` |
   | `carpetas` | Preguntar dónde guarda NIVO los PDF y corregir `carpetas` en `config.json` |
   | `bot` | Guiar el alta en @BotFather (`/newbot`, nombre, usuario terminado en `bot`). Cuando la persona diga que copió el token, correr `uv run python configurar.py` y dejar que conteste ella las preguntas (s/n) |
   | `robot` | `uv run python -m nivoevweb.arranque reiniciar`, esperar 10 s y verificar. Si sigue, parar el arranque (`… arranque quitar`) y correr `iniciar.ps1` / `iniciar.command` en una consola visible para ver el error (cortar con Ctrl+C) y volver a instalar el arranque (`… arranque instalar`) |
   | `vinculo` | Decirle a la persona exactamente el mensaje de `hacer` (`/start NNNNNN`) para que se lo mande a su bot en Telegram |
   | `extension` | Guiar: `chrome://extensions` → «Modo de desarrollador» → «Cargar descomprimida» → la carpeta que dice `hacer` |

   El paso `arranque` no es obligatorio. Si falta, correr `uv run python -m nivoevweb.arranque instalar`.
4. **Primera vez en EvWeb.** Cuando `verificar.py` termine en «Todo listo», pedirle a la persona que entre a EvWeb y
   abra una vez «Cargar intervención». Explicarle los botones NIVO y 💸 Débitos y cómo se usa (INSTALAR.md, «Cómo
   se usa»).
5. **Listo** cuando `uv run python verificar.py` sale con código 0.

**Actualizar:** `git pull`, `instalar.ps1` de nuevo, y en Chrome ↻ en la extensión y recargar EvWeb.
**Desinstalar:** INSTALAR.md, «Desinstalar».

---

## B. Cambiar el código

- Leé `LEEME.md` (cómo funciona todo) y `SEGURIDAD.md`.
- Las reglas 1 a 3 de la parte A valen igual.
- Pruebas: `uv run python -m unittest discover -s tests`. Tienen que pasar todas antes de un commit. Las pruebas
  usan datos inventados; no agregues datos reales de pacientes ni de colegas.
- Después de tocar la extensión: `uv run python instalar_extension.py` y ↻ en Chrome. Si tocaste el robot:
  `uv run python -m nivoevweb.arranque reiniciar`.
- Cada push corre las pruebas en Mac y en Windows, y la instalación completa en una Mac limpia
  (`.github/workflows/pruebas.yml`).
- EvWeb sólo se explora leyendo. Nunca se prueba enviando ni guardando una intervención real.
