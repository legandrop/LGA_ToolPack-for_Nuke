"""
____________________________________________________________________

  LGA_ShotSync_Bridge v1.01 | Lega

  De que app y de que edicion (Studio o Client) sale un proyecto, y como
  se le habla a esa app sin abrir su ventana. Lo usan Show Flow Notes,
  Add Comment, Show in Flow y el Download del Media Manager. Sin Qt ni
  nuke: se prueba desde tests/.

  Reglas:
    - Cada lado usa SOLO lo suyo: su base y su perfil. Un mismo shot existe
      en los dos con ids distintos, asi que cruzarlos mandaria una nota a
      otra version.
    - Desde la 1.12 hay una sola ShotSync, y el lado se le pide con
      --context. Las anteriores y PipeSync tienen un ejecutable por lado.
    - En Studio manda ShotSync, despues ShotPipe (su nombre anterior) y
      despues PipeSync: la primera que tenga proyectos. A las otras no se
      les pregunta, porque su base quedo vieja.
    - En Client decide el proyecto, que puede seguir en PipeSync Client.
    - Un proyecto que esta en los dos lados se decide por el disco donde
      esta el archivo. Si no alcanza, BridgeError: no se elige uno, y
      Studio nunca es lo que queda por descarte.

  v1.01: Reconoce el lado Client de la ShotSync unica: antes lo buscaba en un
         ShotSync_Client.exe que ya no existe y todo salia por Studio. El
         Download dice siempre el lado.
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

# `--context` manda de verdad recien desde esta version. Antes, ShotSync.exe
# acepta `--context client` y corre igual en Studio.
CONTEXT_VERSION = (1, 110)

# Desde esta version ShotSync.exe es tambien la app del lado Client.
SINGLE_APP_VERSION = (1, 120)

_SESSION_TTL_SEC = 60.0
_session_cache = {}
# Shots donde el servidor ya dijo que la persona puede comentar.
_open_shots = set()

# Que app, que base y como se la ejecuta. `spec` es la ficha de la edicion;
# `app`, la instalacion. `command` es el binario (en macOS, el de adentro del
# bundle) y `context` el valor de --context, o "" si esa version no lo cumple.
# `problem` es por que no se la puede usar, para mostrarlo, o "" si se puede.
Source = namedtuple("Source", "spec app db_path command context problem")


class BridgeError(RuntimeError):
    """
    Un error para mostrarle a la persona tal cual. `sources` son las apps que
    se miraron, para quien tenga otro camino cuando no hay ShotSync.
    """

    def __init__(self, message, sources=()):
        super(BridgeError, self).__init__(message)
        self.sources = tuple(sources)


class RequestRejected(BridgeError):
    """La app contesto que no. `code` es su error_code."""

    def __init__(self, message, code=""):
        super(RequestRejected, self).__init__(message)
        self.code = code


class ShotNotAllowed(BridgeError):
    """La persona no puede comentar en este shot."""


class NoLocalData(BridgeError):
    """No hay ninguna app instalada con datos en esta maquina."""


class ProjectNotFound(BridgeError):
    """El proyecto no esta en ninguna de las bases que cuentan."""


def label(source):
    """El nombre de la app como se lo muestra: "ShotSync (Client)", "PipeSync Client"."""
    return source.spec.name


def uses_cli(source):
    """True si se le manda por su linea de comandos; False si va a Flow."""
    return source.spec.kind in ("shotsync", "shotpipe")


def reset_cache():
    """Olvida las sesiones consultadas. Para las pruebas."""
    _session_cache.clear()
    _open_shots.clear()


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


def _source(spec, app, home, version=None, problem=""):
    db_path = next(
        (path for path in _db_candidates(spec, app, home) if os.path.isfile(path)), ""
    )
    version = version or _version_tuple(app.version)
    # Sin saber la version, pedirle Studio no hace dano: una vieja ya corre ahi.
    known = version >= CONTEXT_VERSION or (version == (0, 0) and spec.edition == STUDIO)
    context = spec.edition if spec.kind == "shotsync" and known else ""
    return Source(spec, app, db_path, _command_path(spec, app), context, problem)


def _shotsync_version(app, **host):
    """
    La version de esta ShotSync, o (0, 0) si no se sabe. Cada lado anota la suya
    en su registro al abrirse, asi que uno puede haber quedado atrasado; y una
    app encontrada por su carpeta no trae ninguna.
    """
    versions = [_version_tuple(app.version)]
    folder = os.path.normcase(os.path.join(app.install_path, ""))
    registry = apps.registry_directory(**host)
    for spec in (apps.SHOTSYNC_STUDIO, apps.SHOTSYNC_CLIENT):
        entry = apps._read_json(os.path.join(registry, spec.profiles[0] + ".json"))
        executable = os.path.normpath(str(entry.get("executable") or ""))
        if os.path.normcase(os.path.join(executable, "")).startswith(folder):
            versions.append(_version_tuple(entry.get("version")))
    return max(versions)


def installed_sources(system=None, env=None, home=None, resolve=None):
    """
    Las apps instaladas, Studio primero y por prioridad en cada edicion.

    El lado Client de ShotSync es la misma app de Studio desde la 1.12. En una
    anterior es su ShotSync_Client.exe; si no esta, queda igual en la lista,
    con `problem`: sus proyectos existen y no se los puede tomar por Studio.
    """
    host = {"system": system, "env": env, "home": home}
    resolve = resolve or apps.resolve_lga_app
    found = []
    shotsync, version = None, (0, 0)
    for spec in apps.STUDIO_APPS + apps.CLIENT_APPS:
        app = resolve(spec, **host)
        problem = ""
        if spec is apps.SHOTSYNC_STUDIO and app is not None:
            shotsync, version = app, _shotsync_version(app, **host)
        elif spec is apps.SHOTSYNC_CLIENT and shotsync is not None:
            single = version >= SINGLE_APP_VERSION
            if single or app is None:
                app = shotsync
                spec = spec._replace(name="ShotSync (Client)")
                problem = "" if single else (
                    "Client projects need ShotSync 1.12 or later.\n"
                    "Open ShotSync, update it if needed, and try again."
                )
        if app is not None:
            found.append(
                _source(spec, app, home, version if app is shotsync else None, problem)
            )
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


def _profile_path(source, suffix, system=None, env=None, home=None):
    root = apps.registry_directory(system, env=env, home=home)
    return os.path.join(root, source.spec.profiles[0] + suffix)


def _has_config(source, **host):
    return os.path.isfile(_profile_path(source, os.sep + "config.secure", **host))


def _is_used(source, **host):
    """Si en esta PC se uso ese lado: tiene base, configuracion o registro."""
    return (
        bool(source.db_path)
        or _has_config(source, **host)
        or os.path.isfile(_profile_path(source, ".json", **host))
    )


def _work_root(source, system=None, env=None, home=None):
    """
    El disco de trabajo de esta edicion. Vacio en la configuracion, o en un lado
    que nunca se uso, es el disco por defecto de la app: N: en ShotSync Client y
    T: en todas las demas. Devuelve "" si la configuracion falta o no se lee.
    """
    config = _read_profile(source, system, env, home)
    if not isinstance(config, dict):
        if _is_used(source, system=system, env=env, home=home):
            return ""
        config = {}
    section = config.get("App")
    configured = section.get("AltTPath") if isinstance(section, dict) else ""
    if str(configured or "").strip():
        return _normalize_root(configured)
    client_drive = source.spec.kind == "shotsync" and source.spec.edition == CLIENT
    drive = "N" if client_drive else "T"
    if source.app.system == "macos":
        return "/volumes/" + drive.lower()
    return drive.lower() + ":"


def _sides_from_path(file_path, sources, **host):
    """
    `(lados, dudosos)`: en el disco de que lados esta el archivo, y de cuales
    no se pudo saber el disco. Con un disco adentro de otro vale el de adentro.
    """
    path = _normalize_root(file_path)
    longest, sides, unknown = 0, set(), set()
    for source in sources:
        root = _work_root(source, **host)
        if not root:
            unknown.add(source.spec.edition)
        elif path == root or path.startswith(root + "/"):
            if len(root) > longest:
                longest, sides = len(root), set()
            if len(root) == longest:
                sides.add(source.spec.edition)
    return sides, unknown


def _sources_with_drive(installed, with_db):
    """
    Las apps cuyo disco cuenta: las que tienen base y, de un lado sin ninguna,
    las instaladas. Una PipeSync vieja al lado de ShotSync no cuenta.
    """
    sides = {source.spec.edition for source in with_db}
    return with_db + [s for s in installed if s.spec.edition not in sides]


def _preference(env):
    environment = os.environ if env is None else env
    return str(environment.get("LGA_BACKEND_PREFERENCE") or "").strip().lower()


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
    with_db = _sources_that_count(installed, _preference(env))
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

    hits = {}
    for source in with_db:
        edition = source.spec.edition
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

    if len(hits) > 1:
        sides, unknown = _sides_from_path(file_path, hits.values(), **host)
        if unknown or len(sides) != 1:
            raise BridgeError(
                "Project %s is in both %s and %s, and the folder of this file does not "
                "tell which one to use. Check the work drive in the Settings of both apps."
                % (project_name, label(hits[STUDIO]), label(hits[CLIENT]))
            )
        return _usable(hits[sides.pop()])

    # En una sola base. El otro lado se descarta si su base esta y no lo tiene,
    # y el archivo no esta en su disco.
    source = next(iter(hits.values()))
    side = source.spec.edition
    counted = _sources_with_drive(installed, with_db)
    sides, unknown = _sides_from_path(file_path, counted, **host)
    if sides and side not in sides:
        other = next(iter(sides))
        raise BridgeError(
            "This file is on the %s drive, but project %s was only found in %s.\n"
            "Sync the %s side and try again."
            % (other.capitalize(), project_name, label(source), other.capitalize())
        )
    unread = unknown | {
        s.spec.edition for s in counted if not s.db_path and _is_used(s, **host)
    }
    if unread - {side} and sides != {side}:
        raise BridgeError(
            "Project %s was found in %s, but the folder of this file does not tell "
            "whether it is Studio or Client. Open the %s side, sync and try again."
            % (project_name, label(source), (CLIENT if side == STUDIO else STUDIO).capitalize())
        )
    return _usable(source)


def _usable(source):
    if source.problem:
        raise BridgeError(source.problem)
    return source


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
    raise RequestRejected(
        "%s rejected the request:\n%s" % (label(source), detail), code
    )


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


def shot_not_allowed(source):
    """El aviso de que ese shot no es de la persona."""
    name = label(source)
    return ShotNotAllowed(
        "%s does not let you comment on this shot.\n"
        "Artists can comment only on the shots assigned to them.\n"
        "If it was just assigned to you in %s, try again." % (name, name)
    )


def check_shot(source, shot_id, run=None):
    """
    Levanta ShotNotAllowed si el servidor no deja comentar en este shot.

    Pide la lista de versiones del shot, que solo lee y pasa por el mismo
    control que una nota nueva. Asi la regla (quien, y en que shots) es la del
    servidor y no una copia. Cualquier otra falla no dice nada del permiso: se
    deja pasar, y la explica el envio.
    """
    key = (source.command, source.spec.edition, int(shot_id))
    if key in _open_shots:
        return
    try:
        run_command(source, "version.list_for_task", {"shot_id": int(shot_id)}, run=run)
    except RequestRejected as error:
        if error.code == "forbidden":
            raise shot_not_allowed(source)
        return
    except BridgeError:
        return
    _open_shots.add(key)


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
    return {role.strip().lower() for role in str(raw or "").split(",") if role.strip()}


def flow_section(source, system=None, env=None, home=None):
    """La seccion Flow del perfil de ESA edicion de PipeSync."""
    config = _read_profile(source, system, env, home)
    section = config.get("Flow") if isinstance(config, dict) else None
    return section if isinstance(section, dict) else {}


def can_comment(source, system=None, env=None, home=None):
    """
    Si se le ofrece Add Comment. Con ShotSync, siempre: que shots puede
    comentar cada uno lo contesta el servidor (`check_shot`). Con PipeSync,
    solo a un Reviewer.
    """
    if uses_cli(source):
        return True
    raw = flow_section(source, system, env, home).get("SpecialRoles", "")
    return "reviewer" in _split_roles(
        ",".join(raw) if isinstance(raw, (list, tuple)) else raw
    )


# ---------------------------------------------------------------------------
#                       Download del Media Manager
# ---------------------------------------------------------------------------
def _project_from_path(path):
    match = re.search(r"(?:^|[\\/])VFX-([^\\/]+)", str(path or ""), re.IGNORECASE)
    return match.group(1) if match else ""


def _check_filemanagers3_side(side, installed, **host):
    """
    FileManager S3 habilita solo los lados que tienen claves de Wasabi en esta
    PC. Si se le pide otro, usa el que tiene sin avisar: aca se corta antes.
    """
    with_keys = set()
    for source in installed:
        config = _read_profile(source, **host)
        section = config.get("Wasabi") if isinstance(config, dict) else None
        if isinstance(section, dict) and all(
            str(section.get(key) or "").strip() for key in ("AccessKey", "SecretKey")
        ):
            with_keys.add(source.spec.edition)
    if with_keys and side not in with_keys:
        raise BridgeError(
            "FileManager S3 has no Wasabi access for the %s side on this computer.\n"
            "Open that side in ShotSync, sign in and try again.\n"
            "Nothing was requested." % side.capitalize()
        )


def resolve_download(target, paths, system=None, env=None, home=None, resolve=None):
    """
    `(app, context)` con que se bajan estas rutas, sin salir de su lado. El lado
    se dice siempre que se sabe: sin el, la app usaria uno por su cuenta.

    Un proyecto que no esta en ninguna base local se pide en Studio solo si el
    archivo esta en el disco de Studio. En una PC sin ninguna app que trabaje en
    Client no hay lado que confundir, y se pide como siempre.
    """
    host = {"system": system, "env": env, "home": home}
    installed = installed_sources(resolve=resolve, **host)
    if not any(s.spec.edition == CLIENT for s in installed):
        return target.app, None
    counted = _sources_with_drive(
        installed, _sources_that_count(installed, _preference(env))
    )

    chosen = {}
    for path in paths:
        try:
            source = resolve_source(
                _project_from_path(path), path, resolve=resolve, **host
            )
        except (NoLocalData, ProjectNotFound):
            if _sides_from_path(path, counted, **host) != ({STUDIO}, set()):
                raise
            source = None
        chosen[source.spec if source else None] = source
    sides = {s.spec.edition if s else STUDIO for s in chosen.values()}
    if len(sides) > 1:
        raise BridgeError(
            "The selection mixes Studio and Client files. Download them separately.\n"
            "Nothing was requested."
        )
    side = sides.pop() if sides else STUDIO
    for source in chosen.values():
        # Sin la configuracion de Client, FileManager S3 no lo tiene habilitado
        # y contesta por Studio sin avisar.
        if side == CLIENT and not _has_config(source, **host):
            raise BridgeError(
                "%s is not set up on this computer. Open it, sign in and try again.\n"
                "Nothing was requested." % label(source)
            )
    if target.kind == "filemanagers3":
        _check_filemanagers3_side(side, installed, **host)
        return target.app, side
    if side == STUDIO:
        same = (s for s in installed if s.app.executable == target.app.executable)
        return target.app, next((s.context for s in same), "") or None
    if len(chosen) > 1:
        raise BridgeError(
            "The selection mixes projects of %s. Download them separately.\n"
            "Nothing was requested." % " and ".join(sorted(s.name for s in chosen))
        )
    source = next(iter(chosen.values()))
    return source.app, source.context or None
