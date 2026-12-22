> **Regla de documentacion**: este archivo describe el estado actual del codigo y el plan tecnico de implementacion. No es un historial de cambios, changelog ni bitacora temporal.
> **Regla de documentacion**: este archivo debe incluir una seccion de referencias tecnicas con rutas completas a los archivos mas importantes relacionados, y para cada archivo nombrar las funciones, clases o metodos clave vinculados a este tema.

# LGA_showFlowNotes - Plan tecnico Add Comment oculto

## 1. Objetivo

Implementar en `LGA_showFlowNotes` una funcion oculta para usuarios reviewers: agregar un boton `Add Comment` en el header de cada version, abrir un popover de comentario, enviar la nota a la app de donde salio la version (ShotSync por su linea de comandos, o Flow si es PipeSync), adjuntar imagenes opcionales, reflejarla en esa misma DB local y refrescar el popover de notas.

Esta funcion no debe documentarse en el `README.md` publico del ToolPack ni agregarse al changelog/header visible del script, porque no es una funcionalidad pensada para artistas.

## 2. Comportamiento esperado

1. `LGA_showFlowNotes.py` lee el shot desde el nombre del script abierto en Nuke.
2. La task se infiere desde el nombre:
   - si aparece `_roto_`, usa `roto`;
   - si aparece `_cleanup_`, usa `cleanup`;
   - en cualquier otro caso, usa `comp`.
3. La ventana muestra versiones y notas desde la DB local de la app y la edicion que resuelve `LGA_ShotSync_Bridge` (ver `LGA_showFlowNotes.md`, seccion 3).
4. Si el usuario actual puede comentar (seccion 3), cada version muestra un boton `Add Comment`. El dialogo dice a que app va.
5. El boton abre un popover para escribir comentario y elegir adjuntos `.jpg`, `.jpeg` o `.png`.
6. Al enviar:
   - con ShotSync, comprueba la sesion y la edicion, sube los adjuntos y crea la nota por la linea de comandos;
   - con PipeSync, crea la `Note` en Flow vinculada a la `Version` y le sube los adjuntos;
   - inserta la nota en `version_notes` de la misma DB de donde salio la version, si el sync no la trajo antes;
   - refresca la UI para que la nota nueva aparezca sin reiniciar Nuke.

## 3. Quien ve el boton

`LGA_ShotSync_Bridge.is_reviewer(source, session)`:

- **ShotSync:** los roles de la persona en `flow_users` (`pipesync_stats.db`, columna `roles_json`; `roles` en ShotPipe). Pueden comentar reviewer, reviewer3d, master, producer y coordinator. Al abrir la ventana se lee solo del disco; al enviar se suman los roles que devuelve `--session-info`. El permiso final lo decide el servidor.
- **PipeSync:** `Flow.SpecialRoles` del `config.secure` de esa edicion, que tiene que incluir `Reviewer`. No se usa `Flow.PermissionGroup`.

## 4. Archivos a modificar o crear

### Script principal

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showFlowNotes.py`

Responsabilidades:

- mantener la UI principal del popover de notas;
- cargar mas metadata desde la DB:
  - `project_sg_id`;
  - `task` local DB id;
  - `version` local DB id;
  - `version_sg_id`;
- mostrar el boton `Add Comment` solo si el helper indica que el usuario es reviewer;
- abrir el popover de comentario;
- refrescar los datos luego de insertar la nota.

### Helper nuevo

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showFlowNotes_AddComment.py`

Responsabilidades:

- `submit_comment(source, version, content, ...)`: permisos, envio y copia local. `source` es de donde salio la version y no se vuelve a elegir.
- `add_comment_to_shotsync(...)`: adjuntos con `--upload-file` y nota con `--cmd note.create` (o `note.reply`). Un adjunto que falta corta el envio.
- `add_comment_to_flow(...)`: envio con `shotgun_api3` y las credenciales del perfil de PipeSync de esa edicion.
- `insert_local_comment(...)` / `insert_local_reply(...)`: la copia en `version_notes` o `version_note_replies`. Una nota que el sync ya trajo no se repite.

El dialogo manda una clave de idempotencia que se mantiene si se reintenta el mismo comentario: si el primer intento llego y se perdio la respuesta, ShotSync no crea la nota dos veces. Con Flow no existe esa proteccion.

### API Flow local

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\shotgun_api3`

Uso esperado:

- importar `shotgun_api3` desde el path local del ToolPack;
- seguir el patron ya usado por `LGA_showInlFlow.py`.

### Secure config

`C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\SecureConfig_Reader.py`

- `read_secure_config(profile, root)`: el perfil es el de la edicion elegida (`PipeSync`, `PipeSyncClient`, `ShotSync`...).

### DB local

`pipesync.db` en la cache de la app elegida (`LGA_showFlowNotes.md`, seccion 3).

Tablas relevantes:

- `app_settings`: usuario actual (`user_id`, `user_login`, `user_name`);
- `projects`: `project_sg_id`;
- `tasks`: task local y relacion con shot;
- `versions`: version local DB id, `version_sg_id`, numero, descripcion, autor, fecha;
- `version_notes`: notas locales, links y adjuntos.

## 5. Formato de insercion local

La insercion local debe copiar el comportamiento de PipeSync C++:

```sql
INSERT INTO version_notes
  (version_id, note_sg_id, content, created_by, created_on, from_playlist,
   playlist_name, note_links, attachment_info, local_attachment_paths)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
```

Valores:

- `version_id`: id local de `versions.id`;
- `note_sg_id`: id que devolvio ShotSync o Flow. El sync reconoce la nota por este numero;
- `content`: comentario escrito;
- `created_by`: `user_name` de `app_settings` o fallback al login;
- `created_on`: fecha/hora actual;
- `from_playlist`: `false`;
- `playlist_name`: string vacio;
- `note_links`: JSON compacto con la `Version`, por ejemplo `[{"type":"Version","id":1234}]`;
- `attachment_info`: JSON compacto con archivos locales seleccionados;
- `local_attachment_paths`: rutas de adjuntos separadas por `;`.

## 6. UI del popover Add Comment

La UI debe copiar la intencion del C++:

- campo multilinea `Comentario:`;
- selector de adjuntos limitado a `.jpg`, `.jpeg`, `.png`;
- evitar adjuntos duplicados;
- boton `Add Comment`;
- atajo `Ctrl+Enter` para enviar;
- `Escape` para cerrar;
- cierre automatico luego de exito;
- no cerrar por click accidental fuera del popover si se implementa como dialogo modal.

## 7. Envio a Flow

Debe copiarse la funcion ya probada de PipeSync:

`C:\Portable\LGA_PipeSync_2\py_scr\add_version_comment_to_flow.py`

Comportamiento a replicar:

1. leer credenciales de Flow;
2. crear `Note` con:
   - `project`: `Project` con `project_sg_id`;
   - `content`: comentario;
   - `user`: `HumanUser` con `user_id`;
   - `note_links`: `Version` con `version_sg_id`;
3. subir cada adjunto con `sg.upload("Note", note_id, path)`;
4. devolver el `note_id`.

## 8. Cuidado tecnico

- No bloquear la UI de Nuke durante el envio a Flow. PipeSync C++ usa `QProcess`; en Nuke conviene usar un worker con `QThread` o `threading.Thread` y reportar resultado a Qt.
- Si faltan `project_sg_id`, `version_sg_id`, `version_db_id` o `user_id`, el boton debe fallar con un mensaje claro y no intentar escribir en Flow.
- Si el usuario no es reviewer, no se muestra el boton.
- Si Flow falla pero la DB local no fue escrita, no debe quedar una nota local falsa.
- La DB local se escribe solo despues de recibir `note_sg_id` valido desde Flow.

## 9. Validacion

Validacion minima:

```powershell
python -m py_compile .\LGA_ToolPack\py\LGA_showFlowNotes.py .\LGA_ToolPack\py\LGA_showFlowNotes_AddComment.py
```

Validacion manual en Nuke:

1. abrir un script con nombre de shot valido;
2. ejecutar `Show Flow Notes`;
3. confirmar que un usuario reviewer ve `Add Comment`;
4. confirmar que un usuario no reviewer no ve `Add Comment`;
5. enviar comentario sin adjuntos;
6. enviar comentario con `.jpg` o `.png`;
7. confirmar que la nota aparece en Flow;
8. confirmar que la nota se inserta en `version_notes`;
9. confirmar que la UI se refresca.

## 10. Referencias tecnicas

### ToolPack

- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showFlowNotes.py`
  - `ShotGridManager.find_shot`
  - `FlowNotesPopover`
  - `NukeOperations.process_current_script`
  - `main`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showFlowNotes_AddComment.py`
  - `submit_comment`, `add_comment_to_shotsync`, `add_comment_to_flow`, `insert_local_comment`, `insert_local_reply`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_ShotSync_Bridge.py`
  - `is_reviewer`, `require_session`, `run_command`, `upload_attachment`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showInlFlow.py`
  - patron de import de `shotgun_api3`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\shotgun_api3`
  - API local de Flow/ShotGrid

### PipeSync C++

- `C:\Portable\LGA_PipeSync_2\Docs\Doc_Flow_VersionNotes.md`
  - seccion `Boton Add Comment para Reviewers`
- `C:\Portable\LGA_PipeSync_2\src\features\shots\components\FlowNotesPopover.cpp`
  - `FlowNotesPopover::fetchVersionDataFromDB`
  - `FlowNotesPopover::updateUIWithVersionData`
  - uso de `SpecialUsers::getRolesForUser`
- `C:\Portable\LGA_PipeSync_2\include\pipesync\FlowNotesPopover.h`
  - `VersionInfo`
- `C:\Portable\LGA_PipeSync_2\src\features\shots\components\AddVersionCommentPopover.cpp`
  - `AddVersionCommentPopover::setVersionInfo`
  - `AddVersionCommentPopover::submitComment`
  - `AddVersionCommentPopover::insertLocalComment`
  - `AddVersionCommentPopover::onAttachmentButtonClicked`
- `C:\Portable\LGA_PipeSync_2\include\pipesync\AddVersionCommentPopover.h`
  - interfaz del popover de comentario
- `C:\Portable\LGA_PipeSync_2\src\services\VersionCommentService.cpp`
  - `VersionCommentService::addCommentToFlow`
  - parseo de `NOTE_SG_ID`
- `C:\Portable\LGA_PipeSync_2\py_scr\add_version_comment_to_flow.py`
  - `create_note`
  - `upload_attachments`
  - `main`
- `C:\Portable\LGA_PipeSync_2\src\core\config\SpecialUsers.cpp`
  - `SpecialUsers::getRolesForUser`
- `C:\Portable\LGA_PipeSync_2\src\core\config\SecureConfig.cpp`
  - `SecureConfig::getFlowLogin`
  - `SecureConfig::getFlowPermissionGroup`

### Configuracion y DB

- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\SecureConfig_Reader.py`
  - `read_secure_config`
