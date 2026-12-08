import httpx

OVERPASS = "https://overpass-api.de/api/interpreter"

QUERY = """
[out:json][timeout:25];
relation(id:{relation});
node(r)[name][~"^(historic|tourism|amenity)$"~"."];
out tags;
"""


def places_on(walk_id: str) -> list[dict]:
    """Named places on the route of a walk, from OpenStreetMap. A walk's id is its route relation."""
    response = httpx.post(OVERPASS, data={"data": QUERY.format(relation=int(walk_id))}, timeout=30)
    response.raise_for_status()
    return [element["tags"] for element in response.json()["elements"]]
