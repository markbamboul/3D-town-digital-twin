#!/usr/bin/env python3
"""
Calcul hors-ligne du masque d'horizon montagneux et du potentiel photovoltaïque
(toitures IGN & terrains) pour Les Hôpitaux-Neufs, le bassin local ou toute la CCLMHD.
Usage:
  python3 compute_solar_potential.py --scope bassin   # ~8x8 km (H9, Jougne, Métabief)
  python3 compute_solar_potential.py --scope cclmhd   # Ensemble de la CCLMHD (~22x28 km)
  python3 compute_solar_potential.py --scope village  # Bourg 2x2 km uniquement
"""
import os, sys, json, math, zlib, struct, argparse, urllib.request
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

SCOPES = {
    "village": {
        "label": "Les Hôpitaux-Neufs (2x2 km)",
        "v_bounds": (46.7650, 46.7850, 6.3580, 6.3880),
        "margin": 0.045, "zoom": 13, "cell_stride": 2, "min_roof_m2": 25
    },
    "bassin": {
        "label": "Bassin Hôpitaux-Neufs · Jougne · Métabief (~8x8 km)",
        "v_bounds": (46.7420, 46.8120, 6.3250, 6.4280),
        "margin": 0.050, "zoom": 13, "cell_stride": 3, "min_roof_m2": 30
    },
    "cclmhd": {
        "label": "CCLMHD — Lacs et Montagnes du Haut-Doubs",
        "v_bounds": (46.5850, 46.8400, 6.1300, 6.4550),
        "margin": 0.055, "zoom": 12, "cell_stride": 3, "min_roof_m2": 45
    }
}

LAT0 = 46.7750

def deg2tile(lat, lon, z):
    lat_r = math.radians(lat)
    n = 2.0 ** z
    return int((lon + 180.0) / 360.0 * n), int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)

def tile2deg(x, y, z):
    n = 2.0 ** z
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n)))), x / n * 360.0 - 180.0

def decode_png_rgb(raw_bytes):
    try:
        from PIL import Image
        import io
        return np.array(Image.open(io.BytesIO(raw_bytes)).convert("RGB"), dtype=np.float32)
    except ImportError:
        pass
    pos = 8
    idat = bytearray()
    w = h = color_type = 0
    while pos < len(raw_bytes):
        length, ctype = struct.unpack(">I4s", raw_bytes[pos:pos+8])
        chunk = raw_bytes[pos+8:pos+8+length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, _, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    bpp = 3 if color_type == 2 else 4
    stride = w * bpp
    out = np.zeros((h, w, 3), dtype=np.float32)
    prev = np.zeros(stride, dtype=np.uint8)
    idx = 0
    for y in range(h):
        ftype = raw[idx]; idx += 1
        row = np.frombuffer(raw[idx:idx+stride], dtype=np.uint8).copy(); idx += stride
        if ftype == 1:
            for i in range(bpp, stride): row[i] = (int(row[i]) + int(row[i - bpp])) & 0xFF
        elif ftype == 2:
            row = ((row.astype(np.int16) + prev.astype(np.int16)) & 0xFF).astype(np.uint8)
        elif ftype == 3:
            for i in range(stride):
                a = int(row[i - bpp]) if i >= bpp else 0
                row[i] = (int(row[i]) + ((a + int(prev[i])) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = int(row[i - bpp]) if i >= bpp else 0
                b = int(prev[i])
                c = int(prev[i - bpp]) if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (int(row[i]) + pr) & 0xFF
        prev = row
        out[y] = row.reshape(w, bpp)[:, :3]
    return out

def write_rgba_png(path, rgba):
    h, w, _ = rgba.shape
    raw_rows = bytearray()
    for y in range(h):
        raw_rows.append(0)
        raw_rows.extend(rgba[y].tobytes())
    comp = zlib.compress(bytes(raw_rows), level=6)
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", comp) + chunk(b"IEND", b""))

def fetch_dem(h_bounds, zoom):
    h_lat_min, h_lat_max, h_lon_min, h_lon_max = h_bounds
    x0, y1 = deg2tile(h_lat_min, h_lon_min, zoom)
    x1, y0 = deg2tile(h_lat_max, h_lon_max, zoom)
    nx, ny = (x1 - x0 + 1), (y1 - y0 + 1)
    dem = np.zeros((ny * 256, nx * 256), dtype=np.float32)
    print(f"Téléchargement MNT Terrarium ({nx}x{ny} tuiles au zoom {zoom})...")
    for ix, tx in enumerate(range(x0, x1 + 1)):
        for iy, ty in enumerate(range(y0, y1 + 1)):
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{tx}/{ty}.png"
            req = urllib.request.Request(url, headers={"User-Agent": "H9-DigitalTwin/1.0"})
            raw = urllib.request.urlopen(req, timeout=25).read()
            rgb = decode_png_rgb(raw)
            dem[iy*256:(iy+1)*256, ix*256:(ix+1)*256] = (rgb[:, :, 0] * 256.0 + rgb[:, :, 1] + rgb[:, :, 2] / 256.0) - 32768.0
    lat_top, lon_left = tile2deg(x0, y0, zoom)
    lat_bot, lon_right = tile2deg(x1 + 1, y1 + 1, zoom)
    return dem, (lat_bot, lat_top, lon_left, lon_right)

def sun_pos(doy, hour, lat_ref):
    lat_r = math.radians(lat_ref)
    decl = math.radians(23.44) * math.sin(2 * math.pi / 365.0 * (doy - 81))
    ha = math.radians((hour - 12.0) * 15.0)
    sin_alt = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(ha)
    alt = math.asin(max(-1.0, min(1.0, sin_alt)))
    cos_az = (math.sin(decl) - math.sin(alt) * math.sin(lat_r)) / (math.cos(alt) * math.cos(lat_r) + 1e-6)
    az = math.degrees(math.acos(max(-1.0, min(1.0, cos_az))))
    if ha > 0:
        az = 360.0 - az
    return math.degrees(alt), az

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", choices=SCOPES.keys(), default="bassin")
    args = parser.parse_args()
    cfg = SCOPES[args.scope]
    v_lat_min, v_lat_max, v_lon_min, v_lon_max = cfg["v_bounds"]
    m = cfg["margin"]
    zoom = cfg["zoom"]
    lat_center = 0.5 * (v_lat_min + v_lat_max)

    print(f"=== Périmètre sélectionné : {cfg['label']} ===")
    dem, (lat_bot, lat_top, lon_left, lon_right) = fetch_dem(
        (v_lat_min - m, v_lat_max + m, v_lon_min - m * 1.4, v_lon_max + m * 1.4), zoom
    )
    H, W = dem.shape
    dy_m = (lat_top - lat_bot) * 111320.0 / H
    dx_m = (lon_right - lon_left) * 111320.0 * math.cos(math.radians(lat_center)) / W

    r0 = max(0, int((lat_top - v_lat_max) / (lat_top - lat_bot) * H))
    r1 = min(H, int((lat_top - v_lat_min) / (lat_top - lat_bot) * H))
    c0 = max(0, int((v_lon_min - lon_left) / (lon_right - lon_left) * W))
    c1 = min(W, int((v_lon_max - lon_left) / (lon_right - lon_left) * W))
    vh, vw = r1 - r0, c1 - c0
    rr, cc = np.mgrid[r0:r1, c0:c1]
    z0 = dem[r0:r1, c0:c1]

    print(f"Calcul du masque d'horizon ({vw}x{vh} cellules)...")
    az_bins = np.arange(0, 360, 10)
    horizon_deg = np.zeros((len(az_bins), vh, vw), dtype=np.float32)
    max_steps = int(4500.0 / max(dx_m, dy_m))
    steps = np.arange(1, max_steps + 1, dtype=np.float32)
    for idx, az in enumerate(az_bins):
        rad = math.radians(az)
        dr, dc = -math.cos(rad), math.sin(rad)
        dist = np.sqrt((steps * dr * dy_m) ** 2 + (steps * dc * dx_m) ** 2)
        max_ang = np.zeros((vh, vw), dtype=np.float32)
        for s_i, st in enumerate(steps):
            sr = np.clip(np.round(rr + st * dr).astype(np.int32), 0, H - 1)
            sc = np.clip(np.round(cc + st * dc).astype(np.int32), 0, W - 1)
            ang = np.degrees(np.arctan2(dem[sr, sc] - z0, dist[s_i]))
            max_ang = np.maximum(max_ang, ang)
        horizon_deg[idx] = max_ang

    scenarios = [
        ("hiver_matin", 355, 9.5), ("hiver_midi", 355, 12.5), ("hiver_soir", 355, 15.5),
        ("equinoxe_matin", 80, 9.5), ("equinoxe_midi", 80, 12.5), ("equinoxe_soir", 80, 16.5),
        ("ete_matin", 172, 9.0), ("ete_midi", 172, 12.5), ("ete_soir", 172, 17.5),
    ]
    shadow_meta = {"scope": args.scope, "label": cfg["label"], "bounds": [[v_lon_min, v_lat_min], [v_lon_max, v_lat_max]], "scenarios": {}}
    for key, doy, hr in scenarios:
        alt, az = sun_pos(doy, hr, lat_center)
        b_idx = int(round(az / 10.0)) % 36
        shaded = (alt <= 0) | (horizon_deg[b_idx] > alt)
        rgba = np.zeros((vh, vw, 4), dtype=np.uint8)
        rgba[shaded] = [15, 23, 42, 115]
        fname = f"shadow_{key}.png"
        write_rgba_png(os.path.join(DATA_DIR, fname), rgba)
        shadow_meta["scenarios"][key] = {"file": f"./data/{fname}", "doy": doy, "hour": hr, "alt": round(alt, 1), "az": round(az, 1)}
    with open(os.path.join(DATA_DIR, "ombres_relief.json"), "w") as f:
        json.dump(shadow_meta, f, indent=2)

    print("Intégration annuelle de l'irradiation solaire...")
    annual_horiz = np.zeros((vh, vw), dtype=np.float32)
    for doy in range(1, 366, 6):
        for hr in np.arange(5.5, 20.5, 0.5):
            alt, az = sun_pos(doy, hr, lat_center)
            if alt <= 2.0:
                continue
            b_idx = int(round(az / 10.0)) % 36
            direct_ok = horizon_deg[b_idx] <= alt
            sin_a = math.sin(math.radians(alt))
            annual_horiz += (0.76 * sin_a * direct_ok.astype(np.float32) + 0.24 * sin_a) * 0.5 * 6.0 * 1.18

    gy, gx = np.gradient(z0, dy_m, dx_m)
    slope_deg = np.degrees(np.arctan(np.sqrt(gx**2 + gy**2)))
    aspect_deg = (np.degrees(np.arctan2(-gx, gy)) + 360.0) % 360.0
    south_align = -np.cos(np.radians(aspect_deg))
    tilt_factor = 1.0 + 0.14 * south_align * np.sin(np.radians(np.minimum(slope_deg, 30.0))) * 2.0
    ground_kwh = annual_horiz * tilt_factor

    def latlon_at(r, c):
        return round(lon_left + (c / W) * (lon_right - lon_left), 6), round(lat_top - (r / H) * (lat_top - lat_bot), 6)

    cs = cfg["cell_stride"]
    promising_ground = (slope_deg < 20.0) & (ground_kwh >= 1090.0) & (((aspect_deg >= 115) & (aspect_deg <= 245)) | (slope_deg < 3.0))
    ground_features = []
    for r in range(0, vh - cs, cs):
        for c in range(0, vw - cs, cs):
            if not promising_ground[r, c]:
                continue
            lon_a, lat_a = latlon_at(r0 + r, c0 + c)
            lon_b, lat_b = latlon_at(r0 + r + cs, c0 + c + cs)
            kwh = float(ground_kwh[r, c])
            cls = "A+" if kwh >= 1165 else "A"
            ground_features.append({
                "type": "Feature",
                "properties": {
                    "type_zone": "Coteau Sud prioritaire" if cls == "A+" else "Terrain / Ombrière favorable",
                    "kwh_kwc_an": round(kwh),
                    "pente_deg": round(float(slope_deg[r, c]), 1),
                    "exposition_deg": round(float(aspect_deg[r, c])),
                    "classe": cls
                },
                "geometry": {"type": "Polygon", "coordinates": [[[lon_a, lat_a], [lon_b, lat_a], [lon_b, lat_b], [lon_a, lat_b], [lon_a, lat_a]]]}
            })
    with open(os.path.join(DATA_DIR, "potentiel_solaire_terrains.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": ground_features}, f)

    ign_bat_path = os.path.join(DATA_DIR, "ign_batiments.geojson")
    roof_features = []
    if os.path.exists(ign_bat_path):
        bdata = json.load(open(ign_bat_path))
        for feat in bdata.get("features", []):
            geom = feat.get("geometry", {})
            coords = geom.get("coordinates", [])
            if not coords:
                continue
            ring = coords[0][0] if geom.get("type") == "MultiPolygon" else coords[0]
            lons = [pt[0] for pt in ring]
            lats = [pt[1] for pt in ring]
            clon, clat = sum(lons)/len(lons), sum(lats)/len(lats)
            if not (v_lon_min <= clon <= v_lon_max and v_lat_min <= clat <= v_lat_max):
                continue
            ri = min(vh - 1, max(0, int((lat_top - clat) / (lat_top - lat_bot) * H) - r0))
            ci = min(vw - 1, max(0, int((clon - lon_left) / (lon_right - lon_left) * W) - c0))
            base_kwh = float(annual_horiz[ri, ci])

            best_len = 0.0
            ridge_az = 0.0
            for i in range(len(ring) - 1):
                dx = (ring[i+1][0] - ring[i][0]) * math.cos(math.radians(clat))
                dy = (ring[i+1][1] - ring[i][1])
                seg = math.hypot(dx, dy)
                if seg > best_len:
                    best_len = seg
                    ridge_az = (math.degrees(math.atan2(dx, dy)) + 180.0) % 180.0
            kwh = base_kwh * (0.91 + 0.16 * math.sin(math.radians(ridge_az)))

            area_m2 = abs((max(lons) - min(lons)) * 111320 * math.cos(math.radians(clat)) * (max(lats) - min(lats)) * 111320) * 0.65
            if area_m2 < cfg["min_roof_m2"]:
                continue
            kwc = round(area_m2 * 0.45 * 0.20, 1)
            cls = "Très favorable" if kwh >= 1175 else ("Favorable" if kwh >= 1070 else "Modéré")
            props = dict(feat.get("properties", {}))
            props.update({
                "kwh_kwc_an": round(kwh),
                "surface_utile_m2": round(area_m2 * 0.45),
                "puissance_kwc": kwc,
                "production_mwh_an": round(kwc * kwh / 1000.0, 1),
                "classe_solaire": cls
            })
            roof_features.append({"type": "Feature", "properties": props, "geometry": geom})

    with open(os.path.join(DATA_DIR, "potentiel_solaire_toitures.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": roof_features}, f)

    print(f"Terminé [{args.scope}] : {len(roof_features)} toitures scorées, {len(ground_features)} mailles terrain favorables.")

if __name__ == "__main__":
    main()
