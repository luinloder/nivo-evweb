# Instalar el robot NIVO → EvWeb

Para anestesiólogos de AMA que cargan sus intervenciones en EvWeb y usan NIVO+. El robot lee los PDF que exporta
NIVO, te avisa por Telegram y, con la extensión de Chrome, te rellena «Cargar intervención» en EvWeb. También sigue
tus débitos.

**Tus datos quedan en tu PC:** casos, PDF y débitos. No hay ningún servidor central. Cada uno tiene su propio bot de
Telegram, y en Telegram van las iniciales del paciente, no el nombre (Telegram no cifra los chats con bots). Los
casos se anonimizan a los 90 días.

Si usás una IA que puede correr comandos en tu PC (por ejemplo Claude Code), pedile: *«Instalá y configurá el robot
siguiendo AGENTS.md»*. Te va a guiar por estos mismos pasos. Los secretos (el token del bot) nunca pasan por la IA.

## Lo que necesitás

- Windows 10 u 11. Mac todavía no.
- Google Chrome.
- Tu usuario de EvWeb (ama.evweb.com.ar).
- Telegram en el celular. Telegram Desktop en la PC ayuda para copiar el token.
- Esta carpeta en tu PC: por ejemplo `C:\Users\<vos>\NivoEvweb`, clonada con `git` o descomprimida del zip que te
  pasaron. No la pongas dentro de OneDrive ni de Drive.

## Paso a paso (una sola vez)

1. **Instalar.** En la carpeta, abrí PowerShell (clic derecho → «Abrir en Terminal») y corré:

   ```
   powershell -ExecutionPolicy Bypass -File instalar.ps1
   ```

   - Instala `uv`, que trae Python y las librerías sólo para este programa: no toca otras cosas de tu PC.
   - Corre las pruebas, prepara la extensión y deja el robot arrancando solo al iniciar sesión.
   - Al final te dice qué falta.
2. **Crear tu bot de Telegram.**
   - En Telegram, buscá **@BotFather** y mandale `/newbot`.
   - Elegí un nombre y un usuario, que tiene que terminar en `bot`.
   - Te contesta con un **token**, del estilo `123456789:AAF…`. Copialo: en Telegram Desktop alcanza con un clic.
   - Después corré:

   ```
   uv run python configurar.py
   ```

   Toma el token del portapapeles (no lo pegues en ningún lado), lo prueba y lo guarda en el almacén de
   credenciales de Windows.
3. **Vincular el bot a tu chat.** Corré `uv run python verificar.py`. Te da un código: mandale al bot exactamente
   `/start 123456`, con tu número. El bot contesta «¡Listo! Quedé vinculado».
4. **Cargar la extensión en Chrome.**
   - Abrí `chrome://extensions` y prendé «Modo de desarrollador», arriba a la derecha.
   - Tocá «Cargar descomprimida» y elegí la carpeta que te dice `verificar.py`: `%LOCALAPPDATA%\NivoEvweb\extension`.
5. **Primera vez en EvWeb.**
   - Entrá a EvWeb y abrí una vez «Cargar intervención»: la extensión aprende tu usuario.
   - Desde ahí, en cualquier pantalla de EvWeb ves los botones **NIVO** y **💸 Débitos**.
6. **Verificar.** `uv run python verificar.py` tiene que terminar en «Todo listo».

**Opcional: que NIVO mande los reportes por mail** en vez de bajarlos a Descargas. Corré
`uv run python configurar.py --mail`, con una contraseña de aplicación de Gmail copiada.

## Cómo se usa

- **Exportás los PDF desde NIVO** (preanestésico, protocolo, post) a Descargas. En unos segundos te llega una
  tarjeta por Telegram.
- **En EvWeb, el botón NIVO** te muestra los casos y «Cargar en EvWeb» rellena el formulario.
  - Vos revisás y tocás «Finalizar»: el robot nunca envía nada por su cuenta.
  - Si el caso trae preanestésico, agrega la EV (evaluación anestesiológica).
  - Las prácticas que cargás a mano las aprende para la próxima.
- **El botón 💸 Débitos** te muestra cada débito de la cirugía al cobro.

## Ajustes

Están en `config.json`, dentro de la carpeta de datos (`%LOCALAPPDATA%\NivoEvweb`). Después de cambiar algo,
reiniciá el robot (paso 1 de nuevo, o `Stop-ScheduledTask` / `Start-ScheduledTask "Robot NIVO EvWeb"`).

- `"nombre_en_telegram": true` muestra el nombre del paciente en Telegram, en vez de las iniciales.
- `"carpetas"`: dónde mirar los PDF de NIVO. Por defecto, Descargas.

## Actualizar

En la carpeta: `git pull`, y de nuevo `powershell -ExecutionPolicy Bypass -File instalar.ps1`. Después, en
`chrome://extensions`, tocá ↻ en «NIVO → EvWeb» y recargá EvWeb.

## Desinstalar

1. `powershell -ExecutionPolicy Bypass -File quitar_inicio.ps1` para el robot y saca el arranque automático.
2. `uv run python configurar.py --borrar` saca el token y las claves del almacén de credenciales.
3. Quitá la extensión en `chrome://extensions` y borrá `%LOCALAPPDATA%\NivoEvweb`, que es donde están tus datos.

## Si algo falla

- `uv run python verificar.py` dice qué paso falla y qué hacer.
- Para ver al robot trabajando con su consola: `powershell -ExecutionPolicy Bypass -File iniciar.ps1`. Se corta con
  Ctrl+C.
- El registro está en `%LOCALAPPDATA%\NivoEvweb\robot.log`. Lleva iniciales, no DNI ni nombres.
- Si te escribe alguien por el soporte, mandale la salida de `verificar.py`. **Nunca** el token ni archivos de la
  carpeta de datos.
