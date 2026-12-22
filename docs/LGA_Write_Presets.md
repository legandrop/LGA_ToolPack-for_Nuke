> **Regla de documentacion**: este archivo describe el estado actual del codigo. No es un historial de cambios, changelog ni bitacora temporal.
> **Regla de documentacion**: este archivo debe incluir una seccion de referencias tecnicas con rutas completas a los archivos mas importantes relacionados, y para cada archivo nombrar las funciones, clases o metodos clave vinculados a este tema.

# LGA_Write_Presets

Sistema para crear nodos Write con configuraciones predefinidas. Genera paths automáticamente basándose en el nombre del script o del nodo Read seleccionado.

## Archivos Principales

- **`LGA_ToolPack/LGA_Write_Presets.py`**: Script principal que contiene la interfaz y lógica de creación de Write nodes
- **`LGA_ToolPack/LGA_Write_Presets.ini`**: Archivo de configuración con los presets disponibles
- **`LGA_ToolPack/LGA_Write_Presets_Check.py`**: Módulo auxiliar para verificación y edición de paths antes de crear el Write o editar Writes existentes
- **`LGA_ToolPack/py/LGA_Write_Presets_Chain.py`**: Presets de cadena: guardar la selección con Alt+Shift+W, listarlos, pegarlos y mandarlos a la papelera
- **`LGA_ToolPack/py/LGA_Write_Presets_Look.py`**: Al pegar un preset, carga el CDL y el LMT del shot desde su `.amf` (copia de la lógica de AMF de ToolPack-B)
- **`LGA_ToolPack/py/LGA_Write_Presets_Dialogs.py`**: Cartel para elegir el plate o el LUT (copia del de AMF)
- **`LGA_ToolPack/py/LGA_Write_Presets_Range.py`**: Ofrece limitar los Write MOV/MXF nuevos al rango del TimeClip del EditRef
- **`LGA_ToolPack/py/LGA_Write_Presets_Backdrop.py`**: Backdrops como LGA_backdrop y su z order, para el preset preRender + Switch y para los presets de cadena

## Funcionalidad Principal

### Creación de Write Nodes

El sistema permite crear nodos Write con configuraciones predefinidas mediante una interfaz de tabla. Cada preset puede:

- Generar paths basados en el script actual (`button_type = script`)
- Generar paths basados en el nodo Read más alto en la jerarquía (`button_type = read`)
- Incluir un diálogo para ingresar texto personalizado (reemplaza `****` en el `file_pattern`)
- Crear nodos Switch y Dot adicionales para bypass
- Crear backdrops con colores personalizados

### Detección Automática de Formato

El sistema detecta automáticamente el formato de naming del shot:

- **Formato con descripción** (5 bloques): `PROYECTO_SEQ_SHOT_DESC1_DESC2`
- **Formato simplificado** (3 bloques): `PROYECTO_SEQ_SHOT`

Las fórmulas TCL en los presets se ajustan automáticamente según el formato detectado, sumando 2 a los índices cuando se detecta formato con descripción.

### Funciones Clave

- `load_presets()`: Lee el archivo `.ini` y retorna los presets
- `adjust_tcl_formulas(presets, has_description)`: Ajusta las fórmulas TCL según el formato detectado
- `create_write_from_preset(preset, user_text=None, modified_file_pattern=None)`: Crea el Write node con toda la configuración
- `detect_shotname_format_from_script()`: Detecta el formato del shotname usando el módulo compartido `LGA_ToolPack_NamingUtils`

## Presets de cadena

Además de los presets del `.ini`, el usuario puede guardar una cadena de nodos entera: un Write y lo que tenga arriba (OCIO, CDL, LUT, burn-ins, groups, metadata) como un pedazo de `.nk`.

- **Guardar (Alt+Shift+W)**: hace falta al menos un Write en la selección. Los Read (y DeepRead, ReadGeo) quedan afuera: un preset de salida no trae media. Se suman solos los backdrops que encierran nodos seleccionados y no tienen adentro ningún nodo sin seleccionar; se repite hasta que no cambia nada, así un backdrop que encierra a otro también entra. Se copia con `nuke.nodeCopy` a un temporal del sistema y se guarda atómico.
- **Limpieza al guardar**: a los Write de primer nivel se les saca `first`, `last` y `use_limit`. No se guarda ninguna ruta fija: en los knobs de archivo (`file`, `proxy`, `path` o terminados en `_file`/`_path`) se borra la línea cuyo valor es una ruta sin TCL, y el knob vuelve a vacío. Las rutas con TCL quedan. El cartel final dice qué se dejó afuera.
- **Dónde viven**: `%APPDATA%/LGA/ToolPack/WritePresets/<nombre>.nk` (macOS: `~/Library/Application Support/...`), con respaldo en `<.nuke>/LGA_Settings/ToolPack/WritePresets/`. Nunca adentro del pack. El nombre del archivo es el nombre del preset.
- **En la ventana (Shift+W)**: van al final con el prefijo `[Chain]`. Las filas salen de `self.rows` (presets del `.ini` y después los de cadena), no de las secciones `PresetN`. Click o Shift+Click los pega; click derecho los manda a la papelera con `send2trash`, previa confirmación.
- **Al pegar**: con un nodo seleccionado, `nodePaste` conecta la entrada de la cadena a ese nodo y `_place_below` la mueve para que arranque debajo. Sin selección se pega suelta y se encuadra. Con varios nodos seleccionados se avisa y no se pega. Todo va en un solo paso de undo.
- **Compartir**: una fila `[Chain]` se arrastra fuera de la ventana como archivo (`ShiftClickTableWidget._start_file_drag`, un `QDrag` con la URL del `.nk`; el soltado copia). Un `.nk` soltado sobre la ventana (`dropEvent`, con borde violeta mientras se arrastra) pasa por `import_preset_files`: el nombre del preset es el del archivo, si existe se pregunta si reemplazarlo, y `_clean_external_preset` lo pega en el root con el undo apagado y la selección guardada, saca los Read, lo copia con `nodeCopy`, borra lo pegado y aplica las mismas limpiezas que al guardar. Después `reload_rows` rearma la tabla sin mover la ventana.
- **Lectura del `.nk`**: `strip_write_frame_range` y `strip_fixed_paths` recorren el texto con `_walk_nk`, que sigue la estructura (nodo que abre con `Clase {`, llaves balanceadas de los knobs de varias líneas, hijos de un Group hasta `end_group`) y no la sangría: `nodeCopy` a veces escribe los knobs con un espacio adelante y a veces sin.
- **Backdrops**: los del preset se convierten en LGA_backdrop con `to_lga_backdrop`, que le agrega al mismo nodo la pestaña `backdrop` con los knobs de Layout (copia de la estructura de `LGA_BD_knobs.add_all_knobs`). No depende de Layout: sin él los knobs quedan inertes, como en un script con LGA_backdrops abierto en otra máquina; con él se agregan con `suppress_callbacks` y el margen sale de sus defaults guardados. Después `raise_backdrops` fija `z_order` (y el slider `zorder`): uno más que el mayor de los backdrops existentes que se le superponen, o uno menos que el menor de los que encierra entero. Los backdrops pegados se resuelven del más grande al más chico. Lo mismo hace el preset preRender + Switch del `.ini`.
- **Look del shot**: si el preset trae `OCIOCDLTransform` u `OCIOFileTransform`, antes de pegar se arma el plan con `LGA_Write_Presets_Look.resolve_look_plan`: sube desde el `.nk` hasta la carpeta con `_input`, lista los `.amf` de `_input/Look_Files` por plate (versión más alta), y elige el plate: uno solo, el que nombra la ruta de un Read de arriba del ancla (como bloque y sin distinguir mayúsculas: `APLATE` → `aPlate`), o el cartel `pick_plate`. Del `.amf` salen el `.cdl` hermano con su `cccid`, el `.clf` del LMT y el working space de cada uno (sin `.amf`: el `.cdl` suelto y UN LMT, que es el `.clf` y, si no hay, el `.cube`; nunca los dos, porque los dos son el LMT del shot y aplicarlos juntos dobla el look; un `.cdl` y un `.cube` sí van juntos). Un `.cube` no trae metadata: su working space sale del nombre del archivo (`ACEScct`, `ACEScc`, `ACEScg`/`AP1`, `ACES2065`/`AP0`/`Linear`) y, sin pista, es ACEScct, la convención de los LMT en ACES; con varios `.cube` se agrupan por nombre sin el `_vNNN` final (versión más alta) y, si quedan varios, el cartel `pick_plate` con `extension=".cube"` pregunta cuál. Con `.amf` manda el `.amf` y el `.cube` no entra (si el `.amf` nombra un `.cube` en su `<file>`, entra por ahí, en el espacio de la cadena del `.amf`). Después de pegar, `apply_look_plan` carga eso en los nodos de look a completar, por tipo y en orden de cadena. Son los que quedaron sin archivo y los `OCIOFileTransform` con una ruta FIJA a un `.cube` o `.clf` (un preset armado a mano: al guardar o importar las rutas fijas se quitan, así que un preset de la tabla nunca trae una); los que tienen TCL no se tocan (se mira el texto crudo del knob: un `[glob ...*.cube]` evalúa a una ruta fija y no es una). El nodo LMT recibe el LMT del shot sea `.clf` o `.cube`, sin importar con qué formato se armó el preset: un preset con un nodo `.cube` en un shot que solo trae `.clf` recibe el `.clf`. Si el shot no trae ningún LMT, el nodo queda como estaba y el cartel dice `the shot has no matching look file, left empty` (o `left unchanged` si traía una ruta fija). Lo que no se pudo resolver sale en un cartel, y también un nodo que quedó con error al cargar su archivo (`.clf` o `.cdl` vacío, corrupto o inexistente: el knob `file` acepta cualquier ruta, así que sin este chequeo el nodo quedaba con `hasError()` y sin aviso). El nombre del colorspace de cada nodo se resuelve contra las opciones del knob `working_space` del config OCIO activo, y se usa solo el **nombre corto**: en Nuke 17 cada opción trae campos separados por TAB (`ACEScct<TAB>Colorspaces/ACES/ACEScct<TAB><TAB>ACES - ACEScct,acescct_ap1` en los configs v2 de Foundry) y el nodo con la cadena entera queda con error y el look sin aplicar (píxel 0.0), sin aviso. Los alias de aces_1.2 (`acescct`, `acescg`…) se dejan para el final.

## Rango del EditRef en los Write MOV/MXF

Al crear un Write MOV o MXF (desde un preset del `.ini` o pegando un preset de cadena, incluidos los Write dentro de Groups), `LGA_Write_Presets_Range.offer_editref_range` busca en el grafo actual los Read cuyo archivo contiene "editref" (sin distinguir mayúsculas ni separadores) y los TimeClip que dependen de ellos, directa o indirectamente. Si todos dan el mismo rango, pregunta si limitar los Writes nuevos a ese rango: `firstFrame()`/`lastFrame()` del TimeClip, que ya incluyen start at y offset (1–68 con start at 1009 da 1009–1076). Con «Limit range» copia `first`/`last` y prende `use_limit`; con «Keep range» no toca nada. Si los TimeClip dan rangos distintos o inválidos avisa y no elige ninguno. No modifica Writes existentes. Log: `py/logs/DebugPy_LGA_Write_Presets_Range.log`.

## Posición de los diálogos

Todos los diálogos que siguen a la ventana de presets se abren centrados donde estaba ella, ajustados a la pantalla de ese punto: el nombre del render o del preset, la elección de plate, el rango del EditRef y los carteles de guardar, importar y borrar. `LGA_Write_Presets_Dialogs.set_dialog_center` guarda el punto (el centro de la ventana de presets, o el cursor si no hubo ventana) y `position_dialog` lo aplica. Los carteles del helper del pack se envuelven (`ask_question`, `show_info`, `show_warning`, `show_error` de `LGA_Write_Presets_Dialogs`) con un filtro de eventos que vive solo mientras el cartel está abierto.

## Compatibilidad con OCIO

- **Writes float**: los presets EXR/TIFF de 32 bits usan `colorspace = default`, por lo que siempre heredan el `floatLut` configurado en el proyecto (ej. `ACES - ACES2065-1`, `scene_linear`, `ARRI LogC4`). No requieren ajustes adicionales.
- **Writes con Output Rec.709**: los presets de review/entrega que usan `Output - Rec.709` se adaptarán según la versión del config. En OCIO/ACES 1.2 se mantiene el knob `colorspace`. Cuando se detecte un config ACES 1.3 / OCIO v2.1, el Write cambiará a `transformType = display` y copiará `display/view` del proyecto (por ejemplo `sRGB - Display` + `ACES 1.0 - SDR Video`).
- **Fallback seguro**: si el espacio detectado no existe en el Write del usuario, se usará el working space actual como respaldo y se notificará para que el preset pueda ajustarse.

## Verificación y Edición de Paths

Al hacer **click normal** sobre un preset, se muestra una ventana de verificación (`PathCheckWindow`) que permite revisar y editar el path antes de crear el Write node.

**Shift+Click** crea el Write directamente sin mostrar la ventana de verificación.

### Edición de Write Nodes Existentes

**Comportamiento Completamente Automático:** El sistema detecta automáticamente el contexto de uso:

- **Si hay un Write seleccionado con file pattern válido:** Se abre directamente la ventana de edición (`PathCheckWindow`) cargada con el contenido del Write seleccionado
- **Si hay un Write seleccionado sin file pattern válido:** Se muestra una ventana de error explicando que el Write necesita un patrón de archivo válido configurado
- **Si no hay Write seleccionado:** Se muestra la interfaz normal de creación de presets

La ventana de edición permite:

- Revisar el path actual del Write
- Editar índices ajustables si los tiene
- Modificar niveles de directorio
- Aplicar cambios directamente al Write seleccionado
- Ver la misma detección de extensiones problemáticas

Los cambios se aplican al Write seleccionado mediante undo/redo, manteniendo la integridad del flujo de trabajo.

### Contenido de la Ventana

La ventana muestra en orden:

1. **Controles de edición**: Controles en la misma sección (visibilidad condicional):
   - **Naming Segments**: Control para editar índices ajustables en expresiones `lrange`. Solo se muestra cuando el preset tiene índices ajustables
   - **FOLDER UP LEVELS**: Control para ajustar la cantidad de niveles de directorio hacia arriba (`../`, `../../`, etc.). Siempre visible y habilitado
2. **Original TCL Path**: El `file_pattern` tal como está configurado, dividido en 3 o 4 líneas visuales según corresponda
3. **Final Path**: El path resuelto y normalizado con colores por nivel de directorio, dividido en 3 o 4 líneas visuales

Los paths se dividen automáticamente: la primera línea muestra la parte que coincide con el shot folder (en violeta), las siguientes muestran el resto del path. Si es una secuencia, se separa la subcarpeta y el archivo en líneas distintas. Esto mejora la legibilidad en paths largos.

### La extensión del nodo fuente nunca entra en el nombre

Los presets que nombran desde el nodo fuente parten su nombre por `_` y se quedan con los primeros bloques (`lrange`). Si se parte `[file tail [knob [topnode].file]]` tal cual, el último bloque trae la extensión pegada (`adelante_atras_orig.mov` → `adelante`, `atras`, `orig.mov`), y con un nombre de pocos bloques Naming Segments no podía incluir el último sin meter el `.mov` (`adelante_atras_orig.mov_Stab43_v002W.mov`). Por eso todo `[file tail [knob X.file]]` (o `[value X.file]`) va envuelto en `[file rootname ...]`:

- El `.ini` de presets ya lo trae escrito así.
- `strip_source_extension()` lo aplica igual a cada `file_pattern` al cargar los presets (`load_presets`) y al Write existente que se abre para editar (`show_write_path_window`); ahí la corrección se guarda al dar OK aunque no se haya tocado nada. No envuelve dos veces un patrón que ya usa `rootname`.

En una secuencia, `rootname` saca `.exr` pero deja el patrón de frames (`..._010.%04d`): si Naming Segments llega hasta ese bloque, el `%04d` entra en el nombre y el preview lo marca en rojo (ver abajo).

**El archivo fuente no se pisa.** Con el nombre ya limpio, bajar Folder Up Levels puede dejar el path igual al de la fuente (por ejemplo `MOV Rec709 LT` desde un `.mov`, con 0 niveles). `PathCheckWindow.accept()` lo compara con `writes_over_source()` y, si es el mismo archivo, avisa y no crea ni cambia el Write. Con los niveles de fábrica no pasa.

### El preview no toca el historial de undo

`evaluate_file_pattern()` crea un Write temporal, lo conecta al nodo seleccionado, evalúa el path con `nuke.filename()` y lo borra. Lo hace al abrir la ventana y con cada cambio de Naming Segments o Folder Up Levels. Por eso apaga el undo (`nuke.Undo.disable()`) mientras dura y lo deja como estaba (si ya venía apagado, no lo prende): sin eso cada recálculo dejaba un paso «change write.file» y, al cancelar, el primer undo del usuario no deshacía nada visible. El cuerpo vive en `_evaluate_file_pattern()`. Los nodos del preset se crean recién al dar OK, dentro de un solo grupo de undo.

### Detección de Extensiones Originales

El sistema detecta automáticamente cuando los nombres de carpetas o archivos generados incluyen extensiones originales del archivo fuente (topnode), o el patrón de frames (`%04d`) de una secuencia fuente. Esto ocurre cuando se incluyen demasiados segmentos en las expresiones `lrange`, o con un patrón viejo que no usa `rootname`.

**Indicadores visuales:**
- Los segmentos que contienen extensiones originales se muestran en **rojo** (#ff0000) en el "Final Path"
- Esto ayuda a identificar rápidamente cuando hay un problema en la configuración del preset

**Ejemplo de problema detectado:**
- Archivo original: `PROJA_DAY007_102_059_010.%04d.exr`
- Path generado problemático: `PROJA_DAY007_102_059_010.%04d.exr_Denoised_v01` (subcarpeta en rojo)
- El sistema detecta que `.%04d.exr` es parte de la extensión original y marca el segmento completo en rojo

### Edición de Índices Ajustables

El control **Naming Segments** siempre está visible en la ventana. Cuando el preset contiene expresiones `lrange` con índices ajustables (patrón `] 0 X]`), el control está habilitado y permite:

- Ver el número actual de segmentos a incluir
- Incrementar/decrementar el valor con botones triangulares (▲ ▼)
- Ver cambios en tiempo real en el "Final Path" (con debounce de 200ms)

Si el preset no tiene índices ajustables, el control aparece deshabilitado (gris) mostrando "N/A" y los botones no son funcionales.

### Edición de Niveles de Directorio

El control **FOLDER UP LEVELS** siempre está visible y habilitado. La ventana detecta automáticamente si el `file_pattern` contiene niveles de directorio (`../`, `../../`, etc.) y permite:

- Ver la cantidad actual de niveles hacia arriba detectados en el preset
- Incrementar/decrementar la cantidad de niveles con botones triangulares (▲ ▼)
- Modificar todos los patrones `../` consecutivos en el `file_pattern` simultáneamente
- Ver cambios en tiempo real en el "Original TCL Path" y "Final Path" (con debounce de 200ms)
- Los cambios se combinan con los de índices ajustables si ambos están presentes

### Controles de la Ventana

- **ESC**: Cancela y cierra la ventana sin crear el Write
- **Enter**: Acepta y crea el Write node con la configuración (modificada si se editaron índices o niveles de directorio)
- **Cancel**: Cierra la ventana sin crear el Write
- **OK**: Crea el Write node con la configuración

**Nota**: El control "Naming Segments" solo aparece cuando el preset contiene expresiones `lrange` con índices ajustables. Si no hay índices ajustables, este control no se muestra y solo aparece "FOLDER UP LEVELS".

### Archivos y Funciones Relacionadas

**`LGA_ToolPack/LGA_Write_Presets_Check.py`**:
- `has_adjustable_indices(file_pattern)`: Detecta si el file_pattern tiene índices ajustables y retorna el valor actual
- `replace_indices_in_pattern(file_pattern, new_index)`: Reemplaza todos los índices ajustables con el nuevo valor
- `has_directory_levels(file_pattern)`: Detecta si el file_pattern tiene niveles de directorio (`../`, `../../`, etc.) y retorna la cantidad máxima
- `replace_directory_levels(file_pattern, new_level)`: Reemplaza todos los patrones `../` consecutivos con la cantidad especificada de niveles
- `get_topnode_file_path(temp_write)`: Obtiene el path del archivo del topnode desde un Write temporal buscando recursivamente el Read más alto
- `strip_source_extension(file_pattern)`: Envuelve cada `[file tail [knob X.file]]` / `[file tail [value X.file]]` con `[file rootname ...]` para que el nombre fuente entre sin extensión. Idempotente
- `extract_original_extension(file_path)`: Extrae la extensión original del archivo, incluyendo el patrón de frames si es secuencia (ej: `.%04d.exr`, `.exr`, `%04d`)
- `contains_original_extension(part, original_extensions)`: Verifica si una parte del path contiene alguna de las extensiones originales
- `split_path_at_violet_end(path, shot_folder_parts, is_sequence=False, original_extensions=None)`: Divide el path normalizado en partes visuales (parte violeta, intermedia, subcarpeta y archivo según corresponda). Marca en rojo los segmentos que contienen extensiones originales
- `split_tcl_path_at_shot_end(tcl_path, shot_folder_parts, is_sequence=False)`: Divide el TCL path en partes visuales correspondientes
- `is_sequence_pattern(pattern)`: Detecta si un pattern contiene una secuencia de cuadros (`%04d`, `%03d`, etc.)
- `evaluate_file_pattern(file_pattern)`: Evalúa expresiones TCL creando un Write temporal, con el undo apagado mientras dura (cuerpo en `_evaluate_file_pattern`). Retorna tupla `(evaluated_path, original_extensions)` donde `original_extensions` es una lista de extensiones detectadas del topnode
- `show_path_check_window(preset, user_text=None, callback=None)`: Muestra la ventana de verificación
- `PathCheckWindow`: Clase de la ventana que muestra los controles de edición, el TCL path original y el path final normalizado con detección de extensiones problemáticas

**`LGA_ToolPack/LGA_Write_Presets.py`**:
- `ShiftClickTableWidget`: Clase personalizada de `QTableWidget` que detecta Shift+Click
- `handle_render_option(row, column)`: Maneja click normal y muestra la ventana de verificación
- `handle_render_option_shift(row, column)`: Maneja Shift+Click y crea el Write directamente sin ventana
- `_create_write_from_pending(modified_file_pattern=None)`: Callback que crea el Write usando el file_pattern modificado si aplica

**`LGA_ToolPack/py/LGA_Write_Presets_Chain.py`**:
- `save_selection_as_preset()`: Entrada de Alt+Shift+W; pide nombre, confirma reemplazo, limpia y guarda
- `collect_preset_nodes()`: Selección sin Reads, más los backdrops que la encierran
- `strip_write_frame_range(text)` y `strip_fixed_paths(text)`: Limpieza del texto `.nk` antes de guardar
- `list_chain_presets()`: Presets de las dos carpetas posibles, sin repetir nombre
- `apply_chain_preset(preset)` y `_place_below(anchor, pasted)`: Pegado y ubicación de la cadena
- `delete_chain_preset(preset)`: Confirmación y envío a la papelera

**`LGA_ToolPack/LGA_Write_Presets.py`** (presets de cadena):
- `SelectedNodeInfo.rows`: Lista de filas de la tabla, presets del `.ini` y de cadena
- `apply_if_chain(preset)` y `handle_right_click(row, column)`: Pegar y borrar presets de cadena desde la tabla
- `NameInputDialog(initial_text, title, width)` y `show_name_input_dialog(...)`: Diálogo de nombre, compartido entre el nombre de render y el de preset

**`LGA_ToolPack/py/LGA_Write_Presets_Look.py`**:
- `resolve_look_plan(anchor, ask_plate)`: Look_Files del shot, elección de plate y plan desde el `.amf` (o el plan fijo `.cdl` + LMT, con el `.cube` elegido por `pick_cube`)
- `plate_from_read(anchor, entries)`: Plate que nombra un Read de arriba del ancla
- `apply_look_plan(look_nodes, plan)`: Carga archivo, `cccid` y working space en los nodos de look
- `scan_look_entries`, `parse_lut_name`, `cube_working_space`, `cube_spec`, `has_look_file`, `build_effect_plan`, `_fallback_plan`, `configure_node`, `match_colorspace_option`: Copias de `LGA_ApplyAMF.py` (ToolPack-B). `match_colorspace_option` y el chequeo de `hasError` de `configure_node` son los de ApplyAMF v0.15; lo del `.cube` y el plan fijo, los de v0.16; el resto, los de v0.13

**`LGA_ToolPack/py/LGA_Write_Presets_Dialogs.py`**:
- `pick_plate(parent, entries, extension=".amf")`: Cartel de elección de plate o, con `extension=".cube"`, de LUT

**`LGA_ToolPack/py/LGA_Write_Presets_Backdrop.py`**:
- `to_lga_backdrop(node)`: Agrega la pestaña de LGA_backdrop al BackdropNode
- `raise_backdrops(backdrops)`: Z order de los backdrops nuevos sobre los existentes
- `import_preset_files(paths)` y `_clean_external_preset(src_path)`: Importar `.nk` soltados en la ventana
- `_walk_nk(text)`: Recorrido del `.nk` por estructura, para las limpiezas

**`LGA_ToolPack/LGA_Write_Presets.py`** (compartir):
- `dragEnterEvent`, `dropEvent`, `_import_dropped`, `reload_rows`: Soltar `.nk` sobre la ventana
- `chain_path_for_row(row)` y `ShiftClickTableWidget._start_file_drag(row)`: Arrastrar una fila `[Chain]` hacia afuera

**`LGA_ToolPack/py/LGA_Write_Presets_Range.py`**:
- `offer_editref_range(created_nodes)`: Pregunta y aplica el rango del EditRef a los Write MOV/MXF nuevos
- `find_editref_clips(nodes)`: TimeClips que dependen de un Read de EditRef

**`LGA_ToolPack/py/LGA_Write_Presets_Dialogs.py`** (posición):
- `set_dialog_center(point=None)` y `position_dialog(dialog)`: Centro compartido de los diálogos de una operación
- `ask_question`, `show_info`, `show_warning`, `show_error`: Carteles del pack ubicados en ese centro
