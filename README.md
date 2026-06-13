# AI Screen Quiz Helper

Demo técnica de **IA local** para Windows. La aplicación captura la pantalla
cada *X* segundos, lee el texto con **OCR local (Tesseract)** y lo envía a una
**IA local (Ollama)** para clasificar lo que ve en:

- **TEST** → detecta la letra correcta (A/B/C/D) y la muestra en un **badge
  fijo arriba a la derecha** de la pantalla (sin depender de acertar la
  posición de la opción).
- **ABIERTA** → muestra una **notificación de Windows** con una respuesta
  sugerida.
- **NADA** → oculta el overlay y espera al siguiente ciclo.

Todo se ejecuta **en local**: la única conexión de red es la llamada a Ollama
en `localhost`. No se usan APIs de pago ni servicios externos.

## Vista previa

<p align="center"><img src="docs/assets/preview.svg" width="640" alt="AI Screen Quiz Helper — vista previa de la interfaz"/></p>

> Vista ilustrativa: la app lee el cuestionario en pantalla con OCR, lo clasifica
> con un LLM local y muestra la letra correcta en un *badge* flotante (o una
> notificación de Windows para preguntas abiertas).

---

## ⚠️ Aviso de uso

Esta aplicación es una **demo educativa** pensada para **cuestionarios propios
o controlados** (por ejemplo, para aprender sobre OCR, overlays y modelos de
lenguaje locales). **No está pensada para pruebas evaluables reales** ni para
ningún uso que infrinja normas académicas o de examen. Úsala de forma
responsable.

---

## ¿Qué hace, paso a paso?

Al pulsar **Start**, un worker en segundo plano repite cada *X* segundos:

1. Captura la pantalla (`mss`).
2. Ejecuta OCR (`pytesseract`) y extrae texto **y coordenadas** de cada palabra.
3. Limpia el texto. Si no hay texto suficiente → `NADA`.
4. Envía el texto a Ollama (`/api/generate`) con un prompt que obliga a
   responder en JSON.
5. Procesa el JSON y actualiza la GUI, el overlay y/o las notificaciones.

La interfaz **no se congela** porque el procesamiento ocurre en un hilo aparte.

---

## Funciones avanzadas

- **Búsqueda web (opcional)**: en preguntas abiertas busca en internet
  (DuckDuckGo, con respaldo de Wikipedia) y pasa fragmentos a la IA como
  contexto. Se activa con la casilla *"Usar búsqueda web"*. Los TEST no la usan
  para mantenerse instantáneos.
- **Teoría de la asignatura (RAG local)**: coloca PDFs/textos en la raíz del
  proyecto y la app los indexa (BM25) para responder con vuestro material. Se
  activa con la casilla *"Usar teoría de la asignatura"*. No requiere descargas
  ni modelo de embeddings.
- **Portapapeles**: la respuesta de una pregunta abierta se copia
  automáticamente al portapapeles.
- **Historial sin repetir**: las preguntas ya respondidas se listan en su panel
  y no se vuelven a consultar a la IA (evita notificaciones duplicadas).
- **Cadencia por tipo**: los TEST se refrescan casi al instante; las preguntas
  abiertas esperan más (~15 s) para darte tiempo a escribir.
- **Cierre de emergencia**: **Ctrl+F12** (atajo *global*: funciona aunque la app
  no tenga el foco) cierra la aplicación al instante y oculta el overlay.
- **Logs**: cada sesión se guarda en `logs/app.log` (UTF-8, rotativo).

---

## Requisitos

- **Windows 10/11**
- **Python 3.11+**
- **Tesseract OCR** (instalación nativa de Windows)
- **Ollama** con un modelo descargado (por defecto `gemma4:latest`)

---

## Instalación

### 1) Python 3.11+

Descarga desde <https://www.python.org/downloads/windows/> e instala marcando
**"Add Python to PATH"**. Comprueba:

```powershell
python --version
```

### 2) Tesseract OCR (Windows)

Instalador recomendado (build de UB-Mannheim):
<https://github.com/UB-Mannheim/tesseract/wiki>

- Instala en la ruta por defecto:
  `C:\Program Files\Tesseract-OCR\tesseract.exe`
- (Opcional) Durante la instalación, añade los **idiomas** que necesites
  (p. ej. *Spanish*) para mejorar el OCR en español.

La app intenta localizar Tesseract automáticamente en las rutas habituales. Si
lo instalaste en otra carpeta, define una variable de entorno:

```powershell
$env:TESSERACT_CMD = "D:\ruta\a\tesseract.exe"
```

> Si no instalas el idioma español, la app hace *fallback* automático a inglés.

### 3) Ollama

Descarga e instala desde <https://ollama.com/download>. Luego descarga el
modelo por defecto:

```powershell
ollama pull gemma4:latest
```

Asegúrate de que Ollama está en marcha (su icono en la bandeja del sistema o el
servidor en `http://localhost:11434`). Puedes cambiar el modelo desde la propia
interfaz de la app.

### 4) Dependencias de Python

(Recomendado) crea un entorno virtual e instala los requisitos:

```powershell
cd ai-screen-quiz-helper
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## Ejecución

```powershell
python main.py
```

En la ventana:

1. Ajusta el **modelo** y el **intervalo** (por defecto 5 s) si quieres.
2. Pulsa **Probar Ollama** y **Probar OCR** para validar el entorno.
3. Pulsa **Start** para comenzar y **Stop** para detener.

---

## Estructura del proyecto

```
ai-screen-quiz-helper/
├─ main.py                 # Punto de entrada
├─ requirements.txt
├─ README.md
└─ app/
   ├─ __init__.py
   ├─ main_window.py       # GUI principal (PyQt6)
   ├─ worker.py            # Bucle en segundo plano (QThread)
   ├─ screen_capture.py    # Captura con mss
   ├─ ocr_engine.py        # OCR con pytesseract (texto + coordenadas)
   ├─ ollama_client.py     # Cliente HTTP de Ollama
   ├─ overlay.py           # Badge de respuesta (esquina sup. derecha), click-through
   ├─ notifier.py          # Notificaciones Windows (winotify) + anti-spam
   ├─ web_search.py        # Búsqueda web (DuckDuckGo + Wikipedia)
   ├─ theory.py            # Índice RAG (BM25) de los PDFs de teoría
   └─ utils.py             # Logging, limpieza, parseo JSON, localización opción
```

---

## Problemas comunes

| Problema | Causa probable | Solución |
| --- | --- | --- |
| "No se pudo conectar con Ollama" | Ollama no está abierto | Abre Ollama / inicia el servicio en `localhost:11434`. |
| "El modelo no está descargado" | Falta el modelo | `ollama pull gemma4:latest` (o el que uses). |
| "No se encontró Tesseract OCR" | Tesseract no instalado o fuera del PATH | Instálalo y/o define `TESSERACT_CMD`. |
| OCR devuelve poco/mal texto | Texto pequeño o idioma no instalado | Aumenta el tamaño en pantalla; instala el idioma en Tesseract. |
| La IA tarda mucho (timeout) | Modelo grande / equipo lento | Usa un modelo más ligero o sube el intervalo. |
| No aparece la letra de respuesta | Confianza de la IA baja, o no es un test claro | Revisa `logs/app.log`; en tests claros debería mostrarse arriba a la derecha. |
| "JSON inválido devuelto por la IA" | El modelo no respetó el formato | La app lo gestiona y reintenta en el siguiente ciclo; prueba otro modelo. |

---

## Limitaciones conocidas

- **Badge de respuesta**: se muestra en la esquina superior derecha del monitor
  **primario**; ya no depende de acertar la posición de la opción, así que evita
  los problemas de DPI/posicionamiento del enfoque anterior.
- **Multimonitor**: por defecto se captura el monitor primario.
- La detección de coordenadas de la opción depende de que el OCR reconozca el
  marcador (`A`, `A)`, `A.`…). Si no lo reconoce, se usa una posición
  aproximada.
- La calidad de la respuesta depende del modelo de Ollama y de la calidad del
  OCR.

---

## Próximas mejoras posibles

- Selector de monitor en la interfaz.
- Captura por región/recorte en lugar de pantalla completa.
- Resaltado de la opción (rectángulo) además del punto.
- Soporte robusto de DPI/multimonitor usando coordenadas nativas de Windows.
- Caché de resultados y deduplicación más fina.
- Configuración del idioma de OCR desde la GUI.
- Empaquetado como `.exe` con PyInstaller.

---

## License

Este proyecto se distribuye bajo la licencia MIT. Consulta el archivo
[LICENSE](LICENSE) para más detalles.
