#!/usr/bin/env python3
"""
Compacte data/bus_trips.json (de ~50 Mo à ~400 Ko) en :
1. Simplifiant les courbes OSRM à 15 m (Douglas-Peucker) sans perte visuelle sur la carte
2. Stockant chaque point sous forme compacte [t, lon, lat] ou [t, lon, lat, stop_name]
   uniquement aux vrais arrêts, évitant la répétition de millions de chaînes JSON.
"""
import os, json, math

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRIPS_PATH = os.path.join(BASE_DIR, "data", "bus_trips.json")

def perp_dist_m(p, a, b):
    # Distance perpendiculaire approximative en mètres
    ax, ay = a[1] * 76300.0, a[2] * 111130.0
    bx, by = b[1] * 76300.0, b[2] * 111130.0
    px, py = p[1] * 76300.0, p[2] * 111130.0
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))

def simplify_run(pts, tol_m=15.0):
    if len(pts) <= 2:
        return pts
    max_d = 0.0
    idx = 0
    for i in range(1, len(pts) - 1):
        d = perp_dist_m(pts[i], pts[0], pts[-1])
        if d > max_d:
            max_d = d
            idx = i
    if max_d > tol_m:
        left = simplify_run(pts[:idx + 1], tol_m)
        right = simplify_run(pts[idx:], tol_m)
        return left[:-1] + right
    return [pts[0], pts[-1]]

def main():
    raw = json.load(open(TRIPS_PATH, encoding="utf-8"))
    compact_trips = []

    for tr in raw.get("trips", []):
        wps = tr.get("waypoints", [])
        if len(wps) < 2:
            continue

        # Séparer les vrais arrêts (sans "→" et != "En ligne") des points intermédiaires OSRM
        compact_wps = []
        run = []
        last_stop = ""

        for i, w in enumerate(wps):
            st = w.get("stop", "")
            is_real_stop = (i == 0) or (i == len(wps) - 1) or ("→" not in st and st != "En ligne")
            pt = [round(w["t"], 2), round(w["coord"][0], 5), round(w["coord"][1], 5)]
            if is_real_stop:
                if run:
                    run.append(pt)
                    simp = simplify_run(run, 15.0)
                    # Ajouter les points intermédiaires simplifiés (sans le premier ni le dernier)
                    for mid in simp[1:-1]:
                        compact_wps.append(mid)
                    run = []
                compact_wps.append([pt[0], pt[1], pt[2], st])
                last_stop = st
                run = [pt]
            else:
                run.append(pt)

        compact_trips.append({
            "id": tr["id"],
            "mode": tr["mode"],
            "code": tr["code"],
            "name": tr["name"],
            "destination": tr["destination"],
            "start_min": round(tr["start_min"], 2),
            "end_min": round(tr["end_min"], 2),
            "w": compact_wps
        })

    with open(TRIPS_PATH, "w", encoding="utf-8") as f:
        json.dump({"trips": compact_trips}, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = os.path.getsize(TRIPS_PATH) / 1024
    print(f"[OK] bus_trips.json compacté : {len(compact_trips)} courses -> {size_kb:.1f} Ko")

if __name__ == "__main__":
    main()
