"""
_____________________________________________________________________________________________________

  LGA_showInFlow v2.54 | Lega
  Abre la pagina web de la task del shot, en ShotSync o en Flow segun de
  donde salga el proyecto, a partir del nombre del script activo.

  v2.54: Encuentra el shot cuando el script lleva el vendor y el shot no.
  v2.53: Funciona con ShotSync. LGA_ShotSync_Bridge decide de que app y de
         que edicion sale el proyecto. Con ShotSync abre su pagina, sin
         credenciales; con PipeSync Client, el Flow de ese perfil y no el del
         estudio; con PipeSync Studio sigue como antes. Tambien entiende
         scripts con rutas de Windows abiertos en macOS.
  v2.52: El error de main() pasa al helper LGA_UI_MessageBox_ToolPack
         (show_error) con fallback a nuke.message. El aviso de
         credenciales de threaded_function() se queda en nuke.message:
         corre en un hilo secundario y ahi no se puede armar un QDialog.
_____________________________________________________________________________________________________
"""

import os
import sys
import re
import sqlite3
import platform
import webbrowser
import threading
import subprocess
import base64
import binascii

try:
    import nuke
except ImportError:
    nuke = None

# Variable global para controlar el debug
DEBUG = False


def debug_print(*message):
    if DEBUG:
        print(*message)


def _ensure_toolpack_py_path():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    return script_dir


def _get_bridge():
    _ensure_toolpack_py_path()
    import LGA_ShotSync_Bridge as bridge

    return bridge


def _import_shotgun_api3():
    script_dir = _ensure_toolpack_py_path()
    shotgun_api_path = os.path.join(script_dir, "shotgun_api3")
    if shotgun_api_path not in sys.path:
        sys.path.append(shotgun_api_path)
    import shotgun_api3

    return shotgun_api3


def get_user_config_dir():
    """
    Obtiene el directorio de configuracion del usuario segun el sistema operativo.
    Windows: %APPDATA%
    Mac: ~/Library/Application Support
    """
    system = platform.system()
    if system == "Windows":
        config_path = os.getenv("APPDATA")
        if not config_path:
            debug_print("Error: No se pudo encontrar la variable de entorno APPDATA.")
            return None
    elif system == "Darwin":
        config_path = os.path.expanduser("~/Library/Application Support")
    else:
        config_path = os.path.expanduser("~/.config")
        debug_print(
            f"Sistema no reconocido ({system}), usando ~/.config como fallback."
        )

    return config_path


# Constantes para el archivo de configuracion de Flow
CONFIG_FILE_NAME = "ShowInFlow.dat"
CONFIG_URL_KEY = "shotgrid_url"
CONFIG_LOGIN_KEY = "shotgrid_login"
CONFIG_PASSWORD_KEY = "shotgrid_password"


def get_config_path():
    """Devuelve la ruta completa al archivo de configuracion."""
    try:
        user_config_dir = get_user_config_dir()
        if not user_config_dir:
            return None
        config_dir = os.path.join(user_config_dir, "LGA", "ToolPack")
        return os.path.join(config_dir, CONFIG_FILE_NAME)
    except Exception as e:
        debug_print(f"Error al obtener la ruta de configuracion: {e}")
        return None


def ensure_config_exists():
    """
    Asegura que el directorio de configuracion y el archivo .dat existan.
    Si no existen, los crea con valores vacios codificados.
    """
    config_file_path = get_config_path()
    if not config_file_path:
        return

    config_dir = os.path.dirname(config_file_path)

    try:
        if not os.path.exists(config_dir):
            os.makedirs(config_dir)
            debug_print(f"Directorio de configuracion creado: {config_dir}")

        if not os.path.exists(config_file_path):
            empty_encoded = base64.b64encode("".encode("utf-8")).decode("utf-8")
            with open(config_file_path, "w", encoding="utf-8") as configfile:
                configfile.write(f"{empty_encoded}\n")
                configfile.write(f"{empty_encoded}\n")
                configfile.write(f"{empty_encoded}\n")
            debug_print(
                f"Archivo de configuracion creado: {config_file_path}. Por favor, completelo usando LGA_ToolPack_settings."
            )
    except Exception as e:
        debug_print(f"Error al asegurar la configuracion: {e}")


def get_credentials_from_config():
    """
    Lee las credenciales de ShotGrid desde el archivo .dat codificado.
    Devuelve (url, login, password) decodificados o (None, None, None) si hay errores.
    """
    config_file_path = get_config_path()
    if not config_file_path or not os.path.exists(config_file_path):
        debug_print(
            f"Archivo de configuracion (.dat) no encontrado en la ruta esperada: {config_file_path}"
        )
        return None, None, None

    try:
        with open(config_file_path, "r", encoding="utf-8") as configfile:
            lines = configfile.readlines()

        if len(lines) < 3:
            debug_print(
                f"Archivo de configuracion {config_file_path} esta incompleto o corrupto."
            )
            return None, None, None

        sg_url_encoded = lines[0].strip()
        sg_login_encoded = lines[1].strip()
        sg_password_encoded = lines[2].strip()

        sg_url = base64.b64decode(sg_url_encoded).decode("utf-8")
        sg_login = base64.b64decode(sg_login_encoded).decode("utf-8")
        sg_password = base64.b64decode(sg_password_encoded).decode("utf-8")

        if sg_url and sg_login and sg_password:
            return sg_url, sg_login, sg_password
        debug_print(
            f"Una o mas credenciales en {config_file_path} estan vacias (despues de decodificar)."
        )
        return None, None, None

    except (binascii.Error, UnicodeDecodeError) as e:
        debug_print(
            f"Error al decodificar el archivo de configuracion {config_file_path}: {e}"
        )
        return None, None, None
    except Exception as e:
        debug_print(f"Error inesperado al leer la configuracion codificada: {e}")
        return None, None, None


def save_credentials_to_config(url, login, password):
    """
    Guarda las credenciales codificadas en base64 en el archivo .dat.
    Devuelve True si exito, False si falla.
    """
    ensure_config_exists()
    config_file_path = get_config_path()
    if not config_file_path:
        debug_print("No se pudo obtener la ruta del archivo de configuracion.")
        return False
    try:
        url_encoded = base64.b64encode(url.encode("utf-8")).decode("utf-8")
        login_encoded = base64.b64encode(login.encode("utf-8")).decode("utf-8")
        password_encoded = base64.b64encode(password.encode("utf-8")).decode("utf-8")

        lines_to_write = [
            f"{url_encoded}\n",
            f"{login_encoded}\n",
            f"{password_encoded}\n",
        ]
        with open(config_file_path, "w", encoding="utf-8") as configfile:
            configfile.writelines(lines_to_write)
        debug_print(
            "Credenciales de ShowInFlow guardadas de forma segura (writelines)."
        )
        return True
    except Exception as e:
        debug_print(f"Error al guardar la configuracion codificada: {e}")
        return False


__all__ = [
    "get_config_path",
    "ensure_config_exists",
    "get_credentials_from_config",
    "save_credentials_to_config",
    "parse_script_target",
    "find_local_task",
    "resolve_task_url_for_script",
]


# Configuracion de navegador
if platform.system() == "Windows":
    browser_path = "C:/Program Files/Google/Chrome/Application/chrome.exe %s"
elif platform.system() == "Darwin":
    browser_path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
else:
    browser_path = ""

use_default_browser = False


def parse_script_target(file_path):
    """Extrae `(project_name, shot_code, task_name)` desde la ruta o nombre del script."""
    if not file_path or file_path == "Root":
        return None, None, "comp"

    file_name = str(file_path).replace("\\", "/").rsplit("/", 1)[-1]
    _ensure_toolpack_py_path()
    try:
        from LGA_NKS_Flow_NamingUtils import (
            clean_base_name,
            extract_project_name,
            extract_shot_code,
            extract_task_name,
        )

        base_name = clean_base_name(file_name)
        project_name = extract_project_name(base_name)
        shot_code = extract_shot_code(base_name)
        raw_task = (extract_task_name(base_name) or "").strip().lower()
        task_name = raw_task if raw_task in ("comp", "roto", "cleanup") else "comp"
        return project_name, shot_code, task_name
    except Exception:
        pass

    base_name = re.sub(r"_%04d\.nk$", "", file_name)
    base_name = re.sub(r"\.nk$", "", base_name)
    parts = base_name.split("_")
    project_name = parts[0] if parts else ""
    is_simplified_format = (
        len(parts) >= 5
        and parts[4].startswith("v")
        and len(parts[4]) > 1
        and parts[4][1:].isdigit()
    )
    shot_code = "_".join(parts[:3]) if is_simplified_format else "_".join(parts[:5])
    lowered = f"_{base_name.lower()}_"
    task_name = "comp"
    for candidate in ("roto", "cleanup", "comp"):
        if f"_{candidate}_" in lowered:
            task_name = candidate
            break
    return project_name, shot_code, task_name


def find_local_task(db_path, project_name, shot_code, task_name="comp"):
    """
    `("Task", id)` de la task en la base local, `("Shot", id)` si el shot no
    tiene tasks, o None si el shot no esta. Sin la task pedida va la de comp,
    y si tampoco hay, la primera.
    """
    _ensure_toolpack_py_path()
    from LGA_NKS_Flow_NamingUtils import shot_code_candidates

    codes = shot_code_candidates(shot_code)
    with sqlite3.connect(db_path, timeout=2.0) as conn:
        conn.row_factory = sqlite3.Row
        shot = conn.execute(
            """
            SELECT s.id, s.shot_sg_id
            FROM shots s
            JOIN projects p ON s.project_id = p.id
            WHERE LOWER(p.project_name) = LOWER(?)
              AND LOWER(s.shot_name) IN (LOWER(?), LOWER(?))
            ORDER BY LENGTH(s.shot_name) DESC
            LIMIT 1
            """,
            (str(project_name or "").strip(), codes[0], codes[-1]),
        ).fetchone()
        if not shot:
            return None
        tasks = {}
        for row in conn.execute(
            "SELECT task_id, task_type FROM tasks WHERE shot_id = ? ORDER BY id",
            (shot["id"],),
        ):
            if row["task_id"]:
                kind = str(row["task_type"] or "").strip().lower()
                tasks.setdefault(kind, int(row["task_id"]))
    wanted = (task_name or "comp").strip().lower()
    task_id = tasks.get(wanted) or tasks.get("comp") or next(iter(tasks.values()), None)
    if task_id:
        return "Task", task_id
    return ("Shot", int(shot["shot_sg_id"])) if shot["shot_sg_id"] else None


class ShotGridManager:
    def __init__(self, url, login, password):
        shotgun_api3 = _import_shotgun_api3()
        self.sg = shotgun_api3.Shotgun(url, login=login, password=password)

    def find_shot_and_tasks(self, project_name, shot_code):
        debug_print(f"Buscando proyecto: {project_name}, shot: {shot_code}")
        projects = self.sg.find(
            "Project", [["name", "is", project_name]], ["id", "name"]
        )
        if projects:
            project_id = projects[0]["id"]
            debug_print(f"Proyecto encontrado: {project_id}")
            filters = [
                ["project", "is", {"type": "Project", "id": project_id}],
                ["code", "is", shot_code],
            ]
            fields = ["id", "code", "description"]
            shots = self.sg.find("Shot", filters, fields)
            if shots:
                shot_id = shots[0]["id"]
                debug_print(f"Shot encontrado: {shot_id}")
                tasks = self.find_tasks_for_shot(shot_id)
                return shots[0], tasks
            debug_print("No se encontro el shot.")
        else:
            debug_print("No se encontro el proyecto en ShotGrid.")
        return None, None

    def find_tasks_for_shot(self, shot_id):
        debug_print(f"Buscando tareas para el shot: {shot_id}")
        filters = [["entity", "is", {"type": "Shot", "id": shot_id}]]
        fields = ["id", "content", "sg_status_list"]
        tasks = self.sg.find("Task", filters, fields)
        debug_print(f"Tareas encontradas: {tasks}")
        return tasks

    def get_task_url(self, task_id):
        return f"{self.sg.base_url.rstrip('/')}/detail/Task/{task_id}"


def open_url(url):
    if not url:
        return False
    if use_default_browser:
        return webbrowser.open(url)
    return open_url_in_browser(url)


def open_url_in_browser(url):
    if platform.system() == "Darwin":
        try:
            if os.path.exists(browser_path):
                subprocess.run([browser_path, url])
                debug_print(f"Opening {url} in specified browser on macOS...")
                return True
        except Exception as e:
            debug_print(f"Failed to open URL in specified browser on macOS: {e}")
    elif platform.system() == "Windows":
        debug_print("Windows")
        try:
            chrome_exe = browser_path.replace(" %s", "").strip()
            if os.path.exists(chrome_exe):
                webbrowser.get(browser_path).open(url)
                debug_print(f"Opening {url} in specified browser on Windows...")
                return True
        except Exception as e:
            debug_print(f"Failed to open URL in specified browser on Windows: {e}")
    return webbrowser.open(url)


def _flow_studio_task_url(project_name, shot_code, task_name, manager_factory, credentials):
    """La task en el Flow del estudio, con las credenciales de los ajustes del pack."""
    from LGA_ShotSync_Bridge import BridgeError

    if not all(credentials):
        raise BridgeError(
            "Flow login is missing. Fill in the Show in Flow section of the\n"
            "ToolPack settings and try again."
        )
    manager = manager_factory(*credentials)
    shot, tasks = manager.find_shot_and_tasks(project_name, shot_code)
    if not shot:
        raise BridgeError("Shot %s was not found in Flow." % shot_code)
    by_name = {}
    for task in tasks or []:
        by_name.setdefault(str(task.get("content") or "").strip().lower(), task)
    chosen = by_name.get(task_name.lower()) or by_name.get("comp")
    if not chosen:
        raise BridgeError("Shot %s has no %s task in Flow." % (shot_code, task_name))
    return manager.get_task_url(chosen["id"])


def resolve_task_url_for_script(
    file_path,
    flow_manager_factory=None,
    credentials_provider=None,
    run=None,
    system=None,
    env=None,
    home=None,
    resolve=None,
):
    """
    La URL a abrir para un script de Nuke. Levanta BridgeError, con el motivo
    para mostrarle a la persona, si no hay una.
    """
    bridge = _get_bridge()
    project_name, shot_code, task_name = parse_script_target(file_path)
    if not project_name or not shot_code:
        raise bridge.BridgeError("Open a shot script first.")

    host = {"system": system, "env": env, "home": home}
    try:
        source = bridge.resolve_source(project_name, file_path, resolve=resolve, **host)
    except (bridge.NoLocalData, bridge.ProjectNotFound) as error:
        # Con solo PipeSync Studio, o sin ninguna app, queda el Flow del
        # estudio: no necesita una base local y es como anduvo siempre. Con
        # ShotSync o una edicion Client, abrir ese Flow seria otro lado.
        if any(
            bridge.uses_cli(s) or s.spec.edition == bridge.CLIENT for s in error.sources
        ):
            raise
        source = None

    if source is None or (
        source.spec.kind == "pipesync" and source.spec.edition == bridge.STUDIO
    ):
        return _flow_studio_task_url(
            project_name,
            shot_code,
            task_name,
            flow_manager_factory or ShotGridManager,
            (credentials_provider or get_credentials_from_config)(),
        )

    found = find_local_task(source.db_path, project_name, shot_code, task_name)
    name = bridge.label(source)
    if not found:
        raise bridge.BridgeError(
            "Shot %s was not found in %s. Sync %s and try again."
            % (shot_code, name, name)
        )
    if bridge.uses_cli(source):
        return bridge.web_url(source, found[0], found[1], run=run)
    # PipeSync Client: su Flow no es el del estudio.
    flow_url = str(bridge.flow_section(source, **host).get("Url") or "").strip()
    if not flow_url:
        raise bridge.BridgeError(
            "The Flow address of %s could not be read. Check it in its Settings." % name
        )
    return "%s/detail/%s/%d" % ((flow_url.rstrip("/"),) + found)


def threaded_function():
    """Resuelve y abre la pagina. Devuelve el error para mostrar, o None."""
    if nuke is None:
        return "Nuke no esta disponible."
    ensure_config_exists()
    file_path = nuke.root().name()
    if not file_path or file_path == "Root":
        debug_print("No se encontro un script activo en Nuke.")
        return None

    try:
        url = resolve_task_url_for_script(file_path)
    except _get_bridge().BridgeError as error:
        return str(error)
    except Exception as e:
        debug_print(f"Error detallado: {e}")
        if type(e).__name__ == "AuthenticationFault":
            return (
                "Flow rejected the login. Check it in the Show in Flow section\n"
                "of the ToolPack settings."
            )
        return f"Show in Flow failed: {e}"
    open_url(url)
    return None


def main():
    result_container = {}

    def run_in_thread():
        result_container["error"] = threaded_function()

    thread = threading.Thread(target=run_in_thread)
    thread.start()
    thread.join()

    error_message = result_container.get("error")
    if error_message:
        try:
            from LGA_UI_MessageBox_ToolPack import show_error

            show_error(None, "Show in Flow", error_message)
        except Exception:
            if nuke is not None:
                nuke.message(error_message)


if __name__ == "__main__":
    main()
