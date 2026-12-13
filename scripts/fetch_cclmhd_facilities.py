#!/usr/bin/env python3
"""
Récupère les équipements publics réels du territoire CCLMHD (+ Pontarlier / Frasne)
depuis les API officielles de l'État :
- Écoles, Collèges, Lycées : data.education.gouv.fr
- France Services & Mairies / CCLMHD : api-lannuaire.service-public.gouv.fr
- Hôpitaux, Maisons de Santé (MSP) & Santé : OpenStreetMap
Exporte data/equipements_publics.geojson.
"""
import os, json, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(BASE_DIR, "data", "equipements_publics.geojson")

CCLMHD_INSEE = [
    "25096","25121","25131","25142","25179","25252","25254","25263",
    "25295","25307","25308","25318","25320","25348","25361","25362",
    "25380","25405","25413","25442","25451","25459","25464","25483",
    "25486","25494","25501","25514","25525","25534","25565","25619",
    "25462", "25250"
]

HEADERS = {"User-Agent": "H9-DigitalTwin-Equipements/1.0", "Accept": "application/json"}

def fetch_json(url, data=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def fetch_schools(features):
    insee_csv = ",".join(f'"{c}"' for c in CCLMHD_INSEE)
    where = urllib.parse.quote(f"code_commune in ({insee_csv}) and etat='OUVERT'")
    url = f"https://data.education.gouv.fr/api/explore/v2.1/catalog/datasets/fr-en-annuaire-education/records?where={where}&limit=100"
    res = fetch_json(url)
    for rec in res.get("results", []):
        lat, lon = rec.get("latitude"), rec.get("longitude")
        if not lat or not lon:
            continue
        type_etab = rec.get("type_etablissement") or "École"
        features.append({
            "type": "Feature",
            "properties": {
                "category": "school",
                "category_label": type_etab,
                "name": rec.get("nom_etablissement") or type_etab,
                "commune": rec.get("nom_commune") or "",
                "address": f"{rec.get('adresse_1') or ''}, {rec.get('code_postal') or ''} {rec.get('nom_commune') or ''}".strip(", "),
                "details": f"{rec.get('statut_public_prive') or 'Public'} · {rec.get('nombre_d_eleves') or '?'} élèves"
            },
            "geometry": {"type": "Point", "coordinates": [lon, lat]}
        })
    print(f"[OK] Éducation Nationale : {len(res.get('results', []))} écoles / collèges / lycées.")

def fetch_france_services_and_mairies(features):
    count_fs = 0
    for insee in CCLMHD_INSEE:
        where = urllib.parse.quote(f'code_insee_commune="{insee}" and (pivot LIKE "france_services" or pivot LIKE "epci")')
        url = f"https://api-lannuaire.service-public.gouv.fr/api/explore/v2.1/catalog/datasets/api-lannuaire-administration/records?where={where}&limit=20"
        try:
            res = fetch_json(url)
            for rec in res.get("results", []):
                adrs = json.loads(rec["adresse"]) if isinstance(rec.get("adresse"), str) else (rec.get("adresse") or [])
                if not adrs:
                    continue
                a0 = adrs[0]
                lat, lon = a0.get("latitude"), a0.get("longitude")
                if not lat or not lon:
                    continue
                lat, lon = float(lat), float(lon)
                nom = rec.get("nom") or "Service Public"
                is_fs = "france services" in nom.lower()
                features.append({
                    "type": "Feature",
                    "properties": {
                        "category": "france_services" if is_fs else "admin",
                        "category_label": "Maison France Services" if is_fs else "Intercommunalité / Administration",
                        "name": nom,
                        "commune": a0.get("nom_commune") or "",
                        "address": f"{a0.get('numero_voie') or ''} {a0.get('complement1') or ''}, {a0.get('code_postal') or ''} {a0.get('nom_commune') or ''}".strip(", "),
                        "details": rec.get("telephone") or "Accueil du public"
                    },
                    "geometry": {"type": "Point", "coordinates": [lon, lat]}
                })
                count_fs += 1
        except Exception:
            continue
    print(f"[OK] Service-Public.gouv.fr : {count_fs} France Services & pôles intercommunaux.")

def fetch_health_facilities(features):
    q = """
    [out:json][timeout:30];
    (
      node["amenity"~"^(hospital|clinic)$"](46.575,6.100,46.915,6.440);
      way["amenity"~"^(hospital|clinic)$"](46.575,6.100,46.915,6.440);
      node["healthcare"~"^(hospital|clinic|centre)$"](46.575,6.100,46.915,6.440);
      way["healthcare"~"^(hospital|clinic|centre)$"](46.575,6.100,46.915,6.440);
    );
    out center tags;
    """
    try:
        res = fetch_json("https://overpass-api.de/api/interpreter", data=urllib.parse.urlencode({"data": q}).encode("utf-8"), timeout=35)
        added = 0
        for el in res.get("elements", []):
            tags = el.get("tags", {})
            lat = el.get("lat") or (el.get("center") or {}).get("lat")
            lon = el.get("lon") or (el.get("center") or {}).get("lon")
            if not lat or not lon:
                continue
            nom = tags.get("name") or "Établissement de santé"
            features.append({
                "type": "Feature",
                "properties": {
                    "category": "health",
                    "category_label": "Hôpital / Maison de Santé",
                    "name": nom,
                    "commune": tags.get("addr:city") or "",
                    "address": f"{tags.get('addr:housenumber') or ''} {tags.get('addr:street') or ''} {tags.get('addr:city') or ''}".strip() or "Secteur Haut-Doubs",
                    "details": tags.get("healthcare:speciality") or tags.get("operator") or "Soins & urgences"
                },
                "geometry": {"type": "Point", "coordinates": [lon, lat]}
            })
            added += 1
        print(f"[OK] Santé / Hôpitaux / MSP : {added} structures.")
    except Exception as e:
        print(f"[WARN] Santé Overpass : {e}")

def main():
    features = []
    fetch_schools(features)
    fetch_france_services_and_mairies(features)
    fetch_health_facilities(features)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, ensure_ascii=False)
    print(f"[SUCCÈS] {len(features)} équipements publics exportés vers {OUT_PATH}")

if __name__ == "__main__":
    main()
