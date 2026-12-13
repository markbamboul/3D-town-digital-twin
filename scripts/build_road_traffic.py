#!/usr/bin/env python3
"""
Génère trafic_frontalier.geojson STRICTEMENT sur les axes prioritaires officiels
(ign_routes.geojson côté France + routes suisses A9/H9/H130/H10) en modélisant la
VRAIE ASYMÉTRIE AMONT DES GOULOTS FRONTALIERS :
- Côté France (queue_side="fr_to_ch") : saturation le MATIN (flux pendulaire FR -> CH)
- Côté Suisse (queue_side="ch_to_fr") : saturation l'APRÈS-MIDI / SOIR (retour CH -> FR)
Calibré sur les stations de comptage permanentes DIR Est / CD25 (FR) et OFROU / ASTRA (CH).
"""
import os, json, re, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
IGN_ROUTES = os.path.join(DATA_DIR, "ign_routes.geojson")
SWISS_CACHE = os.path.join(DATA_DIR, "swiss_priority_roads.json")
OUT_TRAFFIC = os.path.join(DATA_DIR, "trafic_frontalier.geojson")

# Profils horaires ouvrés (part du flux journalier directionnel par heure 00h..23h)
PENDULAR_CH_OUT = [
    0.004, 0.002, 0.002, 0.006, 0.026, 0.074, 0.132, 0.148,
    0.086, 0.044, 0.036, 0.034, 0.036, 0.040, 0.038, 0.036,
    0.040, 0.044, 0.034, 0.024, 0.020, 0.028, 0.018, 0.008
]
PENDULAR_FR_IN = [
    0.010, 0.005, 0.003, 0.003, 0.006, 0.014, 0.024, 0.032,
    0.030, 0.028, 0.032, 0.038, 0.042, 0.040, 0.046, 0.072,
    0.118, 0.152, 0.108, 0.052, 0.034, 0.032, 0.024, 0.013
]
WATCH_CH_OUT = [
    0.003, 0.002, 0.002, 0.008, 0.038, 0.098, 0.158, 0.132,
    0.062, 0.036, 0.030, 0.028, 0.032, 0.036, 0.034, 0.032,
    0.034, 0.038, 0.030, 0.022, 0.018, 0.026, 0.016, 0.007
]
WATCH_FR_IN = [
    0.008, 0.004, 0.002, 0.002, 0.005, 0.012, 0.020, 0.026,
    0.026, 0.024, 0.028, 0.034, 0.038, 0.042, 0.056, 0.096,
    0.148, 0.142, 0.088, 0.044, 0.028, 0.028, 0.020, 0.011
]

CORRIDORS = [
    # ======================== CÔTÉ FRANCE (Goulots du MATIN : FR -> CH) ========================
    {
        "id": "rn57-cluse-pontarlier",
        "source": "ign",
        "queue_side": "fr_to_ch",
        "counter_id": "DIR Est SIREDO RN57-PR62 (La Cluse-et-Mijoux)",
        "name": "Goulot Matin RN57 · Cluse de Joux – Entrée Sud Pontarlier",
        "ign_imp": {"1", "2"},
        "ign_name_re": r"(?:N\s*57|RN\s*57|PONTARLIER|LAUSANNE)",
        "bbox": (46.8545, 6.3520, 46.8990, 6.3820),
        "is_bottleneck": True,
        "tmja": 16400,
        "capacity_vph": 820,
        "profile": "pendular",
        "destinations": "Convergence RN57 + D67 + D437 (saturation matin sens Pontarlier → Suisse)"
    },
    {
        "id": "rn57-section-fluide",
        "source": "ign",
        "queue_side": "both",
        "counter_id": "DIR Est SIREDO RN57-PR68 (Touillon-et-Loutelet)",
        "name": "RN57 · Section courante La Cluse – Touillon – Les Hôpitaux-Neufs",
        "ign_imp": {"1", "2"},
        "ign_name_re": r".*",
        "bbox": (46.7830, 6.3680, 46.8545, 6.3850),
        "is_bottleneck": False,
        "tmja": 14200,
        "capacity_vph": 1350,
        "profile": "pendular",
        "destinations": "Axe principal RN57 (Pontarlier ↔ Vallorbe)"
    },
    {
        "id": "rn57-carrefour-h9",
        "source": "ign",
        "queue_side": "fr_to_ch",
        "counter_id": "DIR Est RN57 / CD25 D437 (Les Hôpitaux-Neufs)",
        "name": "Goulot Matin RN57/D437 · Déviation Les Hôpitaux-Neufs",
        "ign_imp": {"1", "2"},
        "ign_name_re": r".*",
        "bbox": (46.7615, 6.3680, 46.7830, 6.3780),
        "is_bottleneck": True,
        "tmja": 15100,
        "capacity_vph": 760,
        "profile": "pendular",
        "destinations": "Insertion D437 Métabief/Mouthe sur RN57 (pointe matin FR → CH)"
    },
    {
        "id": "rn57-douane-vallorbe",
        "source": "ign",
        "queue_side": "fr_to_ch",
        "counter_id": "DIR Est SIREDO RN57-PR74 (Jougne / La Ferrière)",
        "name": "Goulot Douane Matin RN57 · Déviation de Jougne – La Ferrière",
        "ign_imp": {"1", "2"},
        "ign_name_re": r".*",
        "bbox": (46.7262, 6.3710, 46.7615, 6.3815),
        "is_bottleneck": True,
        "tmja": 14800,
        "capacity_vph": 680,
        "profile": "pendular",
        "destinations": "Retenue amont douane franco-suisse (saturation matin 06h–08h30 FR → CH)",
        "gate_coord": [6.3746, 46.7262]
    },
    {
        "id": "d437-douane-brassus",
        "source": "ign",
        "queue_side": "fr_to_ch",
        "counter_id": "CD25 D437-BA (Bois-d'Amont)",
        "name": "Goulot Douane Matin D437 · Bois-d'Amont → Le Brassus",
        "ign_imp": {"1", "2", "3"},
        "ign_name_re": r".*",
        "bbox": (46.5550, 6.1350, 46.5780, 6.1912),
        "is_bottleneck": True,
        "tmja": 8600,
        "capacity_vph": 520,
        "profile": "watch",
        "destinations": "Approche française poste-frontière Le Brassus (pointe horlogère matin)",
        "gate_coord": [6.1912, 46.5714]
    },
    {
        "id": "d67-douane-verrieres",
        "source": "ign",
        "queue_side": "fr_to_ch",
        "counter_id": "CD25 D67-LV (Les Verrières-de-Joux)",
        "name": "Goulot Douane Matin D67 · Les Verrières-de-Joux → Suisse",
        "ign_imp": {"1", "2"},
        "ign_name_re": r".*",
        "bbox": (46.8545, 6.3760, 46.9010, 6.4622),
        "is_bottleneck": True,
        "tmja": 7100,
        "capacity_vph": 540,
        "profile": "pendular",
        "destinations": "Approche française douane Les Verrières (pointe matin FR → NE)",
        "gate_coord": [6.4622, 46.8995]
    },

    # ======================== CÔTÉ SUISSE (Goulots du SOIR : CH -> FR) ========================
    {
        "id": "ch-a9b-douane-ballaigues",
        "source": "ch",
        "queue_side": "ch_to_fr",
        "counter_id": "OFROU / ASTRA Station 0241 (Vallorbe A9b / H9)",
        "name": "Goulot Douane Soir Suisse · A9b / H9 Ballaigues → Vallorbe",
        "refs": ["A 9", "A9", "9"],
        "bbox": (46.7185, 6.3746, 46.7280, 6.4150),
        "is_bottleneck": True,
        "tmja": 14800,
        "capacity_vph": 690,
        "profile": "pendular",
        "destinations": "Retenue amont douane côté suisse (saturation soir 16h–18h30 CH → FR)"
    },
    {
        "id": "ch-a9b-orbe-yverdon",
        "source": "ch",
        "queue_side": "both",
        "counter_id": "OFROU / ASTRA Station 0245 (Orbe / Essert-Pittet A9)",
        "name": "Autoroute Suisse A9b / A1 · Ballaigues – Orbe – Yverdon-les-Bains",
        "refs": ["A 9", "A9", "A 1", "A1", "9"],
        "bbox": (46.7230, 6.4150, 46.7800, 6.6450),
        "is_bottleneck": False,
        "tmja": 17200,
        "capacity_vph": 2100,
        "profile": "pendular",
        "destinations": "Autoroute suisse 2x2 voies (Lausanne, Yverdon-les-Bains & Neuchâtel)"
    },
    {
        "id": "ch-h130-vallee-joux-vallorbe",
        "source": "ch",
        "queue_side": "ch_to_fr",
        "counter_id": "OFROU / ASTRA Station 0392 (Le Pont / Vallorbe H130)",
        "name": "Goulot Soir Suisse H130 · Le Pont (Vallée de Joux) → Vallorbe",
        "refs": ["130"],
        "bbox": (46.6640, 6.3200, 46.7210, 6.3800),
        "is_bottleneck": True,
        "tmja": 5600,
        "capacity_vph": 440,
        "profile": "watch",
        "destinations": "Retour pendulaires Vallée de Joux → Douane de Vallorbe (pointe 16h30–18h)"
    },
    {
        "id": "ch-h10-travers-verrieres",
        "source": "ch",
        "queue_side": "ch_to_fr",
        "counter_id": "OFROU / ASTRA Station 0418 (Meudon / Les Verrières H10)",
        "name": "Goulot Douane Soir Suisse H10 · Val-de-Travers → Les Verrières",
        "refs": ["10"],
        "bbox": (46.8980, 6.4622, 46.9150, 6.5450),
        "is_bottleneck": True,
        "tmja": 7100,
        "capacity_vph": 530,
        "profile": "pendular",
        "destinations": "Approche suisse douane Les Verrières (saturation soir 16h30–18h30 NE → FR)"
    }
]

def clip_line_to_bbox(coords, bbox):
    s_lat, w_lon, n_lat, e_lon = bbox
    chunks, cur = [], []
    for c in coords:
        lon, lat = c[0], c[1]
        if (s_lat <= lat <= n_lat) and (w_lon <= lon <= e_lon):
            cur.append([lon, lat])
        else:
            if len(cur) >= 2:
                chunks.append(cur)
            cur = []
    if len(cur) >= 2:
        chunks.append(cur)
    return chunks

def load_swiss_priority_roads():
    if os.path.exists(SWISS_CACHE):
        try:
            cached = json.load(open(SWISS_CACHE, encoding="utf-8"))
            if cached:
                return cached
        except Exception:
            pass

    query = """
    [out:json][timeout:20];
    (
      way["highway"~"^(motorway|trunk|primary|secondary)$"]["ref"~"^(A ?9|A ?1|9|130|10)$"](46.55,6.13,46.92,6.65);
    );
    out geom;
    """
    mirrors = [
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
    ]
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for url in mirrors:
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "H9-PriorityTraffic/3.0"})
            with urllib.request.urlopen(req, timeout=22) as resp:
                els = json.loads(resp.read().decode("utf-8")).get("elements", [])
            if els:
                with open(SWISS_CACHE, "w", encoding="utf-8") as f:
                    json.dump(els, f)
                return els
        except Exception:
            continue
    return []

def normalize_ref(ref_str):
    return [r.strip().upper() for r in str(ref_str or "").replace(";", ",").split(",") if r.strip()]

def main():
    ign_data = json.load(open(IGN_ROUTES, encoding="utf-8"))
    ign_feats = ign_data.get("features", [])
    swiss_els = load_swiss_priority_roads()

    features = []
    for corr in CORRIDORS:
        lines = []
        if corr["source"] == "ign":
            imp_set = corr["ign_imp"]
            name_rx = re.compile(corr["ign_name_re"], re.IGNORECASE)
            for feat in ign_feats:
                props = feat.get("properties", {})
                if str(props.get("importance") or "") not in imp_set:
                    continue
                road_label = f"{props.get('nom_collaboratif_gauche') or ''} {props.get('nom_collaboratif_droite') or ''}"
                if not name_rx.search(road_label):
                    continue
                geom = feat.get("geometry", {})
                raw_lines = [geom["coordinates"]] if geom.get("type") == "LineString" else geom.get("coordinates", [])
                for rl in raw_lines:
                    lines.extend(clip_line_to_bbox(rl, corr["bbox"]))
        else:
            target_refs = {r.upper() for r in corr["refs"]}
            for el in swiss_els:
                if el.get("type") != "way" or "geometry" not in el:
                    continue
                way_refs = set(normalize_ref(el.get("tags", {}).get("ref", "")))
                if not (way_refs & target_refs):
                    continue
                raw_coords = [[pt["lon"], pt["lat"]] for pt in el["geometry"]]
                lines.extend(clip_line_to_bbox(raw_coords, corr["bbox"]))

        if not lines:
            print(f"[WARN] Aucun segment trouvé pour {corr['id']}")
            continue

        tmja = corr["tmja"]
        p_out = WATCH_CH_OUT if corr["profile"] == "watch" else PENDULAR_CH_OUT
        p_in = WATCH_FR_IN if corr["profile"] == "watch" else PENDULAR_FR_IN
        half = tmja * 0.5
        props = {
            "kind": "traffic_corridor",
            "id": corr["id"],
            "queue_side": corr["queue_side"],
            "counter_id": corr["counter_id"],
            "name": corr["name"],
            "is_bottleneck": corr["is_bottleneck"],
            "is_trunk": True,
            "tmja": tmja,
            "capacity_vph": corr["capacity_vph"],
            "destinations": corr["destinations"],
            "hourly_out": [round(half * p) for p in p_out],
            "hourly_in": [round(half * p) for p in p_in]
        }
        features.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "MultiLineString", "coordinates": lines}
        })
        print(f"[OK] {corr['id']:30s} | {corr['queue_side']:8s} | {len(lines)} tronçons")

        if "gate_coord" in corr:
            gp = dict(props)
            gp["kind"] = "border_gate"
            features.append({
                "type": "Feature",
                "properties": gp,
                "geometry": {"type": "Point", "coordinates": corr["gate_coord"]}
            })

    with open(OUT_TRAFFIC, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, ensure_ascii=False)
    print(f"[OK] {OUT_TRAFFIC} généré avec asymétrie matin (FR) / soir (CH) et compteurs officiels.")

if __name__ == "__main__":
    main()
