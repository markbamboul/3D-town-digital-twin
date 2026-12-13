#!/usr/bin/env bash
set -euo pipefail

BASE="/data/nextcloud/mark/files/Jumeau-3D-Hopitaux-Neufs"
SCRIPTS="$BASE/scripts"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Début mise à jour Jumeau 3D Les Hôpitaux-Neufs"

# 1. Actualiser les horaires GTFS & réseaux (si script présent)
[ -f "$SCRIPTS/build_transit_layers.py" ] && python3 "$SCRIPTS/build_transit_layers.py"
[ -f "$SCRIPTS/build_bus_schedules.py" ] && python3 "$SCRIPTS/build_bus_schedules.py"
[ -f "$SCRIPTS/snap_routes_to_network.py" ] && python3 "$SCRIPTS/snap_routes_to_network.py"
[ -f "$SCRIPTS/compact_bus_trips.py" ] && python3 "$SCRIPTS/compact_bus_trips.py"

# 2. Actualiser les tronçons de trafic frontalier
[ -f "$SCRIPTS/build_road_traffic.py" ] && python3 "$SCRIPTS/build_road_traffic.py"

# 3. Mettre à jour le cache-buster dans index.html
python3 - << 'PY'
import re, time
p = "/data/nextcloud/mark/files/Jumeau-3D-Hopitaux-Neufs/index.html"
s = open(p, encoding="utf-8").read()
ver = str(int(time.time()))
for fn in ["bus_trips.json", "trafic_frontalier.geojson", "transports_reseau.geojson", "arrets_transports.geojson"]:
    s = re.sub(rf'{re.escape(fn)}(?:\?v=\d+)?', f'{fn}?v={ver}', s)
open(p, "w", encoding="utf-8").write(s)
print(f"[OK] Cache-buster index.html mis à jour (v={ver})")
PY

# 4. Permissions web + synchronisation avec Nextcloud
chown -R 33:33 "$BASE"
chmod -R a+rX "$BASE"
docker exec -u www-data nextcloud-aio-nextcloud php occ files:scan --path="/mark/files/Jumeau-3D-Hopitaux-Neufs" --quiet || true

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Mise à jour terminée avec succès."
