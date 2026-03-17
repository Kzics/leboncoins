"""Script de recherche Leboncoin avec FlareSolverr."""

import sys
import io

# Fix encodage Windows (emojis dans les titres d'annonces)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import lbc


def rechercher():
    # Connexion avec FlareSolverr
    client = lbc.Client(
        flaresolverr_url="http://localhost:8191",
        max_requests_per_minute=10,
    )

    print("=" * 60)
    print("       RECHERCHE LEBONCOIN")
    print("=" * 60)

    # Demander quoi chercher
    texte = input("\nQue cherches-tu ? (ex: iPhone, voiture, appartement) : ").strip()
    if not texte:
        texte = "iPhone"
        print(f"  -> Recherche par defaut : {texte}")

    # Choisir la categorie
    categories = {
        "1": ("Toutes categories", lbc.Category.TOUTES_CATEGORIES),
        "2": ("Voitures", lbc.Category.VEHICULES_VOITURES),
        "3": ("Immobilier - Vente", lbc.Category.IMMOBILIER_VENTES_IMMOBILIERES),
        "4": ("Immobilier - Location", lbc.Category.IMMOBILIER_LOCATIONS),
        "5": ("Telephones", lbc.Category.ELECTRONIQUE_TELEPHONES_ET_OBJETS_CONNECTES),
        "6": ("Ordinateurs", lbc.Category.ELECTRONIQUE_ORDINATEURS),
        "7": ("Meubles", lbc.Category.MAISON_ET_JARDIN_AMEUBLEMENT),
        "8": ("Vetements", lbc.Category.MODE_VETEMENTS),
        "9": ("Jeux video", lbc.Category.ELECTRONIQUE_JEUX_VIDEO),
        "10": ("Consoles", lbc.Category.ELECTRONIQUE_CONSOLES),
        "11": ("Velos", lbc.Category.VEHICULES_VELOS),
        "12": ("Sport", lbc.Category.LOISIRS_SPORT_ET_PLEIN_AIR),
        "13": ("Electromenager", lbc.Category.ELECTRONIQUE_ELECTROMENAGER),
        "14": ("Motos", lbc.Category.VEHICULES_MOTOS),
    }

    print("\nCategories :")
    for num, (nom, _) in categories.items():
        print(f"  {num}. {nom}")

    choix_cat = input("\nChoisis un numero (defaut: 1) : ").strip() or "1"
    nom_cat, categorie = categories.get(choix_cat, categories["1"])
    print(f"  -> {nom_cat}")

    # Choisir le tri
    tris = {
        "1": ("Plus recentes", lbc.Sort.NEWEST),
        "2": ("Moins cheres", lbc.Sort.CHEAPEST),
        "3": ("Plus cheres", lbc.Sort.EXPENSIVE),
        "4": ("Pertinence", lbc.Sort.RELEVANCE),
    }

    print("\nTrier par :")
    for num, (nom, _) in tris.items():
        print(f"  {num}. {nom}")

    choix_tri = input("\nChoisis un numero (defaut: 1) : ").strip() or "1"
    nom_tri, tri = tris.get(choix_tri, tris["1"])
    print(f"  -> {nom_tri}")

    # Prix min/max (optionnel)
    prix_min = input("\nPrix minimum en EUR (laisser vide = pas de min) : ").strip()
    prix_max = input("Prix maximum en EUR (laisser vide = pas de max) : ").strip()

    prix_min = int(prix_min) if prix_min.isdigit() else None
    prix_max = int(prix_max) if prix_max.isdigit() else None

    prix = None
    if prix_min is not None or prix_max is not None:
        prix = [prix_min or 0, prix_max or 999999999]
        print(f"  -> Prix : {prix[0]} - {prix[1]} EUR")

    # Nombre de resultats
    nb = input("\nCombien de resultats ? (defaut: 20) : ").strip()
    nb = int(nb) if nb.isdigit() else 20

    # Lancer la recherche
    print("\n" + "=" * 60)
    print("  Recherche en cours...")
    print("=" * 60)

    kwargs = {
        "text": texte,
        "category": categorie,
        "sort": tri,
        "limit": nb,
        "ad_type": lbc.AdType.OFFER,
    }
    if prix:
        kwargs["price"] = prix

    try:
        result = client.search(**kwargs)
    except Exception as e:
        print(f"\nErreur : {e}")
        return

    # Afficher les resultats
    print(f"\n{'=' * 60}")
    print(f"  {len(result.ads)} annonces trouvees !")
    print(f"{'=' * 60}\n")

    if not result.ads:
        print("Aucun resultat pour cette recherche.")
        return

    for i, ad in enumerate(result.ads, 1):
        prix_str = f"{int(ad.price)} EUR" if ad.price else "Prix non indique"
        print(f"  {i}. {ad.subject}")
        print(f"     Prix : {prix_str}")
        print(f"     Lien : {ad.url}")
        print()


if __name__ == "__main__":
    try:
        rechercher()
    except KeyboardInterrupt:
        print("\n\nRecherche annulee.")
