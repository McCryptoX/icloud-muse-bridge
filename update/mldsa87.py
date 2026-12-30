"""ML-DSA-87-Signaturprüfung nach NIST FIPS 204 in reinem Python (ab 3.9).

Implementiert ausschließlich die externe Signaturprüfung ML-DSA.Verify (Algorithmus 3)
ohne Vorab-Hash für den Parametersatz ML-DSA-87 (Tabelle 1 und Tabelle 2).
Keine Schlüsselerzeugung, kein Signieren, keine Gleitkommaarithmetik (Abschnitt 3.6.4).
"""

import hashlib
import hmac
from typing import List, Optional, Tuple

__all__ = ["gueltig"]

# ---------- Parametersatz ML-DSA-87 (FIPS 204, Abschnitt 2.3, Abschnitt 4, Tabelle 1 & 2) ----------

# Primzahlmodulus q = 2^23 - 2^13 + 1 (Abschnitt 2.3, S. 5; Tabelle 1, S. 15).
Q = 8380417
# 512. Einheitswurzel modulo q (Abschnitt 2.5, S. 8; Tabelle 1, S. 15).
ZETA = 1753
# Anzahl verworfener niederwertiger Bits aus t (Tabelle 1, S. 15).
D = 13
# Anzahl der Koeffizienten +-1 im Challenge-Polynom c (Tabelle 1, S. 15).
TAU = 60
# Kollisionsstärke von c_tilde in Bit (Tabelle 1, S. 15).
LAMBDA = 256
# Koeffizientenbereich gamma_1 = 2^19 (Tabelle 1, S. 15).
GAMMA1 = 1 << 19  # 524288
# Niederwertiger Rundungsbereich gamma_2 = (q - 1) / 32 (Tabelle 1, S. 15).
GAMMA2 = (Q - 1) // 32  # 261888
# Teiler 2 * gamma_2 von q - 1 für Decompose und UseHint (Algorithmus 36 & 40, S. 40-41).
ZWEI_GAMMA2 = 2 * GAMMA2  # 523776
# Modul m = (q - 1) / (2 * gamma_2) in UseHint (Algorithmus 40, Zeile 1, S. 41).
M_TEILER = (Q - 1) // ZWEI_GAMMA2  # 16
# Matrixdimensionen (k, l) von A (Tabelle 1, S. 15).
K = 8
L = 7
# Koeffizientenbereich eta des privaten Schlüssels und beta = tau * eta (Tabelle 1, S. 15).
ETA = 2
BETA = TAU * ETA  # 120
# Strikte Unendlichkeitsnorm-Schranke ||z||_unendlich < gamma_1 - beta (Algorithmus 8, Zeile 13, S. 27).
Z_SCHRANKE = GAMMA1 - BETA  # 524168
# Höchstzahl der Einsen im Hinweisvektor h (Tabelle 1, S. 15).
OMEGA = 75

# bitlen(q - 1) = bitlen(8380416) = 23; bitlen(gamma_1 - 1) = bitlen(524287) = 19 (Abschnitt 2.3, S. 6).
BITLEN_Q_MINUS_1_MINUS_D = 23 - D  # 10 Bit je t1-Koeffizient (Algorithmus 22 & 23, S. 33)
BITLEN_Z_KOEFF = 1 + 19  # 20 Bit je z-Koeffizient (Algorithmus 26 & 27, S. 35)

# Byte-Längen (Tabelle 2, S. 16; Abschnitt 3.6.2, S. 12; Algorithmen 3, 8, 21, 23, 27, 28).
RHO_LAENGE = 32  # Samen rho in B^32 (Algorithmus 23, S. 33)
T1_POLY_LAENGE = 32 * BITLEN_Q_MINUS_1_MINUS_D  # 320 Byte je Polynom von t1 (Algorithmus 23, S. 33)
PK_LAENGE = RHO_LAENGE + K * T1_POLY_LAENGE  # 2592 Byte (Tabelle 2, S. 16; Algorithmus 23, S. 33)

C_TILDE_LAENGE = LAMBDA // 4  # 64 Byte (Algorithmus 8 & 27, S. 27, 35)
Z_POLY_LAENGE = 32 * BITLEN_Z_KOEFF  # 640 Byte je Polynom von z (Algorithmus 27, S. 35)
HINT_LAENGE = OMEGA + K  # 83 Byte für kodierten Hinweis y (Algorithmus 21 & 27, S. 32, 35)
SIG_LAENGE = C_TILDE_LAENGE + L * Z_POLY_LAENGE + HINT_LAENGE  # 4627 Byte (Tabelle 2, S. 16)

KONTEXT_MAX = 255  # Kontextlänge <= 255 Byte (Algorithmus 3, Zeile 1, S. 18)
TR_LAENGE = 64  # tr = H(pk, 64) (Algorithmus 8, Zeile 6, S. 27)
MU_LAENGE = 64  # mu = H(BytesToBits(tr) || M', 64) (Algorithmus 8, Zeile 7, S. 27)
W1_POLY_LAENGE = 32 * 4  # 128 Byte je Polynom, da bitlen(16 - 1) = 4 (Algorithmus 28, S. 35)

# Konstante f = 256^-1 mod q für NTT^-1 (Algorithmus 42, Zeile 21, S. 44).
INV_256 = 8347681

# Endliche Schleifen- und XOF-Obergrenzen gemäß FIPS 204, Anhang C, Tabelle 3 (S. 52-53):
# - RejNTTPoly benötigt mindestens 298 Iterationen bzw. 894 XOF-Byte für Fehlerwahrscheinlichkeit <= 2^-256.
#   6 SHAKE128-Ratenblöcke (6 * 168 = 1008 Byte = 336 Kandidaten) liegen sicher darüber.
REJ_NTT_BYTES = 6 * 168  # 1008 Byte = 336 Versuche (>= 298 Versuche / 894 Byte, Tabelle 3)
# - SampleInBall benötigt mindestens 221 XOF-Byte (und 121 innere Schritte) für P(n, 60) <= 2^-256.
#   3 SHAKE256-Ratenblöcke (3 * 136 = 408 Byte) liegen sicher darüber.
SAMPLE_BALL_BYTES = 3 * 136  # 408 Byte (>= 221 Byte, Tabelle 3, S. 52-53)


def _bit_rev_8(m: int) -> int:
    """Bitumkehr eines 8-Bit-Werts (FIPS 204, Algorithmus 43, BitRev8, S. 44)."""
    r = 0
    for i in range(8):
        r = (r << 1) | ((m >> i) & 1)
    return r


# Vorberechnete Potenzen zetas[k] = zeta^BitRev8(k) mod q für k = 1..255, zetas[0] = 0
# (FIPS 204, Abschnitt 7.5, S. 42 & Anhang B, S. 51).
ZETAS: Tuple[int, ...] = (0,) + tuple(pow(ZETA, _bit_rev_8(k), Q) for k in range(1, 256))

# Stufenfolgen für NTT (128..1) und NTT^-1 (1..128) ohne unbegrenzte while-Schleifen
# (FIPS 204, Algorithmus 41 & 42, S. 43-44).
_NTT_LAENGEN = (128, 64, 32, 16, 8, 4, 2, 1)
_INV_NTT_LAENGEN = (1, 2, 4, 8, 16, 32, 64, 128)


def _simple_bit_unpack_10(daten: bytes, offset: int) -> List[int]:
    """Entpackt 256 Koeffizienten zu je 10 Bit aus 320 Byte (FIPS 204, Algorithmus 18, S. 31).

    Für b = 2^(23 - 13) - 1 = 1023 ist c = bitlen(1023) = 10 und b + 1 = 2^10 eine Zweierpotenz;
    alle Koeffizienten liegen exakt in [0, 1023] (Algorithmus 23, Zeile 3, S. 33).
    """
    koeff: List[int] = []
    ende = offset + T1_POLY_LAENGE
    for pos in range(offset, ende, 5):
        block = int.from_bytes(daten[pos:pos + 5], "little")
        koeff.append(block & 0x3FF)
        koeff.append((block >> 10) & 0x3FF)
        koeff.append((block >> 20) & 0x3FF)
        koeff.append((block >> 30) & 0x3FF)
    return koeff


def _pk_decode(pk: bytes) -> Tuple[bytes, List[List[int]]]:
    """Dekodiert den öffentlichen Schlüssel in (rho, t1) (FIPS 204, Algorithmus 23, pkDecode, S. 33)."""
    rho = pk[:RHO_LAENGE]
    t1 = [
        _simple_bit_unpack_10(pk, RHO_LAENGE + i * T1_POLY_LAENGE)
        for i in range(K)
    ]
    return rho, t1


def _bit_unpack_z(daten: bytes, offset: int) -> List[int]:
    """Entpackt 256 Koeffizienten von z[i] aus 640 Byte (FIPS 204, Algorithmus 19, BitUnpack, S. 31).

    Für a = gamma_1 - 1 = 524287 und b = gamma_1 = 524288 ist c = bitlen(a + b) = 20;
    jeder Koeffizient ist b - u = gamma_1 - u in [-524287, 524288] (Algorithmus 27, Zeile 3, S. 35).
    """
    koeff: List[int] = []
    ende = offset + Z_POLY_LAENGE
    for pos in range(offset, ende, 5):
        block = int.from_bytes(daten[pos:pos + 5], "little")
        koeff.append(GAMMA1 - (block & 0xFFFFF))
        koeff.append(GAMMA1 - ((block >> 20) & 0xFFFFF))
    return koeff


def _hint_bit_unpack(y: bytes) -> Optional[List[List[int]]]:
    """Strenge Dekodierung des Hinweisvektors h aus 83 Byte (FIPS 204, Algorithmus 21, HintBitUnpack, S. 32).

    Prüft monoton wachsende Zählerstände <= omega (Zeile 4), streng aufsteigende Indizes innerhalb
    jedes Polynoms h[i] (Zeilen 8-11) sowie Null-Restbytes bis omega - 1 (Zeilen 16-19).
    Gibt bei jeder Abweichung None (entspricht Falschsymbol perp) zurück.
    """
    if len(y) != HINT_LAENGE:
        return None
    h = [[0] * 256 for _ in range(K)]
    index = 0
    for i in range(K):
        grenze = y[OMEGA + i]
        if grenze < index or grenze > OMEGA:
            return None
        erster = index
        for pos in range(erster, grenze):
            if pos > erster and y[pos - 1] >= y[pos]:
                return None
            h[i][y[pos]] = 1
        index = grenze
    for pos in range(index, OMEGA):
        if y[pos] != 0:
            return None
    return h


def _sig_decode(sig: bytes) -> Tuple[bytes, List[List[int]], Optional[List[List[int]]]]:
    """Dekodiert eine 4627-Byte-Signatur in (c_tilde, z, h) (FIPS 204, Algorithmus 27, sigDecode, S. 35)."""
    c_tilde = sig[:C_TILDE_LAENGE]
    z = [
        _bit_unpack_z(sig, C_TILDE_LAENGE + i * Z_POLY_LAENGE)
        for i in range(L)
    ]
    h = _hint_bit_unpack(sig[C_TILDE_LAENGE + L * Z_POLY_LAENGE:])
    return c_tilde, z, h


def _z_norm_kleiner_schranke(z: List[List[int]]) -> bool:
    """Prüft ||z||_unendlich < gamma_1 - beta = 524168 (FIPS 204, Abschnitt 2.3 & Algorithmus 8, Zeile 13).

    Da |z[i][j]| <= gamma_1 = 524288 < q / 2 gilt |z[i][j] mod+- q| = |z[i][j]|.
    """
    for poly in z:
        for wert in poly:
            if wert <= -Z_SCHRANKE or wert >= Z_SCHRANKE:
                return False
    return True


def _rej_ntt_poly(samen34: bytes) -> Optional[List[int]]:
    """Erzeugt ein Polynom in T_q per Ablehnungsstichprobe mit SHAKE128 (FIPS 204, Algorithmus 30 & 14, S. 29, 37).

    Begrenzt auf REJ_NTT_BYTES = 1008 Byte (336 Tripel >= 298 nach Anhang C, Tabelle 3, S. 52).
    """
    strom = hashlib.shake_128(samen34).digest(REJ_NTT_BYTES)
    a: List[int] = []
    for pos in range(0, REJ_NTT_BYTES, 3):
        # CoeffFromThreeBytes (Algorithmus 14, Zeilen 1-7, S. 29): oberstes Bit von b2 löschen.
        kandidat = strom[pos] | (strom[pos + 1] << 8) | ((strom[pos + 2] & 0x7F) << 16)
        if kandidat < Q:
            a.append(kandidat)
            if len(a) == 256:
                return a
    return None


def _expand_a(rho: bytes) -> Optional[List[List[List[int]]]]:
    """Erzeugt die k x l-Matrix A_hat über T_q (FIPS 204, Algorithmus 32, ExpandA, S. 38).

    Zeile 3: rho' = rho || IntegerToBytes(s, 1) || IntegerToBytes(r, 1) (Spalte s vor Zeile r).
    """
    matrix: List[List[List[int]]] = []
    for r in range(K):
        zeile: List[List[int]] = []
        for s in range(L):
            eintrag = _rej_ntt_poly(rho + bytes((s, r)))
            if eintrag is None:
                return None
            zeile.append(eintrag)
        matrix.append(zeile)
    return matrix


def _sample_in_ball(samen64: bytes) -> Optional[List[int]]:
    """Erzeugt das Challenge-Polynom c in B_tau mit SHAKE256 (FIPS 204, Algorithmus 29, SampleInBall, S. 36).

    Begrenzt auf SAMPLE_BALL_BYTES = 408 Byte (>= 221 Byte nach Anhang C, Tabelle 3, S. 52-53).
    """
    strom = hashlib.shake_256(samen64).digest(SAMPLE_BALL_BYTES)
    # BytesToBits der ersten 8 Byte (Algorithmus 13 & Algorithmus 29, Zeilen 4-5, S. 29, 36).
    vorzeichen = int.from_bytes(strom[:8], "little")
    c = [0] * 256
    pos = 8
    for i in range(256 - TAU, 256):
        gefunden = -1
        for lese_pos in range(pos, SAMPLE_BALL_BYTES):
            kandidat = strom[lese_pos]
            if kandidat <= i:
                gefunden = kandidat
                pos = lese_pos + 1
                break
        if gefunden < 0:
            return None
        c[i] = c[gefunden]
        # Zeile 12: c_j <- (-1)^(h[i + tau - 256]).
        c[gefunden] = -1 if ((vorzeichen >> (i + TAU - 256)) & 1) else 1
    return c


def _ntt(polynom: List[int]) -> List[int]:
    """Vorwärts-NTT von R_q nach T_q (FIPS 204, Algorithmus 41, NTT, S. 43)."""
    w = [koeff % Q for koeff in polynom]
    m = 0
    for laenge in _NTT_LAENGEN:
        for start in range(0, 256, 2 * laenge):
            m += 1
            z = ZETAS[m]
            for j in range(start, start + laenge):
                t = (z * w[j + laenge]) % Q
                w[j + laenge] = (w[j] - t) % Q
                w[j] = (w[j] + t) % Q
    return w


def _inv_ntt(ntt_werte: List[int]) -> List[int]:
    """Inverse NTT von T_q nach R_q (FIPS 204, Algorithmus 42, NTT^-1, S. 44)."""
    w = list(ntt_werte)
    m = 256
    for laenge in _INV_NTT_LAENGEN:
        for start in range(0, 256, 2 * laenge):
            m -= 1
            z = Q - ZETAS[m]  # -zetas[m] mod q (Algorithmus 42, Zeile 10)
            for j in range(start, start + laenge):
                t = w[j]
                uj = w[j + laenge]
                w[j] = (t + uj) % Q
                w[j + laenge] = (z * (t - uj)) % Q
    return [(INV_256 * koeff) % Q for koeff in w]


def _decompose(r: int) -> Tuple[int, int]:
    """Zerlegt r in (r1, r0) mit r === r1 * (2 * gamma_2) + r0 (mod q) (FIPS 204, Algorithmus 36, S. 40).

    Zeile 2: r0 = r+ mod+- (2 * gamma_2) liegt in (-gamma_2, gamma_2] = [-261887, 261888] (Abschnitt 2.3, S. 6).
    """
    r_plus = r % Q
    r0 = r_plus % ZWEI_GAMMA2
    if r0 > GAMMA2:
        r0 -= ZWEI_GAMMA2
    if r_plus - r0 == Q - 1:
        return 0, r0 - 1
    return (r_plus - r0) // ZWEI_GAMMA2, r0


def _use_hint(h_bit: int, r: int) -> int:
    """Rekonstruiert die höherwertigen Bits r1 anhand des Hinweisbits h (FIPS 204, Algorithmus 40, S. 41)."""
    r1, r0 = _decompose(r)
    if h_bit == 1:
        if r0 > 0:
            return (r1 + 1) % M_TEILER
        return (r1 - 1) % M_TEILER
    return r1


def _w1_encode(w1: List[List[int]]) -> bytes:
    """Kodiert w1' (Koeffizienten in [0, 15], je 4 Bit) in 1024 Byte (FIPS 204, Algorithmus 28 & 16, S. 30, 35)."""
    puffer = bytearray(K * W1_POLY_LAENGE)
    ziel = 0
    for poly in w1:
        for j in range(0, 256, 2):
            puffer[ziel] = poly[j] | (poly[j + 1] << 4)
            ziel += 1
    return bytes(puffer)


def gueltig(oeffentlich: bytes, nachricht: bytes, signatur: bytes, kontext: bytes) -> bool:
    """Prüft eine ML-DSA-87-Signatur nach FIPS 204, Algorithmus 3 (ML-DSA.Verify) und Algorithmus 8.

    Erwartet vier Bytefolgen (`bytes`); jeder andere Datentyp löst `TypeError` aus.
    Alle inhaltlichen oder strukturellen Fehler liefern `False`.
    """
    if (not isinstance(oeffentlich, bytes)
            or not isinstance(nachricht, bytes)
            or not isinstance(signatur, bytes)
            or not isinstance(kontext, bytes)):
        raise TypeError("oeffentlich, nachricht, signatur und kontext muessen vom Typ bytes sein.")

    # Falls eine bytes-Unterklasse übergeben wurde, auf reinen C-Puffer normieren,
    # damit überschriebene Methoden weder Sonderverhalten noch fremde Ausnahmen auslösen.
    if type(oeffentlich) is not bytes:
        oeffentlich = memoryview(oeffentlich).tobytes()
    if type(nachricht) is not bytes:
        nachricht = memoryview(nachricht).tobytes()
    if type(signatur) is not bytes:
        signatur = memoryview(signatur).tobytes()
    if type(kontext) is not bytes:
        kontext = memoryview(kontext).tobytes()

    # Längenprüfungen für pk, sigma und ctx (Abschnitt 3.6.2, S. 12; Algorithmus 3, Zeile 1; Tabelle 2, S. 16).
    if len(oeffentlich) != PK_LAENGE:
        return False
    if len(signatur) != SIG_LAENGE:
        return False
    if len(kontext) > KONTEXT_MAX:
        return False

    # Algorithmus 8, Zeilen 1-4: Schlüssel und Signatur dekodieren; fehlerhafte Hinweise ablehnen.
    rho, t1 = _pk_decode(oeffentlich)
    c_tilde, z, h = _sig_decode(signatur)
    if h is None:
        return False

    # Algorithmus 8, Zeile 13 (Teil 1): Normschranke ||z||_unendlich < gamma_1 - beta.
    if not _z_norm_kleiner_schranke(z):
        return False

    # Algorithmus 8, Zeile 5: Matrix A_hat aus rho entfalten.
    a_hat = _expand_a(rho)
    if a_hat is None:
        return False

    # Algorithmus 3, Zeile 5 & Algorithmus 8, Zeilen 6-7 & Abschnitt 3.7 (Byte-Äquivalenz für SHAKE256):
    # tr = H(pk, 64) und mu = H(tr || IntegerToBytes(0, 1) || IntegerToBytes(|ctx|, 1) || ctx || M, 64).
    tr = hashlib.shake_256(oeffentlich).digest(TR_LAENGE)
    mu_hash = hashlib.shake_256()
    mu_hash.update(tr)
    mu_hash.update(bytes((0, len(kontext))))
    mu_hash.update(kontext)
    mu_hash.update(nachricht)
    mu = mu_hash.digest(MU_LAENGE)

    # Algorithmus 8, Zeile 8: Challenge-Polynom c aus c_tilde erzeugen.
    c = _sample_in_ball(c_tilde)
    if c is None:
        return False

    # Algorithmus 8, Zeilen 9-11 & Algorithmen 41, 42, 44, 45, 47, 48:
    # w'_Approx = NTT^-1(A_hat o NTT(z) - NTT(c) o NTT(t1 * 2^d)), danach w'_1 = UseHint(h, w'_Approx).
    z_hat = [_ntt(poly) for poly in z]
    c_hat = _ntt(c)
    w1_strich: List[List[int]] = []
    for i in range(K):
        t1_verschoben_hat = _ntt([koeff << D for koeff in t1[i]])
        a_zeile = a_hat[i]
        w_approx_hat = [
            (
                sum(a_zeile[j][m] * z_hat[j][m] for j in range(L))
                - c_hat[m] * t1_verschoben_hat[m]
            ) % Q
            for m in range(256)
        ]
        w_approx = _inv_ntt(w_approx_hat)
        h_zeile = h[i]
        w1_strich.append([_use_hint(h_zeile[m], w_approx[m]) for m in range(256)])

    # Algorithmus 8, Zeilen 12-13: c'_tilde = H(mu || w1Encode(w'_1), lambda / 4) und Vollvergleich.
    c_hash = hashlib.shake_256()
    c_hash.update(mu)
    c_hash.update(_w1_encode(w1_strich))
    c_tilde_strich = c_hash.digest(C_TILDE_LAENGE)

    if not hmac.compare_digest(c_tilde, c_tilde_strich):
        return False

    return True
