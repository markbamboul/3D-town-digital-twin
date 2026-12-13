#!/usr/bin/env python3
"""
Extracteur officiel des circuits scolaires Région BFC (PEG3-FO) pour les 32 communes CCLMHD.
Extrait directement depuis la réponse HTML/JS :
- Les numéros de lignes exacts (ex: Ligne : 25-462517MCL)
- Les noms d'arrêts et horaires (Montée / Descente)
- Les coordonnées GPS officielles EPSG:4326 intégrées dans monteesFeaturesByTrajetDict
  et descentesFeaturesByTrajetDict (aucun géocodage approximatif requis).
Reconstruit les tracés complets par ligne scolaire dans data/transports_reseau.geojson.
"""
import os, re, json, time, html, urllib.request, urllib.parse, http.cookiejar

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
CACHE_PATH = os.path.join(DATA_DIR, "peg3_raw_cache.json")
GEOJSON_PATH = os.path.join(DATA_DIR, "transports_reseau.geojson")

PEG_BASE = "https://transports.bourgognefranchecomte.fr"
HORAIRE_URL = f"{PEG_BASE}/PEG3-FO/Usager/PortailUsager/Horaire/"

# Les 32 communes de la CCLMHD (Nom, Code INSEE, Code Postal)
CCLMHD_COMMUNES = [
    ("Brey-et-Maison-du-Bois", "25096", "25240"),
    ("Chapelle-des-Bois", "25121", "25240"),
    ("Châtelblanc", "25131", "25240"),
    ("Chaux-Neuve", "25142", "25240"),
    ("Le Crouzet", "25179", "25240"),
    ("Fourcatier-et-Maison-Neuve", "25252", "25370"),
    ("Les Fourgs", "25254", "25300"),
    ("Gellin", "25263", "25240"),
    ("Les Grangettes", "25295", "25160"),
    ("Les Hôpitaux-Neufs", "25307", "25370"),
    ("Les Hôpitaux-Vieux", "25308", "25370"),
    ("Jougne", "25318", "25370"),
    ("Labergement-Sainte-Marie", "25320", "25160"),
    ("Longevilles-Mont-d'Or", "25348", "25370"),
    ("Malbuisson", "25361", "25160"),
    ("Malpas", "25362", "25160"),
    ("Métabief", "25380", "25370"),
    ("Montperreux", "25405", "25160"),
    ("Mouthe", "25413", "25240"),
    ("Oye-et-Pallet", "25442", "25160"),
    ("Petite-Chaux", "25451", "25240"),
    ("La Planée", "25459", "25160"),
    ("Les Pontets", "25464", "25240"),
    ("Reculfoz", "25483", "25240"),
    ("Remoray-Boujeons", "25486", "25160"),
    ("Rochejean", "25494", "25370"),
    ("Rondefontaine", "25501", "25240"),
    ("Saint-Antoine", "25514", "25370"),
    ("Saint-Point-Lac", "25525", "25160"),
    ("Sarrageois", "25534", "25240"),
    ("Touillon-et-Loutelet", "25565", "25370"),
    ("Les Villedieu", "25619", "25240"),
]

DEST_SCHOOL_COMMUNES = [
    ("Pontarlier", "25300"),
    ("Mouthe", "25240"),
    ("Labergement-Sainte-Marie", "25160"),
    ("Les Hôpitaux-Neufs", "25370"),
    ("Métabief", "25370"),
    ("Jougne", "25370"),
    ("Malbuisson", "25160"),
    ("Frasne", "25560"),
    ("Levier", "25270"),
]

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
opener.addheaders = [
    ("User-Agent", "Mozilla/5.0 (X11; Linux aarch64) H9-DigitalTwin/3.0"),
    ("Accept", "application/json, text/html, */*;q=0.8"),
    ("Referer", HORAIRE_URL),
]

def http_get(url, params=None, is_ajax=False, timeout=25):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url)
    if is_ajax:
        req.add_header("X-Requested-With", "XMLHttpRequest")
    with opener.open(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")

def http_post(url, data_pairs, timeout=35):
    encoded = urllib.parse.urlencode(data_pairs).encode("utf-8")
    req = urllib.request.Request(url, data=encoded)
    req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    with opener.open(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")

def parse_time_min(hhmm):
    m = re.match(r"^(\d{1,2}):(\d{2})$", hhmm.strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else 9999

def discover_target_schools(id_periode):
    schools = {}
    search_prefixes = ["eco", "col", "lyc", "gro", "pri", "mat", "sai", "jul", "xav", "tou", "mar", "jea"]
    for cname, cp in DEST_SCHOOL_COMMUNES:
        try:
            raw_c = http_get(
                f"{PEG_BASE}/PEG3-FO/Referentiel/Commune/GetDataForAutoCompleteCommune/",
                {"searchTerm": cname[:6], "pageSize": 50, "pageNum": 1},
                is_ajax=True
            )
            data_c = json.loads(raw_c)
            id_comm_etab = None
            for item in data_c.get("Results", []):
                txt = (item.get("Text") or "").lower()
                if cname.lower() in txt and (cp in txt or "(25)" in txt or "25" in txt):
                    id_comm_etab = item.get("Value")
                    break
            if not id_comm_etab:
                continue

            for pref in search_prefixes:
                raw_e = http_get(
                    f"{PEG_BASE}/PEG3-FO/EtablissementScolaire/Ecole/GetDataForAutoCompleteEcole/",
                    {
                        "searchTerm": pref,
                        "pageSize": 50,
                        "pageNum": 1,
                        "idCommune": id_comm_etab,
                        "idPeriodeStandard": id_periode
                    },
                    is_ajax=True
                )
                data_e = json.loads(raw_e)
                for ec in data_e.get("Results", []):
                    val = str(ec.get("Value") or "")
                    if val and val not in schools:
                        schools[val] = {
                            "id_ecole": val,
                            "nom_ecole": html.unescape(ec.get("Text") or "Établissement"),
                            "id_commune_etab": str(id_comm_etab),
                            "commune_etab": cname
                        }
        except Exception as e:
            print(f"  [WARN] Découverte établissements {cname}: {e}")
    return list(schools.values())

def parse_peg3_response(resp_html, commune_name, school_name):
    """
    Extrait :
    1. Le dictionnaire GPS exact des arrêts (monteesFeaturesByTrajetDict / descentesFeaturesByTrajetDict)
    2. Chaque tronçon 'Montée / Descente / HH:MM / HH:MM / Arrêt Montée / Ligne : XXX / Arrêt Descente'
    """
    stop_coords = {}
    for m_dict in re.finditer(
        r"(?:montees|descentes)FeaturesByTrajetDict\['[^']+'\]\s*=\s*(\{.*?\});",
        resp_html,
        re.S
    ):
        raw_js = m_dict.group(1).replace("'EPSG:4326'", '"EPSG:4326"')
        try:
            fc = json.loads(raw_js)
            for feat in fc.get("features", []):
                coords = (feat.get("geometry") or {}).get("coordinates")
                props = feat.get("properties") or {}
                tip = html.unescape(str(props.get("tooltip") or "")).strip()
                sid = props.get("id")
                if tip and coords and len(coords) >= 2:
                    stop_coords[tip] = {
                        "id": sid,
                        "name": tip,
                        "lon": float(coords[0]),
                        "lat": float(coords[1])
                    }
        except Exception:
            continue

    # Extraire les lignes de texte propres depuis 'Liste des trajets'
    idx = resp_html.find("Liste des trajets")
    if idx == -1:
        return [], stop_coords

    text_lines = []
    for raw_ln in resp_html[idx:].splitlines():
        clean = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw_ln))).strip()
        if clean:
            text_lines.append(clean)

    legs = []
    i = 0
    while i < len(text_lines) - 6:
        if text_lines[i] == "Montée" and text_lines[i + 1] == "Descente":
            t_dep = text_lines[i + 2]
            t_arr = text_lines[i + 3]
            stop_dep = text_lines[i + 4]
            line_tag = text_lines[i + 5]
            stop_arr = text_lines[i + 6]
            m_ln = re.match(r"^Ligne\s*:\s*(.+)$", line_tag)
            if m_ln and re.match(r"^\d{2}:\d{2}$", t_dep) and re.match(r"^\d{2}:\d{2}$", t_arr):
                legs.append({
                    "commune": commune_name,
                    "ecole": school_name,
                    "line": m_ln.group(1).strip(),
                    "t_dep": t_dep,
                    "t_arr": t_arr,
                    "stop_dep": stop_dep,
                    "stop_arr": stop_arr
                })
                i += 7
                continue
        i += 1

    return legs, stop_coords

def extract_peg3():
    print("[1/4] Initialisation de la session PEG3-FO...")
    page_html = http_get(HORAIRE_URL)
    tok = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', page_html).group(1)
    sec_adr = re.search(r'name="AdressePersonnelle\.IdAdresseSecure\.SecureValue"[^>]*value="([^"]*)"', page_html).group(1)
    m_per = re.search(r'name="IdPeriodeStandard"[^>]*value="([^"]*)"', page_html)
    id_periode = m_per.group(1) if m_per else "1000340"
    m_dt = re.search(r'name="AdressePersonnelle\.Adresse\.DateDebut"[^>]*value="([^"]*)"', page_html)
    date_debut = m_dt.group(1) if m_dt else "01/09/2026 00:00:00"

    schools = discover_target_schools(id_periode)
    print(f"[INFO] {len(schools)} établissements scolaires découverts sur le secteur CCLMHD / Pontarlier / Frasne.")

    all_legs = []
    global_stop_coords = {}

    for cname, insee, cp in CCLMHD_COMMUNES:
        try:
            cp_raw = http_get(
                f"{PEG_BASE}/PEG3-FO/Referentiel/CommuneRO/GetIdCodePostalFromCodeInseeAndCP/",
                {"codeInsee": insee, "codePostal": cp, "codeInseeAncienneCommune": ""},
                is_ajax=True
            )
            cp_json = json.loads(cp_raw)
            id_cp = cp_json.get("IdCodePostal")
            lib_comm = cp_json.get("LibelleCommune") or f"{cp} {cname.upper()}"
            if not id_cp:
                continue

            commune_legs = 0
            for sc in schools:
                payload = [
                    ("__RequestVerificationToken", tok),
                    ("IgnorerSensItineraire", "False"),
                    ("AdressePersonnelle.IdAdresseSecure.SecureValue", sec_adr),
                    ("AdressePersonnelle.Adresse.IndicCentreCommune", "True"),
                    ("AdressePersonnelle.Adresse.BANCityCode", insee),
                    ("AdressePersonnelle.Adresse.CpSaisi", cp),
                    ("AdressePersonnelle.Adresse.CommuneSaisie", lib_comm),
                    ("AdressePersonnelle.IdCodePostal", str(id_cp)),
                    ("AdressePersonnelle.Adresse.Ligne4", "Mairie"),
                    ("AdressePersonnelle.Adresse.DateDebut", date_debut),
                    ("IdCommuneEtab", sc["id_commune_etab"]),
                    ("IdEcole", sc["id_ecole"]),
                    ("RayonRecherche", "2500"),
                    ("JourRecherche", "Tous"),
                    ("TypePeriode", "ANSCO"),
                    ("IdPeriodeStandard", id_periode),
                    ("SensItineraire", "A"),
                    ("SensItineraire", "R"),
                ]
                resp_html = http_post(HORAIRE_URL, payload)
                legs, sc_coords = parse_peg3_response(resp_html, cname, sc["nom_ecole"])
                all_legs.extend(legs)
                global_stop_coords.update(sc_coords)
                commune_legs += len(legs)
                time.sleep(0.06)

            print(f"  - {cname} ({insee}) -> {commune_legs} tronçons trouvés ({len(global_stop_coords)} arrêts géolocalisés)")
        except Exception as e:
            print(f"  [WARN] {cname}: {e}")

    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump({"legs": all_legs, "stops": global_stop_coords}, f, ensure_ascii=False, indent=2)
    print(f"[2/4] {len(all_legs)} tronçons scolaires et {len(global_stop_coords)} arrêts GPS sauvegardés dans {CACHE_PATH}")
    return all_legs, global_stop_coords

def rebuild_school_tracks(all_legs, stop_coords):
    """
    Reconstruit le tracé complet de chaque ligne scolaire (ex: 25-462517MCL)
    en reliant tous ses arrêts par ordre chronologique du trajet aller (matin).
    """
    lines_map = {}
    for leg in all_legs:
        ln = leg["line"]
        entry = lines_map.setdefault(ln, {"stops": {}, "ecoles": set()})
        entry["ecoles"].add(leg["ecole"])

        for stop_name, t_str in [(leg["stop_dep"], leg["t_dep"]), (leg["stop_arr"], leg["t_arr"])]:
            geo = stop_coords.get(stop_name)
            if not geo:
                continue
            t_min = parse_time_min(t_str)
            # Privilégier les heures du matin (< 11h30) pour ordonner les arrêts de l'origine vers l'établissement
            sort_key = t_min if t_min < 11 * 60 + 30 else (10000 - t_min)
            st_rec = entry["stops"].setdefault(stop_name, {
                "name": stop_name,
                "lat": geo["lat"],
                "lon": geo["lon"],
                "times": set(),
                "sort_key": sort_key
            })
            st_rec["times"].add(t_str)
            if t_min < 11 * 60 + 30:
                st_rec["sort_key"] = min(st_rec["sort_key"], t_min)

    school_features = []
    stops_registry = {}

    for ln, info in sorted(lines_map.items()):
        ordered_stops = sorted(info["stops"].values(), key=lambda x: x["sort_key"])
        if len(ordered_stops) < 2:
            continue
        coords = [[s["lon"], s["lat"]] for s in ordered_stops]
        ecoles_str = ", ".join(sorted(info["ecoles"])[:3])
        stops_chain = " → ".join(s["name"] for s in ordered_stops)
        school_features.append({
            "type": "Feature",
            "properties": {
                "kind": "line",
                "mode": "school",
                "name": f"Ligne scolaire {ln} ({ordered_stops[0]['name']} → {ordered_stops[-1]['name']})",
                "operator": "Région BFC / Mobigo Scolaire (PEG3-FO)",
                "cadence": f"Dessertes : {ecoles_str} · {len(ordered_stops)} arrêts : {stops_chain}",
                "velo": "Transport scolaire régional (soute selon car)"
            },
            "geometry": {"type": "LineString", "coordinates": coords}
        })

        for s in ordered_stops:
            sr = stops_registry.setdefault(s["name"], {
                "name": s["name"],
                "lat": s["lat"],
                "lon": s["lon"],
                "lines": set(),
                "times": set()
            })
            sr["lines"].add(ln)
            sr["times"].update(s["times"])

    stops_features = []
    for sr in stops_registry.values():
        stops_features.append({
            "type": "Feature",
            "properties": {
                "kind": "stop",
                "mode": "bus",
                "name": sr["name"],
                "badge": f"Scolaire ({len(sr['lines'])} ligne(s))",
                "velo_ok": False,
                "horaires": ", ".join(sorted(sr["times"])[:10]),
                "correspondance": "Lignes : " + ", ".join(sorted(sr["lines"]))
            },
            "geometry": {"type": "Point", "coordinates": [sr["lon"], sr["lat"]]}
        })

    base_features = []
    if os.path.exists(GEOJSON_PATH):
        gj = json.load(open(GEOJSON_PATH, encoding="utf-8"))
        base_features = [
            f for f in gj.get("features", [])
            if "PEG3-FO" not in (f.get("properties", {}).get("operator") or "")
            and not str(f.get("properties", {}).get("badge") or "").startswith("Scolaire")
        ]

    merged = base_features + school_features + stops_features
    with open(GEOJSON_PATH, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": merged}, f, ensure_ascii=False)
    print(f"[4/4] {len(school_features)} lignes scolaires reconstruites et {len(stops_features)} arrêts GPS ajoutés à {GEOJSON_PATH}")
    for sf in school_features:
        print("  •", sf["properties"]["name"])

if __name__ == "__main__":
    legs, coords = extract_peg3()
    rebuild_school_tracks(legs, coords)
