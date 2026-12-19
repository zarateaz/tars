import os, sys, tempfile, unittest, zipfile
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "local"), str(REPO)]
import memoria, jearvis_local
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
