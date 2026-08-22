<h1 align="center">AI Screen Quiz Helper</h1>

<p align="center">
  <em>Demo técnica de IA 100 % local para Windows: captura de pantalla + OCR + LLM local.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/GUI-PyQt6-41CD52?logo=qt&logoColor=white" alt="PyQt6">
  <img src="https://img.shields.io/badge/LLM-Ollama-000000?logo=ollama&logoColor=white" alt="Ollama">
  <img src="https://img.shields.io/badge/OCR-Tesseract-4285F4" alt="Tesseract">
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT">
</p>

<p align="center"><img src="docs/assets/preview.svg" width="640" alt="AI Screen Quiz Helper — vista previa de la interfaz"/></p>

La aplicación captura la pantalla cada *X* segundos, lee el texto con **OCR
local (Tesseract)** y se lo pasa a una **IA local (Ollama)** para clasificar lo
que ve:

| Tipo | Qué hace |
| --- | --- |
| **TEST** | Muestra la letra correcta en un badge flotante y, si localiza la opción en pantalla, la **rodea con un recuadro**. |
| **ABIERTA** | Copia la respuesta al portapapeles y lanza una notificación de Windows. |
| **NADA** | Oculta el overlay y espera al siguiente ciclo. |

Todo se ejecuta en local: la única conexión de red obligatoria es la llamada a
Ollama en `localhost`. Sin APIs de pago ni servicios externos (la búsqueda web
es opcional y se desactiva con una casilla).

---

## ⚠️ Aviso de uso

Esta aplicación es una **demo educativa** pensada para **cuestionarios propios
o controlados** — aprender sobre OCR, overlays, RAG y modelos de lenguaje
locales. **No está pensada para pruebas evaluables reales** ni para ningún uso
que infrinja normas académicas o de examen. Úsala de forma responsable.

---

## Novedades de la v2

- Configuración persistente y editable desde la interfaz (nada de constantes
  escondidas en el código).
- Interfaz rediseñada: pestañas *Sesión / Ajustes / Diagnóstico*, tema claro y
  oscuro, historial en tabla, contadores de sesión y bandeja del sistema.
- Respuestas garantizadas en JSON gracias a los *structured outputs* de Ollama.
- Selector de monitor, región de captura y preprocesado de OCR configurable.
- Salto del OCR cuando la pantalla no cambia: menos CPU y menos latencia.
- El tipo de pregunta lo decide el código, no el modelo: se acabaron los falsos
  "TEST" (de 0/6 a 8/8 aciertos con `gemma3:4b`).
- 97 tests con pytest y CI en GitHub Actions.

El detalle completo está en el [CHANGELOG](CHANGELOG.md).

---

## Cómo funciona

```
┌──────────┐   ┌────────────┐   ┌───────────────┐   ┌──────────┐   ┌───────────┐
│ Captura  │──▶│ ¿Cambió la │──▶│ OCR Tesseract │──▶│ Contexto │──▶│  Ollama   │
│  (mss)   │   │  pantalla? │   │ texto + cajas │   │ apuntes  │   │ JSON con  │
└──────────┘   └────────────┘   └───────────────┘   │ + web    │   │  esquema  │
                     │ no                            └──────────┘   └─────┬─────┘
                     └──────────── siguiente ciclo ────────────────        │
                                                                           ▼
                                          ┌────────────────────────────────────┐
                                          │ badge + recuadro · notificación ·  │
                                          │ portapapeles · historial · logs    │
                                          └────────────────────────────────────┘
```

Cada paso está en su módulo y el bucle vive en un `QThread`, así que la
interfaz nunca se congela.

### Decisiones de diseño

- **El tipo de pregunta lo decide el código, no el modelo.** Detectar si hay
  opciones `A) B) C)` en pantalla es un problema de patrones que Python
  resuelve siempre bien; `gemma3:4b`, en cambio, contestaba "TEST" al 100 % de
  las pantallas de prueba. Ahora hay dos modos con esquemas JSON distintos: en
  modo test el modelo *solo puede* devolver una letra, y en modo abierto *solo
  puede* responder o decir que no hay pregunta. La clasificación errónea deja
  de ser posible por construcción (de 0/6 a 8/8 en el banco de pruebas).
- **Filtro previo**: si no hay opciones ni señal de enunciado (un `?` o un
  verbo tipo "Explica…"), ni se consulta al modelo. Ahorra latencia y evita que
  la IA se invente una pregunta al ver una bandeja de correo.
- **Esquema JSON en `format`**: en vez de rogarle al modelo que devuelva JSON,
  se le pasa el esquema y Ollama restringe la generación. Si el servidor es
  antiguo, se degrada solo a `format: "json"` y, en el peor caso, se parsea el
  texto (aguantando vallas markdown y llaves dentro de cadenas).
- **La primera pregunta sin responder la elige el código, no la IA**: los
  modelos pequeños se saltan el orden de arriba a abajo, así que se detecta en
  Python y se le indica explícitamente cuál responder.
- **Comparación de fotogramas antes del OCR**: una miniatura 32×32 en escala de
  grises basta para saber si la pantalla ha cambiado. Es órdenes de magnitud
  más barato que una pasada de Tesseract.
- **BM25 en lugar de embeddings** para los apuntes: cero descargas, cero GPU y
  resultados de sobra para buscar el pasaje de un temario.
- **Cadencia por tipo**: los tests se refrescan en ~2 s; tras una pregunta
  abierta se esperan ~15 s para darte tiempo a escribir.

---

## Requisitos

- **Windows 10/11**
- **Python 3.11+**
- **Tesseract OCR** (instalación nativa de Windows)
- **Ollama** con al menos un modelo descargado

---

## Instalación

### 1) Python 3.11+

Descárgalo de <https://www.python.org/downloads/windows/> marcando
**"Add Python to PATH"**, o con winget:

```powershell
winget install Python.Python.3.12
```

### 2) Tesseract OCR

Instalador recomendado (build de UB-Mannheim):
<https://github.com/UB-Mannheim/tesseract/wiki>

```powershell
winget install UB-Mannheim.TesseractOCR
```

Durante la instalación, **añade el idioma español** para mejorar el OCR. La app
busca `tesseract.exe` en las rutas habituales; si lo instalaste en otro sitio,
indícalo en **Ajustes → Ruta de tesseract.exe** o define `TESSERACT_CMD`.

Si ya lo instalaste sin el español (o no tienes permisos de administrador para
tocar `C:\Program Files`), puedes montarte una carpeta de idiomas propia:

```powershell
$dir = "$env:APPDATA\ai-screen-quiz-helper\tessdata"
New-Item -ItemType Directory -Force -Path $dir
Copy-Item "C:\Program Files\Tesseract-OCR\tessdata\*.traineddata" $dir
Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_fast/raw/main/spa.traineddata" -OutFile "$dir\spa.traineddata"
```

y apuntarla en **Ajustes → Carpeta de idiomas**. Ojo: al usar una carpeta
propia, Tesseract deja de mirar la suya, así que debe contener todos los
idiomas que uses (por eso se copian los que ya había).

### 3) Ollama

Descárgalo de <https://ollama.com/download> y baja un modelo:

```powershell
ollama pull gemma3:4b
```

Modelos ligeros que funcionan bien: `gemma3:4b`, `llama3.2:3b`, `qwen2.5:7b`.
Cuanto más grande, mejor respuesta y más latencia.

### 4) Dependencias de Python

```powershell
.\run.ps1 -Setup
```

o a mano:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## Ejecución

```powershell
.\run.ps1
```

`run.ps1` localiza Tesseract, arranca el servidor de Ollama si hace falta y
abre la aplicación. Alternativas:

```powershell
.\run.ps1 -Console      # con consola visible, para depurar
python main.py          # directo, con el venv activado
python main.py --log-level DEBUG
python main.py --reset-config
```

En la ventana:

1. Ve a **Diagnóstico** y pulsa *Probar Ollama* y *Probar OCR*.
2. Ajusta modelo, intervalo y monitor en **Ajustes** (se guardan solos).
3. Pulsa **Iniciar**.

---

## Funciones

- **Badge de respuesta** en la esquina que elijas, con la letra del test.
- **Recuadro sobre la opción correcta** cuando el OCR consigue localizarla.
- **Apuntes de la asignatura (RAG local)**: deja PDF/TXT/MD en `theory/` y la
  app los indexa con BM25 para que la IA responda con tu material. El índice se
  cachea y solo se reconstruye si cambian los ficheros.
- **Búsqueda web opcional** (DuckDuckGo con respaldo de Wikipedia) en preguntas
  abiertas; los tests no la usan para mantenerse instantáneos.
- **Portapapeles e historial**: las respuestas abiertas se copian solas y las
  preguntas ya resueltas no se vuelven a consultar a la IA.
- **Cierre de emergencia**: `Ctrl+F12` (atajo *global*, funciona sin foco)
  cierra la app al instante y oculta el overlay.
- **Bandeja del sistema**: minimiza sin ocupar barra de tareas.
- **Logs** rotativos en `%APPDATA%\ai-screen-quiz-helper\logs\app.log`, también
  visibles en la pestaña *Sesión*.

---

## Configuración

Los ajustes se guardan en `%APPDATA%\ai-screen-quiz-helper\config.json`
(cámbialo con `--config` o con la variable `AISQH_CONFIG`).

| Sección | Ajustes destacados |
| --- | --- |
| `ollama` | `model`, `base_url`, `temperature`, `request_timeout`, `keep_alive`, `use_json_schema` |
| `ocr` | `languages`, `psm`, `min_word_confidence`, `grayscale`, `upscale`, `tesseract_cmd`, `tessdata_dir` |
| `capture` | `monitor_index`, `region` |
| `analysis` | `interval_seconds`, `test_interval_seconds`, `open_interval_seconds`, `min_confidence`, `use_web_search`, `use_theory`, `skip_unchanged_frames` |
| `overlay` | `position`, `size`, `duration_ms`, `opacity`, `show_open_answers` |
| `ui` | `theme`, `notifications`, `copy_open_answers`, `minimize_to_tray` |

---

## Estructura del proyecto

```
ai-screen-quiz-helper/
├─ main.py                  # Punto de entrada y argumentos de CLI
├─ run.ps1 / run.bat        # Lanzadores para Windows
├─ pyproject.toml           # Metadatos, ruff y pytest
├─ theory/                  # Tus apuntes (ignorados por git)
├─ app/
│  ├─ config.py             # Configuración persistente (dataclasses -> JSON)
│  ├─ models.py             # Tipos de dominio (AnalysisResult, OcrWord, ...)
│  ├─ screen_capture.py     # Captura con mss, monitores y firma de fotograma
│  ├─ ocr_engine.py         # OCR con pytesseract (texto + coordenadas)
│  ├─ ollama_client.py      # Cliente /api/chat con esquema JSON
│  ├─ theory.py             # Índice BM25 de apuntes, con caché en disco
│  ├─ web_search.py         # DuckDuckGo + Wikipedia, con caché LRU
│  ├─ worker.py             # Bucle en segundo plano (QThread)
│  ├─ overlay.py            # Badge y recuadro click-through
│  ├─ notifier.py           # Notificaciones de Windows
│  ├─ hotkey.py             # Atajos globales (RegisterHotKey)
│  ├─ utils.py              # Logging, limpieza, parseo JSON, heurísticas
│  └─ ui/
│     ├─ main_window.py     # Ventana principal
│     ├─ theme.py           # Paletas y hoja de estilos
│     └─ widgets.py         # Card, StatusPill, StatTile...
└─ tests/                   # 97 tests (pytest)
```

---

## Desarrollo

```powershell
pip install -r requirements-dev.txt
ruff check .
pytest
```

Los tests no necesitan Tesseract, Ollama ni pantalla: la capa de dominio está
aislada y el worker se prueba con dobles. En CI se ejecutan sobre Windows con
`QT_QPA_PLATFORM=offscreen`.

---

## Problemas comunes

| Problema | Causa probable | Solución |
| --- | --- | --- |
| "No se pudo conectar con Ollama" | El servidor no está arrancado | Abre Ollama o ejecuta `ollama serve`. |
| "El modelo no está descargado" | Falta el modelo | `ollama pull gemma3:4b`, o pulsa *Actualizar lista* en Ajustes. |
| "No se encontró Tesseract OCR" | No instalado o fuera del PATH | Instálalo e indica la ruta en Ajustes. |
| OCR con poco o mal texto | Texto pequeño o idioma no instalado | Sube *Reescalado antes del OCR* a 1.5–2.0 e instala el idioma. |
| La IA tarda mucho | Modelo grande o equipo lento | Usa un modelo más ligero o sube el intervalo. |
| No aparece la letra | Confianza por debajo del umbral | Baja *Confianza mínima para actuar* o revisa el registro. |
| El recuadro cae desplazado | Varios monitores con escalados distintos | Captura solo el monitor donde está el cuestionario. |

---

## Limitaciones conocidas

- El recuadro de la opción depende de que el OCR reconozca el marcador
  (`A`, `A)`, `A.`…). Si no lo encuentra, se muestra solo el badge.
- Con monitores de DPI mixto la conversión de coordenadas puede desviarse unos
  píxeles.
- La calidad de la respuesta depende del modelo y de la calidad del OCR.

## Ideas para el futuro

- Selector de región dibujando sobre la pantalla.
- Empaquetado como `.exe` con PyInstaller.
- Historial persistente entre sesiones y exportación a CSV.
- Soporte de coordenadas nativas de Windows para DPI mixto.

---

## Licencia

MIT. Consulta [LICENSE](LICENSE).
