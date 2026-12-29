---
product: LGA ToolPack
release_repo: legandrop/LGA_ToolPack-for_Nuke
tech_changelog: ChangeLog.md
version_heading: "## v{v}"
platforms: [win, mac]
---
# What's new in LGA ToolPack
<!-- Editable while a version is unpublished. NOT append-only. Published versions are frozen. -->

## Unreleased
- [fixed] Show in Flow, Show Flow Notes y Add Comment encuentran el shot cuando el nombre del script lleva el código del vendor y el del shot no.

## v2.68
- [new] Show Flow Notes, Show in Flow y Download del Media Manager funcionan con ShotSync, y cada proyecto usa su lado, Studio o Client, sin importar cuál estés viendo en la app. Si no se puede saber de cuál es, avisan y no bajan nada. Si todavía usás PipeSync, siguen andando igual.
- [new] Con ShotSync, los artistas también pueden usar Add Comment en Show Flow Notes, en los shots que tienen asignados. La nota es siempre interna.
- [improved] Show Flow Notes muestra también las respuestas de cada comentario, y el título de la ventana dice de qué app salen los datos.
- [fixed] Cancelar la ventana de Write Presets ya no deja pasos en el historial de undo: el primer undo deshace lo último que hiciste en Nuke.
- [fixed] En Write Presets, Naming Segments ya no mete la extensión del archivo original en el nombre del render, así podés incluir el último bloque del nombre sin que aparezca, por ejemplo, un ".mov" en el medio.
- [improved] Collect del Media Manager avisa cuántos archivos y carpetas hay en la carpeta de destino cuando no está vacía, así ves antes de copiar que lo que ya estaba ahí va a aparecer mezclado con lo colectado.
- [fixed][win] El Shift+click de Snapshot Gallery trae FrameRev al frente y con el foco, en vez de abrirlo detrás de Nuke.
- [fixed] Show Flow Notes encuentra los shots cuyo nombre tiene un solo bloque de descripción o una descripción que empieza con un número.

## v2.67
- [improved] Write Presets loads the shot's look files correctly with the OCIO v2 configs that ship with Nuke 17, uses the shot's .cube LUT when there is no .clf, and warns when a look file can't be loaded.
- [improved] Write Presets keeps its follow-up dialogs, including the frame range question and plate selection, near the presets window instead of opening them in the middle of the screen.
- [improved] Write Presets offers to limit new MOV and MXF Writes, including those in chain presets, to the frame range of the TimeClip connected to your EditRef Read, including its start frame or offset and showing the exact first and last frames before you choose.

## v2.66
- [improved] Write Presets' path review window opens where the presets list was, instead of in the middle of the screen.
- [new] Write Presets can now save your own presets: select a Write together with the nodes above it (color transforms, burn-ins, a backdrop) and press Alt+Shift+W, and that whole setup appears at the end of the Shift+W list, ready to paste under any node in any script.
- [new] When you paste one of your own Write Presets, its CDL and LUT nodes load the look files of the shot you are working on, taken from that shot's .amf.
- [new] You can share your own Write Presets: drag one from the Shift+W list to your desktop, a folder or a chat to get it as a .nk file, and drop a .nk from your file browser onto the list to add it to yours. Right-click one to move it to the trash.
- [fixed] Write Presets' preRender + Switch creates an LGA backdrop again, placed above the backdrops already in the Node Graph.
- [fixed] Build Grade, Build Merge, Build RotoBlur, Iteration, Channels Cycle, Rotate Transform and Read to Project no longer act on a node left selected inside a gizmo when nothing is selected in the Node Graph.
- [fixed] With nothing selected, Write Presets creates the Write in the middle of the Node Graph view, instead of always in the same spot and connected to a node inside a gizmo.
- [improved] Media Manager no longer scans unrelated folders when a script is saved outside a shot, so it opens instantly.
- [new] Reset Workspace is now also available in Hiero and Nuke Studio, from a TP menu (Ctrl+Alt+W).
- [improved] Snapshot Gallery's Shift+click opens the snapshot in FrameRev to annotate it, instead of the ShareX image editor that came with HieroTools, so it no longer needs HieroTools. It requires FrameRev 0.265 or later.
- [new][mac] Snapshot Gallery's Shift+click, which opens a snapshot in FrameRev to annotate it, now works on macOS too.
