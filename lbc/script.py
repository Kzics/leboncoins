 import lbc

  client = lbc.Client()

  location = lbc.City(lat=48.8566, lng=2.3522, radius=10_000, city="Paris")

  result = client.search(
      text="appartement",
      locations=[location],
      category=lbc.Category.IMMOBILIER_LOCATIONS,  # Locations
      sort=lbc.Sort.NEWEST,
      price=[500, 1500],       # Entre 500€ et 1500€
      limit=35
  )

  for ad in result.ads:
      print(f"{ad.subject} | {ad.price}€ | {ad.url}")