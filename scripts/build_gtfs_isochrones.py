#!/usr/bin/env python3
"""
Construit les tracés complets passant par TOUS les arrêts ordonnés (stop_sequence)
à l'intérieur du périmètre CCLMHD (+ pôles Pontarlier / Vallorbe / Le Day),
uniquement à partir des horaires officiels (GTFS FR + API ouverte CH).
"""
import os, csv, io, json, zipfile, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
GTFS_DIR = os.path.join(DATA_DIR, "gtfs")
os.makedirs(GTFS_DIR, exist_ok=True)

# Périmètre complet des 32 communes de la CCLMHD + Pontarlier / Vallorbe
CCLMHD_MIN_LAT, CCLMHD_MAX_LAT = 46.575, 46.915
CCLMHD_MIN_LON, CCLMHD_MAX_LON = 6.100, 6.440

HEADERS = {"User-Agent": "H9-DigitalTwin-CCLMHD/6.0", "Accept": "application/json, */*"}

def fetch_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

def parse_gtfs_time(t_str):
    if not t_str:
        return None
    p = t_str.strip().split(":")
    return int(p[0]) * 3600 + int(p[1]) * 60 if len(p) >= 2 else None

def fmt_hhmm(sec):
    return f"{(sec // 3600) % 24:02d}:{(sec % 3600) // 60:02d}"

def in_cclmhd_box(lat, lon):
    return CCLMHD_MIN_LAT <= lat <= CCLMHD_MAX_LAT and CCLMHD_MIN_LON <= lon <= CCLMHD_MAX_LON

def extract_all_cclmhd_journeys(routes_out, stops_registry):
    """
    Parcourt tous les flux GTFS officiels en cache et extrait chaque parcours distinct
    (séquence ordonnée d'arrêts) desservant au moins 2 arrêts dans la CCLMHD.
    """
    zips = sorted(f for f in os.listdir(GTFS_DIR) if f.endswith(".zip"))
    seen_patterns = set()

    for zname in zips:
        zpath = os.path.join(GTFS_DIR, zname)
        with zipfile.ZipFile(zpath) as zf:
            names = set(zf.namelist())
            if not {"stops.txt", "routes.txt", "trips.txt", "stop_times.txt"}.issubset(names):
                continue

            # 1. Charger tous les arrêts situés dans le périmètre CCLMHD + pôles immédiats
            stops = {}
            with io.TextIOWrapper(zf.open("stops.txt"), encoding="utf-8-sig", errors="replace") as f:
                for row in csv.DictReader(f):
                    try:
                        lat, lon = float(row["stop_lat"]), float(row["stop_lon"])
                    except (ValueError, KeyError):
                        continue
                    if in_cclmhd_box(lat, lon):
                        stops[row["stop_id"]] = {
                            "name": row.get("stop_name", "Arrêt").strip(),
                            "lat": lat,
                            "lon": lon
                        }
            if not stops:
                continue

            # 2. Charger les lignes (routes)
            routes = {}
            with io.TextIOWrapper(zf.open("routes.txt"), encoding="utf-8-sig", errors="replace") as f:
                for row in csv.DictReader(f):
                    rtype = int(row.get("route_type", "3") or 3)
                    routes[row["route_id"]] = {
                        "short": (row.get("route_short_name") or "").strip(),
                        "long": (row.get("route_long_name") or "").strip(),
                        "rtype": rtype
                    }

            # 3. Charger les courses (trips)
            trips = {}
            with io.TextIOWrapper(zf.open("trips.txt"), encoding="utf-8-sig", errors="replace") as f:
                for row in csv.DictReader(f):
                    if row.get("route_id") in routes:
                        trips[row["trip_id"]] = {
                            "route_id": row["route_id"],
                            "headsign": (row.get("trip_headsign") or "").strip()
                        }

            # 4. Charger les horaires et séquences d'arrêts par course
            trip_stops = {}
            with io.TextIOWrapper(zf.open("stop_times.txt"), encoding="utf-8-sig", errors="replace") as f:
                for row in csv.DictReader(f):
                    tid, sid = row.get("trip_id"), row.get("stop_id")
                    if tid in trips and sid in stops:
                        seq = int(row.get("stop_sequence", 0) or 0)
                        dep = parse_gtfs_time(row.get("departure_time") or row.get("arrival_time"))
                        trip_stops.setdefault(tid, []).append((seq, sid, dep))

            # 5. Regrouper par dessin de desserte distinct (route_id + séquence exacte d'arrêts)
            pattern_stats = {}
            for tid, seq_list in trip_stops.items():
                if len(seq_list) < 2:
                    continue
                seq_list.sort(key=lambda x: x[0])

                # Dédupliquer d'éventuels arrêts consécutifs identiques
                clean_seq = []
                for seq, sid, dep in seq_list:
                    if not clean_seq or clean_seq[-1][1] != sid:
                        clean_seq.append((seq, sid, dep))
                if len(clean_seq) < 2:
                    continue

                rid = trips[tid]["route_id"]
                stop_names_tuple = tuple(stops[s]["name"] for _, s, _ in clean_seq)
                if len(set(stop_names_tuple)) < 2:
                    continue

                # Enregistrer les horaires à chaque arrêt du territoire CCLMHD
                r = routes[rid]
                line_label = f"{r['short']} {r['long']}".strip() or "Ligne"
                for _, sid, dep in clean_seq:
                    st = stops[sid]
                    st_key = f"{round(st['lat'], 4)}_{round(st['lon'], 4)}"
                    rec = stops_registry.setdefault(st_key, {
                        "name": st["name"],
                        "lat": st["lat"],
                        "lon": st["lon"],
                        "times": set(),
                        "lines": set(),
                        "count": 0
                    })
                    rec["count"] += 1
                    rec["lines"].add(line_label)
                    if dep is not None and 5 * 3600 <= dep <= 22 * 3600:
                        rec["times"].add(fmt_hhmm(dep))

                pkey = (rid, stop_names_tuple)
                if pkey not in pattern_stats:
                    pattern_stats[pkey] = {
                        "rid": rid,
                        "seq": clean_seq,
                        "names": stop_names_tuple,
                        "count": 0,
                        "departures": []
                    }
                pattern_stats[pkey]["count"] += 1
                if clean_seq[0][2] is not None:
                    pattern_stats[pkey]["departures"].append(fmt_hhmm(clean_seq[0][2]))

            # 6. Générer une géométrie LineString passant par TOUS les arrêts ordonnés de chaque parcours
            for (rid, names_tuple), info in pattern_stats.items():
                r = routes[rid]
                orig, dest = names_tuple[0], names_tuple[-1]
                global_sig = (r["short"], names_tuple)
                if global_sig in seen_patterns:
                    continue
                seen_patterns.add(global_sig)

                meta = f"{r['short']} {r['long']} {' '.join(names_tuple)}".lower()
                if r["rtype"] in (2, 100, 101, 102, 106, 109):
                    mode = "train"
                elif any(w in meta for w in ["scol", "rpi", "lycée", "lycee", "collège", "college"]) or r["short"].upper().startswith(("S", "SCO", "RPI")):
                    mode = "school"
                else:
                    mode = "bus"

                coords = [[stops[s]["lon"], stops[s]["lat"]] for _, s, _ in info["seq"]]
                dep_list = ", ".join(sorted(set(info["departures"]))[:8])
                stops_chain = " → ".join(names_tuple)
                label = f"{r['short']} {r['long']}".strip()

                routes_out.append({
                    "type": "Feature",
                    "properties": {
                        "kind": "line",
                        "mode": mode,
                        "name": f"{label} : {orig} → {dest}",
                        "operator": f"GTFS officiel ({info['count']} courses/j)",
                        "cadence": f"{len(names_tuple)} arrêts : {stops_chain}" + (f" · Départs : {dep_list}" if dep_list else ""),
                        "velo": "Selon règlement SNCF / Mobigo"
                    },
                    "geometry": {"type": "LineString", "coordinates": coords}
                })

def add_swiss_border_journeys(routes_out, stops_registry):
    """Ajoute les parcours transfrontaliers suisses (Vallorbe, Le Day, Ballaigues, Ste-Croix)."""
    ch_hubs = [
        ("Vallorbe", 46.7125, 6.3785),
        ("Le Day", 46.7032, 6.4045),
        ("Ballaigues", 46.7275, 6.4130),
        ("Ste-Croix", 46.8225, 6.5025)
    ]
    seen = set()
    for st_name, lat, lon in ch_hubs:
        try:
            url = f"https://transport.opendata.ch/v1/stationboard?station={urllib.parse.quote(st_name)}&limit=25"
            sb = fetch_json(url)
            for entry in sb.get("stationboard", []):
                cat = (entry.get("category") or "").upper()
                num = entry.get("number") or cat
                to_name = entry.get("to") or ""
                dep_iso = (entry.get("stop") or {}).get("departure") or ""
                dep_hhmm = dep_iso.split("T")[1][:5] if "T" in dep_iso else ""

                coords = []
                stop_names = []
                for p_stop in entry.get("passList", []):
                    p_st = p_stop.get("station") or {}
                    c = p_st.get("coordinate") or {}
                    plat, plon = c.get("x"), c.get("y")
                    pname = (p_st.get("name") or "").strip()
                    if plat and plon and (in_cclmhd_box(plat, plon) or pname in ("Vallorbe", "Le Day", "Ballaigues")):
                        coords.append([plon, plat])
                        stop_names.append(pname)
                        st_key = f"{round(plat, 4)}_{round(plon, 4)}"
                        rec = stops_registry.setdefault(st_key, {
                            "name": f"{pname} (CH)",
                            "lat": plat,
                            "lon": plon,
                            "times": set(),
                            "lines": set(),
                            "count": 0
                        })
                        rec["count"] += 1
                        rec["lines"].add(f"{cat} {num}".strip())
                        if dep_hhmm:
                            rec["times"].add(dep_hhmm)

                sig = (cat, num, tuple(stop_names))
                if len(coords) >= 2 and sig not in seen:
                    seen.add(sig)
                    mode = "train" if cat in ("R", "RE", "IR", "IC", "TGV", "S") else "bus"
                    routes_out.append({
                        "type": "Feature",
                        "properties": {
                            "kind": "line",
                            "mode": mode,
                            "name": f"{cat} {num} : {stop_names[0]} → {to_name}".strip(),
                            "operator": "CFF / TRAVYS / CarPostal (API CH)",
                            "cadence": f"{len(stop_names)} arrêts : {' → '.join(stop_names)}",
                            "velo": "Emport vélo autorisé (crochet vélo CFF / TRAVYS)"
                        },
                        "geometry": {"type": "LineString", "coordinates": coords}
                    })
        except Exception as e:
            print(f"[WARN] API CH {st_name}: {e}")

def main():
    routes_out = []
    stops_registry = {}

    extract_all_cclmhd_journeys(routes_out, stops_registry)
    add_swiss_border_journeys(routes_out, stops_registry)

    stop_features = []
    for st in stops_registry.values():
        is_rail = any(w in st["name"].lower() for w in ["gare", "frasne", "pontarlier", "vallorbe", "le day"])
        times_str = ", ".join(sorted(st["times"])[:10]) or "Voir fiche horaire"
        lines_str = " · ".join(sorted(st["lines"])[:5])
        stop_features.append({
            "type": "Feature",
            "properties": {
                "kind": "stop",
                "mode": "rail" if is_rail else "bus",
                "name": st["name"],
                "badge": f"{len(st['lines'])} ligne(s)" + (" · 🚲" if is_rail else ""),
                "velo_ok": is_rail,
                "horaires": times_str,
                "correspondance": lines_str
            },
            "geometry": {"type": "Point", "coordinates": [st["lon"], st["lat"]]}
        })

    features = routes_out + stop_features
    out_path = os.path.join(DATA_DIR, "transports_reseau.geojson")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, ensure_ascii=False)

    print(f"[OK] {len(routes_out)} parcours distincts et {len(stop_features)} arrêts CCLMHD/CH générés :")
    for r in routes_out:
        pr = r["properties"]
        print(f"  - [{pr['mode']}] {pr['name']} | {pr['cadence']}")

if __name__ == "__main__":
    main()
