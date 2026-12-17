"""Vollständige Connector-Inventare aus nichtrekursiven, gebundenen Ordnerseiten.

collect(spec, fetch) ruft fetch(request) pro Seite auf. Der CLI-Adapter arbeitet
mit lokalen Seitendateien, damit nur der Host Zugriff auf den Connector braucht.
"""
from collections import deque
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata


class Fehler(ValueError):
    pass


def _check(ok, message):
    if not ok:
        raise Fehler(message)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _check(key not in result, "Doppelter JSON-Schlüssel.")
        result[key] = value
    return result


def read(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        start = os.fstat(f.fileno())
        _check(stat.S_ISREG(start.st_mode), "Reguläre JSON-Datei erforderlich.")
        data = f.read()
        end = os.fstat(f.fileno())
        _check(start.st_size == len(data) == end.st_size and start.st_ctime_ns == end.st_ctime_ns
               and os.path.samestat(end, os.lstat(path)), "Datei während der Prüfung verändert.")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)


def _text(x):
    return (type(x) is str and bool(x) and x == x.strip()
            and all(unicodedata.category(c) not in ("Cc", "Cs", "Cf") for c in x))


def _key(s):
    return unicodedata.normalize("NFC", s).casefold()


def _parts(path):
    _check(_text(path) and path.startswith("/") and "\\" not in path, "Ungültiger absoluter Pfad.")
    parts = tuple(path[1:].split("/")) if path != "/" else ()
    _check(all(_text(p) and p not in (".", "..") for p in parts), "Ungültiger Pfadbestandteil.")
    return parts


@dataclass(frozen=True)
class Spec:
    provider: str
    root: str
    root_id: str = ""
    exclude: tuple = ()
    path: str = "path"

    @property
    def field(self):
        return "content_hash" if self.provider == "dropbox" else "remote_sha256"

    @property
    def scope(self):
        return {"provider": self.provider, "root": self.root, "root_id": self.root_id or None,
                "exclude": ["/".join(t) for t in self.exclude]}

    def blocked(self, path):
        parts, root = _parts(path), _parts(self.root)
        _check(parts[:len(root)] == root and len(parts) > len(root), "Pfad außerhalb des Zielordners.")
        tail = tuple(map(_key, parts[len(root):]))
        return any(tail[:len(x)] == x for x in self.exclude)


def _entry(raw, spec, *, page=False):
    """Normalisiere nur Felder, die der Abgleich benötigt."""
    _check(type(raw) is dict, "Ungültiger Bestandseintrag.")
    path = raw.get(spec.path)
    _parts(path)
    for k in ("path", "path_display"):
        _check(k not in raw or raw[k] == path, "Widersprüchliche Pfade.")
    _check("path_lower" not in raw or (_text(raw["path_lower"]) and _key(raw["path_lower"]) == _key(path)),
           "Widersprüchlicher Pfad.")
    kinds = [raw[k] for k in ("kind", ".tag", "object_type") if k in raw]
    kind = kinds[0] if kinds else "file"
    _check((not page or kinds) and kind in ("file", "folder") and all(v == kind for v in kinds),
           "Fehlender, widersprüchlicher oder unbekannter Eintragstyp.")
    _check(not (set(raw) & ({"sha256", "remote_sha256", "content_hash"} - {spec.field})),
           "Prüfsumme passt nicht zum Anbieter.")
    item = {spec.path: path, "kind": kind, "id": raw.get("id"), "rev": raw.get("rev")}
    for k in ("id", "rev"):
        _check(item[k] is None or _text(item[k]), "Ungültige ID oder Revision.")
    size, digest = raw.get("size"), raw.get(spec.field)
    if kind == "folder":
        _check((size is None or (type(size) is int and size == 0)) and digest is None,
               "Ordner enthält Dateidaten.")
    else:
        _check(type(size) is int and size >= 0, "Datei ohne gültige Bytezahl.")
        item["size"] = size
        if digest is not None:
            _check(type(digest) is str and re.fullmatch(r"[a-fA-F0-9]{64}", digest),
                   "Ungültige Prüfsumme im Bestand.")
            item[spec.field] = digest.lower()
    return item


class Bestand(dict):
    """(Hash, Größe) → Pfad. Fehlende Hashes bleiben separat."""
    def __init__(self):
        super().__init__()
        self.ohne_hash = ()
        self.versionen = {}


def _complete(raw):
    _check(type(raw) is dict and type(raw.get("entries")) is list
           and raw.get("truncated", False) is False and raw.get("vollstaendig", True) is True
           and raw.get("incompleteSearch", False) is False and raw.get("error") is None
           and type(raw.get("has_more")) is bool, "Bestand unvollständig oder ungültig.")


def _identity(spec, item):
    return {k: item[k] for k in (spec.path, "id", "rev", "size")}


def _proof(spec, item):
    _check(item.get("id") and item.get("rev") and item.get(spec.field),
           "Download ohne stabile ID, Revision oder Prüfsumme.")
    return {**_identity(spec, item), spec.field: item[spec.field]}


def _checksum(raw):
    body = {k: v for k, v in raw.items() if k != "inventory_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def inventory(raw, spec, *, strict=False):
    """Lese auch vorhandene Listen. Nur erzeugte v1-Listen sind als Cache verwendbar."""
    _complete(raw)
    _check(not raw["has_more"] and "request" not in raw and not raw.get("nextPageToken")
           and "cursor" not in raw, "Einzelne Seite ist kein vollständiger Bestand.")
    v1 = "format" in raw
    if v1:
        _check(raw["format"] == "muse-inventory-v1" and all(k in raw and raw[k] == v for k,v in spec.scope.items())
               and type(raw.get("pages")) is int and raw["pages"] > 0
               and raw.get("inventory_sha256") == _checksum(raw),
               "Bestandsversion, Ziel oder Prüfsumme ungültig.")
    else:
        private = spec.path == "path_display"
        _check(not strict and "inventory_sha256" not in raw and "pages" not in raw
               and raw.get("provider", spec.provider if private else None) == spec.provider
               and raw.get("root", spec.root if private else None) == spec.root
               and raw.get("root_id") in ((spec.root_id,) if spec.root_id else (None, "")), "Bestand gehört zu einem anderen Ziel.")
    result, missing, paths, ids = Bestand(), [], set(), set()
    for entry in raw["entries"]:
        item = _entry(entry, spec)
        path, ident = item[spec.path], item["id"]
        _check(not spec.blocked(path) and _key(path) not in paths, "Gesperrter oder doppelter Pfad.")
        paths.add(_key(path))
        if ident:
            _check(ident not in ids and ident != spec.root_id, "Doppelte Datei- oder Ordnerkennung.")
            ids.add(ident)
        if "download_proof" in entry:
            _check(v1 and item["kind"] == "file" and entry["download_proof"] == _proof(spec, item),
                   "Download-Nachweis passt nicht zur Revision.")
            item["download_proof"] = entry["download_proof"]
        _check(not v1 or item == entry, "Unvollständiger oder veränderter v1-Eintrag.")
        if item["kind"] == "file":
            size = item["size"]
            result.versionen[path] = _identity(spec, item)
            if spec.field in item:
                result[(item[spec.field], size)] = path
            else:
                missing.append((size, path.rsplit("/", 1)[-1].casefold(), path))
    result.ohne_hash = tuple(missing)
    return result


def collect(spec, fetch, cache=None):
    """Vollständiger Breitendurchlauf. Gesperrte Pfade kommen nie in die Warteschlange."""
    stored = {}
    if cache is not None:
        inventory(cache, spec, strict=True)
        stored = {e[spec.path]: e for e in cache["entries"] if "download_proof" in e}
    todo = deque([(spec.root, spec.root_id or None)])
    paths, ids, entries, pages = set(), {spec.root_id}, [], 0
    while todo:
        folder, folder_id = todo.popleft()
        cursor, visited = None, set()
        while True:
            pages += 1
            _check(pages <= 100000, "Seitenlimit erreicht. Kein vollständiger Bestand.")
            request = {"provider": spec.provider, "root": spec.root, "root_id": spec.root_id or None,
                       "folder": folder, "folder_id": folder_id, "recursive": False, "cursor": cursor}
            response = fetch(request.copy())
            _complete(response)
            _check(response.get("request") == request and response["request"]["recursive"] is False,
                   "Seite gehört zu einem anderen Ordner, Anbieter oder Cursor.")
            for entry in response["entries"]:
                item = _entry(entry, spec, page=True)
                path, ident = item[spec.path], item["id"]
                _check("download_proof" not in entry and (path.rpartition("/")[0] or "/") == folder,
                       "Falscher Elternordner oder fremder Nachweis.")
                _check(_key(path) not in paths and (not ident or ident not in ids), "Doppelter Pfad oder doppelte ID.")
                paths.add(_key(path))
                if ident:
                    ids.add(ident)
                if spec.blocked(path):
                    continue
                if item["kind"] == "folder":
                    _check(not spec.root_id or ident, "Ordner-ID bei ID-gebundenem Ziel fehlt.")
                    todo.append((path, ident))
                elif path in stored:
                    old = stored[path]
                    if _identity(spec, old) == _identity(spec, item):
                        _check(spec.field not in item or old[spec.field] == item[spec.field],
                               "Prüfsummen derselben Revision widersprechen sich.")
                        if spec.field not in item:
                            item[spec.field] = old[spec.field]
                            item["download_proof"] = old["download_proof"]
                entries.append(item)
            token = response.get("nextPageToken")
            if not response["has_more"]:
                _check(not token, "Weitere Seite trotz has_more=false.")
                break
            cursor = response.get("cursor") or token
            _check(_text(cursor) and cursor not in visited and (not token or token == cursor),
                   "Cursor fehlt, widerspricht dem Seitentoken oder wiederholt sich.")
            visited.add(cursor)
    raw = {"format": "muse-inventory-v1", **spec.scope, "pages": pages, "entries": entries, "has_more": False}
    raw["inventory_sha256"] = _checksum(raw)
    inventory(raw, spec, strict=True)
    return raw



def bind_download(spec, raw, before, after, digest):
    """Ergänze genau eine bisher hashlose Datei mit zwei gleichen Versionsnachweisen."""
    inventory(raw, spec, strict=True)
    records = []
    for meta in (before, after):
        _check(type(meta) is dict and meta.get("provider") == spec.provider
               and meta.get("root") == spec.root and meta.get("root_id") == (spec.root_id or None),
               "Download-Metadaten gehören zu einem anderen Ziel.")
        current = _entry(meta.get("entry"), spec, page=True)
        _check(current["kind"] == "file" and current["id"] and current["rev"]
               and not spec.blocked(current[spec.path]), "Keine eindeutige Dateiversion für den Download.")
        records.append(current)
    a, b = records
    _check(_identity(spec, a) == _identity(spec, b), "Dateiversion während des Downloads geändert.")
    matched = [e for e in raw["entries"] if e[spec.path] == a[spec.path]]
    _check(len(matched) == 1 and matched[0]["kind"] == "file"
           and _identity(spec, matched[0]) == _identity(spec, a) and spec.field not in matched[0],
           "Dateiversion fehlt im Bestand, ist abweichend oder bereits geprüft.")
    result = digest()
    _check(result["size"] == a["size"] and all(e.get(spec.field, result[spec.field]) == result[spec.field]
                                               for e in records), "Download stimmt nicht mit Metadaten überein.")
    new = {**matched[0], spec.field: result[spec.field]}
    new["download_proof"] = _proof(spec, new)
    updated = {**raw, "entries": [new if e is matched[0] else e for e in raw["entries"]]}
    updated["inventory_sha256"] = _checksum(updated)
    inventory(updated, spec, strict=True)
    return updated


def parsers(s):
    x = s.add_parser("bestand", help="Nächste Connector-Seite anfordern oder Vollbestand erstellen")
    x.add_argument("--seiten", required=True, type=Path)
    x.add_argument("--cache", type=Path, help="Älterer vollständiger v1-Bestand mit Download-Nachweisen")
    x.add_argument("--ausgabe", required=True, type=Path)
    x = s.add_parser("bestand-hash", help="Frischen Download einer unveränderten Revision gegenüberstellen")
    for option in ("bestand", "vorher", "nachher", "datei", "ausgabe"):
        x.add_argument("--" + option, required=True, type=Path)


def _publish(path, raw):
    _check(path.suffix == ".json" and not path.is_symlink() and not path.exists(),
           "Neue Ausgabedatei mit Endung .json erforderlich.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((json.dumps(raw, ensure_ascii=False, indent=1) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


class _Pending(Exception):
    pass


def run(args, spec, digest, state):
    """Lokaler Adapter. Exit 3 bedeutet, dass eine exakt bezeichnete Seite noch fehlt."""
    dest = args.ausgabe.absolute()
    _check(dest.resolve() == dest and not dest.is_relative_to(state.resolve()) and not dest.exists()
           and not dest.is_symlink() and dest.name != "zugang.json" and dest.suffix == ".json",
           "Eigene neue .json-Ausgabe außerhalb des Zustands wählen.")
    if args.befehl == "bestand-hash":
        _check(not args.datei.resolve().is_relative_to(state.resolve())
               and not os.path.samefile(args.vorher, args.nachher), "Separate Dateien für Download und Metadaten verwenden.")
        result = bind_download(spec, read(args.bestand), read(args.vorher), read(args.nachher),
                               lambda: digest(args.datei))
    else:
        folder = args.seiten.absolute()
        _check(folder.resolve() == folder and folder.is_dir() and not dest.is_relative_to(folder),
               "Separaten Seitenordner ohne Symlinks wählen.")
        names = {p.name for p in folder.iterdir()}
        _check(names == {f"{i:06}.json" for i in range(1, len(names)+1)},
               "Seitenordner enthält Lücken oder fremde Dateien.")
        count = 0

        def fetch(request):
            nonlocal count
            count += 1
            name = f"{count:06}.json"
            if name not in names:
                print(json.dumps({"status": "anfrage", "seite": name, "request": request}, ensure_ascii=False))
                raise _Pending
            return read(folder / name)

        try:
            cache = read(args.cache) if args.cache else None
            _check(not args.cache or type(cache) is dict, "Ungültiger Bestands-Cache.")
            result = collect(spec, fetch, cache)
        except _Pending:
            return 3
        _check(count == len(names), "Unerwartete Folgeseite nach Abschluss.")
    _publish(dest, result)
    print(json.dumps({"status":"vollstaendig", "pages":result["pages"], "entries":len(result["entries"])}))
    return 0
