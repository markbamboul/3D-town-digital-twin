#!/usr/bin/env python3
"""
Met à jour les couches externes (IGN Géoplateforme WFS, Cadastre Etalab, Overpass Vélo)
dans /data/nextcloud/mark/files/Jumeau-3D-Hopitaux-Neufs/data/ sans toucher aux tracés manuels
(cyclometaval_projet.geojson, rail_historique_montdor.geojson, swisstopo_*).
"""
import os, json, gzip, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

def fetch_json(url, post_data=None):
    req = urllib.request.Request(url, data=post_data, headers={"User-Agent": "H9-DigitalTwin/1.0"})
    raw = urllib.request.urlopen(req, timeout=60).read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))

def save_fc(filename, fc):
    feats = fc.get("features", [])
    if not feats:
        print(f"[SKIP] 0 entités reçues pour {filename} — fichier existant conservé.")
        return
    path = os.path.join(DATA_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False)
    print(f"[OK] {filename} mis à jour ({len(feats)} entités).")

def main():
    # 1. Cadastre Etalab (25307 = Les Hôpitaux-Neufs, 25318 = Jougne)
    for insee, fname in [("25307", "cadastre_hopitaux_neufs.geojson"), ("25318", "cadastre_jougne.geojson")]:
        url = f"https://cadastre.data.gouv.fr/bundler/cadastre-etalab/communes/{insee}/geojson/parcelles"
        try:
            save_fc(fname, fetch_json(url))
        except Exception as e:
            print(f"[ERR] {fname}: {e}")

    # 2. IGN Géoplateforme WFS (BD TOPO v3)
    wfs_base = "https://data.geopf.fr/wfs/ows?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&OUTPUTFORMAT=application/json&SRSNAME=EPSG:4326"
    bbox_ign = "46.745,6.340,46.795,6.415,EPSG:4326"
    ign_layers = [
        ("BDTOPO_V3:batiment", "ign_batiments.geojson"),
        ("BDTOPO_V3:troncon_de_route", "ign_routes.geojson"),
        ("BDTOPO_V3:troncon_de_voie_ferree", "ign_voies_ferrees.geojson"),
    ]
    for typename, fname in ign_layers:
        url = f"{wfs_base}&TYPENAMES={typename}&BBOX={bbox_ign}"
        try:
            save_fc(fname, fetch_json(url))
        except Exception as e:
            print(f"[ERR] {fname}: {e}")

    # 3. Réseau cyclable existant (FR & Veloland CH via Overpass)
    ql = """[out:json][timeout:35];
    (
      way["highway"="cycleway"](46.705,6.335,46.815,6.445);
      way["cycleway"](46.705,6.335,46.815,6.445);
      relation["route"="bicycle"](46.705,6.335,46.815,6.445);
    );
    out body geom;"""
    try:
        osm = fetch_json("https://overpass-api.de/api/interpreter", post_data=urllib.parse.urlencode({"data": ql}).encode())
        feats = []
        for el in osm.get("elements", []):
            if el.get("type") == "way" and "geometry" in el:
                coords = [[pt["lon"], pt["lat"]] for pt in el["geometry"]]
                if len(coords) >= 2:
                    feats.append({"type": "Feature", "properties": el.get("tags", {}), "geometry": {"type": "LineString", "coordinates": coords}})
        save_fc("velo_existant.geojson", {"type": "FeatureCollection", "features": feats})
    except Exception as e:
        print(f"[ERR] velo_existant.geojson: {e}")

if __name__ == "__main__":
    main()
