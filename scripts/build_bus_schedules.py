#!/usr/bin/env python3
"""
Construit data/bus_trips.json avec les horaires RÉELS d'un jour ouvré de référence (2026-12-10) :
- Circuits scolaires PEG3-FO (data/peg3_raw_cache.json)
- Trains réels SNCF TER + TGV Lyria (uniquement sur voie ferrée, sans autocars TER)
- Autocars TER SNCF + Bus réguliers Mobigo / CarPostal (sur réseau routier)
- Corridors ferroviaires suisses ciblés via transport.opendata.ch :
  1) Vallorbe ↔ Le Day ↔ Lausanne (RER Vaud)
  2) Le Day / Vallorbe ↔ Le Sentier ↔ Le Brassus (Vallée de Joux)
  3) Pontarlier ↔ Les Verrières ↔ Travers ↔ Neuchâtel [span_4](start_span)(RE Frasne–Neuchâtel)[span_4](end_span)
  4) Ste-Croix ↔ Yverdon-les-Bains (Travys R12/R22)
"""
import os, re, csv, io, json, time, zipfile, urllib.request, urllib.parse

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
GTFS_DIR = os.path.join(DATA_DIR, "gtfs")
PEG_CACHE = os.path.join(DATA_DIR, "peg3_raw_cache.json")
TRANSIT_GJ = os.path.join(DATA_DIR, "transports_reseau.geojson")
OUT_TRIPS = os.path.join(DATA_DIR, "bus_trips.json")

BBOX = (5.75, 46.50, 6.95, 47.05)
REF_DATE = "20261210"
REF_DOW = "thursday"

ROAD_COACH_STOPS = (
    "hopitaux-neufs", "hôpitaux-neufs", "jougne", "metabief", "métabief",
    "saint-antoine", "longevilles", "malbuisson", "granges-sainte-marie",
    "vaux-et-chantegrue", "bonnevaux", "tavins", "dompierre", "bouverans",
    "la riviere", "la rivière", "sainte-colombe", "granges-narboz", "halte routiere", "halte routière"
)

# Coordonnées exactes des gares des 4 corridors suisses ciblés
SWISS_STATIONS = {
    # Axe Vallorbe - Le Day - Lausanne
    "Vallorbe": [6.37095, 46.71211],
    "Le Day": [6.38262, 46.70698],
    "Bretonnières": [6.46781, 46.71186],
    "Croy-Romainmôtier": [6.48072, 46.69765],
    "Arnex": [6.51975, 46.68893],
    "La Sarraz": [6.51420, 46.65910],
    "Cossonay-Penthalaz": [6.52690, 46.60960],
    "Renens VD": [6.57860, 46.53720],
    "Lausanne": [6.62910, 46.51680],
    # Branche Vallée de Joux (Le Day - Le Brassus)
    "Le Pont": [6.32645, 46.66615],
    "Les Charbonnières": [6.31485, 46.66340],
    "Le Lieu": [6.27845, 46.65175],
    "Le Séchey": [6.26920, 46.64310],
    "Les Esserts-de-Rive": [6.24695, 46.62755],
    "Le Solliat-La Golisse": [6.22485, 46.61430],
    "Le Sentier-L'Orient": [6.23190, 46.60835],
    "Chez-le-Maître-Ecoles": [6.22110, 46.59790],
    "Le Brassus": [6.21275, 46.58295],
    # Axe Pontarlier - Les Verrières - Travers - Neuchâtel
    "Pontarlier": [6.35342, 46.90099],
    "Les Verrières": [6.48195, 46.90225],
    "Boveresse": [6.59610, 46.91540],
    "Couvet": [6.63280, 46.92590],
    "Travers": [6.67495, 46.93985],
    "Noiraigue": [6.72445, 46.95540],
    "Champ-du-Moulin": [6.79185, 46.95920],
    "Boudry": [6.83640, 46.95480],
    "Auvernier": [6.87620, 46.97650],
    "Neuchâtel": [6.93575, 46.99675],
    # Axe Ste-Croix - Yverdon-les-Bains
    "Ste-Croix": [6.50155, 46.82115],
    "Six-Fontaines": [6.54410, 46.80120],
    "Baulmes": [6.52185, 46.79155],
    "Vuiteboeuf": [6.55045, 46.80585],
    "Valeyres-sous-Montagny": [6.61290, 46.79420],
    "Yverdon-les-Bains": [6.64105, 46.78125],
}

def in_bbox(lon, lat):
    return BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]

def to_min(t_str):
    m = re.match(r"^(\d{1,2}):(\d{2})", str(t_str or "").strip())
    if not m:
        return None
    val = int(m.group(1)) * 60 + int(m.group(2))
    return val if 0 <= val <= 1560 else None

def active_services_for_date(zf, names, ref_date, ref_dow):
    active = set()
    if "calendar.txt" in names:
        with io.TextIOWrapper(zf.open("calendar.txt"), encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f):
                s_start = (row.get("start_date") or "").strip()
                s_end = (row.get("end_date") or "").strip()
                if s_start and s_end and not (s_start <= ref_date <= s_end):
                    continue
                if row.get(ref_dow) == "1":
                    active.add(row["service_id"])

    if "calendar_dates.txt" in names:
        with io.TextIOWrapper(zf.open("calendar_dates.txt"), encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f):
                if (row.get("date") or "").strip() != ref_date:
                    continue
                exc = (row.get("exception_type") or "").strip()
                sid = row["service_id"]
                if exc == "1":
                    active.add(sid)
                elif exc == "2":
                    active.discard(sid)
    return active

def extract_school_trips(trips):
    if not os.path.exists(PEG_CACHE):
        return 0
    cache = json.load(open(PEG_CACHE, encoding="utf-8"))
    stops_geo = cache.get("stops", {})
    legs = cache.get("legs", [])

    by_line_period = {}
    seen_legs = set()
    for lg in legs:
        key = (lg["line"], lg["t_dep"], lg["t_arr"], lg["stop_dep"], lg["stop_arr"])
        if key in seen_legs:
            continue
        seen_legs.add(key)

        g1, g2 = stops_geo.get(lg["stop_dep"]), stops_geo.get(lg["stop_arr"])
        t1, t2 = to_min(lg["t_dep"]), to_min(lg["t_arr"])
        if not g1 or not g2 or t1 is None or t2 is None or t2 <= t1:
            continue

        period = "matin" if t1 < 11 * 60 + 30 else ("midi" if t1 < 14 * 60 + 30 else "soir")
        bucket = by_line_period.setdefault((lg["line"], period), {
            "line": lg["line"], "period": period, "ecoles": set(), "segments": []
        })
        bucket["ecoles"].add(lg["ecole"])
        bucket["segments"].append({
            "t0": t1, "t1": t2,
            "s0": lg["stop_dep"], "s1": lg["stop_arr"],
            "c0": [g1["lon"], g1["lat"]], "c1": [g2["lon"], g2["lat"]]
        })

    count = 0
    for (ln, period), info in sorted(by_line_period.items()):
        segs = sorted(info["segments"], key=lambda x: x["t0"])
        if not segs:
            continue
        wps = [{"t": segs[0]["t0"], "coord": segs[0]["c0"], "stop": segs[0]["s0"]}]
        for sg in segs:
            if sg["t0"] > wps[-1]["t"]:
                wps.append({"t": sg["t0"], "coord": sg["c0"], "stop": sg["s0"]})
            if sg["t1"] > wps[-1]["t"]:
                wps.append({"t": sg["t1"], "coord": sg["c1"], "stop": sg["s1"]})
        if len(wps) >= 2:
            trips.append({
                "id": f"school-{ln}-{period}",
                "mode": "school",
                "code": ln,
                "name": f"Car scolaire {ln} ({period})",
                "destination": ", ".join(sorted(info["ecoles"])[:2]),
                "start_min": wps[0]["t"],
                "end_min": wps[-1]["t"],
                "waypoints": wps
            })
            count += 1
    return count

def extract_gtfs_trips(trips):
    if not os.path.isdir(GTFS_DIR):
        return 0, 0
    zips = sorted(f for f in os.listdir(GTFS_DIR) if f.endswith(".zip"))
    seen_runs = set()
    train_cnt = 0
    bus_cnt = 0

    for zname in zips:
        zpath = os.path.join(GTFS_DIR, zname)
        try:
            with zipfile.ZipFile(zpath) as zf:
                names = set(zf.namelist())
                if not {"stops.txt", "routes.txt", "trips.txt", "stop_times.txt"}.issubset(names):
                    continue

                stops = {}
                with io.TextIOWrapper(zf.open("stops.txt"), encoding="utf-8-sig", errors="replace") as f:
                    for row in csv.DictReader(f):
                        try:
                            lat = float(row.get("stop_lat") or 0)
                            lon = float(row.get("stop_lon") or 0)
                        except ValueError:
                            continue
                        if in_bbox(lon, lat):
                            stops[row["stop_id"]] = (lon, lat, row.get("stop_name") or "Gare/Arrêt")

                if not stops:
                    continue

                routes = {}
                with io.TextIOWrapper(zf.open("routes.txt"), encoding="utf-8-sig", errors="replace") as f:
                    for row in csv.DictReader(f):
                        try:
                            rt = int(row.get("route_type") or 3)
                        except ValueError:
                            rt = 3
                        is_rail = (rt == 2) or (100 <= rt <= 117)
                        is_bus = (rt == 3) or (700 <= rt <= 716)
                        if not (is_rail or is_bus):
                            continue
                        short = (row.get("route_short_name") or "").strip()
                        longn = (row.get("route_long_name") or "").strip()
                        low = (short + " " + longn).lower()
                        if "autocar" in low or "car ter" in low:
                            is_rail = False
                            is_bus = True
                        is_tgv = is_rail and (rt == 101 or "tgv" in low or "lyria" in low)
                        routes[row["route_id"]] = {
                            "mode": "train" if is_rail else "bus",
                            "is_tgv": is_tgv,
                            "short": short or ("TGV Lyria" if is_tgv else ("TER" if is_rail else "Mobigo")),
                            "long": longn
                        }

                valid_services = active_services_for_date(zf, names, REF_DATE, REF_DOW)
                trip_meta = {}
                with io.TextIOWrapper(zf.open("trips.txt"), encoding="utf-8-sig", errors="replace") as f:
                    for row in csv.DictReader(f):
                        rid = row.get("route_id")
                        if rid not in routes:
                            continue
                        if valid_services and row.get("service_id") not in valid_services:
                            continue
                        trip_meta[row["trip_id"]] = (
                            routes[rid],
                            (row.get("trip_headsign") or "").strip(),
                            (row.get("trip_short_name") or "").strip()
                        )

                trip_stops = {}
                with io.TextIOWrapper(zf.open("stop_times.txt"), encoding="utf-8-sig", errors="replace") as f:
                    for row in csv.DictReader(f):
                        tid = row.get("trip_id")
                        sid = row.get("stop_id")
                        if tid not in trip_meta or sid not in stops:
                            continue
                        t_arr = to_min(row.get("arrival_time") or row.get("departure_time"))
                        t_dep = to_min(row.get("departure_time") or row.get("arrival_time"))
                        if t_arr is None:
                            continue
                        seq = int(row.get("stop_sequence") or 0)
                        trip_stops.setdefault(tid, []).append((seq, t_arr, t_dep or t_arr, stops[sid]))

                for tid, st_list in trip_stops.items():
                    if len(st_list) < 2:
                        continue
                    st_list.sort(key=lambda x: x[0])
                    rinfo, headsign, tshort = trip_meta[tid]
                    mode = rinfo["mode"]

                    stop_names_low = " | ".join(s[3][2].lower() for s in st_list)
                    if mode == "train" and any(rs in stop_names_low for rs in ROAD_COACH_STOPS):
                        mode = "bus"

                    dedup_key = (
                        mode,
                        st_list[0][1], st_list[-1][2],
                        st_list[0][3][2][:15], st_list[-1][3][2][:15]
                    )
                    if dedup_key in seen_runs:
                        continue
                    seen_runs.add(dedup_key)

                    wps = []
                    for seq, t_arr, t_dep, (lon, lat, sname) in st_list:
                        if not wps or t_arr > wps[-1]["t"]:
                            wps.append({"t": t_arr, "coord": [lon, lat], "stop": sname})
                        if t_dep > wps[-1]["t"]:
                            wps.append({"t": t_dep, "coord": [lon, lat], "stop": sname})

                    if len(wps) < 2 or wps[-1]["t"] <= wps[0]["t"]:
                        continue

                    if mode == "train":
                        base_lbl = "TGV Lyria" if rinfo["is_tgv"] else "TER"
                        label_code = f"{base_lbl} {tshort}".strip() if tshort else base_lbl
                    else:
                        label_code = f"Car TER {tshort}".strip() if (rinfo["mode"] == "train" and tshort) else rinfo["short"]

                    dest = headsign or f"{wps[0]['stop']} → {wps[-1]['stop']}"
                    trips.append({
                        "id": f"gtfs-{tid}",
                        "mode": mode,
                        "code": label_code[:22],
                        "name": f"{label_code} · {wps[0]['stop']} → {wps[-1]['stop']}",
                        "destination": dest,
                        "start_min": wps[0]["t"],
                        "end_min": wps[-1]["t"],
                        "waypoints": wps
                    })
                    if mode == "train":
                        train_cnt += 1
                    else:
                        bus_cnt += 1
        except Exception as e:
            print(f"[WARN] Lecture GTFS {zname}: {e}")

    return train_cnt, bus_cnt

def extract_swiss_gateway_trains(trips):
    """Récupère les trains ciblés aux 4 nœuds suisses (Vallorbe, Le Brassus, Travers, Ste-Croix)."""
    hubs = [
        ("Vallorbe", 40),
        ("Le Brassus", 35),
        ("Travers", 30),
        ("Ste-Croix", 35),
    ]
    added = 0
    seen = set()

    for hub_name, lim in hubs:
        try:
            url = f"https://transport.opendata.ch/v1/stationboard?station={urllib.parse.quote(hub_name)}&limit={lim}"
            req = urllib.request.Request(url, headers={"User-Agent": "H9-DigitalTwin-CFF/1.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                sb = json.loads(r.read().decode("utf-8")).get("stationboard", [])

            for item in sb:
                cat = (item.get("category") or "").strip()
                if not cat or "TGV" in cat.upper() or cat.upper() in ("B", "BUS", "NFB"):
                    continue
                num = (item.get("number") or "").strip()
                to_st = (item.get("to") or "").strip()
                pass_list = item.get("passList") or []

                wps = []
                for p in pass_list:
                    st_name = ((p.get("station") or {}).get("name") or "").strip()
                    if st_name not in SWISS_STATIONS:
                        continue
                    t_raw = p.get("departure") or p.get("arrival")
                    if not t_raw or "T" not in t_raw:
                        continue
                    tm = to_min(t_raw.split("T")[1][:5])
                    if tm is None:
                        continue
                    if not wps or tm > wps[-1]["t"]:
                        wps.append({"t": tm, "coord": SWISS_STATIONS[st_name], "stop": st_name})

                if len(wps) >= 2:
                    dedup = (wps[0]["stop"], wps[-1]["stop"], wps[0]["t"], wps[-1]["t"])
                    if dedup in seen:
                        continue
                    seen.add(dedup)
                    code = f"{cat} {num}".strip()
                    trips.append({
                        "id": f"ch-{cat}-{num}-{wps[0]['t']}-{wps[0]['stop'][:6]}",
                        "mode": "train",
                        "code": code[:20],
                        "name": f"{code} · {wps[0]['stop']} → {wps[-1]['stop']}",
                        "destination": to_st or wps[-1]["stop"],
                        "start_min": wps[0]["t"],
                        "end_min": wps[-1]["t"],
                        "waypoints": wps
                    })
                    added += 1
            time.sleep(0.15)
        except Exception as e:
            print(f"[WARN] Swiss gateway {hub_name}: {e}")

    return added

def ensure_swiss_corridors_in_geojson():
    """Ajoute les 3 branches ferroviaires suisses (Le Brassus, Travers-Neuchâtel, Ste-Croix-Yverdon) à transports_reseau.geojson."""
    if not os.path.exists(TRANSIT_GJ):
        return
    gj = json.load(open(TRANSIT_GJ, encoding="utf-8"))
    feats = gj.get("features", [])
    existing_names = {f.get("properties", {}).get("name", "") for f in feats}

    corridors = [
        ("CFF / Travys RER : Vallorbe – Le Day – Le Brassus", "CFF / Travys", [
            SWISS_STATIONS["Vallorbe"], SWISS_STATIONS["Le Day"], SWISS_STATIONS["Le Pont"],
            SWISS_STATIONS["Les Charbonnières"], SWISS_STATIONS["Le Lieu"], SWISS_STATIONS["Le Séchey"],
            SWISS_STATIONS["Les Esserts-de-Rive"], SWISS_STATIONS["Le Solliat-La Golisse"],
            SWISS_STATIONS["Le Sentier-L'Orient"], SWISS_STATIONS["Le Brassus"]
        ]),
        ("RE / CFF : Pontarlier – Les Verrières – Travers – Neuchâtel", "SNCF / CFF / BLS", [
            SWISS_STATIONS["Pontarlier"], SWISS_STATIONS["Les Verrières"], SWISS_STATIONS["Boveresse"],
            SWISS_STATIONS["Couvet"], SWISS_STATIONS["Travers"], SWISS_STATIONS["Noiraigue"],
            SWISS_STATIONS["Champ-du-Moulin"], SWISS_STATIONS["Boudry"], SWISS_STATIONS["Auvernier"],
            SWISS_STATIONS["Neuchâtel"]
        ]),
        ("Travys R12/R22 : Ste-Croix – Yverdon-les-Bains", "Travys", [
            SWISS_STATIONS["Ste-Croix"], SWISS_STATIONS["Six-Fontaines"], SWISS_STATIONS["Baulmes"],
            SWISS_STATIONS["Vuiteboeuf"], SWISS_STATIONS["Valeyres-sous-Montagny"], SWISS_STATIONS["Yverdon-les-Bains"]
        ])
    ]

    added = 0
    for cname, op, coords in corridors:
        if cname not in existing_names:
            feats.append({
                "type": "Feature",
                "properties": {"kind": "line", "mode": "train", "name": cname, "operator": op},
                "geometry": {"type": "LineString", "coordinates": coords}
            })
            added += 1
    if added:
        gj["features"] = feats
        with open(TRANSIT_GJ, "w", encoding="utf-8") as f:
            json.dump(gj, f, ensure_ascii=False)
        print(f"[OK] {added} branches ferroviaires suisses ajoutées à transports_reseau.geojson.")

def main():
    trips = []
    n_sch = extract_school_trips(trips)
    n_trn, n_bus = extract_gtfs_trips(trips)
    n_ch = extract_swiss_gateway_trains(trips)
    ensure_swiss_corridors_in_geojson()

    with open(OUT_TRIPS, "w", encoding="utf-8") as f:
        json.dump({"trips": trips}, f, ensure_ascii=False)
    print(f"[OK] Courses réelles (1 jour ouvré) : {n_sch} cars scolaires | {n_bus} bus & cars TER | {n_trn} trains SNCF/TGV | {n_ch} trains suisses ciblés (Total: {len(trips)})")

if __name__ == "__main__":
    main()
