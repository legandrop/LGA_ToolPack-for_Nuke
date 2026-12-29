"""
____________________________________________________________________

  LGA_showFlowNotes v1.11 | Lega

  Muestra informacion del shot y notas/versiones desde la DB local de
  ShotSync o PipeSync, la que corresponda al proyecto y a la edicion.
  El shot se determina priorizando un nodo Read seleccionado en Nuke.
  Si no hay Read seleccionado, usa el nombre del script abierto.
  Si el nombre incluye _roto_ o _cleanup_, usa esa task. Si no, usa comp.

  Modulos de esta tool:
    LGA_showFlowNotes.py             <- este, el principal
    LGA_showFlowNotes_AddComment.py
    LGA_ShotSync_Bridge.py           de que app sale el shot (compartido
                                     con Show in Flow y Media Manager)

  v1.11: Encuentra el shot cuando el render lleva el vendor y el shot no.
  v1.10: Funciona con ShotSync: LGA_ShotSync_Bridge decide de que app y de
         que edicion (Studio o Client) sale el proyecto, sin rutas fijas, y
         el titulo de la ventana dice cual es. Muestra las respuestas de
         cada nota y no repite adjuntos. Con ShotSync, Add Comment aparece
         para todos y avisa al abrirse si el shot no es de la persona.
  v1.09: Se elimina el desvio al Shot Info del Playlist Panel de HieroTools,
         copiado de LGA_NKS_Flow_Shot_info: nadie lo llamaba, importaba un
         modulo de otro repo y ese panel ya no existe.
  v1.08: COLORS y SHOT_INFO_QSS migran al modulo de estilo
         LGA_UI_Style_ToolPack, con los mismos mapeos que la ventana
         hermana de HieroTools (LGA_NKS_Flow_Shot_info v1.97). Los
         carteles pasan al helper LGA_UI_MessageBox_ToolPack y los
         nuke.message caen a helper con fallback.
  v1.03: Usa dependencias locales del ToolPack para naming y configuracion
         segura, evitando depender de HieroTools instalado/cargado.
  v1.04: Normaliza el log a LGA_ToolPack/logs/LGA_showFlowNotes.log y
         registra fallos tempranos de imports/main para diagnostico.
  v1.05: Agrega trazas top-level alrededor de imports locales para detectar
         fallos antes de main().
  v1.06: Corrige carga de colores de usuarios sin depender de NUKE_DIR y
         expone show_flow_notes() como entrada explicita.
  v1.07: La config de colores de usuarios se lee solo desde HieroTools,
         resuelta de forma relativa a .nuke; si no existe usa defaults.
____________________________________________________________________

"""

import os
import re
import json
import sys
import sqlite3
import subprocess
import platform
import logging
import queue
import time
import uuid
from datetime import datetime, timezone
from logging.handlers import QueueHandler, QueueListener
from pathlib import Path
try:
    import nuke
except ImportError:
    nuke = None

try:
    from LGA_QtAdapter_ToolPack import QtWidgets, QtGui, QtCore, QApplication
    from LGA_UI_Style_ToolPack import Style as UIStyleSheets, Color as UIColor
    from LGA_UI_MessageBox_ToolPack import show_warning, show_error
    HAS_QT = True
except ImportError:
    QtWidgets = QtGui = QtCore = QApplication = None
    UIStyleSheets = UIColor = show_warning = show_error = None
    HAS_QT = False

if HAS_QT:
    # Usar directamente las clases del adapter (ya manejan compatibilidad PySide2/6)
    QCoreApplication = QApplication  # Para compatibilidad
    Qt = QtCore.Qt
    QShortcut = getattr(QtGui, "QShortcut", getattr(QtWidgets, "QShortcut", None))
    QSize = QtCore.QSize
    Signal = QtCore.Signal
    QFontMetrics = QtGui.QFontMetrics
    QKeySequence = QtGui.QKeySequence
    QPixmap = QtGui.QPixmap
    QCursor = QtGui.QCursor
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QTextEdit = QtWidgets.QTextEdit
    QScrollArea = QtWidgets.QScrollArea
    QLabel = QtWidgets.QLabel
    QFrame = QtWidgets.QFrame
    QPushButton = QtWidgets.QPushButton
    QSizePolicy = QtWidgets.QSizePolicy
    QDialog = QtWidgets.QDialog
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QIcon = QtGui.QIcon
    QColor = QtGui.QColor
else:
    QCoreApplication = None
    Qt = QShortcut = QSize = QFontMetrics = QKeySequence = None
    QPixmap = QCursor = QWidget = QVBoxLayout = QHBoxLayout = QTextEdit = None
    QScrollArea = QLabel = QFrame = QPushButton = QSizePolicy = None
    QDialog = QFileDialog = QMessageBox = QIcon = QColor = None

    def Signal(*_args, **_kwargs):  # pragma: no cover - solo sin Qt
        return None


_QLabelBase = QLabel if HAS_QT else object
_QWidgetBase = QWidget if HAS_QT else object
_QPushButtonBase = QPushButton if HAS_QT else object
_QThreadBase = QtCore.QThread if HAS_QT else object
_QDialogBase = QDialog if HAS_QT else object

DEBUG = True
DEBUG_CONSOLE = False
DEBUG_LOG = True

script_start_time = None
debug_log_listener = None


class RelativeTimeFormatter(logging.Formatter):
    """Formatter que incluye tiempo relativo desde el inicio del script."""

    def format(self, record):
        global script_start_time
        if script_start_time is None:
            script_start_time = record.created
        relative_time = record.created - script_start_time
        record.relative_time = f"{relative_time:.3f}s"
        return super().format(record)


def setup_debug_logging(script_name="LGA_showFlowNotes"):
    """Configura el logging para escribir solo en archivo."""
    global debug_log_listener

    log_filename = f"{script_name}.log"
    log_file_path = os.path.join(os.path.dirname(__file__), "..", "logs", log_filename)
    log_file_path = os.path.normpath(log_file_path)

    os.makedirs(os.path.dirname(log_file_path), exist_ok=True)

    try:
        with open(log_file_path, "w", encoding="utf-8") as handle:
            handle.write(f"Fecha: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    except Exception:
        pass

    logger_name = f"{script_name.lower()}_logger"
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    if logger.handlers:
        logger.handlers.clear()

    file_handler = logging.FileHandler(log_file_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    formatter = RelativeTimeFormatter("[%(relative_time)s] %(message)s")
    file_handler.setFormatter(formatter)

    log_queue = queue.Queue()
    queue_handler = QueueHandler(log_queue)
    queue_handler.setLevel(logging.DEBUG)
    logger.addHandler(queue_handler)

    if debug_log_listener:
        try:
            debug_log_listener.stop()
        except Exception:
            pass

    debug_log_listener = QueueListener(
        log_queue, file_handler, respect_handler_level=True
    )
    debug_log_listener.daemon = True
    debug_log_listener.start()

    return logger


debug_logger = setup_debug_logging(script_name="LGA_showFlowNotes")


def debug_print(*message, level="info"):
    """Loggea por defecto a archivo y opcionalmente a consola."""
    global script_start_time

    msg = " ".join(str(arg) for arg in message)

    if DEBUG and DEBUG_LOG:
        if script_start_time is None:
            script_start_time = time.time()
        if level == "debug":
            debug_logger.debug(msg)
        elif level == "warning":
            debug_logger.warning(msg)
        elif level == "error":
            debug_logger.error(msg)
        else:
            debug_logger.info(msg)

    if DEBUG and DEBUG_CONSOLE:
        if script_start_time is None:
            script_start_time = time.time()
        relative_time = time.time() - script_start_time
        print(f"[{relative_time:.3f}s] {msg}")


debug_print("LGA_showFlowNotes module import started.")
debug_print("LGA_showFlowNotes file:", __file__)
debug_print("sys.path head:", sys.path[:8])

debug_print("Preparing local ToolPack dependency path.")
toolpack_py_dir = Path(__file__).resolve().parent
debug_print("toolpack_py_dir:", toolpack_py_dir)
if str(toolpack_py_dir) not in sys.path:
    sys.path.insert(0, str(toolpack_py_dir))
    debug_print("Inserted toolpack_py_dir into sys.path.")
else:
    debug_print("toolpack_py_dir already present in sys.path.")

import LGA_ShotSync_Bridge as ShotSyncBridge

try:
    import LGA_showFlowNotes_AddComment as AddCommentHelper
    debug_print("LGA_showFlowNotes_AddComment import OK.")
except Exception as exc:
    AddCommentHelper = None
    debug_print("Error importando LGA_showFlowNotes_AddComment:", str(exc), level="error")

debug_print("Importing LGA_NKS_Flow_NamingUtils.")
try:
    from LGA_NKS_Flow_NamingUtils import (
        extract_shot_code,
        shot_code_candidates,
        extract_project_name,
        clean_base_name,
        extract_task_name,
    )
    debug_print("LGA_NKS_Flow_NamingUtils import OK.")
except Exception as exc:
    debug_print("Error importing LGA_NKS_Flow_NamingUtils:", repr(exc), level="error")
    raise

# Importar módulo utilitario para obtener clips
utils_path = None
HAS_CLIP_UTILS = False
if False:
    try:
        sys.path.insert(0, str(utils_path))
        from LGA_NKS_Shared.LGA_NKS_GetClip import get_clip_to_process, get_selected_clips
        from LGA_NKS_Shared import LGA_NKS_GetClip as clip_utils
        from LGA_NKS_Shared.LGA_NKS_TaskSelectionDialog import (
            resolve_task_at_playhead,
            track_for_task,
        )
        HAS_CLIP_UTILS = True
    except ImportError as e:
        debug_print(f"Error importando módulo LGA_NKS_GetClip: {e}")

debug_print("Top-level dependency imports completed. HAS_CLIP_UTILS=", HAS_CLIP_UTILS)


# Umbral (en segundos) para considerar que una nota fue auto-generada al subir
# una version desde PipeSync. Si la nota tiene mismo autor y mismo contenido
# que la descripcion de la version, y se creo dentro de este umbral, se descarta.
VERSION_DUPLICATE_NOTE_WINDOW_SECONDS = 600


# --------------------------------------------------------------------------- #
# Paleta y QSS. Era un port directo de PipeSync 2 (mainwindow.cpp +
# flow_notes.qss); ahora los valores salen del modulo de estilo del pack
# (LGA_UI_Style_ToolPack), con los mismos mapeos que la ventana hermana de
# HieroTools (LGA_NKS_Flow_Shot_info). Fondos con la jerarquia del pack
# (WINDOW abajo, SURFACE para las cajas) y el header de version en el violeta
# de la marca (ACCENT). La pastilla ambar de attachment es informacion, no
# estilo: queda a mano.
if HAS_QT:
    COLORS = {
        "bg_principal": UIColor.WINDOW,  # sin uso en el QSS; se conserva la clave
        "bg_popover": UIColor.WINDOW,
        "bg_version_container": UIColor.SURFACE,
        "bg_version_header": UIColor.ACCENT,
        "border_principal": UIColor.BORDER,
        "border_strong": UIColor.BORDER_STRONG,
        "border_hover": UIColor.BORDER_HOVER,
        "hover_bg": UIColor.SURFACE_HOVER,
        # Scrollbars: mismo mapa que Style.SCROLLBAR (track al fondo de la
        # ventana, manija en BORDER_STRONG).
        "scroll_track": UIColor.WINDOW,
        "scroll_handle": UIColor.BORDER_STRONG,
        "scroll_handle_hover": UIColor.BORDER_HOVER,
        "txt_principal": UIColor.TEXT,
        # Los tres siguientes viven SOLO en el header de version, que ahora es
        # ACCENT: el numero fuerte va en el blanco sobre acento.
        "txt_principal_strong": UIColor.TEXT_ON_COLOR,
        "txt_secundario": UIColor.TEXT,
        "txt_subtle": UIColor.TEXT_STRONG,
        "txt_desc_title": UIColor.TEXT_STRONG,
        "txt_desc_meta": UIColor.TEXT,
        "txt_body": UIColor.TEXT,
        # --- data semantica: NO migrar -----------------------------------------
        "attachment_label_bg": "#2D2A26",
        "attachment_label_fg": "#8B7355",
    }

    SHOT_INFO_QSS = """
QWidget#flowNotesContentWidget {
    background-color: %(bg_popover)s;
}
QWidget#flowNotesHeaderWidget {
    background-color: %(bg_popover)s;
    border-bottom: 1px solid %(border_principal)s;
}
QDialog#flowAddCommentDialog {
    background-color: %(bg_popover)s;
}
QLabel#flowNotesTitle {
    color: %(txt_principal)s;
    font-family: "Segoe UI", "Inter", Arial, Helvetica, sans-serif;
    font-weight: 500;
    font-size: 18px;
    background-color: transparent;
}
QScrollArea#flowNotesScrollArea {
    background-color: transparent;
    border: none;
}
QWidget#flowNotesScrollContent {
    background-color: transparent;
}
QScrollArea#flowNotesScrollArea QScrollBar:vertical {
    background-color: %(scroll_track)s; width: 8px; margin: 0px; border-radius: 4px;
}
QScrollArea#flowNotesScrollArea QScrollBar::handle:vertical {
    background-color: %(scroll_handle)s; min-height: 30px; border-radius: 4px;
}
QScrollArea#flowNotesScrollArea QScrollBar::handle:vertical:hover {
    background-color: %(scroll_handle_hover)s;
}
QScrollArea#flowNotesScrollArea QScrollBar::add-line:vertical,
QScrollArea#flowNotesScrollArea QScrollBar::sub-line:vertical {
    height: 0px; background: none;
}
QWidget#flowVersionContainer {
    background-color: %(bg_version_container)s;
    border: 1px solid %(border_principal)s;
    border-radius: 6px;
}
QWidget#flowVersionHeader {
    background-color: %(bg_version_header)s;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QLabel#flowVersionInfo {
    background-color: transparent; font-size: 14px; font-weight: 500;
}
QLabel#flowVersionTimeLogged {
    background-color: transparent; font-size: 13px; font-weight: 400;
}
QPushButton#flowVersionAddCommentButton {
    background-color: %(bg_popover)s;
    color: %(txt_subtle)s;
    border: 1px solid %(border_strong)s;
    border-radius: 4px;
    padding: 3px 10px;
    font-size: 12px;
}
QPushButton#flowVersionAddCommentButton:hover {
    background-color: %(hover_bg)s;
    border-color: %(border_hover)s;
}
QPushButton#flowVersionAddCommentButton:disabled {
    color: %(txt_principal)s;
    border-color: %(border_principal)s;
}
QLabel#flowVersionDescriptionTitle,
QLabel#flowVersionDescriptionContent {
    background-color: transparent; font-size: 14px; border: none; padding: 4px 0px;
}
QWidget#flowVersionCommentsContainer {
    background-color: transparent; border-radius: 4px;
}
QWidget#flowVersionComment { background-color: transparent; }
QFrame#flowCommentSeparator {
    color: %(border_principal)s;
    background-color: %(border_principal)s;
    border: none; max-height: 1px;
}
QLabel#flowVersionCommentHeader {
    background-color: transparent; padding-top: 4px;
    font-size: 14px; font-weight: 400;
}
QLabel#flowVersionCommentContent {
    background-color: transparent; color: %(txt_body)s; font-size: 14px;
    border: none; padding: 0; margin: 0;
}
QLabel#flowVersionCommentAttachment {
    color: %(attachment_label_fg)s;
    background-color: %(attachment_label_bg)s;
    border-radius: 0px; font-size: 13px;
}
QPushButton#flowVersionCommentThumbnail {
    border: 2px solid %(border_strong)s; border-radius: 8px;
    background-color: transparent; padding: 2px;
}
    QPushButton#flowVersionCommentThumbnail:hover {
        border-color: %(border_hover)s; background-color: %(hover_bg)s;
    }
    """ % COLORS
else:
    COLORS = {}
    SHOT_INFO_QSS = ""


# --------------------------------------------------------------------------- #
# Formato de fechas (port de DateUtils::formatFriendlyDate de PipeSync 2)
# --------------------------------------------------------------------------- #
_MONTHS_SHORT = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic",
}


def _format_friendly_date(dt, include_time=False):
    """Reproduce DateUtils::formatFriendlyDate del PipeSync C++."""
    if dt is None:
        return "Fecha desconocida"
    today = datetime.now(dt.tzinfo).date() if dt.tzinfo else datetime.now().date()
    date_day = dt.date()
    days_diff = (today - date_day).days

    if days_diff > 0:
        if days_diff == 1:
            out = "Ayer"
        elif days_diff <= 15:
            out = f"Hace {days_diff} dias"
        elif date_day.year == today.year:
            out = f"{date_day.day} {_MONTHS_SHORT[date_day.month]}"
        else:
            out = f"{date_day.day} {_MONTHS_SHORT[date_day.month]} {date_day.year % 100}"
    elif days_diff == 0:
        out = "Hoy"
    else:
        d = -days_diff
        if d == 1:
            out = "Manana"
        elif d == 2:
            out = "Pasado manana"
        elif d <= 15:
            out = f"Dentro de {d} dias"
        elif date_day.year == today.year:
            out = f"{date_day.day} {_MONTHS_SHORT[date_day.month]}"
        else:
            out = f"{date_day.day} {_MONTHS_SHORT[date_day.month]} {date_day.year % 100}"

    if include_time:
        out += f" a las {dt.strftime('%H:%M')}"
    return out


def _format_logged_time(minutes):
    """Reproduce el formato de Time logged de PipeSync (8h = 1 dia)."""
    if not minutes or minutes <= 0:
        return ""
    days = minutes / (8.0 * 60.0)
    if days >= 1.0:
        return f"{days:.1f}d"
    hours = minutes / 60.0
    return f"{hours:.1f}h"


def _html_escape(text):
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# --------------------------------------------------------------------------- #
# Colores de autores en notas (port de ShotCard_UI.cpp / getAssigneeReadableTextColor)
# --------------------------------------------------------------------------- #
_FALLBACK_USER_COLORS = {
    "lega pugliese":     "#50214A",
    "sebas romano":      "#4A2D3C",
    "mariel falco":      "#3C3809",
    "patricio barreiro": "#114829",
    "matias moretti":    "#291148",
    "ignacio jamilis":   "#481111",
}
_USER_COLOR_FEDE_BLESA = "#b084ff"
_USER_COLOR_UNKNOWN    = "#d6c94a"


def _load_user_colors_from_json():
    """Carga colores desde LGA_NKS_Flow_Users.json (mismo archivo que el panel Assignee)."""
    colors = {}
    try:
        nuke_dir = Path(__file__).resolve().parents[2]
        json_path = nuke_dir / "Python" / "Startup" / "LGA_HieroTools" / "LGA_NKS_Flow_Users.json"
        debug_print("User color config path:", json_path or "not found")
        if not json_path.exists():
            debug_print("User color config not found; using fallback colors.")
            return colors

        with open(json_path, encoding="utf-8") as fh:
            data = json.load(fh)
        for entry in data.get("users", []):
            name   = (entry.get("name")        or "").strip()
            wasabi = (entry.get("wasabi_user")  or "").strip()
            hex_c  = (entry.get("color")        or "").strip()
            if not hex_c or not hex_c.startswith("#"):
                continue
            if name:
                colors[name.casefold()] = hex_c
            if wasabi:
                colors[wasabi.casefold()] = hex_c
    except Exception as exc:
        debug_print(f"Error cargando LGA_NKS_Flow_Users.json: {exc}", level="warning")
    return colors


# Cargar una sola vez al importar el modulo
_USER_COLORS = _load_user_colors_from_json()


def _get_user_text_color(user_name):
    """Devuelve color CSS legible para un autor (port de getAssigneeReadableTextColor).

    Reglas:
    - Fede Blesa: siempre #b084ff.
    - Buscar en JSON; si no, en fallback hardcodeado.
    - Si no se encuentra: amarillo #d6c94a.
    - El color base se aclara iterativamente hasta brillo percibido >= 155.
    """
    if not user_name:
        return _USER_COLOR_UNKNOWN
    normalized = user_name.strip().casefold()
    if normalized == "fede blesa":
        return _USER_COLOR_FEDE_BLESA
    base_hex = _USER_COLORS.get(normalized) or _FALLBACK_USER_COLORS.get(normalized)
    if not base_hex:
        return _USER_COLOR_UNKNOWN
    if not HAS_QT or QColor is None:
        return base_hex
    color = QColor(base_hex)
    if not color.isValid():
        return _USER_COLOR_UNKNOWN
    for _ in range(50):
        brightness = (color.red() * 299 + color.green() * 587 + color.blue() * 114) // 1000
        if brightness >= 155:
            break
        color = color.lighter(118)
        if color.red() >= 245 and color.green() >= 245 and color.blue() >= 245:
            break
    return color.name()


def _user_name_span(user_name):
    """Nombre de usuario coloreado como <span> HTML (port de userColorSpan() de C++)."""
    safe = _html_escape((user_name or "").strip())
    if not safe:
        return ""
    return f"<span style='color: {_get_user_text_color(user_name)};'>{safe}</span>"


def _parse_pipesync_datetime(value):
    """Parsea el formato de fecha de pipesync.db ('YYYY-MM-DD HH:MM:SS[+/-HH:MM]').

    Retorna un datetime con tzinfo o None si no se puede parsear.
    """
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    # SQLite suele guardar 'YYYY-MM-DD HH:MM:SS-03:00'. fromisoformat necesita 'T'.
    iso = text.replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        try:
            dt = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _is_version_upload_duplicate_note(note, version_description, version_created_by, version_created_on):
    """Detecta si una nota es la auto-generada por PipeSync al subir la version.

    Se considera duplicada cuando:
    - Mismo autor que la version.
    - Contenido (trim) igual a la descripcion de la version.
    - Fecha dentro de VERSION_DUPLICATE_NOTE_WINDOW_SECONDS respecto de la version.
    """
    note_user = (note["created_by"] or "").strip()
    version_user = (version_created_by or "").strip()
    if not note_user or note_user != version_user:
        return False

    note_text = (note["content"] or "").strip()
    desc_text = (version_description or "").strip()
    if not note_text or not desc_text or note_text != desc_text:
        return False

    note_dt = _parse_pipesync_datetime(note["created_on"])
    version_dt = _parse_pipesync_datetime(version_created_on)
    if not note_dt or not version_dt:
        # Si falta fecha pero coinciden autor y contenido, lo tratamos como duplicado.
        return True

    delta = abs((note_dt - version_dt).total_seconds())
    return delta <= VERSION_DUPLICATE_NOTE_WINDOW_SECONDS


def extract_frame_from_filename(filename):
    """
    Extrae el numero de frame de un nombre de archivo de attachment.
    Los archivos siguen el patron: {shot_name}_{task_name}_v{version_number}_{frame_number}[_{counter}].{extension}
    Retorna el numero de frame o "---" si no encuentra
    """
    try:
        # Obtener solo el nombre sin extension
        name_without_ext = os.path.splitext(os.path.basename(filename))[0]
        debug_print(f"Extrayendo frame de: {name_without_ext}")

        # Separar por guiones bajos
        parts = name_without_ext.split("_")

        # Patron 1: Buscar despues de v{numero} debe venir el frame
        for i, part in enumerate(parts):
            if part.lower().startswith("v") and len(part) > 1 and part[1:].isdigit():
                # Encontramos la version, el siguiente elemento deberia ser el frame
                if i + 1 < len(parts) and parts[i + 1].isdigit():
                    frame_number = parts[i + 1]
                    debug_print(f"Frame encontrado (patron v_frame): {frame_number}")
                    return frame_number

        # Patron 2: Buscar cualquier parte que sea solo numeros y tenga 2-4 digitos (frame range tipico)
        for part in parts:
            if part.isdigit() and 2 <= len(part) <= 4:
                debug_print(f"Frame encontrado (patron numerico): {part}")
                return part

        # Patron 3: Buscar numeros al final del nombre
        if parts and parts[-1].isdigit():
            debug_print(f"Frame encontrado (final): {parts[-1]}")
            return parts[-1]

        debug_print("No se encontro numero de frame en el nombre del archivo")
        return "---"

    except Exception as e:
        debug_print(f"Error al extraer frame: {e}")
        return "---"


class ThumbnailWidget(_QLabelBase):
    """Widget personalizado para mostrar un thumbnail clickeable"""

    def __init__(self, image_path, thumbnail_size=80):
        super().__init__()
        self.image_path = image_path
        self.thumbnail_size = thumbnail_size
        self.original_pixmap = None
        self.load_image()
        self.update_size()
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setStyleSheet(
            f"""
            QLabel {{
                border: 0px solid {UIColor.BORDER_STRONG};
                background-color: {UIColor.SURFACE_RAISED};
                margin: 2px;
                padding: 2px;
            }}
            QLabel:hover {{
                border: 0px solid {UIColor.ACCENT_HOVER};
            }}
        """
        )

    def load_image(self):
        """Carga la imagen original"""
        try:
            if os.path.exists(self.image_path):
                self.original_pixmap = QPixmap(self.image_path)
                if self.original_pixmap.isNull():
                    debug_print(f"No se pudo cargar la imagen: {self.image_path}")
                    self.create_placeholder()
            else:
                debug_print(f"Archivo de imagen no existe: {self.image_path}")
                self.create_placeholder()
        except Exception as e:
            debug_print(f"Error al cargar imagen {self.image_path}: {e}")
            self.create_placeholder()

    def create_placeholder(self):
        """Crea un pixmap de placeholder"""
        self.original_pixmap = QPixmap(self.thumbnail_size, self.thumbnail_size)
        self.original_pixmap.fill(Qt.gray)

    def update_size(self):
        """Actualiza el tamaño del thumbnail manteniendo la relación de aspecto"""
        if self.original_pixmap and not self.original_pixmap.isNull():
            scaled_pixmap = self.original_pixmap.scaled(
                self.thumbnail_size,
                self.thumbnail_size,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            self.setPixmap(scaled_pixmap)
            self.setFixedSize(
                self.thumbnail_size + 4, self.thumbnail_size + 4
            )  # +4 for border and padding

    def mousePressEvent(self, event):
        """Maneja el evento de clic del mouse para abrir la imagen"""
        if event.button() == Qt.LeftButton:
            debug_print(f"Abriendo imagen: {self.image_path}")
            try:
                if platform.system() == "Windows":
                    os.startfile(self.image_path)
                elif platform.system() == "Darwin":  # macOS
                    subprocess.Popen(["open", self.image_path])
                else:  # Linux
                    subprocess.Popen(["xdg-open", self.image_path])
            except Exception as e:
                debug_print(f"Error al abrir imagen: {e}")
        super().mousePressEvent(event)


class ThumbnailContainerWidget(_QWidgetBase):
    """Widget contenedor que incluye thumbnail y frame number"""

    def __init__(self, image_path, thumbnail_size=80):
        super().__init__()
        self.image_path = image_path
        self.thumbnail_size = thumbnail_size
        self.setup_ui()

    def setup_ui(self):
        """Configura la interfaz del contenedor"""
        layout = QVBoxLayout(self)
        layout.setSpacing(2)
        layout.setContentsMargins(2, 2, 2, 2)

        # Thumbnail principal
        self.thumbnail = ThumbnailWidget(self.image_path, self.thumbnail_size)
        layout.addWidget(self.thumbnail, alignment=Qt.AlignCenter)

        # Label de frame number
        frame_number = extract_frame_from_filename(self.image_path)
        self.frame_label = QLabel(f"f{frame_number}")
        self.frame_label.setStyleSheet(
            f"color: {UIColor.TEXT}; font-size: 10px; background-color: transparent;"
        )
        self.frame_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.frame_label, alignment=Qt.AlignCenter)


class ThumbnailButton(_QPushButtonBase):
    """QPushButton que muestra un thumbnail de imagen y lo abre al hacer clic."""

    def __init__(self, image_path, parent=None):
        super().__init__(parent)
        self.image_path = image_path
        self.setObjectName("flowVersionCommentThumbnail")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFlat(True)

        pix = QPixmap(image_path)
        if pix.isNull():
            pix = QPixmap(150, 80)
            pix.fill(QColor(UIColor.SURFACE_RAISED))
        else:
            pix = pix.scaledToWidth(150, Qt.SmoothTransformation)
        self.setIcon(QIcon(pix))
        self.setIconSize(pix.size())
        self.setFixedSize(pix.size())
        self.setToolTip(f"Clic para abrir: {os.path.basename(image_path)}")
        self.clicked.connect(self._open_image)

    def _open_image(self):
        debug_print(f"Abriendo imagen: {self.image_path}")
        try:
            if platform.system() == "Windows":
                os.startfile(self.image_path)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", self.image_path])
            else:
                subprocess.Popen(["xdg-open", self.image_path])
        except Exception as exc:
            debug_print(f"Error al abrir imagen: {exc}")


app = None
window = None


class ShotGridManager:
    """Clase para manejar operaciones con datos de la base de datos SQLite de ShotSync o PipeSync."""

    def __init__(self, source):
        self.source = source
        self.db_path = source.db_path
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row

    def _table_exists(self, table_name):
        cur = self.conn.cursor()
        row = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ? LIMIT 1",
            (table_name,),
        ).fetchone()
        return row is not None

    def _table_columns(self, table_name):
        cur = self.conn.cursor()
        return {r[1] for r in cur.execute(f"PRAGMA table_info({table_name})").fetchall()}

    @staticmethod
    def _parse_attachment_info_entries(attachment_info_raw):
        if not attachment_info_raw:
            return []
        try:
            data = json.loads(attachment_info_raw)
        except (TypeError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [entry for entry in data if isinstance(entry, dict)]

    @staticmethod
    def _safe_attachment_filename(name):
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._")
        return cleaned or "file.bin"

    def _resolve_note_attachments(self, local_attachment_paths, attachment_info_raw):
        """Resuelve adjuntos locales existentes sin duplicados y alinea sus frames."""
        entries = self._parse_attachment_info_entries(attachment_info_raw)
        cache_dir = os.path.dirname(os.path.abspath(self.db_path)) if self.db_path else ""

        resolved_paths = []
        seen = set()

        def _add_if_exists(raw_path):
            p = str(raw_path or "").strip()
            if not p:
                return
            norm = os.path.normpath(p)
            key = norm.lower() if os.name == "nt" else norm
            if key in seen:
                return
            if os.path.isfile(norm):
                seen.add(key)
                resolved_paths.append(norm)

        if local_attachment_paths:
            for raw_path in str(local_attachment_paths).split(";"):
                _add_if_exists(raw_path)

        if cache_dir and entries:
            notes_dir = os.path.join(cache_dir, "notes")
            for entry in entries:
                aid = entry.get("id")
                fname = str(entry.get("name") or "").strip()
                if aid and fname:
                    candidate = os.path.join(
                        notes_dir, f"att_{int(aid)}_{self._safe_attachment_filename(fname)}"
                    )
                    _add_if_exists(candidate)
                    if fname != self._safe_attachment_filename(fname):
                        _add_if_exists(os.path.join(notes_dir, f"att_{int(aid)}_{fname}"))

        entries_by_name = {}
        for entry in entries:
            name = str(entry.get("name") or "").strip().lower()
            if name and name not in entries_by_name:
                entries_by_name[name] = entry

        attachment_frames = []
        for idx, path in enumerate(resolved_paths):
            base = os.path.basename(path).lower()
            matched_entry = entries_by_name.get(base)
            if matched_entry is None:
                for entry_name, entry in entries_by_name.items():
                    if base.endswith("_" + entry_name):
                        matched_entry = entry
                        break
            if matched_entry is None and idx < len(entries):
                matched_entry = entries[idx]

            frame_val = matched_entry.get("frame") if matched_entry else None
            if frame_val is not None and str(frame_val).strip() != "":
                attachment_frames.append(f"Frame {frame_val}")
            else:
                extracted = extract_frame_from_filename(path)
                if extracted and extracted != "---":
                    attachment_frames.append(f"Frame {extracted}")
                else:
                    attachment_frames.append("Sin Frame Number")

        return resolved_paths, attachment_frames

    def find_project(self, project_name):
        cur = self.conn.cursor()
        cur.execute("SELECT * FROM projects WHERE project_name = ?", (project_name,))
        return cur.fetchone()

    def find_shot(self, project_name, shot_code):
        codes = shot_code_candidates(shot_code)
        cur = self.conn.cursor()
        cur.execute(
            """
            SELECT s.*, p.project_sg_id, p.project_name FROM shots s
            JOIN projects p ON s.project_id = p.id
            WHERE LOWER(p.project_name) = LOWER(?)
              AND LOWER(s.shot_name) IN (LOWER(?), LOWER(?))
            ORDER BY LENGTH(s.shot_name) DESC
            """,
            (project_name, codes[0], codes[-1]),
        )
        shot = cur.fetchone()
        if not shot:
            return None
        shot_keys = shot.keys()
        # Estructura igual al JSON original
        shot_dict = {
            "project_name": shot["project_name"] if "project_name" in shot_keys else project_name,
            "shot_name": shot["shot_name"],
            "shot_sg_id": shot["shot_sg_id"] if "shot_sg_id" in shot_keys else None,
            "sequence": shot["sequence"],
            "project_sg_id": shot["project_sg_id"] if "project_sg_id" in shot_keys else None,
            "tasks": [],
        }
        # Obtener las tasks asociadas a este shot
        cur.execute("SELECT * FROM tasks WHERE shot_id = ?", (shot["id"],))
        tasks = cur.fetchall()
        assign_cols = self._table_columns("task_assignments") if self._table_exists("task_assignments") else set()
        has_replies_table = self._table_exists("version_note_replies")

        for task in tasks:
            task_keys = task.keys()
            task_dict = {
                "task_db_id": task["id"],
                "task_sg_id": task["task_id"] if "task_id" in task_keys else None,
                "task_type": task["task_type"],
                "task_description": task["task_description"],
                "task_status": task["task_status"],
                "task_assigned_to": None,
                "versions": [],
            }
            # Obtener asignado (priorizando is_viewer = 0 cuando existe)
            assign = None
            if assign_cols:
                if "is_viewer" in assign_cols:
                    cur.execute(
                        "SELECT assigned_to FROM task_assignments WHERE task_id = ? "
                        "AND TRIM(COALESCE(assigned_to, '')) <> '' "
                        "ORDER BY is_viewer ASC, id ASC LIMIT 1",
                        (task["id"],),
                    )
                else:
                    cur.execute(
                        "SELECT assigned_to FROM task_assignments WHERE task_id = ? "
                        "AND TRIM(COALESCE(assigned_to, '')) <> '' LIMIT 1",
                        (task["id"],),
                    )
                assign = cur.fetchone()
            if assign:
                task_dict["task_assigned_to"] = assign["assigned_to"]
            else:
                task_dict["task_assigned_to"] = "No asignado"
            # Obtener timelogs y agruparlos por numero de version (regex v0*N)
            timelog_minutes_by_version = {}
            try:
                cur.execute(
                    "SELECT duration, description FROM task_timelogs WHERE task_id = ?",
                    (task["id"],),
                )
                tl_re = re.compile(r"v0*(\d+)", re.IGNORECASE)
                for tl in cur.fetchall():
                    desc = (tl["description"] or "").strip()
                    m = tl_re.search(desc)
                    if not m:
                        continue
                    vn = int(m.group(1))
                    timelog_minutes_by_version[vn] = (
                        timelog_minutes_by_version.get(vn, 0.0)
                        + float(tl["duration"] or 0.0)
                    )
            except sqlite3.Error as exc:
                debug_print(
                    "Error consultando task_timelogs:", str(exc), level="warning"
                )
            # Obtener versiones
            cur.execute(
                "SELECT * FROM versions WHERE task_id = ? ORDER BY version_number DESC",
                (task["id"],),
            )
            versions = cur.fetchall()
            for v in versions:
                # Obtener comentarios/notas de la version con información de attachments
                cur.execute(
                    "SELECT id, note_sg_id, content, created_by, created_on, "
                    "local_attachment_paths, attachment_info, from_playlist, playlist_name "
                    "FROM version_notes WHERE version_id = ? ORDER BY created_on ASC",
                    (v["id"],),
                )
                notes = cur.fetchall()
                comments = []
                seen_contents = set()
                for n in notes:
                    # Saltar la nota auto-generada por PipeSync/ShotSync al subir la version
                    # (mismo autor + mismo contenido que la descripcion + fecha cercana).
                    if _is_version_upload_duplicate_note(
                        n,
                        v["description"],
                        v["created_by"],
                        v["created_on"],
                    ):
                        debug_print(
                            "Skipping auto-generated upload note:",
                            f"version_id={v['id']}",
                            f"user='{n['created_by']}'",
                            f"note_date='{n['created_on']}'",
                            f"version_date='{v['created_on']}'",
                            level="debug",
                        )
                        continue
                    # Saltar duplicados de content exacto (igual que FlowNotesPopover de PipeSync)
                    content_key = (n["content"] or "").strip()
                    if content_key and content_key in seen_contents:
                        continue
                    seen_contents.add(content_key)

                    attachment_paths, attachment_frames = self._resolve_note_attachments(
                        n["local_attachment_paths"],
                        n["attachment_info"],
                    )

                    replies = []
                    if has_replies_table:
                        cur.execute(
                            "SELECT reply_sg_id, content, created_by, created_on "
                            "FROM version_note_replies WHERE version_note_id = ? "
                            "ORDER BY created_on ASC",
                            (n["id"],),
                        )
                        for rep in cur.fetchall():
                            replies.append(
                                {
                                    "reply_sg_id": rep["reply_sg_id"],
                                    "user": rep["created_by"] or "",
                                    "text": rep["content"] or "",
                                    "date": rep["created_on"],
                                }
                            )

                    comments.append(
                        {
                            "note_db_id": n["id"],
                            "note_sg_id": n["note_sg_id"],
                            "user": n["created_by"] or "",
                            "text": n["content"] or "",
                            "date": n["created_on"],
                            "attachments": attachment_paths,
                            "attachment_frames": attachment_frames,
                            "attachment_info": n["attachment_info"] or "",
                            "from_playlist": bool(n["from_playlist"] or 0),
                            "playlist_name": n["playlist_name"] or "",
                            "replies": replies,
                        }
                    )
                version_dict = {
                    "project_name": shot_dict["project_name"],
                    "shot_code": shot_dict["shot_name"],
                    "shot_sg_id": shot_dict.get("shot_sg_id"),
                    "task_sg_id": task_dict.get("task_sg_id"),
                    "project_sg_id": shot_dict.get("project_sg_id"),
                    "version_db_id": v["id"],
                    "version_sg_id": v["version_sg_id"] if "version_sg_id" in v.keys() else None,
                    "version_number": f"v{v['version_number']:03d}",
                    "version_number_int": int(v["version_number"]),
                    "version_description": v["description"] or "",
                    "version_date": v["created_on"] or "",
                    "created_by": v["created_by"] or "Unknown",
                    "logged_minutes": float(
                        timelog_minutes_by_version.get(int(v["version_number"]), 0.0)
                    ),
                    "comments": comments,
                }
                task_dict["versions"].append(version_dict)
            shot_dict["tasks"].append(task_dict)
        return shot_dict

    def find_task(self, shot, task_name):
        for t in shot["tasks"]:
            if t["task_type"].lower() == task_name.lower():
                return t
        return None

    def close(self):
        if hasattr(self, "conn") and self.conn:
            self.conn.close()


class HieroOperations:
    """Clase para manejar operaciones en Hiero."""

    def __init__(self, shotgrid_manager):
        self.sg_manager = shotgrid_manager
        # Sincronizar debug con el módulo utilitario
        if HAS_CLIP_UTILS:
            clip_utils.DEBUG = DEBUG

    def parse_exr_name(self, file_name):
        """Extrae el nombre base del archivo EXR y el numero de version."""
        # Usar función compartida para limpiar el nombre base
        base_name = clean_base_name(file_name)
        # Buscar versión en el nombre original (antes de limpiar)
        version_match = re.search(r"_v(\d+)", file_name)
        version_number = version_match.group(1) if version_match else "Unknown"
        return base_name, version_number

    def process_selected_clips(self):
        """Procesa el clip del playhead resolviendo la task entre las disponibles.

        Si en el playhead hay clips de varias tasks (`_comp_`, `_roto_`, `_cleanup_`),
        muestra un popover para elegir cuál mostrar. Si hay una sola, la usa
        automáticamente. Si no hay clip en ninguna, cae al método actual con
        TRACK_comp_EXR y selección como fallback.
        """
        debug_print("Processing selected clips...")

        if not HAS_CLIP_UTILS:
            debug_print("ERROR: Módulo LGA_NKS_GetClip no disponible. No se pueden procesar clips.")
            return []

        seq = hiero.ui.activeSequence()
        resolved_task = resolve_task_at_playhead(seq, title="Select task") if seq else None
        debug_print(f"Task resuelta para Shot_info: {resolved_task}")

        if resolved_task:
            target_track = track_for_task(resolved_task)
            playhead_clip = get_clip_to_process(track_name=target_track)
        else:
            playhead_clip = get_clip_to_process(track_name=None)

        if playhead_clip:
            clips_to_process = [playhead_clip]
            debug_print(
                f">>> Usando clip del playhead. resolved_task='{resolved_task}'"
            )
        else:
            clips_to_process = get_selected_clips()
            debug_print(
                ">>> No hay clip en playhead; usando clips seleccionados como fallback"
            )

        # Task name a usar en find_task: la resuelta del playhead, o 'comp' por compatibilidad
        active_task_name = resolved_task or "comp"

        results = []
        if not clips_to_process:
            debug_print("No se encontraron clips para procesar.")
            return results

        for clip in clips_to_process:
            if isinstance(clip, hiero.core.EffectTrackItem):
                continue  # Pasar de largo los clips que sean efectos

            file_path = clip.source().mediaSource().fileinfos()[0].filename()
            exr_name = os.path.basename(file_path)
            base_name, version_number = self.parse_exr_name(exr_name)
            clip_name = ""
            try:
                clip_name = clip.name()
            except Exception:
                clip_name = exr_name

            # Usar funciones compartidas para extraer información
            project_name = extract_project_name(base_name)
            shot_code = extract_shot_code(base_name)
            debug_print(
                "Clip context:",
                f"clip_name='{clip_name}'",
                f"file_path='{file_path}'",
                f"exr_name='{exr_name}'",
                f"base_name='{base_name}'",
                f"project_name='{project_name}'",
                f"shot_code='{shot_code}'",
            )

            # Operaciones intensivas: ceder tiempo de UI
            QCoreApplication.processEvents()
            shot = self.sg_manager.find_shot(project_name, shot_code)
            debug_print(f"Shot found: {shot}")
            if not shot:
                debug_print(
                    "No se encontro shot en pipesync.db para la combinacion parseada.",
                    f"project_name='{project_name}'",
                    f"shot_code='{shot_code}'",
                    level="warning",
                )

            QCoreApplication.processEvents()
            if shot:
                task = self.sg_manager.find_task(shot, active_task_name)
                debug_print(f"Task found ({active_task_name}): {task}")
                task_description = (
                    task["task_description"] if task else "No info available"
                )
                assignee = task["task_assigned_to"] if task else "No assignee"
                versions = task["versions"] if task else []

                last_versions = sorted(
                    versions, key=lambda v: v["version_date"], reverse=True
                )
                version_info = []
                for v in last_versions:
                    match = re.search(r"v(\d+)", v["version_number"])
                    version_number = match.group() if match else v["version_number"]
                    version_info.append(
                        {
                            "version_number": version_number,
                            "version_description": v["version_description"]
                            or "",
                            "version_date": v.get("version_date", ""),
                            "comments": v.get("comments", []),
                            "created_by": v.get("created_by", "Unknown"),
                            "logged_minutes": v.get("logged_minutes", 0.0),
                            "project_sg_id": v.get("project_sg_id"),
                            "version_db_id": v.get("version_db_id"),
                            "version_sg_id": v.get("version_sg_id"),
                        }
                    )

                # Display name de la task (capitalizado: "comp" -> "Comp")
                task_type_display = (task["task_type"] if task else active_task_name) or active_task_name
                if task_type_display:
                    task_type_display = task_type_display[:1].upper() + task_type_display[1:]

                shot_info = {
                    "shot_code": shot["shot_name"],
                    "task_type": task_type_display,
                    "description": task_description,
                    "assignee": assignee,
                    "versions": version_info,
                }
                results.append(shot_info)
            QCoreApplication.processEvents()

        debug_print("Processing completed.")
        return results


class NukeOperations:
    """Operaciones para resolver el shot desde el script abierto en Nuke."""

    TASK_NAMES = ("comp", "roto", "cleanup")

    def __init__(self, shotgrid_manager):
        self.sg_manager = shotgrid_manager

    def parse_nuke_script_name(self, file_name):
        base_name = clean_base_name(file_name)
        version_match = re.search(r"_v(\d+)", file_name, re.IGNORECASE)
        version_number = version_match.group(1) if version_match else "Unknown"
        return base_name, version_number

    def infer_task_name(self, base_name):
        task_name = extract_task_name(base_name)
        if task_name and task_name.lower() in self.TASK_NAMES:
            return task_name.lower()

        lowered = f"_{base_name.lower()}_"
        for candidate in self.TASK_NAMES:
            if f"_{candidate}_" in lowered:
                return candidate
        return "comp"

    def _get_source_file_name(self):
        """
        Determina el archivo fuente para resolver el shot.
        Prioridad: si hay al menos un nodo Read seleccionado, usa el primero.
        Si no, usa el nombre del script abierto en Nuke.
        Retorna (file_path, source) donde source es 'read_node' o 'script'. La
        ruta va completa: su disco dice si el shot es de Studio o de Client.
        """
        if nuke is None:
            return None, 'script'

        selected_reads = nuke.selectedNodes('Read')
        if selected_reads:
            read_node = selected_reads[0]
            file_path = read_node['file'].value()
            if file_path:
                debug_print(f"Read node seleccionado — usando archivo: {file_path}")
                return file_path, 'read_node'

        file_path = nuke.root().name()
        if not file_path or file_path == "Root":
            return None, 'script'
        return file_path, 'script'

    def extract_current_context(self):
        """Extrae contexto `{file_name, file_path, source, project_name, shot_code, task_name, version_number}`."""
        file_path, source = self._get_source_file_name()
        if file_path is None:
            return None
        file_name = file_path.replace("\\", "/").rsplit("/", 1)[-1]
        # Un Read con ruta relativa o con TCL esta donde esta el script.
        if not re.match(r"^([A-Za-z]:)?[\\/]", file_path) and nuke is not None:
            file_path = nuke.root().name()
        base_name, version_number = self.parse_nuke_script_name(file_name)
        return {
            "file_name": file_name,
            "file_path": file_path,
            "source": source,
            "base_name": base_name,
            "version_number": version_number,
            "project_name": extract_project_name(base_name),
            "shot_code": extract_shot_code(base_name),
            "task_name": self.infer_task_name(base_name),
        }

    def process_current_script(self):
        debug_print("Processing current Nuke script...")

        ctx = self.extract_current_context()
        if ctx is None:
            debug_print("No se encontro un script activo en Nuke.", level="warning")
            return []

        file_name = ctx["file_name"]
        source = ctx["source"]
        base_name = ctx["base_name"]
        version_number = ctx["version_number"]
        project_name = ctx["project_name"]
        shot_code = ctx["shot_code"]
        active_task_name = ctx["task_name"]

        debug_print(
            f"{'Read node' if source == 'read_node' else 'Nuke script'} context:",
            f"file_name='{file_name}'",
            f"base_name='{base_name}'",
            f"version='{version_number}'",
            f"project_name='{project_name}'",
            f"shot_code='{shot_code}'",
            f"task='{active_task_name}'",
        )

        if QCoreApplication is not None:
            QCoreApplication.processEvents()
        shot = self.sg_manager.find_shot(project_name, shot_code)
        debug_print(f"Shot found: {shot}")
        if not shot:
            debug_print(
                "No se encontro shot en DB local para el script abierto.",
                f"project_name='{project_name}'",
                f"shot_code='{shot_code}'",
                level="warning",
            )
            return []

        task = self.sg_manager.find_task(shot, active_task_name)
        debug_print(f"Task found ({active_task_name}): {task}")
        task_description = task["task_description"] if task else "No info available"
        assignee = task["task_assigned_to"] if task else "No assignee"
        versions = task["versions"] if task else []

        last_versions = sorted(
            versions, key=lambda version: version["version_date"], reverse=True
        )
        version_info = []
        for version in last_versions:
            match = re.search(r"v(\d+)", version["version_number"])
            display_version_number = match.group() if match else version["version_number"]
            version_info.append(
                {
                    "project_name": version.get("project_name"),
                    "shot_code": version.get("shot_code"),
                    "shot_sg_id": version.get("shot_sg_id"),
                    "task_sg_id": version.get("task_sg_id"),
                    "version_number": display_version_number,
                    "version_description": version["version_description"] or "",
                    "version_date": version.get("version_date", ""),
                    "comments": version.get("comments", []),
                    "created_by": version.get("created_by", "Unknown"),
                    "logged_minutes": version.get("logged_minutes", 0.0),
                    "project_sg_id": version.get("project_sg_id"),
                    "version_db_id": version.get("version_db_id"),
                    "version_sg_id": version.get("version_sg_id"),
                }
            )

        task_type_display = (task["task_type"] if task else active_task_name) or active_task_name
        if task_type_display:
            task_type_display = task_type_display[:1].upper() + task_type_display[1:]

        debug_print("Processing completed.")
        return [
            {
                "shot_code": shot["shot_name"],
                "task_type": task_type_display,
                "description": task_description,
                "assignee": assignee,
                "versions": version_info,
            }
        ]


class AddCommentWorker(_QThreadBase):
    progress_changed = Signal(int, str)
    succeeded = Signal(int)
    failed = Signal(str)

    def __init__(self, source, version, content, attachment_paths, request_key, parent=None):
        super(AddCommentWorker, self).__init__(parent)
        self.source = source
        self.version = version
        self.content = content
        self.attachment_paths = attachment_paths
        self.request_key = request_key

    def run(self):
        try:
            if AddCommentHelper is None:
                raise RuntimeError("No se pudo cargar LGA_showFlowNotes_AddComment.py.")

            note_id = AddCommentHelper.submit_comment(
                self.source,
                self.version,
                self.content,
                attachment_paths=self.attachment_paths,
                progress_callback=self.progress_changed.emit,
                request_key=self.request_key,
            )
            self.succeeded.emit(int(note_id))
        except Exception as exc:
            self.failed.emit(str(exc))


class ShotCheckWorker(_QThreadBase):
    """Pregunta, con el dialogo ya abierto, si la persona puede comentar en el shot."""

    refused = Signal(str)
    # El dialogo se puede cerrar antes de la respuesta: el hilo no es suyo.
    _alive = set()

    def __init__(self, source, shot_id):
        super(ShotCheckWorker, self).__init__()
        self.source = source
        self.shot_id = shot_id
        self._alive.add(self)
        self.finished.connect(self._forget)

    def _forget(self):
        self._alive.discard(self)

    def run(self):
        try:
            ShotSyncBridge.check_shot(self.source, self.shot_id)
        except ShotSyncBridge.ShotNotAllowed as exc:
            self.refused.emit(str(exc))


class AddCommentDialog(_QDialogBase):
    comment_added = Signal()

    def __init__(self, source, version, parent=None):
        super(AddCommentDialog, self).__init__(parent)
        self.source = source
        self.version = version
        # El mismo comentario reintentado lleva la misma clave: si el primer
        # intento llego y se corto la respuesta, no se crea dos veces.
        self._request_base = uuid.uuid4()
        self.attachment_paths = []
        self.worker = None
        self._build_ui()
        if ShotSyncBridge.uses_cli(source) and version.get("shot_sg_id"):
            self.shot_check = ShotCheckWorker(source, version["shot_sg_id"])
            self.shot_check.refused.connect(self.on_refused)
            self.shot_check.start()

    def on_refused(self, message):
        # Con el envio en curso, el aviso lo da el envio.
        if not self.isVisible() or self.worker is not None:
            return
        show_warning(self, "Add Comment", message)
        self.reject()

    def _build_ui(self):
        self.setWindowTitle("Add Comment")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setMinimumHeight(390)
        # El objectName engancha la regla QDialog#flowAddCommentDialog del QSS:
        # sin ella el dialogo quedaba con el fondo del host, no el del pack.
        self.setObjectName("flowAddCommentDialog")
        self.setStyleSheet(SHOT_INFO_QSS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        raw_vn = self.version.get("version_number", "v???")
        title = QLabel(
            f"Add Comment  |  {raw_vn}  |  {ShotSyncBridge.label(self.source)}"
        )
        title.setObjectName("flowNotesTitle")
        layout.addWidget(title)

        label = QLabel("Comentario:")
        label.setStyleSheet(f"color: {COLORS['txt_principal']};")
        layout.addWidget(label)

        self.comment_edit = QTextEdit()
        self.comment_edit.setMinimumHeight(150)
        self.comment_edit.setStyleSheet(
            f"QTextEdit {{ background-color: {UIColor.SURFACE}; "
            f"color: {UIColor.TEXT_STRONG}; "
            f"border: 1px solid {UIColor.BORDER_STRONG}; "
            "border-radius: 4px; padding: 8px; }"
        )
        layout.addWidget(self.comment_edit, 1)

        self.attachments_label = QLabel("Sin adjuntos")
        self.attachments_label.setStyleSheet(f"color: {COLORS['txt_secundario']};")
        self.attachments_label.setWordWrap(True)
        layout.addWidget(self.attachments_label)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet(f"color: {COLORS['txt_secundario']};")
        layout.addWidget(self.status_label)

        buttons_layout = QHBoxLayout()
        self.attach_button = QPushButton("Adjuntar JPG/PNG")
        self.attach_button.setStyleSheet(UIStyleSheets.BTN_SECONDARY)
        self.attach_button.clicked.connect(self.select_attachments)
        buttons_layout.addWidget(self.attach_button)

        buttons_layout.addStretch(1)

        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.setStyleSheet(UIStyleSheets.BTN_SECONDARY)
        self.cancel_button.clicked.connect(self.reject)
        buttons_layout.addWidget(self.cancel_button)

        # Boton de accion del dialogo: el unico violeta, ultimo a la derecha
        self.submit_button = QPushButton("Add Comment")
        self.submit_button.setStyleSheet(UIStyleSheets.BTN_PRIMARY)
        self.submit_button.clicked.connect(self.submit)
        buttons_layout.addWidget(self.submit_button)
        layout.addLayout(buttons_layout)

        if QShortcut is not None:
            shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
            shortcut.activated.connect(self.submit)
            shortcut2 = QShortcut(QKeySequence("Ctrl+Enter"), self)
            shortcut2.activated.connect(self.submit)

    def select_attachments(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleccionar adjuntos",
            "",
            "Imagenes (*.jpg *.jpeg *.png)",
        )
        if not files:
            return
        valid_ext = {".jpg", ".jpeg", ".png"}
        for path in files:
            if os.path.splitext(path)[1].lower() not in valid_ext:
                continue
            if path not in self.attachment_paths:
                self.attachment_paths.append(path)
        self._update_attachments_label()

    def _update_attachments_label(self):
        if not self.attachment_paths:
            self.attachments_label.setText("Sin adjuntos")
            return
        names = [os.path.basename(path) for path in self.attachment_paths]
        self.attachments_label.setText("; ".join(names))

    def _set_busy(self, busy):
        self.comment_edit.setEnabled(not busy)
        self.attach_button.setEnabled(not busy)
        self.cancel_button.setEnabled(not busy)
        self.submit_button.setEnabled(not busy)

    def submit(self):
        content = self.comment_edit.toPlainText().strip()
        if not content:
            show_warning(self, "Add Comment", "Escribi un comentario.")
            return

        required = ("project_sg_id", "version_db_id", "version_sg_id")
        missing = [key for key in required if not self.version.get(key)]
        if missing:
            show_warning(
                self,
                "Add Comment",
                "Faltan datos de la version: " + ", ".join(missing),
            )
            return

        self._set_busy(True)
        self.status_label.setText("Enviando comentario...")
        request_key = "tp-note:%s" % uuid.uuid5(
            self._request_base, "\n".join([content] + self.attachment_paths)
        ).hex
        self.worker = AddCommentWorker(
            self.source,
            self.version,
            content,
            list(self.attachment_paths),
            request_key,
            self,
        )
        self.worker.progress_changed.connect(self.on_progress)
        self.worker.succeeded.connect(self.on_success)
        self.worker.failed.connect(self.on_error)
        self.worker.start()

    def reject(self):
        # Cerrar con el envio en curso destruiria el hilo que lo hace.
        if self.worker is not None and self.worker.isRunning():
            return
        super(AddCommentDialog, self).reject()

    def on_progress(self, percent, message):
        self.status_label.setText(f"{message} ({percent}%)")

    def on_success(self, note_id):
        self.status_label.setText(f"Comentario agregado. Note {note_id}")
        self.comment_added.emit()
        QtCore.QTimer.singleShot(500, self.accept)

    def on_error(self, message):
        self._set_busy(False)
        self.status_label.setText("Error")
        show_error(self, "Add Comment", message)


class GUIWindow(_QWidgetBase):
    def __init__(self, hiero_ops, parent=None):
        super(GUIWindow, self).__init__(parent)
        self.hiero_ops = hiero_ops
        self.source = hiero_ops.sg_manager.source
        self.can_comment = False
        try:
            # Solo lee del disco: la ventana no espera a que la app responda.
            self.can_comment = AddCommentHelper is not None and (
                ShotSyncBridge.can_comment(self.source)
            )
        except Exception as exc:
            debug_print("No se pudo leer roles Reviewer:", str(exc), level="warning")
        self.initUI()

    def initUI(self):
        self.setWindowTitle(f"Info  |  {ShotSyncBridge.label(self.source)}")
        self.setObjectName("flowNotesContentWidget")
        self.setStyleSheet(SHOT_INFO_QSS)
        self.setMinimumSize(900, 700)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header (titulo del shot/task/assignee)
        self.header_widget = QWidget()
        self.header_widget.setObjectName("flowNotesHeaderWidget")
        header_layout = QHBoxLayout(self.header_widget)
        header_layout.setContentsMargins(16, 12, 12, 12)
        self.title_label = QLabel("")
        self.title_label.setObjectName("flowNotesTitle")
        header_layout.addWidget(self.title_label, 1)
        main_layout.addWidget(self.header_widget)

        # Scroll area
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("flowNotesScrollArea")
        self.scroll_area.setWidgetResizable(True)

        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("flowNotesScrollContent")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(16, 12, 16, 12)
        self.scroll_layout.setSpacing(16)
        self.scroll_layout.setAlignment(Qt.AlignTop)

        self.scroll_area.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll_area, 1)

        # Cerrar con ESC
        if QShortcut is not None:
            shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self)
            shortcut.activated.connect(self.close)

    def closeEvent(self, event):
        # Cerrar la conexión de sg_manager si existe
        if hasattr(self.hiero_ops, "sg_manager") and self.hiero_ops.sg_manager:
            self.hiero_ops.sg_manager.close()
            self.hiero_ops.sg_manager = None
        super(GUIWindow, self).closeEvent(event)

    def _set_title(self, shot_code, task_type, assignee):
        parts = [p for p in (shot_code, task_type, assignee) if p]
        self.title_label.setText("  |  ".join(parts))

    def create_version_widget(self, version):
        """Crea el widget contenedor para una version (header morado + descripcion + comentarios)."""
        container = QWidget()
        container.setObjectName("flowVersionContainer")
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(0, 0, 0, 12)
        c_layout.setSpacing(0)

        c_layout.addWidget(self._build_version_header(version))
        c_layout.addWidget(self._build_description_section(version))

        comments = version.get("comments", [])
        if comments:
            c_layout.addWidget(self._build_comments_section(comments))

        return container

    def _build_version_header(self, version):
        header = QWidget()
        header.setObjectName("flowVersionHeader")
        header.setFixedHeight(40)

        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)

        # version_number puede venir como "v007" o "v7"; normalizar a 3 digitos
        raw_vn = version.get("version_number", "")
        m = re.search(r"\d+", raw_vn or "")
        vn_text = f"v{int(m.group()):03d}" if m else (raw_vn or "v???")

        version_dt = _parse_pipesync_datetime(version.get("version_date"))
        date_text = _html_escape(_format_friendly_date(version_dt, include_time=False))
        author_text = _html_escape(version.get("created_by") or "Unknown")

        info_html = (
            f"<span style='color: {COLORS['txt_principal_strong']}; font-weight: 800;'>{vn_text}</span>"
            f"<span style='color: {COLORS['txt_secundario']};'> &nbsp;&nbsp; | &nbsp;&nbsp; subida </span>"
            f"<span style='color: {COLORS['txt_subtle']};'>{date_text}</span>"
            f"<span style='color: {COLORS['txt_secundario']};'> &nbsp;&nbsp; por </span>"
            f"<span style='color: {COLORS['txt_subtle']};'>{author_text}</span>"
        )
        info_label = QLabel(info_html)
        info_label.setObjectName("flowVersionInfo")
        info_label.setTextFormat(Qt.RichText)
        info_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hl.addWidget(info_label)
        hl.addStretch(1)

        if self.can_comment:
            add_button = QPushButton("Add Comment")
            add_button.setObjectName("flowVersionAddCommentButton")
            add_button.setFixedHeight(24)
            add_button.clicked.connect(lambda checked=False, v=version: self.open_add_comment_dialog(v))
            hl.addWidget(add_button)

        time_text = _format_logged_time(version.get("logged_minutes", 0.0))
        if time_text:
            time_html = (
                f"<span style='color: {COLORS['txt_secundario']};'>Time logged: </span>"
                f"<span style='color: {COLORS['txt_subtle']};'>{time_text}</span>"
            )
            time_label = QLabel(time_html)
            time_label.setObjectName("flowVersionTimeLogged")
            time_label.setTextFormat(Qt.RichText)
            time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            hl.addWidget(time_label)

        return header

    def open_add_comment_dialog(self, version):
        dialog = AddCommentDialog(self.source, version, self)
        dialog.comment_added.connect(self.refresh_results)
        dialog.exec_()

    def refresh_results(self):
        try:
            results = self.hiero_ops.process_current_script()
            self.display_results(results)
        except Exception as exc:
            debug_print("Error refrescando Flow Notes:", str(exc), level="error")

    def _build_description_section(self, version):
        section = QWidget()
        sl = QVBoxLayout(section)
        sl.setContentsMargins(16, 8, 12, 8)
        sl.setSpacing(0)

        author = (version.get("created_by") or "").strip()
        title_html = (
            f"<span style='color: {COLORS['txt_desc_title']}; font-weight: 700; font-size: 15px;'>Descripción:</span>"
        )
        if author:
            title_html += (
                f"<span style='color: {COLORS['txt_desc_meta']}; font-size: 14px;'>"
                f"&nbsp;(por {_user_name_span(author)})</span>"
            )
        title_label = QLabel(title_html)
        title_label.setObjectName("flowVersionDescriptionTitle")
        title_label.setTextFormat(Qt.RichText)
        title_label.setWordWrap(True)
        sl.addWidget(title_label)
        sl.addSpacing(2)

        desc = (version.get("version_description") or "").strip()
        if desc:
            esc = _html_escape(desc).replace("\n", "<br/>")
            content_html = f"<span style='color: {COLORS['txt_body']};'>{esc}</span>"
        else:
            content_html = f"<span style='color: {COLORS['txt_body']};'>Sin descripción</span>"

        content_label = QLabel(content_html)
        content_label.setObjectName("flowVersionDescriptionContent")
        content_label.setTextFormat(Qt.RichText)
        content_label.setWordWrap(True)
        content_label.setContentsMargins(16, 0, 0, 0)
        sl.addWidget(content_label)

        return section

    def _build_comments_section(self, comments):
        section = QWidget()
        section.setObjectName("flowVersionCommentsContainer")
        sl = QVBoxLayout(section)
        sl.setContentsMargins(8, 0, 8, 0)
        sl.setSpacing(4)

        for comment in comments:
            sep = QFrame()
            sep.setObjectName("flowCommentSeparator")
            sep.setFrameShape(QFrame.HLine)
            sep.setFixedHeight(1)
            sl.addWidget(sep)
            sl.addWidget(self.create_comment_widget(comment))

        return section

    def create_comment_widget(self, comment):
        """Crea el widget para un comentario con header, contenido y thumbnails."""
        w = QWidget()
        w.setObjectName("flowVersionComment")
        wl = QVBoxLayout(w)
        wl.setContentsMargins(24, 0, 0, 8)
        wl.setSpacing(0)

        author = (comment.get("user") or "").strip()
        n_dt = _parse_pipesync_datetime(comment.get("date"))
        date_str = _format_friendly_date(n_dt, include_time=True)

        from_playlist = comment.get("from_playlist", False)
        playlist_name = (comment.get("playlist_name") or "").strip()

        meta_parts = _user_name_span(author) + f", {_html_escape(date_str)}"
        if from_playlist:
            pname = _html_escape(playlist_name) if playlist_name else "Playlist"
            meta_parts += f", {pname}"

        header_html = (
            f"<span style='color: {COLORS['txt_desc_title']}; font-size: 15px; font-weight: 700;'>Comentario:</span>"
            f"<span style='color: {COLORS['txt_desc_meta']}; font-size: 14px;'>"
            f"&nbsp;(por {meta_parts})</span>"
        )
        header_label = QLabel(header_html)
        header_label.setObjectName("flowVersionCommentHeader")
        header_label.setTextFormat(Qt.RichText)
        header_label.setWordWrap(True)
        header_label.setContentsMargins(0, 8, 0, 0)
        wl.addWidget(header_label)
        wl.addSpacing(6)

        text = (comment.get("text") or "").strip()
        if text:
            esc = _html_escape(text).replace("\n", "<br/>")
            content_html = f"<span style='color: {COLORS['txt_body']};'>{esc}</span>"
            content_label = QLabel(content_html)
            content_label.setObjectName("flowVersionCommentContent")
            content_label.setTextFormat(Qt.RichText)
            content_label.setWordWrap(True)
            content_label.setContentsMargins(16, 0, 0, 0)
            wl.addWidget(content_label)

        # Attachments con frame info
        attachments = comment.get("attachments", []) or []
        frame_texts = comment.get("attachment_frames")
        if frame_texts is None:
            frame_texts = self._frame_texts_from_attachment_info(comment.get("attachment_info"))
        if attachments:
            wl.addWidget(self.create_thumbnails_widget(attachments, frame_texts))

        # Replies asociados al comentario (si existen en version_note_replies)
        for reply in comment.get("replies", []) or []:
            rep_author = (reply.get("user") or "").strip()
            rep_dt = _parse_pipesync_datetime(reply.get("date"))
            rep_date_str = _format_friendly_date(rep_dt, include_time=True)
            rep_header_html = (
                f"<span style='color: {COLORS['txt_desc_title']}; font-size: 13px; font-weight: 600;'>Respuesta:</span>"
                f"<span style='color: {COLORS['txt_desc_meta']}; font-size: 13px;'>"
                f"&nbsp;(por {_user_name_span(rep_author)}, {_html_escape(rep_date_str)})</span>"
            )
            rep_header = QLabel(rep_header_html)
            rep_header.setObjectName("flowVersionCommentHeader")
            rep_header.setTextFormat(Qt.RichText)
            rep_header.setWordWrap(True)
            rep_header.setContentsMargins(16, 6, 0, 0)
            wl.addWidget(rep_header)

            rep_text = (reply.get("text") or "").strip()
            if rep_text:
                rep_esc = _html_escape(rep_text).replace("\n", "<br/>")
                rep_content = QLabel(f"<span style='color: {COLORS['txt_body']};'>{rep_esc}</span>")
                rep_content.setObjectName("flowVersionCommentContent")
                rep_content.setTextFormat(Qt.RichText)
                rep_content.setWordWrap(True)
                rep_content.setContentsMargins(24, 0, 0, 0)
                wl.addWidget(rep_content)

        return w

    @staticmethod
    def _frame_texts_from_attachment_info(attachment_info):
        out = []
        if not attachment_info:
            return out
        try:
            data = json.loads(attachment_info)
        except (TypeError, ValueError):
            return out
        if not isinstance(data, list):
            return out
        for entry in data:
            if isinstance(entry, dict) and entry.get("frame") is not None:
                out.append(f"Frame {entry['frame']}")
            else:
                out.append("Sin Frame Number")
        return out

    def create_thumbnails_widget(self, attachment_paths, frame_texts=None):
        """Layout horizontal de thumbnails con label "Frame N" debajo de cada uno."""
        if frame_texts is None:
            frame_texts = []

        thumbs_w = QWidget()
        thumbs_w.setObjectName("flowVersionCommentThumbnails")
        tl = QHBoxLayout(thumbs_w)
        tl.setContentsMargins(16, 8, 0, 8)
        tl.setSpacing(8)

        valid_idx = 0
        for path in attachment_paths:
            if not path.lower().endswith((".jpg", ".jpeg", ".png", ".tiff", ".tif")):
                continue
            col = QWidget()
            cl = QVBoxLayout(col)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(4)

            btn = ThumbnailButton(path)
            cl.addWidget(btn)

            frame_text = (
                frame_texts[valid_idx] if valid_idx < len(frame_texts) else "Sin Frame Number"
            )
            lab = QLabel(frame_text)
            lab.setObjectName("flowVersionCommentAttachment")
            lab.setFixedWidth(150)
            lab.setAlignment(Qt.AlignCenter)
            cl.addWidget(lab)

            tl.addWidget(col)
            valid_idx += 1

        tl.addStretch(1)
        return thumbs_w

    def display_results(self, results):
        """Muestra los resultados recopilados en el scroll area."""
        debug_print("Displaying results...")

        # Limpiar contenido anterior
        for i in reversed(range(self.scroll_layout.count())):
            child = self.scroll_layout.itemAt(i).widget()
            if child:
                child.setParent(None)

        if not results:
            app_name = ShotSyncBridge.label(self.source)
            no_results_label = QLabel(
                f"No se encontró este shot en {app_name}.\n"
                f"Sincronizá {app_name} y volvé a abrir esta ventana."
            )
            no_results_label.setAlignment(Qt.AlignCenter)
            no_results_label.setStyleSheet(
                f"color: {UIColor.TEXT_DIM}; font-size: 14px;"
            )
            self.scroll_layout.addWidget(no_results_label)
            self.show()
            return

        # Titulo: datos del primer resultado
        first = results[0]
        self._set_title(
            first.get("shot_code", ""),
            first.get("task_type", ""),
            first.get("assignee", ""),
        )

        for result in results:
            debug_print(f"Processing result: {result}")
            for version in result.get("versions", []):
                self.scroll_layout.addWidget(self.create_version_widget(version))

        self.setWindowFlags(self.windowFlags() | Qt.Window)
        self.show()
        debug_print("Results displayed successfully.")


def show_flow_notes():
    global app, window
    debug_print("show_flow_notes() started.")
    try:
        probe_ops = NukeOperations(None)
        script_ctx = probe_ops.extract_current_context() or {}
        if not script_ctx:
            raise ShotSyncBridge.BridgeError(
                "Open a shot script or select a Read node first."
            )
        source = ShotSyncBridge.resolve_source(
            script_ctx["project_name"], script_ctx["file_path"]
        )
        debug_print(
            f"App resuelta: {ShotSyncBridge.label(source)}, db_path='{source.db_path}'"
        )

        debug_print("Creating ShotGridManager and NukeOperations.")
        sg_manager = ShotGridManager(source)
        nuke_ops = NukeOperations(sg_manager)

        if not QApplication.instance():
            debug_print("Creating QApplication instance.")
            app = QApplication(sys.argv)
        else:
            debug_print("Using existing QApplication instance.")
            app = QApplication.instance()

        debug_print("Creating GUIWindow.")
        window = GUIWindow(nuke_ops)

        debug_print("Processing current script.")
        results = nuke_ops.process_current_script()
        debug_print(f"Results: {results}")

        debug_print("Displaying window.")
        window.display_results(results)
        window.show()
        debug_print("show_flow_notes() completed.")
    except ShotSyncBridge.BridgeError as exc:
        # Un aviso para la persona, no una falla: ya dice que hacer.
        debug_print("Show Flow Notes:", str(exc), level="warning")
        show_warning(None, "Show Flow Notes", str(exc))
    except Exception as exc:
        debug_print("Unhandled error in show_flow_notes():", repr(exc), level="error")
        texto = f"Show Flow Notes fallo. Revisar log:\n{exc}"
        try:
            show_error(None, "Show Flow Notes", texto)
        except Exception:
            try:
                nuke.message(texto)
            except Exception:
                pass
        raise


def main():
    debug_print("main() compatibility alias called.")
    return show_flow_notes()


debug_print("LGA_showFlowNotes module import completed; show_flow_notes is defined.")


if __name__ == "__main__":
    debug_print("__main__ guard executing show_flow_notes().")
    show_flow_notes()
