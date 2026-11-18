// OCR de macOS (el Vision de Apple), sin instalar nada. Lo llama documentos.py.
// Uso: osascript -l JavaScript ocr_mac.js <imagen>
// Salida: una línea de texto por renglón reconocido.
ObjC.import('Foundation');
ObjC.import('Vision');

function leer(url, idiomas) {
  const pedido = $.VNRecognizeTextRequest.alloc.init;
  pedido.recognitionLevel = 0; // VNRequestTextRecognitionLevelAccurate
  pedido.usesLanguageCorrection = true;
  if (idiomas) pedido.recognitionLanguages = $(idiomas);
  const manejador = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
  if (!manejador.performRequestsError($([pedido]), null)) return null;
  const res = pedido.results;
  const lineas = [];
  for (let i = 0; i < res.count; i++) {
    const candidatos = res.objectAtIndex(i).topCandidates(1);
    if (candidatos.count) lineas.push(candidatos.objectAtIndex(0).string.js);
  }
  return lineas;
}

function run(argv) {
  if (!argv.length) throw new Error('Falta la ruta de la imagen');
  const url = $.NSURL.fileURLWithPath(argv[0]);
  // en español si el sistema lo tiene; si no, con los idiomas por defecto
  let lineas = leer(url, ['es-ES', 'en-US']);
  if (lineas === null) lineas = leer(url, null);
  if (lineas === null) throw new Error('Vision no pudo leer la imagen');
  return lineas.join('\n');
}
