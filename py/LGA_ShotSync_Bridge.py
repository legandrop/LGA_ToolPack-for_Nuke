"""
____________________________________________________________________

  LGA_ShotSync_Bridge v1.00 | Lega

  De que app y de que edicion (Studio o Client) sale un proyecto, y como
  se le habla a esa app sin abrir su ventana. Lo usan Show Flow Notes,
  Add Comment, Show in Flow y el Download del Media Manager. Sin Qt ni
  nuke: se prueba desde tests/.

  Reglas:
    - Cada edicion usa SOLO lo suyo: su base, su perfil y su ejecutable.
      Un mismo shot existe en los dos lados con ids distintos, asi que
      cruzarlos mandaria una nota a otra version.
    - En Studio manda ShotSync, despues ShotPipe (su nombre anterior) y
      despues PipeSync: la primera que tenga proyectos. A las otras no se
      les pregunta, porque su base quedo vieja.
    - En Client decide el proyecto, que puede seguir en PipeSync Client.
    - Un proyecto que esta en los dos lados se decide por el disco donde
      esta el archivo. Si no alcanza, BridgeError: no se elige uno.

  v1.00: Version inicial.
____________________________________________________________________
"""

import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
from collections import namedtuple
from pathlib import Path

import LGA_MediaManager_download as apps


STUDIO = "studio"
CLIENT = "client"

# Quien puede comentar desde el pack en ShotSync.
REVIEWER_ROLES = frozenset(
    {"reviewer", "reviewer3d", "master", "producer", "coordinator"}
)

# `--context` manda de verdad recien desde esta version. Antes, ShotSync.exe
# acepta `--context client` y corre igual en Studio.
CONTEXT_VERSION = (1, 110)

_SESSION_TTL_SEC = 60.0
_session_cache = {}

# Que app, que base y como se la ejecuta. `spec` es la ficha de la edicion;
# `app`, la instalacion. `command` es el binario (en macOS, el de adentro del
# bundle) y `context` el valor de --context, o "" si esa version no lo cumple.
Source = namedtuple("Source", "spec app db_path command context")


class BridgeError(RuntimeError):
    """
    Un error para mostrarle a la persona tal cual. `sources` son las apps que
    se miraron, para quien tenga otro camino cuando no hay ShotSync.
    """

    def __init__(self, message, sources=()):
        super(BridgeError, self).__init__(message)
        self.sources = tuple(sources)


class NoLocalData(BridgeError):
    """No hay ninguna app instalada con datos en esta maquina."""


class ProjectNotFound(BridgeError):
    """El proyecto no esta en ninguna de las bases que cuentan."""


def label(source):
    """El nombre de la app como se lo muestra: "ShotSync", "PipeSync Client"."""
    return source.spec.name


def uses_cli(source):
    """True si se le manda por su linea de comandos; False si va a Flow."""
    return source.spec.kind in ("shotsync", "shotpipe")


def reset_cache():
    """Olvida las sesiones consultadas. Para las pruebas."""
    _session_cache.clear()


# ---------------------------------------------------------------------------
#                       Instalaciones y bases locales
# ---------------------------------------------------------------------------
def _version_tuple(text):
    """
    (mayor, menor) comparable. El menor se completa a tres cifras: las apps
    pasaron de tres decimales a dos, y 1.10 (= 1.100) es posterior a 1.031.
    """
    match = re.match(r"^\s*v?(\d+)\.(\d{1,3})", str(text or ""))
    if not match:
        return (0, 0)
    return int(match.group(1)), int(match.group(2).ljust(3, "0"))


def _command_path(spec, app):
    """El binario que se ejecuta. En macOS `app.executable` es el bundle."""
    if app.system != "macos":
        return app.executable
    name = os.path.splitext(os.path.basename(app.executable))[0]
    return os.path.join(app.executable, "Contents", "MacOS", name)


def _db_candidates(spec, app, home=None):
    """
    Donde guarda su base esta instalacion (AppPathManager::getCacheDirectory):
    al lado del .exe en Windows, y en Library/Caches en macOS. Un override por
    env puede apuntar a un build, que la guarda un nivel mas arriba.
    """
    if app.system == "windows":
        leaf = "cacheClient" if spec.edition == CLIENT else "cache"
        folders = [os.path.join(app.install_path, leaf)]
        if app.source == "env":
            folders.append(os.path.join(os.path.dirname(app.install_path), leaf))
    else:
        user_home = os.path.expanduser("~" if home is None else home)
        caches = (
            os.path.join(user_home, "Library", "Caches")
            if app.system == "macos"
            else os.path.join(user_home, ".cache")
        )
        folders = [os.path.join(caches, "LGA", spec.profiles[0])]
    return [os.path.join(folder, "pipesync.db") for folder in folders]


def _source(spec, app, home):
    db_path = next(
        (path for path in _db_candidates(spec, app, home) if os.path.isfile(path)), ""
    )
    modern = _version_tuple(app.version) >= CONTEXT_VERSION
    context = spec.edition if spec.kind == "shotsync" and modern else ""
    return Source(spec, app, db_path, _command_path(spec, app), context)


def installed_sources(system=None, env=None, home=None, resolve=None):
    """Las apps instaladas, Studio primero y por prioridad en cada edicion."""
    resolve = resolve or apps.resolve_lga_app
    found = []
    for spec in apps.STUDIO_APPS + apps.CLIENT_APPS:
        app = resolve(spec, system=system, env=env, home=home)
        if app is not None:
            found.append(_source(spec, app, home))
    return found


def _connect_read_only(db_path):
    conn = sqlite3.connect(
        Path(os.path.abspath(db_path)).as_uri() + "?mode=ro", uri=True, timeout=2.0
    )
    conn.row_factory = sqlite3.Row
    return conn


def _has_project(source, project_name=None):
    """
    Si la base de esta app tiene el proyecto o, sin nombre, si tiene alguno.
    Una base que no se puede leer es un error y no un "no": seguir de largo
    mandaria el pedido a otra app.
    """
    query, values = "SELECT 1 FROM projects", ()
    if project_name is not None:
        query += " WHERE LOWER(project_name) = LOWER(?)"
        values = (str(project_name).strip(),)
    try:
        conn = _connect_read_only(source.db_path)
        try:
            return conn.execute(query + " LIMIT 1", values).fetchone() is not None
        finally:
            conn.close()
    except sqlite3.Error as error:
        raise BridgeError(
            "The local database of %s could not be read:\n%s\n%s"
            % (label(source), source.db_path, error)
        )


def _sources_that_count(installed, preference=""):
    """
    Las bases a las que se les pregunta: UNA de Studio y todas las de Client.
    `preference` ("pipesync") cambia cual manda en Studio.
    """
    studio = [s for s in installed if s.db_path and s.spec.edition == STUDIO]
    studio.sort(key=lambda source: source.spec.kind != preference)
    leader = next((s for s in studio if _has_project(s)), studio[0] if studio else None)
    clients = [s for s in installed if s.db_path and s.spec.edition == CLIENT]
    return ([leader] if leader else []) + clients


# ---------------------------------------------------------------------------
#                             Studio o Client
# ---------------------------------------------------------------------------
def _read_profile(source, system=None, env=None, home=None):
    """El config.secure del perfil de ESA edicion, o None si no se pudo leer."""
    from SecureConfig_Reader import read_secure_config

    root = apps.registry_directory(system, env=env, home=home)
    return read_secure_config(source.spec.profiles[0], root)


def _normalize_root(path):
    return re.sub(r"/+", "/", str(path or "").strip().replace("\\", "/")).rstrip("/").lower()


def _work_root(source, system=None, env=None, home=None):
    """
    El disco de trabajo de esta edicion. Vacio en la configuracion es el disco
    por defecto de la app: N: en ShotSync Client y T: en todas las demas.
    Devuelve "" si la configuracion no se pudo leer.
    """
    config = _read_profile(source, system, env, home)
    if not isinstance(config, dict):
        return ""
    section = config.get("App")
    configured = section.get("AltTPath") if isinstance(section, dict) else ""
    if str(configured or "").strip():
        return _normalize_root(configured)
    client_drive = source.spec.kind == "shotsync" and source.spec.edition == CLIENT
    drive = "N" if client_drive else "T"
    if source.app.system == "macos":
        return "/volumes/" + drive.lower()
    return drive.lower() + ":"


def _edition_from_path(file_path, by_edition, **host):
    """La edicion cuyo disco contiene el archivo, o "" si no se puede saber."""
    path = _normalize_root(file_path)
    if not path:
        return ""
    roots = {
        edition: _work_root(source, **host) for edition, source in by_edition.items()
    }
    if len(roots) < 2 or not all(roots.values()):
        return ""
    matches = [
        (len(root), edition)
        for edition, root in roots.items()
        if path == root or path.startswith(root + "/")
    ]
    matches.sort(reverse=True)
    if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
        return ""
    return matches[0][1]


def resolve_source(
    project_name, file_path=None, system=None, env=None, home=None, resolve=None
):
    """
    La app y la edicion de donde sale un proyecto. `file_path` es el script o
    el Read: con el proyecto en los dos lados, su disco dice cual es.

    Levanta BridgeError si no hay ninguna base, si el proyecto no esta en
    ninguna o si no se puede saber de que lado es.
    """
    host = {"system": system, "env": env, "home": home}
    installed = installed_sources(resolve=resolve, **host)
    environment = os.environ if env is None else env
    preference = str(environment.get("LGA_BACKEND_PREFERENCE") or "").strip().lower()
    with_db = _sources_that_count(installed, preference)
    if not with_db:
        if installed:
            raise NoLocalData(
                "%s has no local data yet. Open it, sign in, sync and try again."
                % label(installed[0]),
                installed,
            )
        raise NoLocalData(
            "ShotSync is not installed. Install it, sign in, sync and try again."
        )
    if not project_name:
        raise BridgeError("The project could not be read from the file name.")

    # `editions` es para saber cual es el disco de cada lado, aunque el
    # proyecto falte ahi.
    hits, editions = {}, {}
    for source in with_db:
        edition = source.spec.edition
        editions.setdefault(edition, source)
        if not _has_project(source, project_name):
            continue
        if edition in hits:
            raise BridgeError(
                "Project %s is in both %s and %s, so it is not clear which one to use."
                % (project_name, label(hits[edition]), label(source))
            )
        hits[edition] = source
    if not hits:
        names = " or ".join(label(source) for source in with_db)
        raise ProjectNotFound(
            "Project %s was not found in %s. Sync %s and try again."
            % (project_name, names, label(with_db[0])),
            with_db,
        )

    editions.update(hits)
    side = _edition_from_path(file_path, editions, **host)
    if side in hits:
        return hits[side]
    if side:
        other = next(iter(hits.values()))
        raise BridgeError(
            "This file is on the %s drive, but project %s was only found in %s.\n"
            "Sync %s and try again."
            % (side.capitalize(), project_name, label(other), label(editions[side]))
        )
    if len(hits) == 1:
        return next(iter(hits.values()))
    raise BridgeError(
        "Project %s is in both %s and %s, and the folder of this file does not\n"
        "tell which one to use. Check the work drive in the Settings of both apps."
        % (project_name, label(hits[STUDIO]), label(hits[CLIENT]))
    )


# ---------------------------------------------------------------------------
#                        Linea de comandos de ShotSync
# ---------------------------------------------------------------------------
def _parse_json_stdout(text):
    """El JSON de la respuesta, aunque venga con lineas de log adelante."""
    for candidate in [str(text or "").strip()] + str(text or "").splitlines()[::-1]:
        candidate = candidate.strip()
        if not candidate.startswith("{"):
            continue
        try:
            parsed = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def _run_process(command, timeout):
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return subprocess.run(
        command,
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=apps.clean_environment(),
        **kwargs
    )


def _call(source, arguments, timeout, run=None):
    """
    Ejecuta la app y devuelve su JSON. Toda respuesta que diga en que edicion
    corrio tiene que decir la que se pidio.
    """
    name = label(source)
    command = [source.command] + list(arguments)
    if source.context:
        command += ["--context", source.context]
    try:
        process = (run or _run_process)(command, timeout)
    except subprocess.TimeoutExpired:
        raise BridgeError(
            "%s did not answer in time. Check in %s whether it was done before "
            "trying again." % (name, name)
        )
    except OSError as error:
        raise BridgeError("%s could not be started:\n%s" % (name, error))
    answer = _parse_json_stdout(process.stdout)
    if not answer:
        detail = (process.stderr or process.stdout or "").strip()[-800:]
        raise BridgeError(
            "%s returned an unexpected answer (exit code %s).\n%s"
            % (name, process.returncode, detail)
        )
    ran_in = str(answer.get("context") or "").strip().lower()
    if ran_in and ran_in != source.spec.edition:
        raise BridgeError(
            "%s answered as %s instead of %s. Update ShotSync and try again."
            % (name, ran_in.capitalize(), source.spec.edition.capitalize())
        )
    return answer


def session_info(source, run=None, use_cache=True):
    """
    `--session-info` de esa edicion. Es tambien la comprobacion previa a
    mandar algo: solo lee, y una version vieja que correria en la edicion
    equivocada lo dice aca, antes de escribir nada.
    """
    key = (source.command, source.spec.edition)
    cached = _session_cache.get(key)
    if use_cache and cached and time.monotonic() - cached[0] < _SESSION_TTL_SEC:
        return dict(cached[1])
    info = _call(source, ["--session-info"], 30, run)
    if str(info.get("context") or "").strip().lower() != source.spec.edition:
        raise BridgeError(
            "%s did not say whether it is running as Studio or Client. "
            "Update it and try again." % label(source)
        )
    # Sin sesion no se recuerda: lo normal es que la persona entre y reintente.
    if info.get("has_session"):
        _session_cache[key] = (time.monotonic(), dict(info))
    return info


def require_session(source, run=None):
    """La sesion de esa edicion, o BridgeError si no hay nadie conectado."""
    info = session_info(source, run)
    if not info.get("has_session"):
        name = label(source)
        raise BridgeError("You are not signed in to %s. Open it, sign in and try again." % name)
    return info


def _checked(source, answer):
    if answer.get("ok"):
        return answer
    detail = str(answer.get("error") or answer.get("error_code") or "Unknown error")
    code = str(answer.get("error_code") or "")
    if code and code not in detail:
        detail += " (%s)" % code
    raise BridgeError("%s rejected the request:\n%s" % (label(source), detail))


def run_command(source, action, payload, idempotency_key="", run=None):
    """`--cmd <action>`. El payload va en un archivo: una nota no tiene largo fijo."""
    handle, payload_path = tempfile.mkstemp(prefix="lga_toolpack_", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False)
        arguments = ["--cmd", action, "--payload", payload_path, "--timeout-ms", "60000"]
        if idempotency_key:
            arguments += ["--idempotency-key", idempotency_key]
        # Hasta 20 s para entrar y 60 s para el pedido: cortar antes dejaria
        # la duda de si se mando.
        return _checked(source, _call(source, arguments, 100, run))
    finally:
        os.unlink(payload_path)


def upload_attachment(source, project_id, file_path, run=None):
    """Sube una imagen para una nota y devuelve como se la nombra en el pedido."""
    answer = _checked(
        source,
        _call(
            source,
            [
                "--upload-file",
                os.path.abspath(file_path),
                "--upload-kind",
                "attachment",
                "--payload-json",
                json.dumps({"project_id": int(project_id)}),
            ],
            260,
            run,
        ),
    )
    if not answer.get("r2_key"):
        raise BridgeError("%s did not confirm the upload of %s."
                          % (label(source), os.path.basename(file_path)))
    return {key: answer.get(key) for key in ("r2_key", "filename", "content_type")}


def web_url(source, entity, entity_id, run=None):
    """La pagina web de una task o un shot en ShotSync, del lado que corresponde."""
    base = str(session_info(source, run).get("backend_url") or "").strip().rstrip("/")
    if not base:
        raise BridgeError("%s did not return its web address." % label(source))
    url = "%s/detail/%s/%d" % (base, entity, int(entity_id))
    return url + "?site=client" if source.spec.edition == CLIENT else url


# ---------------------------------------------------------------------------
#                              Persona y roles
# ---------------------------------------------------------------------------
def current_user(source):
    """{user_id, user_login, user_name} de la base local de esa edicion."""
    try:
        conn = _connect_read_only(source.db_path)
        try:
            return {
                row["setting_key"]: row["setting_value"] or ""
                for row in conn.execute(
                    "SELECT setting_key, setting_value FROM app_settings "
                    "WHERE setting_key IN ('user_id', 'user_login', 'user_name')"
                )
            }
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def _split_roles(raw):
    text = str(raw or "").strip()
    try:
        values = json.loads(text) if text.startswith("[") else text.split(",")
    except ValueError:
        values = []
    return {str(value).strip().lower() for value in values if str(value).strip()}


def local_roles(source):
    """
    Los roles de la persona segun `flow_users`, sin ejecutar la app. ShotSync
    los guarda en `roles_json` y ShotPipe en `roles`.
    """
    user = current_user(source)
    stats = os.path.join(os.path.dirname(source.db_path), "pipesync_stats.db")
    if not os.path.isfile(stats):
        return set()
    try:
        conn = _connect_read_only(stats)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(flow_users)")}
            column = next((c for c in ("roles_json", "roles") if c in columns), "")
            if not column:
                return set()
            for field, value in (
                ("user_id", user.get("user_id")),
                ("email", user.get("user_login")),
                ("login", user.get("user_login")),
            ):
                if not value or field not in columns:
                    continue
                row = conn.execute(
                    "SELECT %s FROM flow_users WHERE LOWER(CAST(%s AS TEXT)) = LOWER(?) "
                    "LIMIT 1" % (column, field),
                    (str(value),),
                ).fetchone()
                if row is not None:
                    return _split_roles(row[0])
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return set()


def flow_section(source, system=None, env=None, home=None):
    """La seccion Flow del perfil de ESA edicion de PipeSync."""
    config = _read_profile(source, system, env, home)
    section = config.get("Flow") if isinstance(config, dict) else None
    return section if isinstance(section, dict) else {}


def is_reviewer(source, session=None, system=None, env=None, home=None):
    """
    Si la persona puede comentar. Sin `session` responde solo con lo que hay
    en disco: se llama al abrir la ventana y no puede esperar a la app.
    """
    if not uses_cli(source):
        raw = flow_section(source, system, env, home).get("SpecialRoles", "")
        roles = _split_roles(",".join(raw) if isinstance(raw, (list, tuple)) else raw)
        return "reviewer" in roles
    roles = {str(role).strip().lower() for role in (session or {}).get("roles") or []}
    return bool((roles | local_roles(source)) & REVIEWER_ROLES)


# ---------------------------------------------------------------------------
#                       Download del Media Manager
# ---------------------------------------------------------------------------
def _project_from_path(path):
    match = re.search(r"(?:^|[\\/])VFX-([^\\/]+)", str(path or ""), re.IGNORECASE)
    return match.group(1) if match else ""


def resolve_download(target, paths, system=None, env=None, home=None, resolve=None):
    """
    `(app, context)` con que se bajan estas rutas, sin salir de su lado.

    Un proyecto que no esta en ninguna base local se pide como siempre, con
    la app elegida al abrir: sin base no hay lado client que confundir.
    """
    host = {"system": system, "env": env, "home": home}
    installed = installed_sources(resolve=resolve, **host)
    editions = {s.spec.edition: s for s in installed[::-1] if s.db_path}
    if not any(s.db_path and s.spec.edition == CLIENT for s in installed):
        return target.app, None

    chosen = {}
    for path in paths:
        try:
            source = resolve_source(
                _project_from_path(path), path, resolve=resolve, **host
            )
        except ProjectNotFound:
            if _edition_from_path(path, editions, **host) == CLIENT:
                raise
            source = None
        chosen[source.spec if source else None] = source
    sides = {s.spec.edition if s else STUDIO for s in chosen.values()}
    if len(sides) > 1:
        raise BridgeError(
            "The selection mixes Studio and Client files. Download them separately.\n"
            "Nothing was requested."
        )
    if sides != {CLIENT}:
        return target.app, None
    if target.kind == "filemanagers3":
        return target.app, CLIENT
    if len(chosen) > 1:
        raise BridgeError(
            "The selection mixes projects of %s. Download them separately.\n"
            "Nothing was requested." % " and ".join(sorted(s.name for s in chosen))
        )
    return next(iter(chosen.values())).app, None
