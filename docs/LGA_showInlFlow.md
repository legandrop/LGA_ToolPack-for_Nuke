> **Regla de documentacion**: este archivo describe el estado actual del codigo. No es un historial de cambios, changelog ni bitacora temporal.
> **Regla de documentacion**: este archivo debe incluir una seccion de referencias tecnicas con rutas completas a los archivos mas importantes relacionados, y para cada archivo nombrar las funciones, clases o metodos clave vinculados a este tema.

# LGA_showInlFlow — Documentación técnica

## 1. Propósito

`LGA_showInlFlow.py` abre en el navegador la página de la task del shot del script abierto en Nuke, en la app de donde sale el proyecto.

## 2. Qué se abre

`resolve_task_url_for_script()` saca proyecto, shot y task del nombre del script (`parse_script_target()`) y la app con `LGA_ShotSync_Bridge.resolve_source()` (reglas en `LGA_showFlowNotes.md`, sección 3):

| De dónde sale el proyecto | Qué abre |
|---|---|
| ShotSync o ShotPipe | `<dirección>/detail/Task/<id>`; en Client, con `?site=client`. La dirección la da sólo `--session-info`: no hay ninguna escrita en el código. No usa las credenciales de los ajustes |
| PipeSync Client | La task en el Flow de ese perfil (`Flow.Url` de su `config.secure`), que no es el del estudio |
| PipeSync Studio, o ninguna app instalada | La task en el Flow del estudio, buscada con las credenciales de `ShowInFlow.dat` |
| ShotSync o una edición Client sin el proyecto, sin datos o sin poder saber de qué lado es | Nada: un aviso con el motivo |

En los dos primeros casos el id sale de la base local (`find_local_task()`): la task pedida; si no está, la de comp; si tampoco, la primera; y sin tasks, la página del shot.

El navegador es Chrome si está instalado, o el del sistema.

## 3. Referencias técnicas

- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_showInlFlow.py`
  - `parse_script_target`, `find_local_task`, `resolve_task_url_for_script`, `_flow_studio_task_url`
  - `ShotGridManager`, `open_url`, `threaded_function`, `main`
  - `get_config_path`, `ensure_config_exists`, `get_credentials_from_config`, `save_credentials_to_config` (las usa también `py/LGA_ToolPack_settings.py`)
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_ShotSync_Bridge.py`
  - `resolve_source`, `web_url`, `flow_section`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\py\LGA_NKS_Flow_NamingUtils.py`
  - `clean_base_name`, `extract_project_name`, `extract_shot_code`, `extract_task_name`
- `C:\Users\leg4-pc\.nuke\LGA_ToolPack\tests\test_shotsync_integration.py`
  - `ShowInFlowTests`
