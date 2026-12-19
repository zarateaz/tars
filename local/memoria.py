"""Memoria de la PC: índice de texto de tus archivos (SQLite FTS5). Nada sale de la laptop."""
import os
import re
import sqlite3
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree

HOME = Path.home()
BASE = Path(os.environ.get("JEARVIS_LOCAL_HOME", HOME / ".local/share/jearvis"))
DB = BASE / "memoria.db"
# Carpetas visibles de tu inicio, salvo este proyecto y el respaldo del teléfono (privado)
SKIP_HOME = {"tars", "telefono-respaldo"}
TEXT = {".txt", ".md", ".tex", ".csv"}  # documentos; el código fuente solo metía ruido
EXTS = TEXT | {".pdf", ".docx", ".pptx", ".odt"}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "build", "dist", "target", "vault", "audio_cache", "backups"}
# Claves y contraseñas no se indexan, aunque la extensión sea de texto
SECRET = re.compile(r"(^\.|\.env|secret|credencial|credential|contrase|password|passwd|token|id_rsa|keystore|recovery|2fa)", re.I)
MAX_BYTES, MAX_CHARS, CHUNK = 40_000_000, 600_000, 900
STOP = set("a al algo ante como con cual cuando de del donde el ella en era es esa ese eso esta estaba este esto fue ha hay la las lo los me mi mis para pero por que quien se sin sobre su sus te tengo tu un una uno y ya mio lo".split())


def plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def extract(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        out, size = [], 0
        for page in PdfReader(path).pages:
            t = page.extract_text() or ""
            out.append(t)
            size += len(t)
            if size > MAX_CHARS:
                break
        return "\n".join(out)
    if ext in (".docx", ".pptx", ".odt"):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if re.fullmatch(r"word/document\.xml|ppt/slides/slide\d+\.xml|content\.xml", n)]
            parts = []
            for n in sorted(names):
                if z.getinfo(n).file_size > MAX_BYTES:  # zip bomba
                    continue
                for el in ElementTree.fromstring(z.read(n)).iter():
                    tag = el.tag.rsplit("}", 1)[-1]
                    if tag in ("p", "h"):
                        parts.append("".join(el.itertext()))
            return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="ignore")


def chunks(text: str):
    text = re.sub(r"[ \t]+", " ", text[:MAX_CHARS])
    buf = ""
    for para in re.split(r"\n\s*\n|\n", text):
        while len(para) > CHUNK:
            yield para[:CHUNK]
            para = para[CHUNK:]
        if len(buf) + len(para) > CHUNK and buf.strip():
            yield buf.strip()
            buf = ""
        buf += para + "\n"
    if buf.strip():
        yield buf.strip()


def connect(db: Path = DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(db)
    os.chmod(db, 0o600)
    c.executescript("""
      CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime REAL, size INT);
      CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(name, body, path UNINDEXED, tokenize='unicode61 remove_diacritics 2');
    """)
    return c


def home_folders() -> list[Path]:
    return sorted(d for d in HOME.iterdir() if d.is_dir() and not d.is_symlink() and not d.name.startswith(".") and d.name not in SKIP_HOME)


def walk(folders):
    for root in folders:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not SECRET.search(x)]
            for f in files:
                p = Path(d) / f
                if p.suffix.lower() in EXTS and not SECRET.search(f) and not p.is_symlink():
                    yield p


def index(folders=None, db: Path = DB, log=print) -> dict:
    """Solo lee lo nuevo o modificado; lo borrado se olvida."""
    c = connect(db)
    known = {p: (m, s) for p, m, s in c.execute("SELECT path,mtime,size FROM files")}
    seen, stats = set(), {"nuevos": 0, "sin_cambios": 0, "borrados": 0, "fallidos": 0}
    for p in walk(folders or home_folders()):
        key = str(p)
        try:
            st = p.stat()
            if st.st_size > MAX_BYTES:
                continue
            seen.add(key)
            if known.get(key) == (st.st_mtime, st.st_size):
                stats["sin_cambios"] += 1
                continue
            parts = list(chunks(extract(p)))
        except Exception as e:  # un PDF roto no detiene el índice
            stats["fallidos"] += 1
            log(f"  no se pudo leer {p.name}: {type(e).__name__}")
            continue
        with c:
            c.execute("DELETE FROM docs WHERE path=?", (key,))
            c.executemany("INSERT INTO docs(name,body,path) VALUES(?,?,?)", [(p.stem, t, key) for t in parts] or [(p.stem, "", key)])
            c.execute("REPLACE INTO files VALUES(?,?,?)", (key, st.st_mtime, st.st_size))
        stats["nuevos"] += 1
    with c:
        for gone in set(known) - seen:
            c.execute("DELETE FROM docs WHERE path=?", (gone,))
            c.execute("DELETE FROM files WHERE path=?", (gone,))
            stats["borrados"] += 1
    c.close()
    return stats


def search(question: str, limit: int = 5, db: Path = DB) -> list[dict]:
    words = [w for w in re.findall(r"\w+", plain(question)) if len(w) > 2 and w not in STOP]
    if not words:
        return []
    # Prefijos: "explosivo" también encuentra "explosivos"
    query = " OR ".join(f'"{w[:-1] if len(w) > 5 and w.endswith("s") else w}"*' for w in words)
    c = connect(db)
    rows = c.execute("SELECT path, body, bm25(docs, 6.0, 1.0) FROM docs WHERE docs MATCH ? ORDER BY 3 LIMIT 80", (query,)).fetchall()
    c.close()
    best = {}
    for path, body, rank in rows:
        text = plain(Path(path).stem + " " + body)
        hits = sum(1 for w in words if w.rstrip("s") in text)  # cuántas palabras distintas aparecen
        score = hits * 10 - rank
        if path not in best or score > best[path]["score"]:
            best[path] = {"path": path, "text": body, "score": score, "hits": hits}
    return sorted(best.values(), key=lambda r: -r["score"])[:limit]
