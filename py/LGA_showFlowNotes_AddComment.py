"""
____________________________________________________________________

  LGA_showFlowNotes_AddComment v1.10 | Lega

  Helper para crear comentarios/respuestas en ShotSync o en Flow (cuando
  el proyecto sale de PipeSync) y reflejarlos en la DB local usada por
  LGA_showFlowNotes.

  v1.10: Recibe de que app y de que edicion sale el shot (`Source` de
         LGA_ShotSync_Bridge) y manda ahi: por la linea de comandos de
         ShotSync, o a Flow con las credenciales del perfil de PipeSync de
         ESA edicion. No vuelve a decidirlo por su cuenta. En ShotSync
         comenta quien el servidor deje: un artista, en sus shots. La nota
         es siempre interna. Si el sync ya trajo la nota, no la repite. Desde aca lleva la version de
         LGA_showFlowNotes.
  v1.02: Agrega trazas de diagnostico para imports, lectura de config y envio.
  v1.01: Usa SecureConfig_Reader local del ToolPack para no depender de
         HieroTools instalado/cargado. Refuerza la validacion Reviewer
         tambien en el helper de envio.
____________________________________________________________________
"""

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


def _trace(*parts):
    try:
        log_path = Path(__file__).resolve().parents[1] / "logs" / "LGA_showFlowNotes.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(log_path), "a", encoding="utf-8") as handle:
            handle.write(
                "[AddComment] {}\n".format(" ".join(str(part) for part in parts))
            )
    except Exception:
        pass


_trace("module import started", "file=", __file__)


def _toolpack_py_dir():
    return Path(__file__).resolve().parent


def _ensure_shotgun_api_path():
    shotgun_api_path = _toolpack_py_dir() / "shotgun_api3"
    path_text = str(shotgun_api_path)
    _trace("_ensure_shotgun_api_path", shotgun_api_path, "exists=", shotgun_api_path.exists())
    if shotgun_api_path.exists() and path_text not in sys.path:
        sys.path.insert(0, path_text)
        _trace("inserted shotgun_api3 path")


def _ensure_secure_reader_path():
    toolpack_py_dir = _toolpack_py_dir()
    path_text = str(toolpack_py_dir)
    _trace("_ensure_secure_reader_path", toolpack_py_dir, "exists=", toolpack_py_dir.exists())
    if toolpack_py_dir.exists() and path_text not in sys.path:
        sys.path.insert(0, path_text)
        _trace("inserted toolpack py path")


def _get_bridge():
    _ensure_secure_reader_path()
    import LGA_ShotSync_Bridge as bridge

    return bridge


def _connect_to_flow(source):
    _trace("_connect_to_flow started", "profile=", source.spec.profiles[0])
    bridge = _get_bridge()
    config = bridge.flow_section(source)
    credentials = [str(config.get(key) or "") for key in ("Url", "Login", "Password")]
    if not all(credentials):
        raise bridge.BridgeError(
            "The Flow login of %s could not be read. Check it in the Settings of %s."
            % (bridge.label(source), bridge.label(source))
        )
    _ensure_shotgun_api_path()
    _trace("importing shotgun_api3")
    import shotgun_api3

    return shotgun_api3.Shotgun(
        credentials[0], login=credentials[1], password=credentials[2]
    )


def add_comment_to_flow(
    source,
    project_id,
    version_sg_id,
    user_id,
    content,
    attachment_paths=None,
    progress_callback=None,
    parent_note_id=None,
):
    attachment_paths = attachment_paths or []
    content = (content or "").strip()
    if not content:
        raise ValueError("El comentario esta vacio.")
    if parent_note_id is None and (not project_id or not version_sg_id or not user_id):
        raise ValueError("Faltan ids requeridos para crear la nota en Flow.")
    if parent_note_id is not None and not user_id:
        raise ValueError("Falta user_id para responder la nota en Flow.")

    def progress(percent, message):
        if progress_callback:
            progress_callback(percent, message)

    progress(5, "Conectando con Flow...")
    sg = _connect_to_flow(source)

    progress(20, "Creando respuesta..." if parent_note_id is not None else "Creando nota...")
    if parent_note_id is not None:
        result = sg.create(
            "Reply",
            {
                "entity": {"type": "Note", "id": int(parent_note_id)},
                "content": content,
                "user": {"type": "HumanUser", "id": int(user_id)},
            },
        )
        note_id = result.get("id") if result else None
        if not note_id:
            raise RuntimeError("Flow no devolvio un id valido para la respuesta.")
        progress(100, "Respuesta enviada.")
        return int(note_id)

    note_data = {
        "project": {"type": "Project", "id": int(project_id)},
        "content": content,
        "user": {"type": "HumanUser", "id": int(user_id)},
        "note_links": [{"type": "Version", "id": int(version_sg_id)}],
    }
    result = sg.create("Note", note_data)
    note_id = result.get("id") if result else None
    if not note_id:
        raise RuntimeError("Flow no devolvio un id valido para la nota.")

    valid_paths = [path for path in attachment_paths if path and os.path.exists(path)]
    total = len(valid_paths)
    for index, path in enumerate(valid_paths, start=1):
        progress(
            25 + int((index - 1) * 70 / max(total, 1)),
            f"Subiendo adjunto {index}/{total}...",
        )
        sg.upload("Note", note_id, path)

    progress(100, "Nota enviada.")
    return int(note_id)


def add_comment_to_shotsync(
    source,
    project_id,
    version_sg_id,
    content,
    attachment_paths=None,
    progress_callback=None,
    parent_note_id=None,
    shot_id=None,
    task_id=None,
    request_key="",
    run=None,
):
    """Envia una nota o una respuesta por la linea de comandos de ShotSync."""
    content = (content or "").strip()
    if not content:
        raise ValueError("El comentario esta vacio.")
    if not project_id or not version_sg_id:
        raise ValueError("Faltan project_id o version_sg_id para crear la nota.")
    # El permiso se decide por shot: una nota sin shot_id no se manda.
    if parent_note_id is None and not shot_id:
        raise ValueError("Falta shot_id para crear la nota.")

    def progress(percent, message):
        if progress_callback:
            progress_callback(percent, message)

    bridge = _get_bridge()
    name = bridge.label(source)
    payload = {
        "project_id": int(project_id),
        "version_id": int(version_sg_id),
        "content": content,
        # Siempre interna, la mande quien la mande.
        "client_visible": False,
    }
    if parent_note_id is not None:
        action = "note.reply"
        payload["parent_note_id"] = int(parent_note_id)
    else:
        action = "note.create"
        payload["shot_id"] = int(shot_id)
        if task_id:
            payload["task_id"] = int(task_id)

    paths = list(attachment_paths or [])
    missing = [path for path in paths if not os.path.isfile(path)]
    if missing:
        raise bridge.BridgeError("Attachment not found:\n%s" % "\n".join(missing))
    uploaded = []
    for index, path in enumerate(paths, start=1):
        progress(
            15 + int((index - 1) * 60 / len(paths)),
            f"Subiendo adjunto {index}/{len(paths)}...",
        )
        uploaded.append(bridge.upload_attachment(source, project_id, path, run=run))
    if uploaded:
        payload["attachments"] = uploaded

    progress(85, f"Creando nota en {name}...")
    try:
        answer = bridge.run_command(
            source, action, payload, idempotency_key=request_key, run=run
        )
    except bridge.RequestRejected as error:
        if error.code == "forbidden":
            raise bridge.shot_not_allowed(source)
        raise
    data = answer.get("data") if isinstance(answer.get("data"), dict) else answer
    note_id = data.get("id")
    if not note_id:
        raise bridge.BridgeError("%s did not return the id of the note." % name)
    progress(100, "Nota enviada.")
    return int(note_id)


def insert_local_comment(
    db_path,
    version_db_id,
    version_sg_id,
    note_sg_id,
    content,
    author_name,
    attachment_paths=None,
    created_on=None,
):
    attachment_paths = attachment_paths or []
    created_on = created_on or datetime.now(timezone.utc).astimezone().isoformat(
        sep=" ", timespec="seconds"
    )
    clean_paths = [path for path in attachment_paths if path]
    attachment_info = [
        {
            "id": 0,
            "name": os.path.basename(path),
            "frame": None,
            "url": "",
        }
        for path in clean_paths
    ]
    note_links = [{"type": "Version", "id": int(version_sg_id)}]

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        # El sync en vivo puede haberla traido antes que la respuesta.
        if cur.execute(
            "SELECT 1 FROM version_notes WHERE note_sg_id = ?", (int(note_sg_id),)
        ).fetchone():
            return
        cur.execute(
            """
            INSERT INTO version_notes
              (version_id, note_sg_id, content, created_by, created_on, from_playlist,
               playlist_name, note_links, attachment_info, local_attachment_paths)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(version_db_id),
                int(note_sg_id),
                content,
                author_name or "",
                created_on,
                0,
                "",
                json.dumps(note_links, separators=(",", ":")),
                json.dumps(attachment_info, separators=(",", ":")),
                ";".join(clean_paths),
            ),
        )
        conn.commit()


def insert_local_reply(
    db_path,
    parent_note_sg_id,
    reply_sg_id,
    content,
    author_name,
    parent_note_db_id=None,
    created_on=None,
):
    """Refleja un reply creado en la tabla local `version_note_replies` si existe."""
    created_on = created_on or datetime.now(timezone.utc).astimezone().isoformat(
        sep=" ", timespec="seconds"
    )
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        has_table = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='version_note_replies'"
        ).fetchone()
        if not has_table:
            return False

        local_note_id = parent_note_db_id
        if not local_note_id and parent_note_sg_id is not None:
            row = cur.execute(
                "SELECT id FROM version_notes WHERE note_sg_id = ? LIMIT 1",
                (int(parent_note_sg_id),),
            ).fetchone()
            if row:
                local_note_id = int(row["id"])
        if not local_note_id:
            return False

        cur.execute(
            """
            INSERT INTO version_note_replies
              (version_note_id, reply_sg_id, content, created_by, created_on)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(version_note_id, reply_sg_id) DO UPDATE SET
              content = excluded.content,
              created_by = excluded.created_by,
              created_on = excluded.created_on
            """,
            (
                int(local_note_id),
                int(reply_sg_id),
                content,
                author_name or "",
                created_on,
            ),
        )
        conn.commit()
        return True


def _mirror_local_note(
    db_path,
    version_db_id,
    version_sg_id,
    note_id,
    content,
    author,
    attachment_paths=None,
    parent_note_id=None,
    parent_note_db_id=None,
):
    if not db_path or not os.path.isfile(db_path):
        _trace("local mirror skipped: db_path missing", db_path)
        return False
    try:
        if parent_note_id is not None:
            ok = insert_local_reply(
                db_path,
                parent_note_id,
                note_id,
                content,
                author,
                parent_note_db_id=parent_note_db_id,
            )
            if not ok:
                _trace("local reply mirror skipped: parent note not in DB", parent_note_id)
            return ok
        if version_db_id and version_sg_id:
            insert_local_comment(
                db_path,
                version_db_id,
                version_sg_id,
                note_id,
                content,
                author,
                attachment_paths=attachment_paths or [],
            )
            return True
    except sqlite3.Error as exc:
        _trace("local mirror warning:", repr(exc))
    return False


def submit_comment(
    source,
    version,
    content,
    attachment_paths=None,
    progress_callback=None,
    parent_note_id=None,
    parent_note_db_id=None,
    request_key="",
    run=None,
):
    """
    Manda el comentario a la app y a la edicion de donde salio la version, y
    lo refleja en esa misma base. `version` es la fila que arma
    ShotGridManager.find_shot(): sus ids son de `source` y de nadie mas.
    """
    bridge = _get_bridge()
    name = bridge.label(source)
    project_id = version.get("project_sg_id")
    version_db_id = version.get("version_db_id")
    version_sg_id = version.get("version_sg_id")
    _trace(
        "submit_comment started",
        "app=", name,
        "project_id=", project_id,
        "version_sg_id=", version_sg_id,
        "parent_note_id=", parent_note_id,
    )

    session = None
    if bridge.uses_cli(source):
        if progress_callback:
            progress_callback(5, f"Conectando con {name}...")
        # Comprueba tambien que la app corra en la edicion pedida, antes de
        # mandar nada.
        session = bridge.require_session(source, run=run)
        # Antes de subir adjuntos que quedarian sin nota.
        if version.get("shot_sg_id"):
            bridge.check_shot(source, version["shot_sg_id"], run=run)
    elif not bridge.can_comment(source):
        _trace("submit_comment blocked: current user is not Reviewer")
        raise bridge.BridgeError("Only reviewers can send notes to %s." % name)

    user = bridge.current_user(source)
    author = (
        user.get("user_name")
        or (session or {}).get("person_name")
        or user.get("user_login")
        or ""
    )

    if bridge.uses_cli(source):
        note_id = add_comment_to_shotsync(
            source,
            project_id,
            version_sg_id,
            content,
            attachment_paths=attachment_paths,
            progress_callback=progress_callback,
            parent_note_id=parent_note_id,
            shot_id=version.get("shot_sg_id"),
            task_id=version.get("task_sg_id"),
            request_key=request_key,
            run=run,
        )
    else:
        if not user.get("user_id"):
            raise bridge.BridgeError(
                "Your user is not known yet in %s. Sync it and try again." % name
            )
        note_id = add_comment_to_flow(
            source,
            project_id,
            version_sg_id,
            user["user_id"],
            content,
            attachment_paths=attachment_paths,
            progress_callback=progress_callback,
            parent_note_id=parent_note_id,
        )
    _mirror_local_note(
        source.db_path,
        version_db_id,
        version_sg_id,
        note_id,
        content,
        author,
        attachment_paths=attachment_paths or [],
        parent_note_id=parent_note_id,
        parent_note_db_id=parent_note_db_id,
    )
    return note_id
