"""Modultests für die reine Python-ML-DSA-87-Signaturprüfung (FIPS 204).

Ausschließlich Prüfung vorhandener Testvektoren und gezielt veränderter Bytefolgen;
weder Schlüsselerzeugung noch Signieren.
"""

import ast
import json
import os
import re
import sys
import time
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
if HIER not in sys.path:
    sys.path.insert(0, HIER)

import mldsa87

# Feste Zeitgrenzen gelten nur in der CI. Bei einer Installation laufen diese Tests auf dem Rechner des Nutzers.
# Eine kurze Last dort darf ein gültiges Release nicht sperren.
ZEITMESSUNG = os.environ.get("GITHUB_ACTIONS") == "true"

MODUL_PFAD = os.path.join(HIER, "mldsa87.py")
VEKTOR_PFAD = os.path.join(HIER, "mldsa87_vektoren.json")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _lade_vektoren():
    with open(VEKTOR_PFAD, "r", encoding="utf-8") as f:
        return json.load(f)


def _setze_z_koeffizient(signatur: bytes, poly_idx: int, koeff_idx: int, z_wert: int) -> bytes:
    """Schreibt einen einzelnen 20-Bit-Koeffizienten w = gamma_1 - u in das z-Feld einer Signatur."""
    u = mldsa87.GAMMA1 - z_wert
    assert 0 <= u <= 0xFFFFF
    paar_offset = (
        mldsa87.C_TILDE_LAENGE
        + poly_idx * mldsa87.Z_POLY_LAENGE
        + (koeff_idx // 2) * 5
    )
    block = int.from_bytes(signatur[paar_offset:paar_offset + 5], "little")
    if koeff_idx % 2 == 0:
        block = (block & ~0xFFFFF) | u
    else:
        block = (block & 0xFFFFF) | (u << 20)
    mut = bytearray(signatur)
    mut[paar_offset:paar_offset + 5] = block.to_bytes(5, "little")
    return bytes(mut)


class _BoesartigeBytes(bytes):
    """bytes-Unterklasse, deren überschriebene Python-Methoden bei direktem Aufruf scheitern würden."""

    def __len__(self):
        raise RuntimeError("__len__ darf nicht aufgerufen werden")

    def __getitem__(self, schluessel):
        raise RuntimeError("__getitem__ darf nicht aufgerufen werden")


class MlDsa87Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.daten = _lade_vektoren()
        for eintrag in cls.daten["acvp"]:
            if eintrag["testPassed"]:
                cls.gueltig_pk = bytes.fromhex(eintrag["pk"])
                cls.gueltig_msg = bytes.fromhex(eintrag["message"])
                cls.gueltig_ctx = bytes.fromhex(eintrag["context"])
                cls.gueltig_sig = bytes.fromhex(eintrag["signature"])
                break

    def test_vektordatei_metadaten_und_groesse(self):
        groesse = os.path.getsize(VEKTOR_PFAD)
        self.assertLess(groesse, 500_000)
        quellen = self.daten["quellen"]
        for name in ("nist_acvp", "wycheproof"):
            eintrag = quellen[name]
            self.assertRegex(eintrag["commit"], HEX40)
            self.assertTrue(eintrag["dateien"])
            for datei in eintrag["dateien"]:
                self.assertTrue(datei["pfad"])
                self.assertRegex(datei["sha256"], HEX64)

    def test_fips204_konstanten_zetas_und_ntt_umkehrung(self):
        self.assertEqual(mldsa87.Q, (1 << 23) - (1 << 13) + 1)
        self.assertEqual(mldsa87.PK_LAENGE, 2592)
        self.assertEqual(mldsa87.SIG_LAENGE, 4627)
        self.assertEqual(mldsa87.Z_SCHRANKE, 524168)
        self.assertEqual(mldsa87.OMEGA, 75)
        self.assertEqual((mldsa87.INV_256 * 256) % mldsa87.Q, 1)
        # zeta = 1753 ist primitive 512. Einheitswurzel: zeta^256 === -1 (mod q).
        self.assertEqual(pow(mldsa87.ZETA, 256, mldsa87.Q), mldsa87.Q - 1)
        # Stichprobe aus FIPS 204, Anhang B (S. 51): Anfang, Mitte, Ende.
        self.assertEqual(mldsa87.ZETAS[0], 0)
        self.assertEqual(mldsa87.ZETAS[1], 4808194)
        self.assertEqual(mldsa87.ZETAS[128], 1753)
        self.assertEqual(mldsa87.ZETAS[255], 7648983)
        # NTT^-1(NTT(w)) == w mod q.
        probe = [(i * 123457 - 500000) % mldsa87.Q for i in range(256)]
        self.assertEqual(mldsa87._inv_ntt(mldsa87._ntt(probe)), probe)

    def test_decompose_und_use_hint_grenzfaelle(self):
        q, g2, zg2, m = mldsa87.Q, mldsa87.GAMMA2, mldsa87.ZWEI_GAMMA2, mldsa87.M_TEILER
        # Sonderfall r+ - r0 == q - 1 (Algorithmus 36, Zeilen 3-5) an der Schwelle q - 1 - gamma_2.
        self.assertEqual(mldsa87._decompose(0), (0, 0))
        self.assertEqual(mldsa87._use_hint(1, 0), m - 1)  # r0 == 0 <= 0 -> (0 - 1) mod 16 = 15
        self.assertEqual(mldsa87._decompose(g2), (0, g2))
        self.assertEqual(mldsa87._use_hint(1, g2), 1)
        self.assertEqual(mldsa87._decompose(g2 + 1), (1, -g2 + 1))
        self.assertEqual(mldsa87._decompose(q - 1 - g2), (m - 1, g2))
        self.assertEqual(mldsa87._decompose(q - 1 - g2 + 1), (0, -g2))
        self.assertEqual(mldsa87._decompose(q - 1), (0, -1))
        self.assertEqual(mldsa87._use_hint(1, q - 1), m - 1)

        for k in range(m + 1):
            basis = k * zg2
            for delta in (-2, -1, 0, 1, 2, g2 - 1, g2, g2 + 1, -g2 - 1, -g2, -g2 + 1):
                r = basis + delta
                if 0 <= r < q:
                    r1, r0 = mldsa87._decompose(r)
                    self.assertTrue(0 <= r1 < m)
                    self.assertTrue(-g2 <= r0 <= g2)
                    self.assertEqual((r1 * zg2 + r0) % q, r)
                    for h_bit in (0, 1):
                        self.assertTrue(0 <= mldsa87._use_hint(h_bit, r) < m)

    def test_quelltext_ohne_gleitkomma_ohne_while_und_einziger_true_rueckgabepfad(self):
        with open(MODUL_PFAD, "r", encoding="utf-8") as f:
            baum = ast.parse(f.read(), filename=MODUL_PFAD)

        for knoten in ast.walk(baum):
            # FIPS 204, Abschnitt 3.6.4: keine Gleitkommaarithmetik.
            if isinstance(knoten, ast.Constant):
                self.assertNotIsInstance(knoten.value, float)
            self.assertNotIsInstance(knoten, ast.Div)
            # Alle Schleifen sind endlich begrenzte for-Schleifen.
            self.assertNotIsInstance(knoten, ast.While)

        gueltig_fn = [
            k for k in baum.body
            if isinstance(k, ast.FunctionDef) and k.name == "gueltig"
        ][0]
        true_returns = [
            k for k in ast.walk(gueltig_fn)
            if isinstance(k, ast.Return)
            and isinstance(k.value, ast.Constant)
            and k.value.value is True
        ]
        self.assertEqual(len(true_returns), 1)
        self.assertIs(gueltig_fn.body[-1], true_returns[0])

    def test_nist_acvp_vektoren(self):
        for fall in self.daten["acvp"]:
            with self.subTest(tcId=fall["tcId"]):
                ergebnis = mldsa87.gueltig(
                    bytes.fromhex(fall["pk"]),
                    bytes.fromhex(fall["message"]),
                    bytes.fromhex(fall["signature"]),
                    bytes.fromhex(fall["context"]),
                )
                self.assertIs(ergebnis, fall["testPassed"])

    def test_wycheproof_vektoren(self):
        for gruppe in self.daten["wycheproof"]:
            pk = bytes.fromhex(gruppe["publicKey"])
            for fall in gruppe["tests"]:
                with self.subTest(tcId=fall["tcId"], comment=fall["comment"]):
                    ergebnis = mldsa87.gueltig(
                        pk,
                        bytes.fromhex(fall["msg"]),
                        bytes.fromhex(fall["sig"]),
                        bytes.fromhex(fall["ctx"]),
                    )
                    self.assertIs(ergebnis, fall["valid"])

    def test_falscher_datentyp_ergibt_typeerror(self):
        fremdtypen = (
            bytearray(b"abc"),
            memoryview(b"abc"),
            "abc",
            0,
            None,
            [1, 2, 3],
            {"a": 1},
        )
        basis = (self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx)
        for pos in range(4):
            for falsch in fremdtypen:
                args = list(basis)
                args[pos] = falsch
                with self.subTest(pos=pos, typ=type(falsch).__name__):
                    with self.assertRaises(TypeError):
                        mldsa87.gueltig(*args)

    def test_bytes_unterklasse_loest_keine_fremde_ausnahme_aus(self):
        self.assertIs(
            mldsa87.gueltig(
                _BoesartigeBytes(self.gueltig_pk),
                _BoesartigeBytes(self.gueltig_msg),
                _BoesartigeBytes(self.gueltig_sig),
                _BoesartigeBytes(self.gueltig_ctx),
            ),
            True,
        )
        self.assertIs(
            mldsa87.gueltig(
                _BoesartigeBytes(b"kurz"),
                _BoesartigeBytes(self.gueltig_msg),
                _BoesartigeBytes(self.gueltig_sig),
                _BoesartigeBytes(self.gueltig_ctx),
            ),
            False,
        )

    def test_laengen_und_kontextgrenzen(self):
        for pk_len in (0, 1, 2591, 2593, 4096):
            self.assertIs(
                mldsa87.gueltig(b"\x00" * pk_len, self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx),
                False,
            )
        for sig_len in (0, 1, 4626, 4628, 8192):
            self.assertIs(
                mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, b"\x00" * sig_len, self.gueltig_ctx),
                False,
            )
        # Kontext > 255 Byte ist unzulässig (Algorithmus 3, Zeile 1); 255 Byte ist strukturell erlaubt.
        for ctx_len in (256, 257, 1024):
            self.assertIs(
                mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, b"k" * ctx_len),
                False,
            )
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, b"k" * 255),
            False,
        )

    def test_hint_bit_unpack_grenzen_und_strenge(self):
        # 0 Hinweise.
        leer = bytes(mldsa87.HINT_LAENGE)
        h_leer = mldsa87._hint_bit_unpack(leer)
        self.assertIsNotNone(h_leer)
        self.assertEqual(sum(sum(p) for p in h_leer), 0)

        # Genau omega = 75 Hinweise in einem Polynom und verteilt über alle 8 Polynome.
        voll_ein_poly = bytearray(mldsa87.HINT_LAENGE)
        for idx in range(mldsa87.OMEGA):
            voll_ein_poly[idx] = idx * 3
        for poly_i in range(mldsa87.K):
            voll_ein_poly[mldsa87.OMEGA + poly_i] = mldsa87.OMEGA
        h_voll = mldsa87._hint_bit_unpack(bytes(voll_ein_poly))
        self.assertIsNotNone(h_voll)
        self.assertEqual(sum(sum(p) for p in h_voll), mldsa87.OMEGA)

        # Über Polynomgrenze hinweg darf der Index kleiner beginnen (z. B. h[0][200]=1, h[1][5]=1).
        grenzwechsel = bytearray(mldsa87.HINT_LAENGE)
        grenzwechsel[0] = 200
        grenzwechsel[1] = 5
        grenzwechsel[mldsa87.OMEGA + 0] = 1
        for poly_i in range(1, mldsa87.K):
            grenzwechsel[mldsa87.OMEGA + poly_i] = 2
        h_wechsel = mldsa87._hint_bit_unpack(bytes(grenzwechsel))
        self.assertIsNotNone(h_wechsel)
        self.assertEqual(h_wechsel[0][200], 1)
        self.assertEqual(h_wechsel[1][5], 1)

        # Echte gültige Wycheproof-Signatur (tcId 161) mit exakt omega = 75 Hinweisen.
        tc161_gefunden = False
        for gruppe in self.daten["wycheproof"]:
            for fall in gruppe["tests"]:
                if fall["tcId"] == 161:
                    tc161_gefunden = True
                    sig161 = bytes.fromhex(fall["sig"])
                    _, _, h161 = mldsa87._sig_decode(sig161)
                    self.assertIsNotNone(h161)
                    self.assertEqual(sum(sum(p) for p in h161), mldsa87.OMEGA)
                    self.assertIs(
                        mldsa87.gueltig(
                            bytes.fromhex(gruppe["publicKey"]),
                            bytes.fromhex(fall["msg"]),
                            sig161,
                            bytes.fromhex(fall["ctx"]),
                        ),
                        True,
                    )
        self.assertTrue(tc161_gefunden)

        # Ungültig: Zählerstand omega + 1 = 76 (sowie 83 und 255) für jedes Polynom.
        hint_start = mldsa87.C_TILDE_LAENGE + mldsa87.L * mldsa87.Z_POLY_LAENGE
        for zu_gross in (mldsa87.OMEGA + 1, mldsa87.HINT_LAENGE, 255):
            for poly_i in range(mldsa87.K):
                b = bytearray(mldsa87.HINT_LAENGE)
                for k in range(poly_i, mldsa87.K):
                    b[mldsa87.OMEGA + k] = zu_gross
                self.assertIsNone(mldsa87._hint_bit_unpack(bytes(b)))
                sig_mut = self.gueltig_sig[:hint_start] + bytes(b)
                self.assertIs(
                    mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, sig_mut, self.gueltig_ctx),
                    False,
                )

        # Ungültig: Rückläufiger Zählerstand (y[omega + i] < y[omega + i - 1]).
        for poly_i in range(1, mldsa87.K):
            b = bytearray(mldsa87.HINT_LAENGE)
            b[0] = 10
            b[1] = 20
            for k in range(poly_i):
                b[mldsa87.OMEGA + k] = 2
            for k in range(poly_i, mldsa87.K):
                b[mldsa87.OMEGA + k] = 1
            self.assertIsNone(mldsa87._hint_bit_unpack(bytes(b)))

        # Ungültig: Doppelter Index (10, 10) und absteigender Index (11, 10) im selben Polynom.
        for paar in ((10, 10), (11, 10), (0, 0), (255, 254)):
            b = bytearray(mldsa87.HINT_LAENGE)
            b[0], b[1] = paar
            for k in range(mldsa87.K):
                b[mldsa87.OMEGA + k] = 2
            self.assertIsNone(mldsa87._hint_bit_unpack(bytes(b)))
            sig_mut = self.gueltig_sig[:hint_start] + bytes(b)
            self.assertIs(
                mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, sig_mut, self.gueltig_ctx),
                False,
            )

        # Ungültig: Jedes einzelne unbenutzte Restbyte in [index, omega - 1] ungleich 0.
        for rest_pos in range(mldsa87.OMEGA):
            b = bytearray(mldsa87.HINT_LAENGE)
            b[rest_pos] = 1
            self.assertIsNone(mldsa87._hint_bit_unpack(bytes(b)))
        # Ebenso 74 gültige Hinweise und Byte 74 ungleich 0.
        fast_voll = bytearray(mldsa87.HINT_LAENGE)
        for idx in range(mldsa87.OMEGA - 1):
            fast_voll[idx] = idx
        fast_voll[mldsa87.OMEGA - 1] = 250
        for k in range(mldsa87.K):
            fast_voll[mldsa87.OMEGA + k] = mldsa87.OMEGA - 1
        self.assertIsNone(mldsa87._hint_bit_unpack(bytes(fast_voll)))

    def test_z_normschranke_exakt_an_der_grenze(self):
        # Schranke gamma_1 - beta = 524168: zulässig sind [-524167, +524167].
        basis_null_z = bytearray(self.gueltig_sig)
        # Setze ein Testpolynom komplett auf 0 (u = gamma_1 = 524288) und prüfe Grenzwerte.
        null_paar = (mldsa87.GAMMA1 | (mldsa87.GAMMA1 << 20)).to_bytes(5, "little")
        z_ende = mldsa87.C_TILDE_LAENGE + mldsa87.L * mldsa87.Z_POLY_LAENGE
        basis_null_z[mldsa87.C_TILDE_LAENGE:z_ende] = null_paar * (128 * mldsa87.L)
        basis_sig = bytes(basis_null_z)

        for zul_wert in (mldsa87.Z_SCHRANKE - 1, -(mldsa87.Z_SCHRANKE - 1), 0):
            sig_ok = _setze_z_koeffizient(basis_sig, 3, 129, zul_wert)
            _, z_dekodiert, _ = mldsa87._sig_decode(sig_ok)
            self.assertEqual(z_dekodiert[3][129], zul_wert)
            self.assertTrue(mldsa87._z_norm_kleiner_schranke(z_dekodiert))

        unzul_werte = (
            mldsa87.Z_SCHRANKE,       # +524168 (exakte Obergrenze)
            -mldsa87.Z_SCHRANKE,      # -524168 (exakte Untergrenze)
            mldsa87.GAMMA1,           # +524288 (maximal kodierbar, u = 0)
            -(mldsa87.GAMMA1 - 1),    # -524287 (minimal kodierbar, u = 2^20 - 1)
        )
        for poly_idx in range(mldsa87.L):
            for koeff_idx in (0, 1, 127, 254, 255):
                for unzul in unzul_werte:
                    with self.subTest(poly=poly_idx, koeff=koeff_idx, wert=unzul):
                        sig_bad = _setze_z_koeffizient(self.gueltig_sig, poly_idx, koeff_idx, unzul)
                        _, z_bad, _ = mldsa87._sig_decode(sig_bad)
                        self.assertEqual(z_bad[poly_idx][koeff_idx], unzul)
                        self.assertFalse(mldsa87._z_norm_kleiner_schranke(z_bad))
                        self.assertIs(
                            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, sig_bad, self.gueltig_ctx),
                            False,
                        )

    def test_gegenproben_signatur_stichprobe_inklusive_aller_c_tilde_bytes(self):
        # Alle 64 Bytes von c_tilde (Vollvergleich), Stichprobe über alle 7 z-Polynome, alle 83 Hint-Bytes.
        positionen = set(range(mldsa87.C_TILDE_LAENGE))
        for poly_i in range(mldsa87.L):
            start = mldsa87.C_TILDE_LAENGE + poly_i * mldsa87.Z_POLY_LAENGE
            positionen.update((start, start + 1, start + 319, start + 638, start + 639))
        hint_start = mldsa87.C_TILDE_LAENGE + mldsa87.L * mldsa87.Z_POLY_LAENGE
        positionen.update(range(hint_start, mldsa87.SIG_LAENGE))

        for pos in sorted(positionen):
            with self.subTest(byte_pos=pos):
                mut = bytearray(self.gueltig_sig)
                mut[pos] ^= 0x01
                self.assertIs(
                    mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, bytes(mut), self.gueltig_ctx),
                    False,
                )

    def test_gegenproben_nachricht_kontext_und_oeffentlicher_schluessel(self):
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx),
            True,
        )

        # Veränderte Nachricht.
        for pos in (0, len(self.gueltig_msg) // 2, len(self.gueltig_msg) - 1):
            msg_mut = bytearray(self.gueltig_msg)
            msg_mut[pos] ^= 0x80
            self.assertIs(
                mldsa87.gueltig(self.gueltig_pk, bytes(msg_mut), self.gueltig_sig, self.gueltig_ctx),
                False,
            )
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg + b"\x00", self.gueltig_sig, self.gueltig_ctx),
            False,
        )
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg[:-1], self.gueltig_sig, self.gueltig_ctx),
            False,
        )

        # Veränderter Kontext (inklusive Grenzverschiebung zwischen Kontext und Nachricht).
        self.assertTrue(len(self.gueltig_ctx) > 0)
        for pos in (0, len(self.gueltig_ctx) - 1):
            ctx_mut = bytearray(self.gueltig_ctx)
            ctx_mut[pos] ^= 0x01
            self.assertIs(
                mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, bytes(ctx_mut)),
                False,
            )
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, b""),
            False,
        )
        self.assertIs(
            mldsa87.gueltig(self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx + b"\x00"),
            False,
        )
        # Gleiche Konkatenation ctx || msg, aber andere Kontextlänge |ctx|.
        self.assertIs(
            mldsa87.gueltig(
                self.gueltig_pk,
                self.gueltig_ctx[-1:] + self.gueltig_msg,
                self.gueltig_sig,
                self.gueltig_ctx[:-1],
            ),
            False,
        )

        # Veränderter öffentlicher Schlüssel (Samen rho sowie alle 8 Polynome von t1).
        pk_positionen = [0, 15, 31, mldsa87.PK_LAENGE - 1]
        for poly_i in range(mldsa87.K):
            pk_positionen.append(mldsa87.RHO_LAENGE + poly_i * mldsa87.T1_POLY_LAENGE)
        for pos in pk_positionen:
            with self.subTest(pk_pos=pos):
                pk_mut = bytearray(self.gueltig_pk)
                pk_mut[pos] ^= 0x01
                self.assertIs(
                    mldsa87.gueltig(bytes(pk_mut), self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx),
                    False,
                )

    def test_laufzeit_unter_zwei_sekunden(self):
        start = time.perf_counter()
        ergebnis = mldsa87.gueltig(
            self.gueltig_pk, self.gueltig_msg, self.gueltig_sig, self.gueltig_ctx
        )
        dauer = time.perf_counter() - start
        self.assertIs(ergebnis, True)
        if ZEITMESSUNG:
            self.assertLess(dauer, 2.0)


if __name__ == "__main__":
    unittest.main()
