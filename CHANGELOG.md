# Changelog

Todas las novedades relevantes del proyecto. El formato sigue
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado es
[SemVer](https://semver.org/lang/es/).

## [2.0.0] — 2026-08-22

Reescritura completa: arquitectura, interfaz y fiabilidad.

### Añadido

- **Configuración persistente** (`app/config.py`): todos los parámetros viven
  en un JSON en `%APPDATA%/ai-screen-quiz-helper/config.json`, editable desde
  la pestaña *Ajustes* y sobreescribible con `AISQH_CONFIG`.
- **Interfaz nueva**: cabecera con estado, pestañas *Sesión / Ajustes /
  Diagnóstico*, tarjeta de respuesta con barra de confianza, contadores de
  sesión, historial en tabla, registro con filtro por nivel, tema claro/oscuro
  e icono en la bandeja del sistema.
- **Resaltado de la opción correcta**: además del badge, se dibuja un
  rectángulo sobre la opción localizada por el OCR.
- **Structured outputs de Ollama**: se envía el esquema JSON exacto en
  `format`, con degradación automática a `format: "json"` en servidores
  antiguos.
- **El tipo de pregunta lo decide el código, no el modelo.** Detectar si hay
  opciones `A) B) C)` en pantalla es determinista; los modelos pequeños, en
  cambio, contestan "TEST" a casi todo. Hay dos modos con esquemas distintos:
  en modo test el modelo solo puede devolver una letra; en modo abierto, solo
  puede responder o declarar que no hay pregunta.
- **Filtro previo de enunciado**: si en pantalla no hay ni opciones ni señal de
  pregunta (un `?` o un verbo tipo "Explica…"), no se consulta a la IA. Menos
  latencia y se acabaron las respuestas inventadas sobre una bandeja de correo.
- **Carpeta de idiomas propia para Tesseract** (`ocr.tessdata_dir`): permite
  añadir idiomas sin permisos de administrador sobre `C:\Program Files`.
- **Selección de monitor y región de captura**.
- **Preprocesado de OCR** configurable (escala de grises, reescalado, `psm`,
  confianza mínima por palabra) y detección/selección de la ruta de Tesseract.
- **Caché en disco del índice de apuntes**, con recarga solo si cambian los
  ficheros, y carpeta dedicada `theory/` (con subcarpetas).
- **Panel de diagnóstico**: prueba de Ollama, prueba de OCR con vista previa
  del texto, reindexado de apuntes y resumen del entorno.
- **Estadísticas de sesión**: ciclos, pasadas de OCR, consultas a la IA,
  respuestas y latencia media.
- **Suite de tests** (97 casos con pytest) y **CI en GitHub Actions** con ruff.
- `pyproject.toml`, `requirements-dev.txt`, `.editorconfig`, `run.ps1`.
- Argumentos de línea de comandos: `--config`, `--reset-config`, `--log-level`.

### Cambiado

- **Tipos de dominio explícitos** (`AnalysisResult`, `QuestionKind`,
  `HistoryEntry`, `OcrWord`) en lugar de diccionarios sin contrato.
- El cliente de IA usa `/api/chat` con mensaje de sistema, `keep_alive` y
  límite de tokens, en vez de `/api/generate` con todo en el prompt.
- La interfaz se ha dividido en `app/ui/` (ventana, tema y widgets).
- El overlay admite posición, tamaño, duración y opacidad configurables, y
  puede mostrar también las respuestas abiertas.
- Los atajos globales se parsean desde la configuración (`Ctrl+F12` por
  defecto) y admiten cualquier combinación válida.
- Los logs viven en la carpeta de datos del usuario y se vuelcan también en la
  interfaz.

### Corregido

- El OCR ejecutaba una **pasada de prueba de idioma en cada fotograma**; ahora
  el idioma se resuelve una sola vez y se cachea.
- Con el reescalado activo, las coordenadas de las palabras se devuelven en el
  espacio de la imagen original (antes se habrían desplazado).
- `extract_json` ya no se confunde con llaves `{}` dentro de cadenas.
- El documento multi-pregunta ya no mezcla el enunciado siguiente dentro del
  área de respuesta de la anterior.
- Las notificaciones se deduplican por respuesta y no por el texto de origen,
  que cambiaba con el ruido del OCR.
- El modelo por defecto era `gemma4:latest`, que no existe; ahora es
  `gemma3:4b` y la lista se puede rellenar desde el servidor.
- Cierre ordenado: se detiene el worker, se guardan geometría y ajustes, y se
  liberan los atajos globales.

## [1.0.0] — 2025

- Versión inicial: captura con `mss`, OCR con `pytesseract`, análisis con
  Ollama, badge de respuesta, notificaciones, búsqueda web opcional y RAG BM25
  sobre PDFs.
