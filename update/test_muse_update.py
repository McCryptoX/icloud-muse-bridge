#!/usr/bin/env python3
"""Offline-Tests für muse_update.py. Keine Verbindung, kein echtes Profil, nur temporäre Ordner."""
import base64, contextlib, hashlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import muse_update as u

# ---------- Vektoren aus ssh-keygen -Y sign mit einem synthetischen Testschlüssel ----------
SCHLUESSEL_A = "ecdsa-sha2-nistp521 AAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAAAIbmlzdHA1MjEAAACFBAFuYKgEk00oCUHIqJgvetLlQDIncOVQatBJN/bXZrsL9y6r+WC97qlM0eZWJ7YChskMoRQIKgIl8uIvmbnH5AIwwQFJ0vmDBv7Dp+9Kjx+b4NO6wBjUR12yJ245VbT5QkK+aA9HetHOpv7wlsMqe9nQeY/x+IWN2bZu0E7indvTtWpHxQ=="
NACHRICHT = b'{"format":1,"beispiel":"synthetisch"}\n'
SIG_GUT = b"""-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAAKwAAAATZWNkc2Etc2hhMi1uaXN0cDUyMQAAAAhuaXN0cDUyMQAAAI
UEAW5gqASTTSgJQciomC960uVAMidw5VBq0Ek39tdmuwv3Lqv5YL3uqUzR5lYntgKGyQyh
FAgqAiXy4i+ZucfkAjDBAUnS+YMG/sOn70qPH5vg07rAGNRHXbInbjlVtPlCQr5oD0d60c
6m/vCWwyp72dB5j/H4hY3Ztm7QTuKd29O1akfFAAAAGmljbG91ZC1tdXNlLWJyaWRnZS1y
ZWxlYXNlAAAAAAAAAAZzaGE1MTIAAACmAAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAACLAA
AAQgHyLfiJmIz4zyPfahJp1n2Lj3HleYAqBwuHDTx8wVGnUwpmIGQ2FgMCEKhsbTzKw7PJ
n9y4L3Zv3V1wkO75MiBRjgAAAEEJDS4lu3jn9lOzcc/tqc7t62ONrTYwkZyzMxk6DtXypa
cDUxoZQB7fxxIFifLyO5Hq+zSM8ccv45bNnPqGzravYg==
-----END SSH SIGNATURE-----
"""
SIG_NAMENSRAUM = b"""-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAAKwAAAATZWNkc2Etc2hhMi1uaXN0cDUyMQAAAAhuaXN0cDUyMQAAAI
UEAW5gqASTTSgJQciomC960uVAMidw5VBq0Ek39tdmuwv3Lqv5YL3uqUzR5lYntgKGyQyh
FAgqAiXy4i+ZucfkAjDBAUnS+YMG/sOn70qPH5vg07rAGNRHXbInbjlVtPlCQr5oD0d60c
6m/vCWwyp72dB5j/H4hY3Ztm7QTuKd29O1akfFAAAAEmFuZGVyZXItbmFtZW5zcmF1bQAA
AAAAAAAGc2hhNTEyAAAApwAAABNlY2RzYS1zaGEyLW5pc3RwNTIxAAAAjAAAAEIBsogzCl
L3biD9Bnva88JoyLVctT4TdCxwY5Q+14RB+0pvnlraxkP5eUI4KUtB7Ko809kNh42KRkyM
KLP9nNxZCAsAAABCATpBGKQZodOLhtSNipc3Iza5Rx+I+THgumW+eAdP4uk93LnCyIszL1
dkJ7qT3TdyNeub6yOsfttE94MyOacP6AGR
-----END SSH SIGNATURE-----
"""
SIG_FREMDER_SCHLUESSEL = b"""-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAAKwAAAATZWNkc2Etc2hhMi1uaXN0cDUyMQAAAAhuaXN0cDUyMQAAAI
UEAHb3l3vgNaT2286ZzV+La8TkXegPo4xzKuLjc3PQE+BnBgiClMv9XolQodHDIaY8QlPK
hglhmLmhIN8jZhnpVwBWAZlI8dWW/svNSaPQJt0iNY2QrisMDbGtLjs/f6g6NhIrAPuCeV
Jq+9A9LKQ/kM+jaS2WOd4qOE/2tByfDgG8LAcrAAAAGmljbG91ZC1tdXNlLWJyaWRnZS1y
ZWxlYXNlAAAAAAAAAAZzaGE1MTIAAACnAAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAACMAA
AAQgH6/d6rXSfWTtavq34vJ1h37g7olrn4usJ46K90tEKtIAxYgcrPsEZwFamJ5a91biR9
jkR0FkC8INWm/FcrCiQEPwAAAEIBT6/CFthJ/ZFbMZvxSfD5Y6t69QWZrzXu8EcfXtJpbM
nHoPlyw+8rayIDAGfP8jk2zy5xOF3n5QWb+MI/1EdFMbQ=
-----END SSH SIGNATURE-----
"""
SIG_LEER = b"""-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAAKwAAAATZWNkc2Etc2hhMi1uaXN0cDUyMQAAAAhuaXN0cDUyMQAAAI
UEAW5gqASTTSgJQciomC960uVAMidw5VBq0Ek39tdmuwv3Lqv5YL3uqUzR5lYntgKGyQyh
FAgqAiXy4i+ZucfkAjDBAUnS+YMG/sOn70qPH5vg07rAGNRHXbInbjlVtPlCQr5oD0d60c
6m/vCWwyp72dB5j/H4hY3Ztm7QTuKd29O1akfFAAAAGmljbG91ZC1tdXNlLWJyaWRnZS1y
ZWxlYXNlAAAAAAAAAAZzaGE1MTIAAACnAAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAACMAA
AAQgFMWK1fZuT88I7vlOIY9zhFx4AJlwyTNSf8SH4CwW4mWPB+1Zmw/MuzWYhMlpHlPt0i
D4igD3CC+r0m2fbzwdIGhgAAAEIB8o16SKWcx0jUHUPKjZzEJAMvDgyiUZFm7cf7ryqnHT
C3yEcD8ao4bisg8HehoXtcmkXusZPT2Llg4goz2twGWTo=
-----END SSH SIGNATURE-----
"""

# ---------- Signieren nur für Tests (synthetischer Schlüssel, nirgends sonst verwendet) ----------
TEST_D = int.from_bytes(hashlib.sha512(b"icloud-muse-bridge synthetischer Testschluessel").digest(), "big") % u.P521.n


def _s(b):
    return len(b).to_bytes(4, "big") + b


def _mpint(x):
    b = x.to_bytes((x.bit_length() + 7) // 8 or 1, "big")
    return b"\0" + b if b[0] & 0x80 else b


def test_schluessel(d=TEST_D):
    q = u._mal(u.P521, d, u.P521.G)
    punkt = b"\x04" + q[0].to_bytes(66, "big") + q[1].to_bytes(66, "big")
    blob = _s(b"ecdsa-sha2-nistp521") + _s(b"nistp521") + _s(punkt)
    return "ecdsa-sha2-nistp521 " + base64.b64encode(blob).decode(), blob


def signieren(nachricht, d=TEST_D, namensraum=u.NAMENSRAUM, hashname=b"sha512", r_s=None):
    _, blob = test_schluessel(d)
    h = hashlib.sha512 if hashname == b"sha512" else hashlib.sha256
    signiert = b"SSHSIG" + _s(namensraum) + _s(b"") + _s(hashname) + _s(h(nachricht).digest())
    e = int.from_bytes(hashlib.sha512(signiert).digest(), "big")
    n = u.P521.n
    k = int.from_bytes(hashlib.sha512(d.to_bytes(66, "big") + signiert).digest(), "big") % n or 1
    r = u._mal(u.P521, k, u.P521.G)[0] % n
    s = pow(k, -1, n) * (e + r * d) % n
    if r_s:
        r, s = r_s(r, s)
    sig = _s(b"ecdsa-sha2-nistp521") + _s(_s(_mpint(r)) + _s(_mpint(s)))
    roh = b"SSHSIG" + (1).to_bytes(4, "big") + _s(blob) + _s(namensraum) + _s(b"") + _s(hashname) + _s(sig)
    b64 = base64.b64encode(roh).decode()
    return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(b64[i:i + 70] for i in range(0, len(b64), 70))
            + "\n-----END SSH SIGNATURE-----\n").encode()


class Kurve(unittest.TestCase):
    def test_parameter(self):
        k = u.P521
        self.assertTrue(u._auf_kurve(k, k.G))
        self.assertIsNone(u._mal(k, k.n, k.G))
        self.assertEqual(k.n.bit_length(), 521)
        self.assertEqual(u._mal(k, k.n + 1, k.G), k.G)

    def test_eingetragener_release_schluessel_ist_gueltig(self):
        blob, q = u.schluessel_lesen(u.RELEASE_SCHLUESSEL)
        self.assertTrue(u._auf_kurve(u.P521, q))
        self.assertNotIn("@", u.RELEASE_SCHLUESSEL)


class Signatur(unittest.TestCase):
    def test_ssh_keygen_signatur_wird_angenommen(self):
        u.signatur_pruefen(NACHRICHT, SIG_GUT, SCHLUESSEL_A)
        u.signatur_pruefen(b"", SIG_LEER, SCHLUESSEL_A)

    def test_veraenderte_nachricht(self):
        for n in (NACHRICHT + b" ", NACHRICHT[:-1], NACHRICHT.replace(b"1", b"2"), b""):
            with self.subTest(n=n), self.assertRaises(u.SignaturFehler):
                u.signatur_pruefen(n, SIG_GUT, SCHLUESSEL_A)

    def test_anderer_namensraum_und_fremder_schluessel(self):
        with self.assertRaisesRegex(u.SignaturFehler, "anderen Zweck"):
            u.signatur_pruefen(NACHRICHT, SIG_NAMENSRAUM, SCHLUESSEL_A)
        with self.assertRaisesRegex(u.SignaturFehler, "nicht vom Release-Schlüssel"):
            u.signatur_pruefen(NACHRICHT, SIG_FREMDER_SCHLUESSEL, SCHLUESSEL_A)
        with self.assertRaisesRegex(u.SignaturFehler, "nicht vom Release-Schlüssel"):
            u.signatur_pruefen(NACHRICHT, SIG_GUT)

    def test_jedes_veraenderte_byte_wird_abgelehnt(self):
        roh = u._armor_lesen(SIG_GUT)
        for i in range(0, len(roh), 7):
            kaputt = bytearray(roh)
            kaputt[i] ^= 0x01
            b64 = base64.b64encode(bytes(kaputt)).decode()
            text = ("-----BEGIN SSH SIGNATURE-----\n" + b64 + "\n-----END SSH SIGNATURE-----\n").encode()
            with self.subTest(i=i), self.assertRaises(u.SignaturFehler):
                u.signatur_pruefen(NACHRICHT, text, SCHLUESSEL_A)

    def test_eigener_test_signierer_passt(self):
        schluessel, _ = test_schluessel()
        u.signatur_pruefen(b"abc", signieren(b"abc"), schluessel)
        with self.assertRaises(u.SignaturFehler):
            u.signatur_pruefen(b"abd", signieren(b"abc"), schluessel)

    def test_unzulaessige_parameter(self):
        schluessel, _ = test_schluessel()
        n = u.P521.n
        faelle = {
            "sha256": signieren(b"x", hashname=b"sha256"),
            "r=0": signieren(b"x", r_s=lambda r, s: (0, s)),
            "s=0": signieren(b"x", r_s=lambda r, s: (r, 0)),
            "r>=n": signieren(b"x", r_s=lambda r, s: (r + n, s)),
            "s>=n": signieren(b"x", r_s=lambda r, s: (r, s + n)),
            "fremder Schlüssel": signieren(b"x", d=TEST_D + 1),
        }
        for name, sig in faelle.items():
            with self.subTest(name), self.assertRaises(u.SignaturFehler):
                u.signatur_pruefen(b"x", sig, schluessel)

    def test_kaputte_huellen(self):
        for text in (b"", b"kein Format", SIG_GUT.replace(b"BEGIN", b"BEGINN"), SIG_GUT[:-40] + b"\n-----END SSH SIGNATURE-----\n",
                     SIG_GUT.replace(b"U1NI", b"U1N!"), b"x" * 9000, "ä".encode()):
            with self.subTest(text=text[:20]), self.assertRaises(u.SignaturFehler):
                u.signatur_pruefen(NACHRICHT, text, SCHLUESSEL_A)

    def test_anhaengsel_nach_der_signatur(self):
        roh = u._armor_lesen(SIG_GUT) + b"\0"
        text = ("-----BEGIN SSH SIGNATURE-----\n" + base64.b64encode(roh).decode() + "\n-----END SSH SIGNATURE-----\n").encode()
        with self.assertRaisesRegex(u.SignaturFehler, "Zusätzliche"):
            u.signatur_pruefen(NACHRICHT, text, SCHLUESSEL_A)

    def test_schluessel_nicht_auf_der_kurve(self):
        _, blob = test_schluessel()
        kaputt = blob[:-1] + bytes([blob[-1] ^ 1])
        with self.assertRaisesRegex(u.SignaturFehler, "Kurve"):
            u.schluessel_lesen("ecdsa-sha2-nistp521 " + base64.b64encode(kaputt).decode())

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen fehlt")
    def test_ssh_keygen_bestaetigt_test_signierer(self):
        schluessel, _ = test_schluessel()
        with tempfile.TemporaryDirectory() as t:
            Path(t, "erlaubt").write_text("release " + schluessel + "\n")
            Path(t, "sig").write_bytes(signieren(NACHRICHT))
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(Path(t, "erlaubt")), "-I", "release",
                                "-n", u.NAMENSRAUM.decode(), "-s", str(Path(t, "sig"))],
                               input=NACHRICHT, capture_output=True)
        if r.returncode != 0 and b"verify" not in r.stdout + r.stderr:
            self.skipTest("ssh-keygen ohne -Y verify")
        self.assertEqual(r.returncode, 0, r.stderr)


def manifest(release=2, pakete=None, aenderungen=("Synthetische Änderung",), commit="a" * 40):
    return {"format": 1, "release": release, "datum": "2026-12-18", "commit": commit,
            "pakete": pakete or {}, "aenderungen": list(aenderungen)}


class Manifest(unittest.TestCase):
    def roh(self, m):
        return json.dumps(m).encode()

    def test_gueltig(self):
        m = manifest(pakete={"mail": {"version": "2026-12-18.18", "dateien": {"icloud_mail.py": "0" * 64}}})
        self.assertEqual(u.manifest_pruefen(self.roh(m))["release"], 2)

    def test_ungueltig(self):
        gut = {"version": "1.0", "dateien": {"icloud_mail.py": "0" * 64}}
        faelle = [
            dict(manifest(pakete={"mail": gut}), extra=1),
            manifest(pakete={"fremd": gut}),
            manifest(pakete={"mail": {"version": "1.0", "dateien": {"../icloud_mail.py": "0" * 64}}}),
            manifest(pakete={"mail": {"version": "1.0", "dateien": {"icloud_mail.py": "0" * 64, "zustand": "0" * 64}}}),
            manifest(pakete={"mail": {"version": "1.0", "dateien": {"bestand.py": "0" * 64}}}),
            manifest(pakete={"mail": {"version": "1.0", "dateien": {"icloud_mail.py": "XYZ"}}}),
            manifest(pakete={"mail": {"version": "1 0", "dateien": {"icloud_mail.py": "0" * 64}}}),
            manifest(release=0, pakete={"mail": gut}),
            manifest(release=True, pakete={"mail": gut}),
            manifest(pakete={"mail": gut}, commit="main"),
            manifest(pakete={"mail": gut}, aenderungen=["a\nb"]),
            manifest(pakete={}),
        ]
        for m in faelle:
            with self.subTest(m=m), self.assertRaises(u.UpdateFehler):
                u.manifest_pruefen(self.roh(m))
        with self.assertRaises(u.UpdateFehler):
            u.manifest_pruefen(b"\xff")


# ---------- Ablauf mit Testpaketen ----------

PROGRAMM = '''import os, sys
VERSION = "{version}"
if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--version"]:
        print(VERSION); sys.exit(0)
    if a == ["--vorab"]:
        print("ok"); sys.exit(0)
    if len(a) == 3 and a[0] == "--zustand" and a[2] == "update-bereit":
        if os.path.exists(os.path.join(a[1], "OFFEN")):
            print("GESTOPPT: Update jetzt nicht möglich: Transfer in Arbeit", file=sys.stderr); sys.exit(1)
        print("UPDATE-BEREIT"); sys.exit(0)
    sys.exit(2)
'''
TESTDATEI = '''import os, unittest
class T(unittest.TestCase):
    def test_umgebung(self):
        self.assertFalse([k for k in os.environ if k.startswith("ICLOUD_")])
        self.assertIn("icloud-update-test-", os.environ["HOME"])
        self.assertFalse(os.path.exists("TESTS_SCHEITERN_HIER"))
        self.assertFalse(os.path.exists("zustand/BERUEHRT"))
'''
HAUPT = {"mail": "icloud_mail.py", "kalender": "icloud_kalender.py", "update": "muse_update.py"}


def dateien(paket, version, test=TESTDATEI):
    return {HAUPT[paket]: PROGRAMM.format(version=version).encode(), "test_paket.py": test.encode()}


class Ablauf(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="icloud-update-ablauf-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.schluessel, _ = test_schluessel()
        for ziel, wert in ((u, "RELEASE_SCHLUESSEL"),):
            p = mock.patch.object(ziel, wert, self.schluessel)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": "/nirgends", "ICLOUD_APP_PASSWORT": "x"})
        p.start()
        self.addCleanup(p.stop)
        self.inst = {}
        for paket, version in (("mail", "1"), ("kalender", "1"), ("update", "1")):
            d = self.tmp / paket
            d.mkdir()
            for name, daten in dateien(paket, version).items():
                (d / name).write_bytes(daten)
            self.inst[paket] = d
        zm = self.inst["mail"] / "zustand"
        zm.mkdir(mode=0o700)
        (zm / "Verlauf.json").write_text('{"echt": {"status": "offen"}}', encoding="utf-8")
        self.zustand_vorher = self.schnappschuss(zm)
        self.z = self.tmp / "update-zustand"
        self.netz = {}
        self.abrufe = []
        p = mock.patch.object(u, "HOLEN", self.holen)
        p.start()
        self.addCleanup(p.stop)
        self.ok("einrichten", "--mail", str(self.inst["mail"]), "--kalender", str(self.inst["kalender"]),
                "--update", str(self.inst["update"]), "--python-mail", sys.executable,
                "--python-kalender", sys.executable, "--python-update", sys.executable)

    @staticmethod
    def schnappschuss(ordner):
        return {p.name: p.read_bytes() for p in sorted(ordner.iterdir()) if p.is_file()}

    def holen(self, url, grenze):
        self.abrufe.append(url)
        if url not in self.netz:
            raise u.UpdateFehler("Download fehlgeschlagen (HTTP 404).")
        return self.netz[url]

    def veroeffentlichen(self, release, versionen, signatur=None, aendern=None, tests=None):
        pakete, commit = {}, hashlib.sha1(str(release).encode()).hexdigest()
        for paket, version in versionen.items():
            inhalt = dateien(paket, version, tests.get(paket, TESTDATEI) if tests else TESTDATEI)
            pakete[paket] = {"version": version, "dateien": {n: hashlib.sha256(d).hexdigest() for n, d in inhalt.items()}}
            for name, daten in inhalt.items():
                url = u.DATEI_URL.format(repo=u.REPO, commit=commit, ordner=u.PAKETE[paket][0], name=name)
                self.netz[url] = aendern(name, daten) if aendern else daten
        roh = (json.dumps(manifest(release=release, pakete=pakete, commit=commit), indent=1) + "\n").encode()
        self.netz[u.MANIFEST_URL] = roh
        self.netz[u.SIGNATUR_URL] = signatur(roh) if signatur else signieren(roh)

    def lauf(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = u.main(["--zustand", str(self.z)] + list(argv))
        return code, out.getvalue() + err.getvalue()

    def ok(self, *argv):
        code, text = self.lauf(*argv)
        self.assertEqual(code, 0, text)
        return text

    def stopp(self, *argv):
        code, text = self.lauf(*argv)
        self.assertEqual(code, 1, text)
        self.assertIn("GESTOPPT", text)
        return text

    def version(self, paket):
        return u.Updater.installierte_version(self.inst[paket], HAUPT[paket])

    def zustand(self):
        return json.loads((self.z / "update.json").read_text(encoding="utf-8"))

    def tearDown(self):
        # Der Mail-Zustand bleibt in jedem Fall unverändert.
        self.assertEqual(self.schnappschuss(self.inst["mail"] / "zustand"),
                         {**self.zustand_vorher, **({"lauf.sperre": b""} if (self.inst["mail"] / "zustand" / "lauf.sperre").exists() else {})})

    def test_fragen_meldet_nur(self):
        self.veroeffentlichen(2, {"mail": "2", "kalender": "1"})
        text = self.ok("pruefen")
        self.assertIn("NEU: Release 2", text)
        self.assertIn("mail: 1 -> 2", text)
        self.assertNotIn("kalender:", text)
        self.assertIn("Synthetische Änderung", text)
        self.assertEqual(self.version("mail"), "1")
        self.assertEqual(self.zustand()["angebot"], 2)

    def test_gleiche_version_nur_begleitdateien(self):
        (self.inst["kalender"] / "test_paket.py").unlink()
        self.veroeffentlichen(2, {"mail": "2", "kalender": "1"})
        text = self.ok("pruefen")
        self.assertIn("kalender: 1 (gleiche Version, nur Begleitdateien)", text)

    def test_einmal_am_tag(self):
        self.veroeffentlichen(2, {"mail": "2"})
        self.ok("pruefen")
        vorher = len(self.abrufe)
        text = self.ok("pruefen")
        self.assertEqual(len(self.abrufe), vorher)
        self.assertIn("OFFEN: Release 2", text)
        self.ok("pruefen", "--jetzt")
        self.assertGreater(len(self.abrufe), vorher)

    def test_installieren_sichert_und_ersetzt(self):
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2", "update": "2"})
        alt = self.schnappschuss(self.inst["mail"])
        text = self.ok("installieren", "--release", "2")
        self.assertIn("FERTIG", text)
        for paket in ("mail", "kalender", "update"):
            self.assertEqual(self.version(paket), "2")
        z = self.zustand()
        self.assertEqual(z["release"], 2)
        sicherung = self.z / "sicherungen" / z["letzte_installation"]["ordner"] / "mail"
        self.assertEqual(self.schnappschuss(sicherung)[HAUPT["mail"]], alt[HAUPT["mail"]])
        self.assertFalse((self.z / "arbeit").exists())
        self.assertEqual(oct((self.inst["mail"] / HAUPT["mail"]).stat().st_mode & 0o777), "0o600")
        self.assertIn("AKTUELL", self.ok("pruefen", "--jetzt"))

    def test_falsche_releasenummer(self):
        self.veroeffentlichen(3, {"mail": "3"})
        self.assertIn("nicht 2", self.stopp("installieren", "--release", "2"))
        self.assertEqual(self.version("mail"), "1")

    def test_ungueltige_signatur_installiert_nichts(self):
        self.veroeffentlichen(2, {"mail": "2"}, signatur=lambda roh: signieren(roh, d=TEST_D + 7))
        self.ok("modus", "automatisch")
        text = self.stopp("pruefen")
        self.assertIn("SIGNATUR UNGÜLTIG", text)
        self.assertEqual(self.version("mail"), "1")
        self.stopp("installieren", "--release", "2")
        self.assertEqual(self.version("mail"), "1")

    def test_manifest_nach_signatur_veraendert(self):
        self.veroeffentlichen(2, {"mail": "2"})
        self.netz[u.MANIFEST_URL] = self.netz[u.MANIFEST_URL].replace(b'"2"', b'"9"')
        self.assertIn("SIGNATUR UNGÜLTIG", self.stopp("installieren", "--release", "2"))

    def test_veraenderte_datei_installiert_nichts(self):
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"},
                              aendern=lambda n, d: d + b"\n# fremd\n" if n == HAUPT["kalender"] else d)
        text = self.stopp("installieren", "--release", "2")
        self.assertIn("Prüfsumme", text)
        self.assertEqual((self.version("mail"), self.version("kalender")), ("1", "1"))
        self.assertNotIn("letzte_installation", self.zustand())

    def test_vorabtest_scheitert_installiert_nichts(self):
        kaputt = TESTDATEI + "    def test_kaputt(self):\n        self.fail('rot')\n"
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"}, tests={"kalender": kaputt})
        text = self.stopp("installieren", "--release", "2")
        self.assertIn("kalender: Prüfung", text)
        self.assertEqual((self.version("mail"), self.version("kalender")), ("1", "1"))
        self.assertIn(2, self.zustand()["fehlgeschlagen"])

    def test_offener_mailvorgang_sperrt(self):
        (self.inst["mail"] / "zustand" / "OFFEN").write_text("")
        self.zustand_vorher = self.schnappschuss(self.inst["mail"] / "zustand")
        self.veroeffentlichen(2, {"mail": "2"})
        self.assertIn("Transfer in Arbeit", self.stopp("installieren", "--release", "2"))
        self.assertEqual(self.version("mail"), "1")
        self.assertNotIn(2, self.zustand().get("fehlgeschlagen", []))
        # Ist der Vorgang geklärt, installiert der automatische Lauf beim nächsten Mal.
        (self.inst["mail"] / "zustand" / "OFFEN").unlink()
        self.zustand_vorher = self.schnappschuss(self.inst["mail"] / "zustand")
        self.ok("modus", "automatisch")
        self.assertIn("automatisch installiert", self.ok("pruefen", "--jetzt"))
        self.assertEqual(self.version("mail"), "2")

    def test_aktiver_maillauf_sperrt(self):
        import fcntl
        self.veroeffentlichen(2, {"mail": "2"})
        with open(self.inst["mail"] / "zustand" / "lauf.sperre", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("Lauf ist gerade aktiv", self.stopp("installieren", "--release", "2"))
        self.assertEqual(self.version("mail"), "1")
        self.assertNotIn(2, self.zustand().get("fehlgeschlagen", []))

    def test_test_am_zielort_scheitert_setzt_zurueck(self):
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        alt = self.schnappschuss(self.inst["kalender"])
        text = self.stopp("installieren", "--release", "2")
        self.assertIn("Bereits installiert: mail", text)
        self.assertEqual(self.version("mail"), "2")
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)
        z = self.zustand()
        self.assertEqual(z["release"], 0)
        self.assertEqual(z["letzte_installation"]["pakete"], ["mail"])
        # Automatisch wird ein fehlgeschlagenes Release nicht erneut versucht.
        self.ok("modus", "automatisch")
        text = self.ok("pruefen", "--jetzt")
        self.assertIn("FEHLGESCHLAGEN", text)
        self.assertEqual(self.version("kalender"), "1")

    def test_symlink_am_ziel_stoppt(self):
        ziel = self.inst["kalender"] / HAUPT["kalender"]
        echt = self.tmp / "echt.py"
        shutil.move(str(ziel), str(echt))
        ziel.symlink_to(echt)
        self.veroeffentlichen(2, {"kalender": "2"})
        self.assertIn("Symlink", self.stopp("installieren", "--release", "2"))
        self.assertTrue(ziel.is_symlink())

    def test_ueberspringen(self):
        self.veroeffentlichen(2, {"mail": "2"})
        self.ok("ueberspringen", "--release", "2")
        self.ok("modus", "automatisch")
        self.assertIn("UEBERSPRUNGEN", self.ok("pruefen", "--jetzt"))
        self.assertEqual(self.version("mail"), "1")
        self.veroeffentlichen(3, {"mail": "3"})
        self.assertIn("FERTIG", self.ok("pruefen", "--jetzt"))
        self.assertEqual(self.version("mail"), "3")

    def test_automatisch(self):
        self.ok("modus", "automatisch")
        self.veroeffentlichen(2, {"mail": "2", "update": "2"})
        text = self.ok("pruefen")
        self.assertIn("automatisch installiert", text)
        self.assertEqual((self.version("mail"), self.version("update")), ("2", "2"))

    def test_aelteres_release_wird_nicht_installiert(self):
        self.veroeffentlichen(5, {"mail": "5"})
        self.ok("installieren", "--release", "5")
        self.veroeffentlichen(4, {"mail": "4"})
        self.ok("modus", "automatisch")
        self.assertIn("älter", self.ok("pruefen", "--jetzt"))
        self.assertEqual(self.version("mail"), "5")
        self.stopp("installieren", "--release", "4")

    def test_zurueck(self):
        alt = {p: self.schnappschuss(self.inst[p]) for p in ("mail", "kalender")}
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.ok("installieren", "--release", "2")
        text = self.ok("zurueck")
        self.assertIn("ZURUECKGESETZT: mail 1", text)
        for p in ("mail", "kalender"):
            self.assertEqual(self.schnappschuss(self.inst[p]), alt[p])
        z = self.zustand()
        self.assertEqual((z["release"], z["uebersprungen"]), (0, [2]))
        self.ok("modus", "automatisch")
        self.assertIn("UEBERSPRUNGEN", self.ok("pruefen", "--jetzt"))
        self.stopp("zurueck")

    def test_neue_datei_wird_beim_zurueck_entfernt(self):
        (self.inst["mail"] / "test_paket.py").unlink()
        self.veroeffentlichen(2, {"mail": "2"})
        self.ok("installieren", "--release", "2")
        self.assertTrue((self.inst["mail"] / "test_paket.py").exists())
        self.ok("zurueck")
        self.assertFalse((self.inst["mail"] / "test_paket.py").exists())
        self.assertEqual(self.version("mail"), "1")

    def test_nicht_eingerichtet(self):
        shutil.rmtree(self.z)
        self.assertIn("Noch nicht eingerichtet", self.stopp("pruefen"))

    def test_status(self):
        text = self.ok("status")
        self.assertIn("Modus fragen", text)
        self.assertIn("mail: 1", text)


class Pruefbericht(Ablauf):
    """Regressionsfälle aus dem Prüfbericht zu Release 4 (Nummern im Testnamen)."""

    def kalender_b(self, version):
        b = self.tmp / "kalender-b"
        b.mkdir()
        for name, daten in dateien("kalender", version).items():
            (b / name).write_bytes(daten)
        return b

    def test_02_gemeinsamer_zustand_mit_mail_wird_abgelehnt(self):
        zm = self.inst["mail"] / "zustand"
        (zm / "arbeit").mkdir()
        (zm / "arbeit" / "beleg.txt").write_text("fremd")
        (zm / "sicherungen" / "vor-update").mkdir(parents=True)
        (zm / "sicherungen" / "vor-update" / "Verlauf.json").write_text("{}")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = u.main(["--zustand", str(zm), "einrichten", "--mail", str(self.inst["mail"])])
        self.assertEqual(code, 1)
        self.assertEqual((zm / "arbeit" / "beleg.txt").read_text(), "fremd")
        self.assertTrue((zm / "sicherungen" / "vor-update" / "Verlauf.json").exists())
        self.assertFalse((zm / "update.json").exists())

    def test_02_fremde_ordner_im_eigenen_zustand_bleiben(self):
        (self.z / "arbeit").mkdir()
        (self.z / "arbeit" / "fremd.txt").write_text("x")
        self.veroeffentlichen(2, {"kalender": "2"})
        self.assertIn("gehört nicht dem Updater", self.stopp("installieren", "--release", "2"))
        self.assertTrue((self.z / "arbeit" / "fremd.txt").exists())
        shutil.rmtree(self.z / "arbeit")
        (self.z / "sicherungen" / "fremd").mkdir(parents=True)
        for r in range(2, 7):
            self.veroeffentlichen(r, {"kalender": str(r)})
            self.ok("installieren", "--release", str(r))
        self.assertTrue((self.z / "sicherungen" / "fremd").is_dir())
        self.assertEqual(len([p for p in (self.z / "sicherungen").iterdir() if p.name != "fremd"]), u.SICHERUNGEN_BEHALTEN)

    def test_04_nach_vorabtest_veraenderte_arbeitskopie_wird_nicht_eingesetzt(self):
        alt = self.schnappschuss(self.inst["kalender"])
        original = u.Updater.tests

        def tests(upd, paket, ordner, python, version):
            original(upd, paket, ordner, python, version)
            if "arbeit" in Path(ordner).parts:
                with open(Path(ordner) / HAUPT[paket], "ab") as f:
                    f.write(b"\n")
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u.Updater, "tests", tests):
            self.assertIn("weicht vom signierten Manifest ab", self.stopp("installieren", "--release", "2"))
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)

    def test_05_teilinstallation_wird_nicht_zurueckgestuft(self):
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        self.veroeffentlichen(3, {"mail": "3", "kalender": "3"})
        self.stopp("installieren", "--release", "3")
        self.assertEqual(self.version("mail"), "3")
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").unlink()
        self.ok("modus", "automatisch")
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.assertIn("älter", self.ok("pruefen", "--jetzt"))
        self.stopp("installieren", "--release", "2")
        self.assertEqual((self.version("mail"), self.version("kalender")), ("3", "1"))

    def test_05_neu_eingerichtete_neuere_version_wird_nicht_zurueckgestuft(self):
        for name, daten in dateien("mail", "4").items():
            (self.inst["mail"] / name).write_bytes(daten)
        self.ok("modus", "automatisch")
        self.veroeffentlichen(3, {"mail": "3"})
        self.assertIn("ältere Version", self.lauf("pruefen", "--jetzt")[1])
        self.assertEqual(self.version("mail"), "4")

    def test_06_zurueck_nach_pfadwechsel_schreibt_nicht_in_die_andere_installation(self):
        self.veroeffentlichen(2, {"kalender": "2"})
        self.ok("installieren", "--release", "2")
        b = self.kalender_b("8")
        vorher = self.schnappschuss(b)
        self.ok("einrichten", "--kalender", str(b))
        self.assertIn("Nichts zurückgesetzt", self.stopp("zurueck"))
        self.assertEqual(self.schnappschuss(b), vorher)
        self.assertEqual(self.version("kalender"), "2")

    def test_07_lokaler_schreibfehler_hinterlaesst_rueckweg(self):
        original = u._schreibe_atomar
        ziel = (self.inst["kalender"] / HAUPT["kalender"]).resolve()
        gescheitert = []

        def schreiben(pfad, daten, rechte=0o600):
            if Path(pfad).resolve() == ziel and not gescheitert:
                gescheitert.append(1)
                raise PermissionError("simuliert")
            return original(pfad, daten, rechte)
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        with mock.patch.object(u, "_schreibe_atomar", schreiben):
            text = self.stopp("installieren", "--release", "2")
        self.assertIn("Lokaler Dateifehler", text)
        self.assertEqual((self.version("mail"), self.version("kalender")), ("2", "1"))
        z = self.zustand()
        self.assertEqual(z["letzte_installation"]["pakete"], ["mail"])
        self.assertIn(2, z["fehlgeschlagen"])
        self.assertIn("ZURUECKGESETZT: mail 1", self.ok("zurueck"))

    def test_volle_platte_sperrt_das_release_nicht(self):
        import errno
        original = u._schreibe_atomar
        ziel = (self.inst["kalender"] / HAUPT["kalender"]).resolve()
        voll = [True]

        def schreiben(pfad, daten, rechte=0o600):
            if voll and Path(pfad).resolve() == ziel:
                raise OSError(errno.ENOSPC, "voll")
            return original(pfad, daten, rechte)
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u, "_schreibe_atomar", schreiben):
            text = self.stopp("installieren", "--release", "2")
            self.assertIn("Kein freier Speicherplatz", text)
            self.assertEqual(self.version("kalender"), "1")
            self.assertNotIn(2, self.zustand().get("fehlgeschlagen", []))
            voll.clear()
            self.ok("installieren", "--release", "2")
        self.assertEqual(self.version("kalender"), "2")

    def test_11_beschaedigte_sicherung_wird_nicht_zurueckgeschrieben(self):
        self.veroeffentlichen(2, {"kalender": "2"})
        self.ok("installieren", "--release", "2")
        li = self.zustand()["letzte_installation"]
        (self.z / "sicherungen" / li["ordner"] / "kalender" / HAUPT["kalender"]).write_bytes(b"")
        self.assertIn("beschädigt", self.stopp("zurueck"))
        self.assertEqual(self.version("kalender"), "2")
        self.assertEqual(self.zustand()["letzte_installation"], li)

    def test_12_aktiver_maillauf_stoppt_zurueck_vor_jeder_aenderung(self):
        import fcntl
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.ok("installieren", "--release", "2")
        with open(self.inst["mail"] / "zustand" / "lauf.sperre", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.stopp("zurueck")
        self.assertEqual((self.version("mail"), self.version("kalender")), ("2", "2"))
        self.assertEqual(self.zustand()["release"], 2)

    def test_13_beschaedigte_update_json_wird_beim_einrichten_nicht_ueberschrieben(self):
        (self.z / "update.json").write_bytes(b"{")
        self.assertIn("beschädigt", self.stopp("einrichten", "--kalender", str(self.inst["kalender"])))
        self.assertEqual((self.z / "update.json").read_bytes(), b"{")

    def test_21_automatik_meldet_sich_nicht_mit_neu(self):
        self.ok("modus", "automatisch")
        self.veroeffentlichen(2, {"mail": "2"})
        text = self.ok("pruefen", "--jetzt")
        self.assertTrue(text.startswith("AUTOMATISCH: Release 2"), text)
        self.assertNotIn("NEU:", text)



class Pruefbericht6(Pruefbericht):
    """Regressionsfälle aus dem Prüfbericht zu Release 6 (U-Nummern im Testnamen)."""

    def schreibschutz(self):
        """Simulierter Schreibschutz für Ordner in der zurückgegebenen Menge. Unabhängig von Dateirechten,
        denn als root (etwa in einem Container) sperrt chmod nichts."""
        gesperrt = set()
        original = tempfile.mkstemp

        def mkstemp(*a, dir=None, **kw):
            if dir is not None and Path(dir).resolve() in gesperrt:
                raise PermissionError("schreibgeschützt (simuliert)")
            return original(*a, dir=dir, **kw)
        umbenennen = os.replace

        def replace(von, nach, **kw):
            if Path(nach).parent.resolve() in gesperrt:
                raise PermissionError("schreibgeschützt (simuliert)")
            return umbenennen(von, nach, **kw)
        for p in (mock.patch.object(u.tempfile, "mkstemp", mkstemp), mock.patch.object(u.os, "replace", replace)):
            p.start()
            self.addCleanup(p.stop)
        return gesperrt

    def platte_voll(self, wann):
        """Ab wann() scheitert jedes Anlegen einer Datei im Kalenderordner. Umbenennen geht weiter."""
        import errno
        original, ordner = tempfile.mkstemp, self.inst["kalender"].resolve()

        def mkstemp(*a, dir=None, **kw):
            if dir is not None and Path(dir).resolve() == ordner and wann():
                raise OSError(errno.ENOSPC, "voll")
            return original(*a, dir=dir, **kw)
        return mock.patch.object(u.tempfile, "mkstemp", mkstemp)

    def test_volle_platte_mitten_im_austausch_laesst_die_alte_version_vollstaendig(self):
        # Prüfbericht Runde 4, U1: Nach der ersten ersetzten Datei lässt sich nichts mehr anlegen.
        alt = self.schnappschuss(self.inst["kalender"])
        self.veroeffentlichen(2, {"kalender": "2"})
        gemischt = []

        def wann():
            gemischt.append(self.version("kalender") == "2")
            return gemischt[-1]
        with self.platte_voll(wann):
            text = self.stopp("installieren", "--release", "2")
        self.assertTrue(any(gemischt))
        self.assertIn("Kein freier Speicherplatz", text)
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)
        self.assertEqual(list(self.inst["kalender"].glob(".tmp-*")), [])
        self.ok("installieren", "--release", "2")
        self.assertEqual(self.version("kalender"), "2")
        self.assertEqual(list(self.inst["kalender"].glob(".tmp-*")), [])

    def test_zuruecksetzen_entfernt_auch_erst_neu_angelegte_dateien(self):
        modul = sys.modules[__name__]
        original = modul.dateien

        def mehr(paket, version, test=TESTDATEI):
            d = original(paket, version, test)
            return {**d, "neu.py": b"NEU = 1\n"} if version == "2" else d
        alt = self.schnappschuss(self.inst["kalender"])
        with mock.patch.object(modul, "dateien", mehr):
            self.veroeffentlichen(2, {"kalender": "2"})
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        self.stopp("installieren", "--release", "2")
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").unlink()
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)

    def test_reste_eines_harten_abbruchs_werden_entfernt(self):
        ordner = self.inst["kalender"]
        for name in (".tmp-update-abcdefgh", ".tmp-update-rueck-ab12_xyz", ".tmp-fremd", ".tmp-update-zu-lang-fremd"):
            (ordner / name).write_text("x")
        self.veroeffentlichen(2, {"kalender": "2"})
        self.ok("installieren", "--release", "2")
        self.assertEqual(sorted(p.name for p in ordner.glob(".tmp-*")), [".tmp-fremd", ".tmp-update-zu-lang-fremd"])

    def test_volle_platte_vor_der_installation_blockiert_spaeter_nichts(self):
        # Prüfbericht Runde 4, U2 bis U4: Arbeitsmarke, Prüftag und Teststart.
        import errno
        voll = OSError(errno.ENOSPC, "voll")
        schreiben, original_run, original_speichern = Path.write_bytes, u.subprocess.run, u.Updater.speichern

        def marke(pfad, daten):
            if pfad.name == u.ARBEIT_MARKE:
                raise voll
            return schreiben(pfad, daten)

        def run(befehl, *a, **kw):
            if "--version" in befehl:
                raise voll
            return original_run(befehl, *a, **kw)
        self.ok("modus", "automatisch")
        self.veroeffentlichen(2, {"kalender": "2"})
        for name, stelle in (("Prüftag", mock.patch.object(u.Updater, "speichern", side_effect=voll)),
                             ("Marke", mock.patch.object(Path, "write_bytes", marke)),
                             ("Teststart", mock.patch.object(u.subprocess, "run", run))):
            with self.subTest(name), stelle:
                rc, text = self.lauf("pruefen", "--jetzt")
                self.assertEqual(rc, 1)
                self.assertIn("Kein freier Speicherplatz", text)
                self.assertEqual("AUTOMATISCH" in text, name != "Prüftag")
                self.assertNotIn(2, self.zustand().get("fehlgeschlagen", []))
                self.assertFalse((self.z / "arbeit").exists())
                self.assertEqual(list((self.z / "sicherungen").glob("*")), [])
        self.assertIn("FERTIG", self.ok("pruefen", "--jetzt"))

    def sicherung(self, paket):
        li = self.zustand()["letzte_installation"]
        return self.z / "sicherungen" / li.get("sicherungen", {}).get(paket, li["ordner"]) / paket

    def test_u1_alter_rueckweg_ohne_pfad_trifft_nach_einrichten_nicht_den_neuen_ordner(self):
        self.veroeffentlichen(2, {"kalender": "2"})
        self.ok("installieren", "--release", "2")
        # So schreibt 1.0.0 Rückweg und Sicherung: ohne pfade, sicherungen, pfad und sha256.
        z = self.zustand()
        for feld in ("pfade", "sicherungen"):
            z["letzte_installation"].pop(feld, None)
        (self.z / "update.json").write_text(json.dumps(z), encoding="utf-8")
        info = self.sicherung("kalender") / "SICHERUNG.json"
        alt = json.loads(info.read_text())
        info.write_text(json.dumps({"dateien": alt["dateien"], "vorhanden": alt["vorhanden"]}))
        b = self.kalender_b("2")
        vorher = self.schnappschuss(b)
        self.ok("einrichten", "--kalender", str(b))
        self.assertIn("Nichts zurückgesetzt", self.stopp("zurueck"))
        self.assertEqual(self.schnappschuss(b), vorher)
        self.assertEqual(self.version("kalender"), "2")

    def test_u3_veraenderte_arbeitskopie_startet_update_bereit_nicht(self):
        original_tests, original_run = u.Updater.tests, u.subprocess.run
        starts, umgebungen = [], []

        def tests(upd, paket, ordner, python, version):
            original_tests(upd, paket, ordner, python, version)
            if "arbeit" in Path(ordner).parts and getattr(self, "aendern", False):
                with open(Path(ordner) / HAUPT[paket], "ab") as f:
                    f.write(b"\n")

        def run(befehl, *a, **kw):
            if "update-bereit" in befehl:
                starts.append(befehl)
                umgebungen.append(kw.get("env"))
            return original_run(befehl, *a, **kw)
        self.veroeffentlichen(2, {"mail": "2"})
        with mock.patch.object(u.Updater, "tests", tests), mock.patch.object(u.subprocess, "run", run):
            self.aendern = True
            self.assertIn("weicht vom signierten Manifest ab", self.stopp("installieren", "--release", "2"))
            self.assertEqual(starts, [])
            self.assertEqual(self.version("mail"), "1")
            # Unverändert startet es, ohne ICLOUD-Variablen.
            self.aendern = False
            self.ok("installieren", "--release", "2")
        self.assertEqual(len(starts), 1)
        self.assertFalse([k for k in umgebungen[0] if k.startswith("ICLOUD_")])
        self.assertEqual(self.version("mail"), "2")

    def test_u4_abschlussfehler_laesst_den_rueckweg_auffindbar(self):
        original = u.Updater.speichern

        def speichern(upd, d):
            if d.get("release") == 2:
                raise PermissionError("simuliert")
            return original(upd, d)
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u.Updater, "speichern", speichern):
            self.assertEqual(self.lauf("installieren", "--release", "2")[0], 1)
        self.assertEqual(self.version("kalender"), "2")
        self.assertIn("ZURUECKGESETZT: kalender 1", self.ok("zurueck"))

    def test_u4_gescheiterte_wiederherstellung_laesst_den_rueckweg_auffindbar(self):
        original = u._schreibe_atomar
        ordner = self.inst["kalender"]
        alt = self.schnappschuss(ordner)

        gesperrt = self.schreibschutz()

        def schreiben(pfad, daten, rechte=0o600):
            if Path(pfad).parent.resolve() == ordner.resolve() and Path(pfad).name == "test_paket.py":
                gesperrt.add(ordner.resolve())  # ab jetzt auch die Wiederherstellung
                raise PermissionError("simuliert")
            return original(pfad, daten, rechte)
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u, "_schreibe_atomar", schreiben):
            text = self.stopp("installieren", "--release", "2")
        self.assertIn("Gemischter Stand", text)
        self.assertNotIn("Nichts installiert", text)
        gesperrt.clear()
        self.assertEqual(self.zustand()["letzte_installation"]["pakete"], ["kalender"])
        self.ok("zurueck")
        self.assertEqual(self.schnappschuss(ordner), alt)

    def gemischter_stand(self, paket):
        """Erster Versuch für Release 2 ersetzt das Hauptprogramm, scheitert an test_paket.py, und auch die
        sofortige Wiederherstellung scheitert. Rückgabe: Stand vor dem Versuch."""
        original = u._schreibe_atomar
        ordner = self.inst[paket]
        alt = self.schnappschuss(ordner)
        gesperrt = self.schreibschutz()

        def schreiben(pfad, daten, rechte=0o600):
            if Path(pfad).parent.resolve() == ordner.resolve() and Path(pfad).name == "test_paket.py":
                gesperrt.add(ordner.resolve())
                raise PermissionError("simuliert")
            return original(pfad, daten, rechte)
        with mock.patch.object(u, "_schreibe_atomar", schreiben):
            self.assertIn("Gemischter Stand", self.stopp("installieren", "--release", "2"))
        gesperrt.clear()
        self.assertEqual(self.schnappschuss(ordner)[HAUPT[paket]], dateien(paket, "2")[HAUPT[paket]])
        self.assertEqual(self.schnappschuss(ordner)["test_paket.py"], alt["test_paket.py"])
        return alt

    def test_a1_zurueck_nach_gemischtem_mailstand(self):
        # Antigravity zu Release 9, Befund 1: Das neue Mailprogramm braucht ein neues Begleitmodul. Im gemischten
        # Stand stürzt es bei update-bereit ab. zurueck fragt dann das gesicherte alte Programm.
        modul = sys.modules[__name__]
        original = modul.dateien

        def neue_dateien(paket, version, test=TESTDATEI):
            d = original(paket, version, test)
            if paket == "mail" and version == "2":
                d[HAUPT["mail"]] = d[HAUPT["mail"]].replace(
                    b"import os, sys\n", b"import os, sys\nimport test_paket\ntest_paket.NEU\n", 1)
                d["test_paket.py"] += b"NEU = 1\n"
            return d
        with mock.patch.object(modul, "dateien", neue_dateien):
            self.veroeffentlichen(2, {"mail": "2"})
            alt = self.gemischter_stand("mail")
        self.assertIn("summen", self.zustand()["letzte_installation"])
        # Ein geordneter Stopp des alten Programms gilt weiterhin.
        offen = self.inst["mail"] / "zustand" / "OFFEN"
        offen.write_text("")
        self.assertIn("Transfer in Arbeit", self.stopp("zurueck"))
        offen.unlink()
        self.assertIn("ZURUECKGESETZT: mail 1", self.ok("zurueck"))
        self.assertEqual({n: b for n, b in self.schnappschuss(self.inst["mail"]).items()}, alt)

    def test_a1_zurueck_fragt_ein_passendes_mailprogramm_wie_bisher(self):
        self.veroeffentlichen(2, {"mail": "2"})
        self.ok("installieren", "--release", "2")
        offen = self.inst["mail"] / "zustand" / "OFFEN"
        offen.write_text("")
        self.assertIn("Transfer in Arbeit", self.stopp("zurueck"))
        offen.unlink()
        self.assertEqual(self.version("mail"), "2")

    def test_a2_zweiter_versuch_stellt_die_erste_sicherung_her(self):
        # Antigravity zu Release 9, Befund 2: Scheitert der zweite Versuch, kommt der Stand vor dem ersten zurück.
        self.veroeffentlichen(2, {"kalender": "2"})
        alt = self.gemischter_stand("kalender")
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        text = self.stopp("installieren", "--release", "2")
        self.assertIn("Nichts installiert", text)
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").unlink()
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)
        # Der Rückweg zeigt weiter auf die erste Sicherung, zurueck bleibt harmlos.
        self.ok("zurueck")
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), alt)

    def test_a2_abbruch_vor_dem_zieltest_wird_wiederholt(self):
        # Nebenbefund: Alle Dateien sind geschrieben, der Test am Zielort lief nicht (Prozessende).
        original = u.Updater.tests

        def tests(upd, paket, ordner, python, version):
            if Path(ordner).resolve() == self.inst["kalender"].resolve():
                raise KeyboardInterrupt
            return original(upd, paket, ordner, python, version)
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u.Updater, "tests", tests), mock.patch.object(u.Updater, "_rueckgabe_umsetzen"):
            with self.assertRaises(KeyboardInterrupt):
                self.lauf("installieren", "--release", "2")
        self.assertEqual(self.version("kalender"), "2")
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        self.assertNotIn("AKTUELL", self.stopp("installieren", "--release", "2"))
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").unlink()
        self.assertEqual(self.version("kalender"), "1")
        self.ok("installieren", "--release", "2")
        self.assertEqual(self.zustand()["paket_release"]["kalender"], 2)
        self.assertIn("AKTUELL", self.ok("installieren", "--release", "2"))

    def test_a5_release_nummer_unter_eins_wird_abgelehnt(self):
        # Antigravity zu Release 9, Befund 5.
        vorher = (self.z / "update.json").read_bytes()
        for befehl in ("ueberspringen", "installieren"):
            for nummer in ("-1", "0"):
                with self.subTest(befehl=befehl, nummer=nummer):
                    self.assertIn("mindestens 1", self.stopp(befehl, "--release", nummer))
                    self.assertEqual((self.z / "update.json").read_bytes(), vorher)
        self.ok("status")

    def test_a5_speichern_schreibt_keine_ungueltige_update_json(self):
        vorher = (self.z / "update.json").read_bytes()
        upd = u.Updater(self.z)
        d = upd.laden()
        d["uebersprungen"] = [-1]
        with self.assertRaises(u.UpdateFehler):
            upd.speichern(d)
        self.assertEqual((self.z / "update.json").read_bytes(), vorher)

    def test_u5_fehlender_name_in_vorhanden_stoppt_vor_jeder_aenderung(self):
        self.u5("vorhanden")

    def test_u5_fehlende_einzelpruefsumme_stoppt_vor_jeder_aenderung(self):
        self.u5("summe")

    def u5(self, variante):
                self.veroeffentlichen(2, {"kalender": "2"})
                self.ok("installieren", "--release", "2")
                info_pfad = self.sicherung("kalender") / "SICHERUNG.json"
                info = json.loads(info_pfad.read_text())
                if variante == "vorhanden":
                    info["vorhanden"].remove(HAUPT["kalender"])
                else:
                    info["sha256"].pop(HAUPT["kalender"])
                    with open(self.sicherung("kalender") / HAUPT["kalender"], "ab") as f:
                        f.write(b"\n")
                info_pfad.write_text(json.dumps(info))
                vorher = self.schnappschuss(self.inst["kalender"])
                self.stopp("zurueck")
                self.assertEqual(self.schnappschuss(self.inst["kalender"]), vorher)

    def test_u6_schreibgeschuetztes_ziel_stoppt_zurueck_vor_der_ersten_ersetzung(self):
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.ok("installieren", "--release", "2")
        gesperrt = self.schreibschutz()
        gesperrt.add(self.inst["mail"].resolve())
        self.assertIn("Nichts zurückgesetzt", self.stopp("zurueck"))
        self.assertEqual((self.version("mail"), self.version("kalender")), ("2", "2"))
        self.assertEqual(self.zustand()["release"], 2)
        self.assertFalse([p for p in self.inst["kalender"].iterdir() if p.name.startswith(".tmp-update")])
        gesperrt.clear()
        self.ok("zurueck")
        self.assertEqual((self.version("mail"), self.version("kalender")), ("1", "1"))

    def test_u7_zweiter_versuch_behaelt_die_erste_teilsicherung(self):
        mail_alt, kal_alt = self.schnappschuss(self.inst["mail"]), self.schnappschuss(self.inst["kalender"])
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").write_text("")
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.stopp("installieren", "--release", "2")
        self.assertEqual((self.version("mail"), self.version("kalender")), ("2", "1"))
        (self.inst["kalender"] / "TESTS_SCHEITERN_HIER").unlink()
        # Derselbe Zeitstempel wie beim ersten Versuch: der zweite bekommt einen eigenen Ordner.
        erster = self.zustand()["letzte_installation"]["sicherungen"]["mail"]
        stempel = erster.split("-r")[0]
        with mock.patch.object(u, "_zeitmarke", lambda: stempel):
            self.ok("installieren", "--release", "2")
        li = self.zustand()["letzte_installation"]
        self.assertEqual(li["pakete"], ["mail", "kalender"])
        self.assertEqual(li["sicherungen"]["mail"], erster)
        self.assertEqual(li["sicherungen"]["kalender"], erster + "-1")
        self.ok("zurueck")
        self.assertEqual(self.schnappschuss(self.inst["mail"]), mail_alt)
        self.assertEqual(self.schnappschuss(self.inst["kalender"]), kal_alt)
        self.assertEqual(self.zustand()["release"], 0)

    def test_u8_einrichten_waehrend_installation_wird_abgelehnt(self):
        original = u.Updater.tests
        b = self.kalender_b("1")
        parallel = []

        def tests(upd, paket, ordner, python, version):
            if not parallel:
                parallel.append(self.lauf("einrichten", "--kalender", str(b)))
            return original(upd, paket, ordner, python, version)
        self.veroeffentlichen(2, {"kalender": "2"})
        with mock.patch.object(u.Updater, "tests", tests):
            self.ok("installieren", "--release", "2")
        code, text = parallel[0]
        self.assertEqual(code, 1, text)
        self.assertIn("anderer Update-Lauf", text)
        self.assertEqual(self.zustand()["installationen"]["kalender"]["pfad"], str(self.inst["kalender"].resolve()))
        # Danach geht es.
        self.ok("einrichten", "--kalender", str(b))
        self.assertEqual(self.zustand()["installationen"]["kalender"]["pfad"], str(b.resolve()))

    def test_u9_relativer_zustand_funktioniert_auch_fuer_mail(self):
        alt = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, alt)
        self.veroeffentlichen(2, {"mail": "2"})
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = u.main(["--zustand", self.z.name, "installieren", "--release", "2"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(self.version("mail"), "2")

    def test_u10_unvollstaendige_update_json_bleibt_unveraendert(self):
        for feld, wert in (("modus", None), ("installationen", {"mail": {"python": "x"}}),
                           ("letzte_installation", {"release": 2}), ("uebersprungen", "3")):
            with self.subTest(feld=feld):
                z = json.loads((self.z / "update.json").read_text(encoding="utf-8"))
                if wert is None:
                    z.pop(feld)
                else:
                    z[feld] = wert
                roh = json.dumps(z).encode()
                sicher = (self.z / "update.json").read_bytes()
                (self.z / "update.json").write_bytes(roh)
                self.assertIn("unvollständig", self.stopp("einrichten", "--kalender", str(self.inst["kalender"])))
                self.assertEqual((self.z / "update.json").read_bytes(), roh)
                (self.z / "update.json").write_bytes(sicher)

    def test_u11_abgelehnte_rueckstufung_wird_am_selben_tag_nicht_wiederholt(self):
        for name, daten in dateien("kalender", "3").items():
            (self.inst["kalender"] / name).write_bytes(daten)
        self.ok("modus", "automatisch")
        self.veroeffentlichen(2, {"kalender": "2"})
        manifest_abrufe = lambda: len([a for a in self.abrufe if a in (u.MANIFEST_URL, u.SIGNATUR_URL)])
        self.assertIn("ältere Version", self.lauf("pruefen")[1])
        self.assertEqual(manifest_abrufe(), 2)
        self.assertIn("HEUTE-SCHON-GEPRUEFT", self.ok("pruefen"))
        self.assertEqual(manifest_abrufe(), 2)
        self.assertIn(2, self.zustand()["fehlgeschlagen"])
        self.assertEqual(self.version("kalender"), "3")
        # Mit --jetzt kommt ein Angebot statt eines weiteren automatischen Versuchs.
        self.assertIn("FEHLGESCHLAGEN", self.ok("pruefen", "--jetzt"))

    def test_u14_zwei_pakete_im_selben_ordner_werden_abgelehnt(self):
        for name, daten in dateien("kalender", "1").items():
            if name != "test_paket.py":
                (self.inst["mail"] / name).write_bytes(daten)
        vorher = (self.z / "update.json").read_bytes()
        self.assertIn("selben Ordner", self.stopp("einrichten", "--kalender", str(self.inst["mail"])))
        self.assertEqual((self.z / "update.json").read_bytes(), vorher)
        # Auch ein schon so eingetragener Zustand installiert nichts.
        z = self.zustand()
        z["installationen"]["kalender"]["pfad"] = str(self.inst["mail"]) + "/."
        (self.z / "update.json").write_text(json.dumps(z), encoding="utf-8")
        mail_vorher = self.schnappschuss(self.inst["mail"])
        self.veroeffentlichen(2, {"mail": "2", "kalender": "2"})
        self.assertIn("selben Ordner", self.stopp("installieren", "--release", "2"))
        self.assertEqual(self.schnappschuss(self.inst["mail"]), mail_vorher)



# Die geerbten Abläufe laufen schon in Ablauf, nicht ein zweites Mal.
for _name in [n for n in vars(Ablauf) if n.startswith("test_")]:
    setattr(Pruefbericht, _name, None)
for _name in [n for n in vars(Pruefbericht) if n.startswith("test_")]:
    setattr(Pruefbericht6, _name, None)

if __name__ == "__main__":
    unittest.main(verbosity=1)
