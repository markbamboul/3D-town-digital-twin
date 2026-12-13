#!/usr/bin/env python3
"""
Script de mise à jour des couches GeoJSON vectorielles (OpenStreetMap / Overpass)
pour le Jumeau Numérique 3D des Hôpitaux-Neufs (transfrontalier FR/CH).
"""
import os, json, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

# Emprise transfrontalière : Métabief - Les Hôpitaux-Neufs - Jougne - Vallorbe / Le Day
BBOX = "46.705,6.335,46.815,6.445"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

def query_overpass(ql):
    data = urllib.parse.urlencode({"data": ql}).encode("utf-8")
    req = urllib.request.Request(OVERPASS_URL, data=data, headers={"User-Agent": "H9-DigitalTwin/1.0"})
    resp = urllib.request.urlopen(req, timeout=45).read().decode("utf-8")
    return json.loads(resp)

def ways_to_geojson(osm_json, extra_props=None):
    features = []
    for el in osm_json.get("elements", []):
        if el.get("type") == "way" and "geometry" in el:
            coords = [[pt["lon"], pt["lat"]] for pt in el["geometry"]]
            if len(coords) < 2:
                continue
            props = dict(el.get("tags", {}))
            props["osm_id"] = el["id"]
            if extra_props:
                props.update(extra_props)
            is_poly = coords[0] == coords[-1] and len(coords) >= 4 and ("building" in props)
            geom = {"type": "Polygon", "coordinates": [coords]} if is_poly else {"type": "LineString", "coordinates": coords}
            features.append({"type": "Feature", "properties": props, "geometry": geom})
    return {"type": "FeatureCollection", "features": features}

def save_geojson(filename, fc):
    if not fc["features"]:
        print(f"[ALERTE] 0 entités reçues pour {filename} — fichier existant conservé.")
        return
    path = os.path.join(DATA_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False)
    print(f"[OK] {filename} mis à jour ({len(fc['features'])} entités).")

def main():
    print("1/3 Mise à jour des itinéraires cyclables existants (FR & Veloland CH)...")
    q_velo = f"""[out:json][timeout:30];
    (
      way["highway"="cycleway"]({BBOX});
      way["cycleway"]({BBOX});
      relation["route"="bicycle"]({BBOX});
    );
    out body geom;"""
    save_geojson("velo_existant.geojson", ways_to_geojson(query_overpass(q_velo)))

    print("2/3 Mise à jour des voies ferrées (SNCF/CFF, Le Coni'fer, ligne historique)...")
    q_rail = f"""[out:json][timeout:30];
    (
      way["railway"~"rail|preserved|abandoned|disused"]({BBOX});
    );
    out body geom;"""
    save_geojson("reseau_ferroviaire_osm.geojson", ways_to_geojson(query_overpass(q_rail)))

    print("3/3 Mise à jour du bâti 3D (Les Hôpitaux-Neufs 2x2 km)...")
    q_bati = f"""[out:json][timeout:30];
    way["building"](46.765,6.358,46.785,6.388);
    out body geom;"""
    fc_bati = ways_to_geojson(query_overpass(q_bati))
    for feat in fc_bati["features"]:
        tags = feat["properties"]
        levels = float(tags.get("building:levels", 2))
        feat["properties"]["height"] = float(tags.get("height", levels * 3.5 + 2.0))
    save_geojson("batiments_h9.geojson", fc_bati)

if __name__ == "__main__":
    main()
