"""Surveillance des 10 voitures les plus recentes sur Leboncoin (toutes les 0.5s)."""

import sys
import io
import time
import builtins
from datetime import datetime

# Fix encodage Windows
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# Forcer l'affichage immediat de chaque print (pas de buffer)
_print = builtins.print
def print(*args, **kwargs):
    kwargs.setdefault("flush", True)
    _print(*args, **kwargs)

import lbc


def main():
    print("=" * 70)
    print("   SURVEILLANCE VOITURES LEBONCOIN (toutes les 0.5s)")
    print("   Ctrl+C pour arreter")
    print("=" * 70)
    print()
    print("Connexion a Leboncoin...")

    client = lbc.Client(
        flaresolverr_url="http://localhost:8191",
        max_requests_per_minute=120,
    )

    annonces_vues = set()
    tour = 0

    while True:
        tour += 1
        heure = datetime.now().strftime("%H:%M:%S")

        print(f"\n[{heure}] Tour #{tour} — Recherche en cours...")

        try:
            result = client.search(
                category=lbc.Category.VEHICULES_VOITURES,
                sort=lbc.Sort.NEWEST,
                limit=10,
                ad_type=lbc.AdType.OFFER,
            )
        except Exception as e:
            print(f"  ERREUR : {e}")
            print(f"  Nouvelle tentative dans 0.5s...")
            time.sleep(0.5)
            continue

        nouvelles = []
        for ad in result.ads:
            if ad.id not in annonces_vues:
                nouvelles.append(ad)
                annonces_vues.add(ad.id)

        if tour == 1:
            print(f"  {len(result.ads)} annonces trouvees :")
            print("-" * 70)
            for i, ad in enumerate(result.ads, 1):
                prix = f"{int(ad.price)} EUR" if ad.price else "?"
                print(f"  {i:>2}. {ad.subject}")
                print(f"      {prix} | {ad.url}")
            print("-" * 70)
        elif nouvelles:
            print(f"  {len(nouvelles)} NOUVELLE(S) !")
            print("-" * 70)
            for ad in nouvelles:
                prix = f"{int(ad.price)} EUR" if ad.price else "?"
                print(f"  NEW  {ad.subject}")
                print(f"       {prix} | {ad.url}")
            print("-" * 70)
        else:
            print(f"  Rien de nouveau.")

        print(f"  Prochaine verification dans 0.5s...")
        time.sleep(0.5)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nSurveillance arretee.")
