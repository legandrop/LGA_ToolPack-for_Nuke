"""De que app y de que lado sale cada proyecto, sin Nuke, Qt, apps ni red."""

import base64
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py"))

import LGA_MediaManager_download as dl
import LGA_ShotSync_Bridge as bridge
import LGA_showFlowNotes as flow_notes
import LGA_showFlowNotes_AddComment as add_comment
import LGA_showInlFlow as show_in_flow

SHOT = "PROJA_010_020"
WEB = "https://shotsync.example.invalid"
FLOW_STUDIO = "https://studio.example.invalid"
FLOW_CLIENT = "https://client.example.invalid"
SCHEMA = """
CREATE TABLE app_settings (setting_key TEXT UNIQUE, setting_value TEXT);
CREATE TABLE projects (id INTEGER PRIMARY KEY, project_name TEXT, project_sg_id INTEGER);
CREATE TABLE shots (id INTEGER PRIMARY KEY, project_id INTEGER, shot_name TEXT,
    sequence TEXT, shot_sg_id INTEGER);
CREATE TABLE tasks (id INTEGER PRIMARY KEY, shot_id INTEGER, task_type TEXT,
    task_description TEXT, task_status TEXT, task_id INTEGER);
CREATE TABLE task_assignments (id INTEGER PRIMARY KEY, task_id INTEGER,
    assigned_to TEXT, is_viewer INTEGER DEFAULT 0);
CREATE TABLE task_timelogs (id INTEGER PRIMARY KEY, task_id INTEGER,
    duration INTEGER, description TEXT);
CREATE TABLE versions (id INTEGER PRIMARY KEY, task_id INTEGER, version_number INTEGER,
    version_sg_id INTEGER, description TEXT, created_by TEXT, created_on TEXT);
CREATE TABLE version_notes (id INTEGER PRIMARY KEY, version_id INTEGER, note_sg_id INTEGER,
    content TEXT, created_by TEXT, created_on TEXT, from_playlist INTEGER DEFAULT 0,
    playlist_name TEXT, note_links TEXT, attachment_info TEXT, local_attachment_paths TEXT);
CREATE TABLE version_note_replies (id INTEGER PRIMARY KEY, version_note_id INTEGER,
    reply_sg_id INTEGER, content TEXT, created_by TEXT, created_on TEXT,
    UNIQUE (version_note_id, reply_sg_id));
"""
# Los ids de cada app son otros a proposito: asi se nota un cruce.
BASE_ID = {
    "ShotSync": 1000, "ShotSyncClient": 2000, "ShotPipe": 3000,
    "PipeSync": 4000, "PipeSyncClient": 5000,
}


def script(drive="T:", shot=SHOT, project="PROJA"):
    return r"%s\VFX-%s\010\%s\Comp\1_projects\%s_comp_v004.nk" % (drive, project, shot, shot)


class Sandbox(unittest.TestCase):
    """Una PC falsa: registro LGA, instalaciones, bases y perfiles propios."""

    system = "win32"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        appdata = os.path.join(self.tmp.name, "appdata")
        os.makedirs(self.home)
        self.env = {"APPDATA": appdata}
        self.registry = dl.registry_directory(self.system, env=self.env, home=self.home)
        os.makedirs(self.registry)
        # Quien llama sin `env` tambien cae en la PC falsa.
        for patcher in (
            mock.patch.dict(os.environ, {"APPDATA": appdata}),
            mock.patch.object(add_comment, "_trace"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        bridge.reset_cache()
        self.addCleanup(bridge.reset_cache)

    # Sin las carpetas por defecto ni la clave de desinstalacion: en la PC de
    # desarrollo las apps de verdad estan ahi.
    def find(self, spec, system=None, env=None, home=None):
        return dl.resolve_lga_app(
            spec, system=self.system, env=self.env, home=self.home,
            read_uninstall=lambda key: None, default_paths=(),
        )

    def host(self):
        return {"system": self.system, "env": self.env, "home": self.home,
                "resolve": self.find}

    def install(self, profile, version="1.10", projects=("PROJA",), drive=None,
                roles=(), flow_url="", with_db=True, shot=SHOT):
        spec = next(s for s in dl.STUDIO_APPS + dl.CLIENT_APPS if s.profiles[0] == profile)
        if self.system == "darwin":
            name = os.path.basename(spec.mac_defaults[0])
            folder = os.path.join(self.tmp.name, "Applications", name)
            exe = os.path.join(folder, "Contents", "MacOS", name[:-4])
            cache = os.path.join(self.home, "Library", "Caches", "LGA", profile)
        else:
            folder = os.path.join(self.tmp.name, "apps", spec.windows_executable[:-4])
            exe = os.path.join(folder, spec.windows_executable)
            cache = os.path.join(folder, "cacheClient" if spec.edition == "client" else "cache")
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "wb").close()
        with open(os.path.join(self.registry, profile + ".json"), "w") as stream:
            json.dump({"installPath": folder, "executable": exe, "version": version}, stream)
        if with_db:
            os.makedirs(cache)
            self.fill_db(os.path.join(cache, "pipesync.db"), BASE_ID[profile], projects, shot)
        config = {"App": {"AltTPath": drive} if drive else {},
                  "Flow": {"Url": flow_url, "Login": profile, "Password": "x",
                           "SpecialRoles": ",".join(roles)}}
        self.write_config(profile, config)
        return exe

    def write_config(self, profile, config):
        folder = os.path.join(self.registry, profile)
        os.makedirs(folder, exist_ok=True)
        key = b"clave de prueba"
        raw = json.dumps(config).encode("utf-8")
        with open(os.path.join(folder, ".key"), "wb") as stream:
            stream.write(key)
        with open(os.path.join(folder, "config.secure"), "wb") as stream:
            stream.write(base64.b64encode(
                bytes(c ^ key[i % len(key)] for i, c in enumerate(raw))))

    @staticmethod
    def fill_db(path, base, projects, shot):
        conn = sqlite3.connect(path)
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO app_settings VALUES (?, ?)",
                         [("user_id", "7"), ("user_name", "Persona Uno")])
        for index, project in enumerate(projects, start=1):
            ids = (index, project, base + 1)
            conn.execute("INSERT INTO projects VALUES (?, ?, ?)", ids)
            conn.execute("INSERT INTO shots VALUES (?, ?, ?, '010', ?)",
                         (index, index, shot, base + 2))
            conn.execute("INSERT INTO tasks VALUES (?, ?, 'comp', 'Desc', 'rev', ?)",
                         (index, index, base + 3))
            conn.execute("INSERT INTO versions VALUES (?, ?, 3, ?, 'Upload', 'Artista', "
                         "'2026-12-10 10:00:00')", (index, index, base + 4))
        conn.commit()
        conn.close()

    def resolve(self, path=None, project="PROJA"):
        return bridge.resolve_source(project, path or script(), **self.host())

    def version_row(self, source):
        manager = flow_notes.ShotGridManager(source)
        try:
            shot = manager.find_shot("PROJA", SHOT)
        finally:
            manager.close()
        return shot["tasks"][0]["versions"][0]


class ResolveSourceTests(Sandbox):
    def test_only_shotsync(self):
        exe = self.install("ShotSync")
        source = self.resolve()
        self.assertEqual(bridge.label(source), "ShotSync")
        self.assertEqual(source.command, exe)
        self.assertEqual(source.db_path,
                         os.path.join(os.path.dirname(exe), "cache", "pipesync.db"))

    def test_only_pipesync_and_only_shotpipe_keep_working(self):
        for profile in ("PipeSync", "ShotPipe"):
            with self.subTest(profile):
                self.install(profile)
                self.assertEqual(bridge.label(self.resolve()), profile)
                os.unlink(os.path.join(self.registry, profile + ".json"))

    def test_shotsync_rules_in_studio(self):
        for profile in ("PipeSync", "ShotPipe", "ShotSync"):
            self.install(profile)
        self.assertEqual(bridge.label(self.resolve()), "ShotSync")

    def test_project_missing_in_shotsync_does_not_fall_back_to_old_pipesync(self):
        self.install("ShotSync", projects=("PROJB",))
        self.install("PipeSync")
        with self.assertRaises(bridge.ProjectNotFound) as caught:
            self.resolve()
        self.assertIn("ShotSync", str(caught.exception))
        self.assertNotIn("PipeSync", str(caught.exception))

    def test_shotsync_never_synced_leaves_pipesync_working(self):
        self.install("ShotSync", with_db=False)
        self.install("PipeSync")
        self.assertEqual(bridge.label(self.resolve()), "PipeSync")
        self.install("ShotPipe", projects=())
        self.assertEqual(bridge.label(self.resolve()), "PipeSync")

    def test_project_only_in_pipesync_client(self):
        self.install("ShotSync", projects=("PROJB",))
        self.install("PipeSyncClient", drive="N:/")
        source = self.resolve(script("N:"))
        self.assertEqual(bridge.label(source), "PipeSync Client")
        self.assertIn("cacheClient", source.db_path)

    def test_project_in_both_sides_goes_by_drive(self):
        self.install("ShotSync")
        self.install("PipeSyncClient", drive="N:/")
        self.assertEqual(bridge.label(self.resolve(script("T:"))), "ShotSync")
        self.assertEqual(bridge.label(self.resolve(script("n:"))), "PipeSync Client")

    def test_shotsync_client_uses_n_drive_by_default(self):
        self.install("ShotSync")
        self.install("ShotSyncClient")
        self.assertEqual(bridge.label(self.resolve(script("N:"))), "ShotSync Client")
        self.assertEqual(bridge.label(self.resolve(script("T:"))), "ShotSync")

    def test_ambiguous_side_is_an_error(self):
        self.install("ShotSync")
        self.install("PipeSyncClient")  # sin disco propio: los dos en T:
        for path in (script("T:"), script("X:"), ""):
            with self.subTest(path), self.assertRaises(bridge.BridgeError):
                bridge.resolve_source("PROJA", path, **self.host())

    def test_unreadable_profile_is_ambiguous(self):
        self.install("ShotSync")
        self.install("PipeSyncClient", drive="N:/")
        os.unlink(os.path.join(self.registry, "PipeSyncClient", "config.secure"))
        with self.assertRaises(bridge.BridgeError):
            self.resolve(script("T:"))

    def test_file_on_the_other_side_is_an_error(self):
        self.install("ShotSync", projects=("PROJB",))
        self.install("PipeSyncClient", drive="N:/")
        with self.assertRaises(bridge.BridgeError):
            self.resolve(script("T:"))

    def test_project_in_two_client_apps_is_an_error(self):
        self.install("ShotSyncClient")
        self.install("PipeSyncClient", drive="N:/")
        with self.assertRaises(bridge.BridgeError):
            self.resolve(script("N:"))

    def test_corrupt_database_is_an_error_and_not_a_fallback(self):
        exe = self.install("ShotSync")
        self.install("PipeSync")
        with open(os.path.join(os.path.dirname(exe), "cache", "pipesync.db"), "wb") as f:
            f.write(b"no es una base" * 100)
        with self.assertRaises(bridge.BridgeError) as caught:
            self.resolve()
        self.assertIn("could not be read", str(caught.exception))

    def test_nothing_installed(self):
        with self.assertRaises(bridge.NoLocalData) as caught:
            self.resolve()
        self.assertIn("ShotSync is not installed", str(caught.exception))

    def test_client_registry_pointing_to_the_studio_exe_uses_the_client_exe(self):
        exe = self.install("ShotSyncClient")
        studio_exe = os.path.join(os.path.dirname(exe), "ShotSync.exe")
        open(studio_exe, "wb").close()
        with open(os.path.join(self.registry, "ShotSyncClient.json"), "w") as stream:
            json.dump({"installPath": os.path.dirname(exe), "executable": studio_exe}, stream)
        self.assertEqual(self.resolve(script("N:")).command, exe)

    def test_context_flag_only_from_1_11(self):
        for version, expected in (("1.10", ""), ("1.031", ""), ("", ""),
                                  ("1.11", "client"), ("2.00", "client")):
            with self.subTest(version):
                self.install("ShotSyncClient", version=version, with_db=False)
                source = bridge.installed_sources(**self.host())[0]
                self.assertEqual(source.context, expected)


class MacTests(Sandbox):
    system = "darwin"

    def test_both_editions(self):
        studio = self.install("ShotSync")
        client = self.install("ShotSyncClient")
        source = self.resolve("/Volumes/N/VFX-PROJA/010/x.nk")
        self.assertEqual((bridge.label(source), source.command), ("ShotSync Client", client))
        source = self.resolve("/Volumes/T/VFX-PROJA/010/x.nk")
        self.assertEqual((bridge.label(source), source.command), ("ShotSync", studio))
        self.assertIn(os.path.join("Library", "Caches", "LGA", "ShotSync"), source.db_path)


class FakeCli:
    """Responde como ShotSync y anota lo que se le pidio."""

    def __init__(self, context="studio", refused_shots=(), **session):
        self.session = dict({"ok": True, "has_session": True, "roles": ["reviewer"],
                             "backend_url": WEB + "/", "context": context}, **session)
        self.calls = []
        self.payloads = []
        self.checked = []
        self.refused_shots = refused_shots
        self.answer = {"ok": True, "data": {"id": 9123}}

    def __call__(self, command, timeout):
        self.calls.append(command)
        if "--session-info" in command:
            answer = self.session
        elif "--upload-file" in command:
            path = command[command.index("--upload-file") + 1]
            answer = {"ok": True, "r2_key": "k/1", "filename": os.path.basename(path),
                      "content_type": "image/png", "data": {}}
        else:
            with open(command[command.index("--payload") + 1], encoding="utf-8") as stream:
                payload = json.load(stream)
            if "version.list_for_task" in command:
                self.checked.append(payload)
                answer = {"ok": True, "data": {"versions": []}}
            else:
                self.payloads.append(payload)
                answer = self.answer
            if payload.get("shot_id") in self.refused_shots:
                answer = {"ok": False, "http_status": 403, "error_code": "forbidden",
                          "error": "Shot sin tasks asignadas"}
        return types.SimpleNamespace(
            returncode=0, stderr="", stdout="una linea de log\n" + json.dumps(answer))

    def actions(self):
        """Lo que se pidio escribir: la consulta del permiso no cuenta."""
        actions = [c[c.index("--cmd") + 1] for c in self.calls if "--cmd" in c]
        return [a for a in actions if a != "version.list_for_task"]


class AddCommentTests(Sandbox):
    def notes(self, source):
        conn = sqlite3.connect(source.db_path)
        try:
            return conn.execute(
                "SELECT note_sg_id, content, created_by FROM version_notes").fetchall()
        finally:
            conn.close()

    def test_note_with_attachment(self):
        self.install("ShotSync")
        source = self.resolve()
        image = os.path.join(self.tmp.name, "f.png")
        open(image, "wb").close()
        cli = FakeCli()
        note_id = add_comment.submit_comment(
            source, self.version_row(source), "Revisar grano ñ", [image],
            request_key="tp-note:1", run=cli)
        self.assertEqual(note_id, 9123)
        self.assertEqual(cli.payloads, [{
            "project_id": 1001, "version_id": 1004, "shot_id": 1002, "task_id": 1003,
            "content": "Revisar grano ñ", "client_visible": False,
            "attachments": [{"r2_key": "k/1", "filename": "f.png",
                             "content_type": "image/png"}]}])
        self.assertIn("tp-note:1", cli.calls[-1])
        self.assertNotIn("--context", cli.calls[-1])
        self.assertFalse(os.path.exists(cli.calls[-1][cli.calls[-1].index("--payload") + 1]))
        self.assertEqual(self.notes(source), [(9123, "Revisar grano ñ", "Persona Uno")])

    def test_note_already_synced_is_not_repeated(self):
        # El sync en vivo puede traerla antes de que vuelva la respuesta.
        self.install("ShotSync")
        source = self.resolve()
        cli = FakeCli()
        for _ in range(2):
            add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        self.assertEqual(self.notes(source), [(9123, "Hola", "Persona Uno")])

    def test_client_note_uses_client_exe_ids_and_context(self):
        self.install("ShotSync", version="1.11")
        exe = self.install("ShotSyncClient", version="1.11")
        source = self.resolve(script("N:"))
        cli = FakeCli("client")
        add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        for call in cli.calls:
            self.assertEqual(call[0], exe)
            self.assertEqual(call[call.index("--context") + 1], "client")
        self.assertEqual(cli.payloads[0]["version_id"], 2004)

    def assert_nothing_sent(self, profile, cli, drive="T:"):
        self.install(profile)
        source = self.resolve(script(drive))
        with self.assertRaises(bridge.BridgeError) as caught:
            add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        self.assertEqual(cli.actions(), [])
        self.assertEqual(self.notes(source), [])
        return str(caught.exception)

    def test_wrong_edition_sends_nothing(self):
        text = self.assert_nothing_sent("ShotSyncClient", FakeCli("studio"), "N:")
        self.assertIn("answered as Studio instead of Client", text)

    def test_edition_not_reported_sends_nothing(self):
        self.assert_nothing_sent("ShotSync", FakeCli(""))

    def test_signed_out_sends_nothing(self):
        text = self.assert_nothing_sent("ShotSync", FakeCli(has_session=False))
        self.assertIn("not signed in to ShotSync", text)

    def test_who_can_comment_is_decided_by_the_server_and_not_by_the_roles(self):
        self.install("ShotSync")
        source = self.resolve()
        for roles in (["artist"], ["reviewer"], ["un rol nuevo"], []):
            with self.subTest(roles):
                bridge.reset_cache()
                cli = FakeCli(roles=roles)
                add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
                self.assertEqual(cli.checked, [{"shot_id": 1002}])
                self.assertEqual(cli.actions(), ["note.create"])
                self.assertEqual(cli.payloads[0]["shot_id"], 1002)
                self.assertIs(cli.payloads[0]["client_visible"], False)

    def test_shot_of_someone_else_sends_nothing_and_says_why(self):
        self.install("ShotSync")
        source = self.resolve()
        image = os.path.join(self.tmp.name, "f.png")
        open(image, "wb").close()
        cli = FakeCli(roles=["artist"], refused_shots=(1002,))
        with self.assertRaises(bridge.ShotNotAllowed) as caught:
            add_comment.submit_comment(
                source, self.version_row(source), "Hola", [image], run=cli)
        self.assertIn("only on the shots assigned to them", str(caught.exception))
        self.assertEqual(cli.actions(), [])
        self.assertFalse(any("--upload-file" in call for call in cli.calls))
        self.assertEqual(self.notes(source), [])
        # Un rechazo no se recuerda: lo pueden asignar un minuto despues.
        cli.refused_shots = ()
        add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        self.assertEqual(cli.actions(), ["note.create"])

    def test_shot_check_does_not_block_when_it_fails_for_another_reason(self):
        self.install("ShotSync")
        source = self.resolve()
        cli = FakeCli()

        def no_check(command, timeout):
            if "version.list_for_task" in command:
                raise subprocess.TimeoutExpired(command, timeout)
            return cli(command, timeout)

        add_comment.submit_comment(source, self.version_row(source), "Hola", run=no_check)
        self.assertEqual(cli.actions(), ["note.create"])

    def test_note_without_shot_is_not_sent(self):
        # El permiso se decide por shot.
        self.install("ShotSync")
        source = self.resolve()
        cli = FakeCli(roles=["artist"])
        version = dict(self.version_row(source), shot_sg_id=None)
        with self.assertRaises(ValueError):
            add_comment.submit_comment(source, version, "Hola", run=cli)
        self.assertEqual(cli.actions(), [])

    def test_pipesync_artist_sends_nothing(self):
        fake_api = types.ModuleType("shotgun_api3")
        fake_api.Shotgun = mock.MagicMock()
        self.install("PipeSync", roles=("Artist",), flow_url=FLOW_STUDIO)
        source = self.resolve()
        with mock.patch.dict(sys.modules, shotgun_api3=fake_api):
            with self.assertRaises(bridge.BridgeError) as caught:
                add_comment.submit_comment(source, self.version_row(source), "Hola")
        self.assertIn("Only reviewers", str(caught.exception))
        fake_api.Shotgun.assert_not_called()

    def test_rejected_or_timed_out_note_is_not_mirrored(self):
        self.install("ShotSync")
        source = self.resolve()
        cli = FakeCli()
        cli.answer = {"ok": False, "error_code": "forbidden", "error": "No"}
        with self.assertRaises(bridge.ShotNotAllowed):
            add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        cli.answer = {"ok": False, "error_code": "invalid", "error": "No"}
        with self.assertRaises(bridge.BridgeError) as caught:
            add_comment.submit_comment(source, self.version_row(source), "Hola", run=cli)
        self.assertIn("invalid", str(caught.exception))

        def slow(command, timeout):
            if "--cmd" in command:
                raise subprocess.TimeoutExpired(command, timeout)
            return FakeCli()(command, timeout)

        with self.assertRaises(bridge.BridgeError) as caught:
            add_comment.submit_comment(source, self.version_row(source), "Hola", run=slow)
        self.assertIn("Check in ShotSync", str(caught.exception))
        self.assertEqual(self.notes(source), [])

    def test_pipesync_notes_use_the_flow_login_of_their_edition(self):
        fake_api = types.ModuleType("shotgun_api3")
        fake_api.Shotgun = mock.MagicMock()
        fake_api.Shotgun.return_value.create.return_value = {"id": 77}
        self.install("PipeSync", roles=("Reviewer",), flow_url=FLOW_STUDIO)
        self.install("PipeSyncClient", roles=("Reviewer",), flow_url=FLOW_CLIENT, drive="N:/")
        for drive, url, login, version_id in (
            ("T:", FLOW_STUDIO, "PipeSync", 4004),
            ("N:", FLOW_CLIENT, "PipeSyncClient", 5004),
        ):
            with self.subTest(login), mock.patch.dict(sys.modules, shotgun_api3=fake_api):
                source = self.resolve(script(drive))
                add_comment.submit_comment(source, self.version_row(source), "Hola")
                fake_api.Shotgun.assert_called_with(url, login=login, password="x")
                data = fake_api.Shotgun.return_value.create.call_args[0][1]
                self.assertEqual(data["note_links"][0]["id"], version_id)


class OfferCommentTests(Sandbox):
    def test_offered_without_running_the_app(self):
        for profile, roles, expected in (
            ("ShotSync", (), True),
            ("ShotPipe", (), True),
            ("PipeSync", ("Artist",), False),
            ("PipeSync", ("Downloader", "Reviewer"), True),
        ):
            with self.subTest((profile, roles)), \
                    mock.patch.object(bridge, "_run_process") as run:
                self.install(profile, roles=roles, with_db=False)
                spec = next(s for s in dl.STUDIO_APPS if s.profiles[0] == profile)
                source = next(s for s in bridge.installed_sources(**self.host())
                              if s.spec is spec)
                self.assertEqual(bridge.can_comment(source), expected)
                run.assert_not_called()


class FlowNotesTests(Sandbox):
    def test_replies_and_attachments(self):
        exe = self.install("ShotSync")
        source = self.resolve()
        notes_dir = os.path.join(os.path.dirname(exe), "cache", "notes")
        os.makedirs(notes_dir)
        real = os.path.join(notes_dir, "att_77_frame.png")
        open(real, "wb").close()
        info = json.dumps([{"id": 76, "name": "missing.png", "frame": 1001},
                           {"id": 77, "name": "frame.png", "frame": 1024}])
        conn = sqlite3.connect(source.db_path)
        conn.execute("INSERT INTO version_notes (id, version_id, note_sg_id, content, created_by,"
                     " created_on) VALUES (1, 1, 500, 'Upload', 'Artista', '2026-12-10 10:01:00')")
        conn.execute("INSERT INTO version_notes (id, version_id, note_sg_id, content, created_by,"
                     " created_on, attachment_info, local_attachment_paths) VALUES (2, 1, 501,"
                     " 'Ajustar borde', 'Persona Uno', '2026-12-10 12:00:00', ?, ?)",
                     (info, ";".join([real, real])))
        conn.execute("INSERT INTO version_note_replies VALUES (1, 2, 601, 'Listo', 'Artista',"
                     " '2026-12-10 13:00:00')")
        conn.commit()
        conn.close()
        comments = self.version_row(source)["comments"]
        self.assertEqual([c["text"] for c in comments], ["Ajustar borde"])
        self.assertEqual(comments[0]["attachments"], [real])
        self.assertEqual(comments[0]["attachment_frames"], ["Frame 1024"])
        self.assertEqual([r["text"] for r in comments[0]["replies"]], ["Listo"])


class ShowInFlowTests(Sandbox):
    class Flow:
        def __init__(self, url, login, password):
            self.url = url

        def find_shot_and_tasks(self, project_name, shot_code):
            return {"id": 1}, [{"id": 55, "content": "Comp"}]

        def get_task_url(self, task_id):
            return "%s/detail/Task/%d" % (self.url, task_id)

    def url(self, path, cli=None, credentials=(FLOW_STUDIO, "u", "p")):
        return show_in_flow.resolve_task_url_for_script(
            path, flow_manager_factory=self.Flow, credentials_provider=lambda: credentials,
            run=cli, **self.host())

    def test_shotsync_studio_and_client(self):
        self.install("ShotSync")
        self.install("ShotSyncClient")
        self.assertEqual(self.url(script("T:"), FakeCli()), WEB + "/detail/Task/1003")
        self.assertEqual(self.url(script("N:"), FakeCli("client")),
                         WEB + "/detail/Task/2003?site=client")

    def test_web_address_comes_only_from_the_app(self):
        self.install("ShotSync")
        with self.assertRaises(bridge.BridgeError):
            self.url(script(), FakeCli(backend_url=""))

    def test_pipesync_client_opens_its_own_flow(self):
        self.install("ShotSync")
        self.install("PipeSyncClient", drive="N:/", flow_url=FLOW_CLIENT + "/")
        self.assertEqual(self.url(script("N:")), FLOW_CLIENT + "/detail/Task/5003")

    def test_pipesync_studio_or_no_app_opens_the_studio_flow(self):
        self.assertEqual(self.url(script()), FLOW_STUDIO + "/detail/Task/55")
        self.install("PipeSync", projects=("PROJB",))
        self.assertEqual(self.url(script()), FLOW_STUDIO + "/detail/Task/55")
        with self.assertRaises(bridge.BridgeError) as caught:
            self.url(script(), credentials=(None, None, None))
        self.assertIn("ToolPack settings", str(caught.exception))

    def test_shotsync_without_data_does_not_open_flow(self):
        self.install("ShotSync", with_db=False)
        with self.assertRaises(bridge.NoLocalData):
            self.url(script())

    def test_shot_not_synced(self):
        self.install("ShotSync", shot="PROJA_999_999")
        with self.assertRaises(bridge.BridgeError) as caught:
            self.url(script(), FakeCli())
        self.assertIn("Sync ShotSync", str(caught.exception))


class DownloadSideTests(Sandbox):
    FM = dl.DownloadTarget(
        "filemanagers3", dl.LgaApp("windows", "FileManager S3", "", "fm.exe", "", ""))

    def target(self, spec=None):
        return dl.DownloadTarget(spec.kind, self.find(spec)) if spec else self.FM

    def pick(self, target, *paths):
        return bridge.resolve_download(target, paths, **self.host())

    def test_studio_machine_is_unchanged(self):
        self.install("ShotSync")
        target = self.target(dl.SHOTSYNC_STUDIO)
        self.assertEqual(self.pick(target, r"T:\VFX-OTRO\a"), (target.app, None))

    def test_client_project_goes_to_the_client_app(self):
        self.install("ShotSync")
        exe = self.install("PipeSyncClient", drive="N:/")
        target = self.target(dl.SHOTSYNC_STUDIO)
        self.assertEqual(self.pick(target, script("N:"))[0].executable, exe)
        self.assertEqual(self.pick(target, script("T:")), (target.app, None))
        self.assertEqual(self.pick(self.FM, script("N:")), (self.FM.app, "client"))

    def test_mixed_or_unknown_client_paths_ask_for_nothing(self):
        self.install("ShotSync")
        self.install("PipeSyncClient", drive="N:/")
        for paths in ((script("T:"), script("N:")), (r"N:\VFX-OTRO\a",)):
            with self.subTest(paths), self.assertRaises(bridge.BridgeError):
                self.pick(self.FM, *paths)

    def test_inherited_edition_is_removed(self):
        env = {"SHOTSYNC_CONTEXT": "studio", "PIPESYNC_CACHE_DIR": "x",
               "SHOTSYNC_EXE": "y", "PATH": "z"}
        self.assertEqual(dl.clean_environment(env), {"SHOTSYNC_EXE": "y", "PATH": "z"})


class SingleShotSyncTests(Sandbox):
    """Desde la 1.12: un solo ShotSync.exe, y el lado se le pide con --context."""

    def single(self, studio=("AMBOS", "SOLOST"), client=("AMBOS", "SOLOCL"), version="1.14",
               client_config=True, client_registry=True, keys=()):
        """`studio` o `client` en None: ese lado nunca bajo su base."""
        exe = self.install("ShotSync", version=version, projects=studio or (),
                           with_db=studio is not None)
        folder = os.path.dirname(exe)
        if client is not None:
            os.makedirs(os.path.join(folder, "cacheClient"))
            self.fill_db(os.path.join(folder, "cacheClient", "pipesync.db"), 2000, client, SHOT)
        if client_registry:  # como en una PC real: con la version de la ultima vez
            with open(os.path.join(self.registry, "ShotSyncClient.json"), "w") as stream:
                json.dump({"installPath": folder, "executable": exe, "version": "1.12"}, stream)
        wasabi = {"AccessKey": "a", "SecretKey": "b"}
        for profile in ("ShotSync", "ShotSyncClient")[:2 if client_config else 1]:
            self.write_config(profile, {"Wasabi": wasabi if profile in keys else {}})
        return exe

    def side(self, project, drive):
        """El lado de las notas y Show in Flow, o el error."""
        try:
            source = self.resolve(script(drive, project=project), project)
        except bridge.BridgeError as error:
            return type(error).__name__
        self.assertEqual(source.context, source.spec.edition)
        self.assertEqual(os.path.basename(os.path.dirname(source.db_path)),
                         "cacheClient" if source.spec.edition == "client" else "cache")
        return source.context

    def command(self, project, drive, target=None):
        """Los argumentos del Download, o None si no pide nada."""
        target = target or dl.DownloadTarget("shotsync", self.find(dl.SHOTSYNC_STUDIO))
        folder = os.path.dirname(script(drive, project=project))
        try:
            app, context = bridge.resolve_download(target, [folder], **self.host())
        except bridge.BridgeError:
            return None
        command = dl.build_download_command(app, [folder], [], context)
        self.assertEqual(command[-2:], ["--download", folder])
        return command[:-2]

    def assert_side(self, project, drive, side):
        """El mismo lado en las notas y en el Download; None es que no se elige."""
        exe = self.find(dl.SHOTSYNC_STUDIO).executable
        got = self.side(project, drive)
        self.assertEqual(got if got in ("studio", "client") else None, side)
        self.assertEqual(self.command(project, drive),
                         [exe, "--context", side] if side else None)

    def test_each_project_goes_to_its_side(self):
        self.single()
        for project, drive, side in (
            ("SOLOST", "T:", "studio"), ("SOLOCL", "N:", "client"),
            ("AMBOS", "T:", "studio"), ("AMBOS", "N:", "client"),
            ("AMBOS", "D:", None), ("SOLOST", "N:", None), ("SOLOCL", "T:", None),
            ("SOLOST", "D:", "studio"), ("SOLOCL", "D:", "client"),
        ):
            with self.subTest(project=project, drive=drive):
                self.assert_side(project, drive, side)

    def test_old_pipesync_installs_do_not_change_the_choice(self):
        self.single()
        self.install("PipeSync", projects=("AMBOS", "SOLOST", "SOLOCL", "VIEJO"))
        self.install("PipeSyncClient", projects=("OTRO",), drive="N:/")
        for project, drive, side in (("SOLOST", "T:", "studio"), ("SOLOCL", "N:", "client"),
                                     ("AMBOS", "T:", "studio"), ("AMBOS", "N:", "client")):
            with self.subTest(project=project, drive=drive):
                self.assert_side(project, drive, side)
        self.assertEqual(self.side("VIEJO", "T:"), "ProjectNotFound")

    def test_project_in_no_database(self):
        exe = self.single()
        for drive in ("T:", "N:", "D:"):
            self.assertEqual(self.side("NUEVO", drive), "ProjectNotFound")
        # El disco de Studio si dice de que lado es; los otros no se piden.
        self.assertEqual(self.command("NUEVO", "T:"), [exe, "--context", "studio"])
        self.assertIsNone(self.command("NUEVO", "N:"))
        self.assertIsNone(self.command("NUEVO", "D:"))

    def test_client_profile_missing(self):
        self.single(client_config=False)
        for drive in ("T:", "N:"):
            self.assert_side("AMBOS", drive, None)
        self.assert_side("SOLOST", "T:", "studio")
        self.assert_side("SOLOST", "N:", None)
        self.assertIsNone(self.command("SOLOCL", "N:"))

    def test_client_without_database(self):
        self.single(client=None)
        self.assert_side("AMBOS", "T:", "studio")
        self.assert_side("AMBOS", "N:", None)
        self.assert_side("AMBOS", "D:", None)

    def test_client_never_used(self):
        self.single(client=None, client_config=False, client_registry=False)
        self.assert_side("AMBOS", "T:", "studio")
        self.assert_side("AMBOS", "D:", "studio")
        self.assert_side("AMBOS", "N:", None)

    def test_studio_without_database(self):
        self.single(studio=None)
        self.assert_side("AMBOS", "N:", "client")
        self.assert_side("AMBOS", "T:", None)

    def test_version_too_old_or_unknown_for_client(self):
        for version in ("1.10", ""):
            with self.subTest(version):
                self.setUp()  # otra PC
                self.single(version=version, client_registry=False)
                self.assertEqual(self.side("SOLOCL", "N:"), "BridgeError")
                self.assertIsNone(self.command("SOLOCL", "N:"))
                self.assertIsNone(self.command("AMBOS", "N:"))
                self.assertIsNotNone(self.command("AMBOS", "T:"))

    def test_version_from_the_client_registry(self):
        # Se actualizo y desde entonces solo se abrio en Client.
        self.single(version="1.11")
        self.assert_side("SOLOCL", "N:", "client")

    def test_two_executables_until_1_11(self):
        studio = self.install("ShotSync", version="1.11", projects=("AMBOS", "SOLOST"))
        client = self.install("ShotSyncClient", version="1.11", projects=("AMBOS", "SOLOCL"))
        for project, drive, expected in (
            ("SOLOST", "T:", [studio, "--context", "studio"]),
            ("AMBOS", "T:", [studio, "--context", "studio"]),
            ("SOLOCL", "N:", [client, "--context", "client"]),
            ("AMBOS", "N:", [client, "--context", "client"]),
        ):
            with self.subTest(project=project, drive=drive):
                self.assertEqual(self.command(project, drive), expected)
                self.assertEqual(self.side(project, drive), expected[2])

    def test_filemanagers3_gets_the_side_only_if_it_has_its_keys(self):
        fm = DownloadSideTests.FM
        self.single(keys=("ShotSync", "ShotSyncClient"))
        self.assertEqual(self.command("AMBOS", "T:", fm), ["fm.exe", "--context", "studio"])
        self.assertEqual(self.command("AMBOS", "N:", fm), ["fm.exe", "--context", "client"])
        self.write_config("ShotSyncClient", {})
        self.assertIsNone(self.command("AMBOS", "N:", fm))

    def test_show_in_flow_and_label(self):
        self.single(client=("PROJA",))
        cli = FakeCli("client")
        url = show_in_flow.resolve_task_url_for_script(script("N:"), run=cli, **self.host())
        self.assertEqual(url, WEB + "/detail/Task/2003?site=client")
        self.assertEqual(cli.calls[0][1:], ["--session-info", "--context", "client"])
        self.assertEqual(bridge.label(self.resolve(script("N:"))), "ShotSync (Client)")


class SingleShotSyncMacTests(Sandbox):
    system = "darwin"

    def test_client_is_the_same_bundle(self):
        exe = self.install("ShotSync", version="1.14", projects=("OTRO",))
        cache = os.path.join(self.home, "Library", "Caches", "LGA", "ShotSyncClient")
        os.makedirs(cache)
        self.fill_db(os.path.join(cache, "pipesync.db"), 2000, ("PROJA",), SHOT)
        self.write_config("ShotSyncClient", {})
        source = self.resolve("/Volumes/N/VFX-PROJA/010/x.nk")
        self.assertEqual((source.command, source.context), (exe, "client"))


class ProcessTests(unittest.TestCase):
    def test_real_process_does_not_inherit_the_edition(self):
        with mock.patch.dict(os.environ, SHOTSYNC_CONTEXT="client"):
            done = bridge._run_process(
                [sys.executable, "-c",
                 "import os; print(os.environ.get('SHOTSYNC_CONTEXT', 'nada'))"], 30)
        self.assertEqual(done.stdout.split(), ["nada"])


if __name__ == "__main__":
    unittest.main()
