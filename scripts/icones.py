# -*- coding: utf-8 -*-
"""
Icones d'ecran d'accueil Strikapital X (PNG 512 x 512), dessinees sans bibliotheque externe.

  dashboard/icones/strikapital-x-vert.png    : fond vert lime, X noir (la pastille du logo)
  dashboard/icones/strikapital-x-bougie.png  : fond noir, bougie verte et X blanc

Usage : python -I scripts/icones.py
"""
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SORTIE = ROOT / "dashboard" / "icones"
T, SS = 512, 3  # taille, sur-echantillonnage par axe
VERT, NOIR, BLANC = (123, 226, 106), (11, 11, 11), (242, 241, 234)


def seg(px, py, ax, ay, bx, by):
    """Distance d'un point au segment AB."""
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def croix(cx, cy, demi, ep):
    a = (cx - demi, cy - demi * 1.1, cx + demi, cy + demi * 1.1)
    b = (cx + demi, cy - demi * 1.1, cx - demi, cy + demi * 1.1)
    return lambda x, y: seg(x, y, *a) <= ep or seg(x, y, *b) <= ep


def rect(x0, y0, x1, y1):
    return lambda x, y: x0 <= x <= x1 and y0 <= y <= y1


def dessiner(fond, formes):
    lignes = []
    for j in range(T):
        ligne = bytearray(b"\x00")
        for i in range(T):
            acc = [0, 0, 0]
            for sj in range(SS):
                for si in range(SS):
                    x, y = i + (si + .5) / SS, j + (sj + .5) / SS
                    c = fond
                    for test, coul in formes:
                        if test(x, y):
                            c = coul
                    acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]
            n = SS * SS
            ligne += bytes((acc[0] // n, acc[1] // n, acc[2] // n))
        lignes.append(bytes(ligne))
    return lignes


def png(chemin, lignes):
    def bloc(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    brut = b"".join(lignes)
    chemin.write_bytes(b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", T, T, 8, 2, 0, 0, 0))
                       + bloc(b"IDAT", zlib.compress(brut, 9)) + bloc(b"IEND", b""))


def main():
    SORTIE.mkdir(parents=True, exist_ok=True)
    # Pastille : X noir epais sur fond vert, marges pour les coins arrondis du telephone
    png(SORTIE / "strikapital-x-vert.png", dessiner(VERT, [(croix(256, 256, 112, 34), NOIR)]))
    # Bougie verte + X blanc sur fond noir, comme l'avatar du logo
    png(SORTIE / "strikapital-x-bougie.png", dessiner(NOIR, [
        (rect(150, 140, 162, 372), VERT),      # meche
        (rect(130, 200, 182, 316), VERT),      # corps
        (croix(316, 256, 78, 26), BLANC),
    ]))
    print({"ok": True, "dossier": str(SORTIE)})


if __name__ == "__main__":
    main()
