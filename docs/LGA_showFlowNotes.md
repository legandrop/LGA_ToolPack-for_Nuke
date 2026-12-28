> **Regla de documentacion**: este archivo describe el estado actual del codigo. No es un historial de cambios, changelog ni bitacora temporal.
> **Regla de documentacion**: este archivo debe incluir una seccion de referencias tecnicas con rutas completas a los archivos mas importantes relacionados, y para cada archivo nombrar las funciones, clases o metodos clave vinculados a este tema.

# LGA_showFlowNotes — Documentación técnica

## 1. Propósito

`LGA_showFlowNotes.py` muestra una ventana con las versiones, notas, respuestas y adjuntos de un shot, leídos de la base local de ShotSync o de PipeSync. Determina el shot y la task a partir de un archivo (Read node o script de Nuke), y de qué app y edición sale con `LGA_ShotSync_Bridge` (sección 3). El título de la ventana dice cuál es.

---

## 2. Resolución del shot: cómo se determina qué buscar

### 2.1 Fuente del archivo (prioridad)

Al ejecutarse, `NukeOperations._get_source_file_name()` determina el archivo fuente en este orden:

1. **Read node seleccionado** — si hay al menos un nodo `Read` seleccionado en Nuke, usa el `file` knob del primero (`nuke.selectedNodes('Read')[0]['file'].value()`).
2. **Script abierto** — si no hay Read seleccionado, usa `nuke.root().name()`.

El shot sale del nombre del archivo; la ruta completa se guarda porque su disco puede decir si es de Studio o de Client. Un Read con ruta relativa o con TCL usa la ruta del script.

### 2.2 Limpieza del nombre de archivo (`clean_base_name`)

Fuente: `LGA_NKS_Flow_NamingUtils.clean_base_name(file_name)`

Pasos aplicados en orden:

| Paso | Regex / función | Qué elimina | Ejemplo |
|------|----------------|-------------|---------|
| 1 | `re.sub(r"_%04d\.(exr\|dpx)$")` | Frame con formato printf | `_v005_%04d.exr` → `_v005` |
| 2 | `re.sub(r"_\d{4}\.(exr\|dpx)$")` | Frame con 4 dígitos literales | `_v005_1001.exr` → `_v005` |
| 3 | `os.path.splitext` | Extensión restante | `.nk`, `.mov`, etc. |
| 4 | `re.sub(r"_v\d+$")` | Sufijo de versión | `_v005`, `_v004` |

**Ejemplos concretos:**

```
PROJA_2029A_040_comp_v004.nk      → PROJA_2029A_040_comp
PROJA_2033_050_comp_v005_1001.exr → PROJA_2033_050_comp
PROJA_2033_050_comp_v005_%04d.exr → PROJA_2033_050_comp
```

### 2.3 Extracción del project_name

Fuente: `LGA_NKS_Flow_NamingUtils.extract_project_name(base_name)`

Simplemente toma el primer campo separado por `_`.

```
PROJA_2029A_040_comp → project_name = "PROJA"
PROJA_2033_050_comp  → project_name = "PROJA"
```

### 2.4 Extracción del shot_code

Fuente: `LGA_NKS_Flow_NamingUtils.extract_shot_code(base_name)`

Internamente llama a `_analyze_shotname(base_name)`, que separa shot y task en dos pasos:

1. **Ancla.** Si el último bloque es una task con track (`comp`, `roto`, `cleanup`, `cg`, o el alias `compo`) o un plate (`aPlate`, `bPlate`…), el shot es todo lo anterior. No cuenta bloques, así que no importa si la descripción tiene uno o dos bloques.
2. **Conteo**, si el último bloque no se reconoce: base de 3 bloques (`PROYECTO_SEQ_SHOT`), más 2 de descripción si sobran al menos dos bloques.

Ya no hay formato de serie (`PROYECTO_TEMP_EP_SEQ_SHOT`): no se usa más, y detectarlo por "tres bloques numéricos tras el proyecto" confundía un shot con descripción cuyo primer bloque es numérico. Con `PROJA_000_115_010_Desc_comp` el shot code se llevaba la task y no se encontraba en la DB.

El `shot_code` devuelto incluye el nombre del proyecto y es el valor que se busca en la columna `shot_name` de la DB local:

| Nombre de archivo limpio | Resuelve por | `shot_code` |
|--------------------------|--------------|-------------|
| `PROJA_2029A_040_comp` | ancla `comp` | `PROJA_2029A_040` |
| `PROJA_000_140_Chroma_Auto_comp` | ancla `comp` | `PROJA_000_140_Chroma_Auto` |
| `PROJA_000_115_010_Desc_comp` | ancla `comp` | `PROJA_000_115_010_Desc` |
| `PROJA_000_140_Chroma_Auto_layout` | conteo (3 + 2) | `PROJA_000_140_Chroma_Auto` |

Límite: el conteo supone dos bloques de descripción. Una task sin track con un solo bloque de descripción (`PROJA_000_140_Chroma_layout`) no se separa bien; con task con track el ancla lo resuelve.

> **Importante:** el `shot_code` incluye el prefijo del proyecto (`PROJA_...`), no solo `SEQ_SHOT`. Así está guardado en la columna `shots.shot_name` de `pipesync.db`.

### 2.5 Detección de la task

Fuente: `NukeOperations.infer_task_name(base_name)` → `LGA_NKS_Flow_NamingUtils.extract_task_name(base_name)`

`extract_task_name` devuelve el bloque que `_analyze_shotname` separó como task (el ancla, o el que sigue al shot en el conteo), tal cual viene en el nombre.

Luego `infer_task_name` valida que sea uno de `("comp", "roto", "cleanup")`. Si no encaja, devuelve `"comp"` como fallback.

**Ejemplos:**

```
PROJA_2029A_040_comp  → task = "comp"
PROJA_2033_050_roto   → task = "roto"
PROJA_000_140_Chroma_Auto_cleanup → task = "cleanup"
```

### 2.6 Consulta en la base local

Función: `ShotGridManager.find_shot(project_name, shot_code)`, sobre la base del `Source` que devolvió `LGA_ShotSync_Bridge.resolve_source()`.

```sql
SELECT s.*, p.project_sg_id, p.project_name FROM shots s
JOIN projects p ON s.project_id = p.id
WHERE LOWER(p.project_name) = LOWER(?) AND LOWER(s.shot_name) = LOWER(?)
```

- `ShotGridManager._resolve_note_attachments()` arma los adjuntos: sólo los que existen en disco, sin repetidos, buscando también en `<cache>/notes/att_<id>_<nombre>`, cada uno con su frame.
- Carga respuestas desde `version_note_replies` cuando la tabla existe.
- En `task_assignments`, prioriza responsables (`is_viewer = 0`) sobre watchers.

Luego `find_task(shot, task_name)` busca dentro de `shot["tasks"]` por `task_type.lower() == task_name`.

---

## 3. De qué app y edición sale un proyecto

`LGA_ShotSync_Bridge.resolve_source(project_name, file_path)`. La usan Show Flow Notes, Add Comment, Show in Flow y el Download del Media Manager. Devuelve un `Source` con la app, su base, su ejecutable y su edición, y todo lo que sigue usa ese mismo `Source`: nada vuelve a elegir por su cuenta.

**Por qué importa.** Un proyecto puede existir en Studio y en Client, con los mismos nombres de shot y otros ids. Leer una base y mandar la nota por la otra app la dejaría en otra versión.

1. **Qué apps hay.** `resolve_lga_app()` de `LGA_MediaManager_download.py`: variable `SHOTSYNC_EXE` / `SHOTPIPE_EXE` / `PIPESYNC_EXE`, registro compartido `<Perfil>.json`, clave de desinstalación y carpetas por defecto. Desde la 1.12 ShotSync es una sola app para los dos lados, así que su lado Client es ese mismo `ShotSync.exe`. En las anteriores y en PipeSync la edición la dice el nombre del ejecutable, y nunca se acepta uno por el otro. La versión sale de `ShotSync.json` o `ShotSyncClient.json`, la más alta de las dos: cada lado anota la suya al abrirse. Una ShotSync anterior o de versión desconocida, sin `ShotSync_Client.exe`, no se usa para Client: si el proyecto es de ahí, avisa.
2. **La base** es la de esa instalación: `<carpeta>\cache\pipesync.db` en Studio y `<carpeta>\cacheClient\pipesync.db` en Client; en macOS, `~/Library/Caches/LGA/<Perfil>/pipesync.db`.
3. **Studio:** una sola base, la primera con proyectos en el orden ShotSync, ShotPipe, PipeSync. A las otras no se les pregunta, aunque tengan el proyecto: después del pase quedan viejas. `LGA_BACKEND_PREFERENCE=pipesync` pone PipeSync adelante.
4. **Client:** la app que tenga el proyecto. Si lo tienen dos, error.
5. **En los dos lados:** decide el disco del archivo, comparado con el disco de trabajo de cada edición (`App.AltTPath` de su `config.secure`; sin cargar es `N:` en el lado Client de ShotSync y `T:` en las demás). Si no se puede leer, o las dos usan el mismo disco, error.
6. **En un solo lado:** es ése, salvo que el archivo esté en el disco del otro (error). Si no está en el disco de ninguno, el otro lado se descarta sólo si su base está y se conoce su disco, o si nunca se usó en esa PC; si no, error.

Una base que no se puede leer es un error y no un «no está». Todos los errores son `BridgeError`, con el texto que ve la persona, y en ninguno se manda nada.

**La línea de comandos.** `--context studio|client` se agrega recién con ShotSync 1.11: las anteriores aceptan el pedido y corren igual en Studio. A una ShotSync 1.11 o anterior se le habla en Client por `ShotSync_Client.exe`; desde la 1.12, por `ShotSync.exe --context client`. No importa qué lado esté mostrando la ventana. Antes de mandar una nota se pide `--session-info`, y si la respuesta no dice la edición pedida se corta ahí.

---

## 4. Flujo completo — ejemplo con Read node

**Path en el Read:** `T:\VFX-PROJA\102\PROJA_2033_050\Comp\4_publish\PROJA_2033_050_comp_v005\PROJA_2033_050_comp_v005_1001.exr`

| Paso | Resultado |
|------|-----------|
| `_get_source_file_name` | la ruta completa, source=`read_node` |
| `clean_base_name` | `"PROJA_2033_050_comp"` |
| `extract_project_name` | `"PROJA"` |
| `extract_shot_code` | `"PROJA_2033_050"` |
| `infer_task_name` | `"comp"` |
| DB query | `find_shot("PROJA", "PROJA_2033_050")` → task `"comp"` |

## 5. Flujo completo — ejemplo con script

**Script abierto:** `T:\VFX-PROJA\102\PROJA_2029A_040\Comp\1_projects\PROJA_2029A_040_comp_v004.nk`

| Paso | Resultado |
|------|-----------|
| `_get_source_file_name` | la ruta completa, source=`script` |
| `clean_base_name` | `"PROJA_2029A_040_comp"` |
| `extract_project_name` | `"PROJA"` |
| `extract_shot_code` | `"PROJA_2029A_040"` |
| `infer_task_name` | `"comp"` |
| DB query | `find_shot("PROJA", "PROJA_2029A_040")` → task `"comp"` |

---

## 6. Referencias técnicas

### Script principal

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showFlowNotes.py`
- `NukeOperations._get_source_file_name` — determina fuente (Read node o script)
- `NukeOperations.extract_current_context` — extrae proyecto, shot y task del archivo fuente
- `NukeOperations.parse_nuke_script_name` — llama a `clean_base_name`
- `NukeOperations.infer_task_name` — detecta task desde el nombre limpio
- `NukeOperations.process_current_script` — orquesta toda la resolución y devuelve resultados
- `ShotGridManager._resolve_note_attachments` — limpia, deduplica y alinea adjuntos con su frame
- `ShotGridManager.find_shot` — consulta SQL de shot, tasks, asignaciones, versiones, notas y respuestas
- `ShotGridManager.find_task` — busca task dentro del shot por nombre
- `GUIWindow.display_results` — muestra el resultado en la UI
- `GUIWindow.refresh_results` — refresca tras agregar un comentario
- `show_flow_notes` / `main` — punto de entrada principal

### Puente con ShotSync y PipeSync

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_ShotSync_Bridge.py`
- `Source`, `installed_sources`, `resolve_source` — de qué app y edición sale un proyecto
- `session_info`, `require_session`, `run_command`, `upload_attachment`, `web_url` — la línea de comandos de ShotSync
- `can_comment`, `check_shot` — a quién se le ofrece Add Comment y si el servidor lo deja comentar en ese shot
- `current_user`, `flow_section` — la persona y su configuración de Flow, del perfil de esa edición
- `_shotsync_version`, `_sides_from_path`, `_is_used` — si esa ShotSync sirve para Client, y qué dice el disco del archivo
- `resolve_download`, `_check_filemanagers3_side` — con qué app y de qué lado se baja una selección del Media Manager
- `BridgeError`, `NoLocalData`, `ProjectNotFound`, `RequestRejected`, `ShotNotAllowed` — los errores para mostrar

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_MediaManager_download.py`
- `STUDIO_APPS`, `CLIENT_APPS`, `resolve_lga_app`, `clean_environment` — las instalaciones

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\SecureConfig_Reader.py`
- `read_secure_config(profile, root)` — el `config.secure` de un perfil

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\tests\test_shotsync_integration.py`
- una PC falsa con registro, instalaciones, bases y perfiles propios; no toca los reales

### Módulo de naming compartido

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_NKS_Flow_NamingUtils.py`
- `clean_base_name` — limpia extensión, frame number y versión del nombre de archivo
- `extract_project_name` — devuelve el primer campo (proyecto)
- `extract_shot_code` — devuelve `PROYECTO_SEQ_SHOT[_DESC1_DESC2]` según formato detectado
- `extract_task_name` — devuelve el campo de task según formato detectado
- `_analyze_shotname` — núcleo de detección: determina si es serie, si tiene descripción, y cuenta de bloques base

### DB local de ShotSync / PipeSync

`pipesync.db` en la caché de la app (las tres usan el mismo nombre de archivo y las mismas tablas)
- `projects.project_name` — nombre del proyecto (ej: `"PROJA"`)
- `shots.shot_name` — shot code completo incluyendo proyecto (ej: `"PROJA_2033_050"`)
- `tasks.task_type` — nombre de la task en minúsculas (ej: `"comp"`, `"roto"`, `"cleanup"`)
- `versions` — versiones asociadas a cada task
- `version_notes` — notas/comentarios de cada versión
- `version_note_replies` — respuestas en hilo asociadas a `version_notes`

### Doc relacionada (Add Comment)

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\docs\LGA_showFlowNotes_AddComment_Plan.md`
- Plan técnico del botón Add Comment y quién puede usarlo
