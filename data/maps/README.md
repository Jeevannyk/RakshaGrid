# Offline map

The dashboard reads one file: `india.pmtiles` (all of India, zoom 0-15, about 5 GB).
It is **not in git** (GitHub rejects files over 100 MB), so every machine downloads its own copy once:

```
pmtiles extract https://build.protomaps.com/<YYYYMMDD>.pmtiles data/maps/india.pmtiles --bbox=68.0,6.5,97.5,35.8 --maxzoom=15
```

`pmtiles` is the go-pmtiles command-line tool (https://github.com/protomaps/go-pmtiles). Use a build date that still exists on build.protomaps.com.
The internet is needed only for this download. To keep the file elsewhere, set `"map_file"` in `config/local.json`.

Attribution (shown on the map): (c) OpenStreetMap contributors (ODbL); basemap by Protomaps.
Borders follow OpenStreetMap, not the Survey of India; this is not an official boundary map.
