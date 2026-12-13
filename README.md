# 3D Town Digital Twin — Les Hôpitaux-Neufs (FR / CH Border)

Interactive 3D web digital twin of **Les Hôpitaux-Neufs** (Haut-Doubs, France) and its cross-border corridor toward **Jougne / Vallorbe** (Vaud, Switzerland), built with **MapLibre GL JS**, **IGN / SwissTopo open geodata**, and **GTFS / SIREDO / OFROU** mobility feeds.

## 📸 Preview & Live Simulation

![24h Transit & Cross-Border Traffic Simulation](docs/demo-simulation.gif)

| 3D Village & 24h Transit Simulation | Asymmetric Border Traffic (FR ↔ CH) | 3D Solar & Relief Illumination |
| :---: | :---: | :---: |
| ![Overview](docs/preview-overview.png) | ![Border Traffic](docs/preview-traffic-morning.png) | ![Solar 3D](docs/preview-solar.png) |

## ✨ Key Features (v0.3)

- **24-Hour Public Transit Simulation (`data/bus_trips.json`)**:
  - Real-time interpolation of **325 daily trips** across regional buses (*Mobigo*, *CarPostal*), open school coaches (*RPI / Collège / Lycée*), and cross-border rail (*SNCF TER/TGV*, *CFF RER Vaud*).
  - Interactive timeline slider, speed multiplier (`1×` to `60×`), peak-hour presets (`05:15` shift workers, `07:15` morning, `12:15` midday, `16:45` school dismissal, `17:45` evening), and live vehicle popups.
- **Asymmetric Cross-Border Traffic Overlay (`data/trafic_frontalier.geojson`)**:
  - Models directional congestion across French approaches (`RN57`, `D437`, `D67`) and Swiss sister corridors (`A9b/H9`, `H130`, `H10`), calibrated with **DIR Est SIREDO** and **OFROU / ASTRA** counting stations.
  - Captures real morning saturation (`FR → CH` upstream customs queues) vs. evening return saturation (`CH → FR`).
- **3D Solar & Relief Illumination**:
  - Astronomical sun-position engine computing solar azimuth and elevation for any day of the year and solar hour, updating MapLibre 3D directional lighting, hillshade, and rooftop/ground solar potential layers.
- **Multimodal & Municipal Layers**:
  - Railway tunnels (including the disused Jougne–Les Hôpitaux-Neufs tunnel), soft-mobility cycling links (*CycloMétaVal*), transit stops, and municipal facilities (*CCLMHD*).

## 🗂️ Repository Structure

```text
├── index.html                        # Main MapLibre GL JS application & unified UI dock
├── data/
│   ├── bus_trips.json                # Compiled 24h GTFS trip schedules & waypoints
│   └── trafic_frontalier.geojson     # Cross-border road corridors & hourly traffic profiles
└── scripts/
    └── build_bus_schedules.py        # GTFS parser & timetable/waypoint builder
```

## 🚀 Quick Start (Static Hosting)

```bash
cd /path/to/3D-town-digital-twin
python3 -m http.server 8085
```

Open `http://localhost:8085` in a WebGL-enabled browser.

## 📋 Changelog

### v0.3 (2026-12)
- Unified bottom-right control dock (`☀️ Ensoleillement` & `⏱️ Simulation 24h`) with mutual-exclusion panel toggling.
- Restored and stabilized 325-trip live vehicle animation engine and interactive timeline scrubber.
- Fixed directional border-traffic rendering (`line_col`, `line_w`, `badge`, `detail`) with morning/evening asymmetric peak visualization.
- Added dismissible `Transports & Accessibilité FR/CH` legend (`✕` close control + automatic visibility sync).

## 📄 Data Sources & Credits

- **French Transport & Road Counts**: *transport.data.gouv.fr* (Bourgogne-Franche-Comté Mobigo & school GTFS), *DIR Est / SIREDO*.
- **Swiss Transport & Road Counts**: *opentransportdata.swiss* (CFF / CarPostal GTFS), *OFROU / ASTRA*.
- **Rendering Engine**: [MapLibre GL JS](https://maplibre.org/).
