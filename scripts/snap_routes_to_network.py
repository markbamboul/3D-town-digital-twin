#!/usr/bin/env python3
"""
Recale toutes les lignes de transport (cars scolaires PEG3-FO, bus réguliers Mobigo/CarPostal,
et trains TER/CFF) sur le réseau routier réel (OSRM) et ferroviaire réel (IGN/Swisstopo),
puis régénère data/bus_trips.json avec des waypoints courbes horodatés proportionnellement
à la distance parcourue entre chaque arrêt.
"""
import os, json, math, time, urllib.request, heapq

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
TRANSIT_PATH = os.path.join(DATA_DIR, "transports_reseau.geojson")
TRIPS_PATH = os.path.join(DATA_DIR, "bus_trips.json")
OSRM_CACHE_PATH = os.path.join(DATA_DIR, "osrm_route_cache.json")
RAIL_CACHE_PATH = os.path.join(DATA_DIR, "rail_route_cache.json")

osrm_cache = {}
if os.path.exists(OSRM_CACHE_PATH):
    try:
        osrm_cache = json.load(open(OSRM_CACHE_PATH, encoding="utf-8"))
    except Exception:
        osrm_cache = {}

def dist_m(c1, c2):
    # Distance approximative en mètres aux latitudes ~46.8°N
    dx = (c2[0] - c1[0]) * 76300.0
    dy = (c2[1] - c1[1]) * 111130.0
    return math.hypot(dx, dy)

def get_road_segment(c1, c2):
    """Retourne la polyligne routière réelle entre c1=[lon,lat] et c2=[lon,lat] via OSRM."""
    if dist_m(c1, c2) < 40:
        return [c1, c2]
    key = f"{c1[0]:.5f},{c1[1]:.5f};{c2[0]:.5f},{c2[1]:.5f}"
    if key in osrm_cache:
        return osrm_cache[key]

    url = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{c1[0]:.6f},{c1[1]:.6f};{c2[0]:.6f},{c2[1]:.6f}"
        f"?overview=full&geometries=geojson"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "H9-DigitalTwin-Router/1.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read().decode("utf-8"))
        routes = data.get("routes") or []
        if routes and routes[0].get("geometry", {}).get("coordinates"):
            coords = routes[0]["geometry"]["coordinates"]
            # Ancrer exactement les extrémités sur les arrêts officiels
            coords[0] = c1
            coords[-1] = c2
            osrm_cache[key] = coords
            time.sleep(0.12)
            return coords
    except Exception:
        pass

    return [c1, c2]

def build_rail_graph():
    """Construit un graphe des voies ferrées locales (IGN + Swisstopo) pour caler les trains."""
    nodes = {}
    adj = {}

    def node_id(pt):
        k = (round(pt[0], 5), round(pt[1], 5))
        if k not in nodes:
            nodes[k] = pt
            adj[k] = []
        return k

    for fname in ["ign_voies_ferrees.geojson", "swisstopo_rail.geojson", "rail_historique_montdor.geojson"]:
        fp = os.path.join(DATA_DIR, fname)
        if not os.path.exists(fp):
            continue
        gj = json.load(open(fp, encoding="utf-8"))
        for feat in gj.get("features", []):
            geom = feat.get("geometry") or {}
            lines = [geom["coordinates"]] if geom.get("type") == "LineString" else (
                geom.get("coordinates", []) if geom.get("type") == "MultiLineString" else []
            )
            for ln in lines:
                for i in range(len(ln) - 1):
                    u, v = node_id(ln[i][:2]), node_id(ln[i + 1][:2])
                    if u != v:
                        w = dist_m(ln[i][:2], ln[i + 1][:2])
                        adj[u].append((v, w))
                        adj[v].append((u, w))
    return nodes, adj

rail_seg_cache = json.load(open(RAIL_CACHE_PATH, encoding="utf-8")) if os.path.exists(RAIL_CACHE_PATH) else {}
MONT_DOR_TUNNEL_SEQ = [
    [6.32280, 46.75240],  # Portail Nord (Longevilles-Rochejean)
    [6.34350, 46.73450],  # Milieu Tunnel du Mont-d'Or
    [6.36420, 46.71680],  # Portail Sud (Vallorbe)
    [6.37095, 46.71211],  # Gare de Vallorbe
]

def is_mont_dor_crossing(c1, c2):
    # Un point côté France (lat > 46.735, lon < 6.36) et un point côté Vallorbe (lat <= 46.735, lon >= 6.355)
    fr_to_ch = (c1[1] > 46.735 and c1[0] < 6.365) and (c2[1] <= 46.735 and c2[0] >= 6.350)
    ch_to_fr = (c2[1] > 46.735 and c2[0] < 6.365) and (c1[1] <= 46.735 and c1[0] >= 6.350)
    return fr_to_ch or ch_to_fr

def get_rail_segment(c1, c2, nodes, adj):
    if not nodes:
        return [c1, c2]
    rkey = f"{c1[0]:.4f},{c1[1]:.4f};{c2[0]:.4f},{c2[1]:.4f}"
    if rkey in rail_seg_cache:
        return rail_seg_cache[rkey]

    # Traversée directe du Tunnel du Mont-d'Or sans détour par d'anciennes voies
    if is_mont_dor_crossing(c1, c2):
        going_ch = c1[1] > c2[1]
        portal_fr = MONT_DOR_TUNNEL_SEQ[0]
        if going_ch:
            fr_part = get_rail_segment(c1, portal_fr, nodes, adj) if dist_m(c1, portal_fr) > 150 else [c1]
            path = fr_part + MONT_DOR_TUNNEL_SEQ
            if dist_m(path[-1], c2) > 80:
                path.append(c2)
        else:
            rev_tun = list(reversed(MONT_DOR_TUNNEL_SEQ))
            fr_part = get_rail_segment(portal_fr, c2, nodes, adj) if dist_m(portal_fr, c2) > 150 else [c2]
            path = ([c1] if dist_m(c1, rev_tun[0]) > 80 else []) + rev_tun + fr_part[1:]
        rail_seg_cache[rkey] = path
        return path
    start = min(nodes.keys(), key=lambda k: dist_m(c1, nodes[k]))
    goal = min(nodes.keys(), key=lambda k: dist_m(c2, nodes[k]))
    if dist_m(c1, nodes[start]) > 1500 or dist_m(c2, nodes[goal]) > 1500:
        return [c1, c2]

    pq = [(0.0, start)]
    dist_map = {start: 0.0}
    prev = {}
    while pq:
        d, u = heapq.heappop(pq)
        if u == goal:
            break
        if d > dist_map.get(u, 1e18):
            continue
        for v, w in adj.get(u, []):
            nd = d + w
            if nd < dist_map.get(v, 1e18):
                dist_map[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))

    if goal not in prev and goal != start:
        return [c1, c2]

    path = [c2]
    cur = goal
    while cur in prev:
        path.append(nodes[cur])
        cur = prev[cur]
    path.append(c1)
    path.reverse()
    rail_seg_cache[rkey] = path
    return path

def densify_waypoints_on_network(waypoints, mode, rail_graph):
    """Intercale les sommets routiers/ferroviaires entre chaque paire d'arrêts horodatés."""
    if len(waypoints) < 2:
        return waypoints
    nodes, adj = rail_graph
    dense = [waypoints[0]]
    for i in range(len(waypoints) - 1):
        w0, w1 = waypoints[i], waypoints[i + 1]
        c0, c1 = w0["coord"], w1["coord"]
        t0, t1 = w0["t"], w1["t"]

        seg_coords = get_rail_segment(c0, c1, nodes, adj) if mode == "train" else get_road_segment(c0, c1)
        if len(seg_coords) <= 2 or t1 <= t0:
            dense.append(w1)
            continue

        cum = [0.0]
        for k in range(len(seg_coords) - 1):
            cum.append(cum[-1] + dist_m(seg_coords[k], seg_coords[k + 1]))
        total_d = max(1.0, cum[-1])

        for k in range(1, len(seg_coords) - 1):
            frac = cum[k] / total_d
            dense.append({
                "t": round(t0 + frac * (t1 - t0), 3),
                "coord": seg_coords[k],
                "stop": f"{w0['stop']} → {w1['stop']}"
            })
        dense.append(w1)
    return dense

def main():
    print("[1/3] Chargement du graphe ferroviaire local (IGN / Swisstopo)...")
    rail_graph = build_rail_graph()
    print(f"      {len(rail_graph[0])} nœuds ferroviaires indexés.")

    print("[2/3] Recalage des tracés de data/transports_reseau.geojson sur les routes et voies ferrées...")
    gj = json.load(open(TRANSIT_PATH, encoding="utf-8"))
    snapped_lines = 0
    for feat in gj.get("features", []):
        pr = feat.get("properties", {})
        if pr.get("kind") != "line":
            continue
        mode = pr.get("mode")
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue

        new_coords = [coords[0]]
        for i in range(len(coords) - 1):
            seg = (
                get_rail_segment(coords[i], coords[i + 1], *rail_graph)
                if mode == "train"
                else get_road_segment(coords[i], coords[i + 1])
            )
            new_coords.extend(seg[1:])
        feat["geometry"]["coordinates"] = new_coords
        snapped_lines += 1

    with open(TRANSIT_PATH, "w", encoding="utf-8") as f:
        json.dump(gj, f, ensure_ascii=False)
    print(f"      {snapped_lines} lignes recalées avec succès.")

    print("[3/3] Recalage des courses horodatées dans data/bus_trips.json...")
    if os.path.exists(TRIPS_PATH):
        trips_obj = json.load(open(TRIPS_PATH, encoding="utf-8"))
        for tr in trips_obj.get("trips", []):
            tr["waypoints"] = densify_waypoints_on_network(tr.get("waypoints", []), tr.get("mode"), rail_graph)
        with open(TRIPS_PATH, "w", encoding="utf-8") as f:
            json.dump(trips_obj, f, ensure_ascii=False)
        print(f"      {len(trips_obj.get('trips', []))} courses animées recalées sur le réseau.")

    with open(OSRM_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(osrm_cache, f)
    with open(RAIL_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(rail_seg_cache, f)
    print(f"[OK] Cache OSRM sauvegardé ({len(osrm_cache)} tronçons routiers).")

if __name__ == "__main__":
    main()
