# Apuntes de la asignatura

Coloca aquí los documentos que quieras usar como contexto para la IA:

- `.pdf` (se extrae el texto con `pypdf`)
- `.txt`
- `.md`

Se indexan también las subcarpetas. La app construye un índice BM25 local (sin
descargar ningún modelo de embeddings) y le pasa a la IA los pasajes más
relevantes para cada pregunta.

El índice se cachea y solo se reconstruye cuando cambia algún documento. Puedes
forzar la reconstrucción desde **Diagnóstico → Reindexar apuntes**.

> El contenido de esta carpeta está ignorado por git: tu material no se sube al
> repositorio.
