import os, sys, tempfile, unittest, zipfile
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "local"), str(REPO)]
import memoria, jearvis_local, respaldo
os.environ.setdefault("STARK_AUTH_TOKEN", "x")
import laptop_satellite as sat


class Memoria(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name) / "docs"; self.d.mkdir()
        self.db = Path(self.t.name) / "m.db"
        (self.d / "tesis hardening.md").write_text("Capítulo 3.\n\nConfiguración del firewall con nftables y política por defecto DROP.")
        (self.d / "receta.txt").write_text("Ají de gallina: pan, leche y ají amarillo.")
        (self.d / "passwords.txt").write_text("firewall clave supersecreta")
        (self.d / ".env").write_text("TOKEN=firewall")
        with zipfile.ZipFile(self.d / "informe.docx", "w") as z:
            z.writestr("word/document.xml", '<w:d xmlns:w="u"><w:p><w:t>Análisis de explosivos ANFO</w:t></w:p></w:d>')
        (self.d / "roto.pdf").write_bytes(b"%PDF-1.4 basura")
    def tearDown(self): self.t.cleanup()
    def idx(self): return memoria.index([self.d], self.db, log=lambda *_: None)
    def test_encuentra_y_protege(self):
        s = self.idx()
        self.assertEqual(s["nuevos"], 3)
        r = memoria.search("¿dónde estaba lo del firewall de mi tesis?", db=self.db)
        self.assertEqual([Path(x["path"]).name for x in r], ["tesis hardening.md"])
        self.assertEqual(Path(memoria.search("explosivo", db=self.db)[0]["path"]).name, "informe.docx")
        self.assertEqual(Path(memoria.search("aji", db=self.db)[0]["path"]).name, "receta.txt")
        self.assertEqual(memoria.search("supersecreta", db=self.db), [])
        self.assertEqual(memoria.search('" OR * (', db=self.db), [])
    def test_incremental(self):
        self.idx(); self.assertEqual(self.idx()["nuevos"], 0)
        (self.d / "receta.txt").unlink(); self.assertEqual(self.idx()["borrados"], 1)
        self.assertEqual(memoria.search("gallina", db=self.db), [])


class Respaldo(unittest.TestCase):
    DATA = {"success": True, "createdAt": "x", "files": {"memory_store.json": '{"a":"ñ"}'}, "workspace": {"sub/n.txt": "aG9sYQ=="}}
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        old = respaldo.GPG_HOME; self.addCleanup(setattr, respaldo, "GPG_HOME", old)
        respaldo.GPG_HOME = Path(t.name) / "g"
        self.addCleanup(respaldo.forget_passphrase)
    def clave(self, p=""): respaldo.generate_key("--batch", "--pinentry-mode", "loopback", "--passphrase", p, interactive=False)
    def test_sin_clave_no_guarda_en_claro(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(respaldo.BackupError, "crear-clave"): respaldo.save(self.DATA, Path(t))
            self.assertEqual(os.listdir(t), [])
    def test_detecta_si_la_clave_tiene_contrasena(self):
        self.clave("cuatro palabras de prueba")
        self.assertTrue(respaldo.has_passphrase())
        with tempfile.TemporaryDirectory() as t:
            out = respaldo.save(self.DATA, Path(t))  # cifrar no pide contraseña
            r = respaldo.gpg("--batch", "--pinentry-mode", "loopback", "--passphrase", "otra", "--decrypt", out)
            self.assertNotEqual(r.returncode, 0); self.assertEqual(r.stdout, b"")
    def test_guarda_rota_y_extrae(self):
        self.clave()
        self.assertFalse(respaldo.has_passphrase())
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "r"; d.mkdir()
            for i in range(1, 32): (d / f"jearvis-2020-01-{i:02}.json.gz.gpg").write_bytes(b"x")
            (d / "antes-de-restaurar-1.json.gz.gpg").write_bytes(b"x")
            out = respaldo.save(self.DATA, d)
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual(respaldo.load(out), self.DATA)
            info = respaldo.gpg("--batch", "-v", "--show-session-key", "--decrypt", out).stderr.decode()
            self.assertRegex(info, r"session key: '9:[0-9A-F]{64}'")  # 9 = AES-256
            self.assertIn(":4096:1:", respaldo.gpg("--batch", "--with-colons", "--list-keys").stdout.decode())  # RSA-4096
            self.assertEqual(len(list(d.glob("jearvis-*.gpg"))), 30)
            self.assertTrue((d / "antes-de-restaurar-1.json.gz.gpg").exists())
            self.assertEqual(respaldo.extract(out, Path(t) / "e"), 2)
            self.assertEqual((Path(t) / "e/documentos/sub/n.txt").read_text(), "hola")
            # Una respuesta vacía no pisa la copia buena del mismo día
            with self.assertRaises(respaldo.BackupError): respaldo.save({"success": True, "files": {}}, d)
            self.assertEqual(respaldo.load(out), self.DATA)
            mala = respaldo.save({**self.DATA, "workspace": {"../../fuera.txt": "eA=="}}, d, "mala.json.gz.gpg")
            with self.assertRaises(respaldo.BackupError): respaldo.extract(mala, Path(t) / "e")
            b = bytearray(out.read_bytes()); b[-40] ^= 1; out.write_bytes(b)  # un solo bit cambiado
            with self.assertRaises(respaldo.BackupError): respaldo.load(out)


class Voz(unittest.TestCase):
    def test_frases(self):
        self.assertEqual(list(jearvis_local.sentences(iter(["Hola, se", "ñor. Son las 3.5 ho", "ras. Fin"]))), ["Hola, señor.", "Son las 3.5 horas.", "Fin"])


class Satelite(unittest.TestCase):
    def test_tapa_y_cargador(self):
        with tempfile.TemporaryDirectory() as t:
            for n, v in (("ADP0", "0"), ("USBC", "0")):
                (Path(t) / n).mkdir(); (Path(t) / n / "online").write_text(v + "\n")
            self.assertFalse(sat.on_ac_power(Path(t)))
            (Path(t) / "ADP0/online").write_text("1\n"); self.assertTrue(sat.on_ac_power(Path(t)))
            (Path(t) / "LID0").mkdir(); (Path(t) / "LID0/state").write_text("state:      closed\n")
            self.assertTrue(sat.lid_closed(Path(t)))
    def test_lista_blanca(self):
        for c in ({"action": "bash", "payload": {"cmd": "id"}}, {"action": "open_url", "payload": {"url": "file:///etc/passwd"}},
                  {"action": "open_app", "payload": {"app": "rm"}}, {"action": "tv_adb", "payload": {"command": "shell rm -rf /"}}):
            self.assertFalse(sat.execute_local_command(c))


if __name__ == "__main__":
    unittest.main()
