# Boat conditions sweep

Grades boating conditions for a 17 ft Montauk in seven zones from Tomales Bay to Monterey, by half-day (AM = sunrise to 12:00,
PM = 12:00 to sunset) for the next 3 days, plus a 4-day outlook. Deterministic, standard library only
(Python 3.9+; written on 3.14).

    python3 sweep.py                  # writes latest.json next to the script, prints a summary
    python3 sweep.py --out PATH       # write the JSON elsewhere
    python3 sweep.py --config PATH    # use another config
    python3 sweep.py --selftest       # offline unit tests of the grading and parsing logic

All thresholds, station IDs and coordinates are in `config.json`. Set `outside_kit_ready` to `true` (and
trim `outside_kit_missing`) to lift the CAUTION cap on the open-coast zones. Bands are starting values, to be
refit against logged trips.

## Zones
Tomales Bay (inside) / San Pablo Bay / Raccoon Strait, Angel Island, Cavallo / Outside the Gate to Bolinas /
Half Moon Bay (out of Pillar Point) / Santa Cruz / Monterey. The last three grade like the outside zone
(wind, seas, wind waves, swell, kit cap) without the Gate current or SF Bar rules; Santa Cruz and Monterey
share the NWS Monterey Bay zone PZZ535, and their model seas are capped at the NWS seas + 1 ft because the
model grid cell sits at the bay mouth.
Out-of-bounds areas (Tomales bar, Potato Patch / Four Fathom Bank, Duxbury Reef, Bolinas Lagoon mouth) are
fixed notes, never graded.

## Grading rules implemented
Grade = worst hour in the window. Governing wind = higher of the NWS upper value and the model max (both
shown). Small craft advisory or gale on the zone's NWS zone = NO-GO. Dense fog = NO-GO outside, CAUTION
inside. Westerly (225-315 deg) against a max ebb = CAUTION (NO-GO in the Raccoon zone at W 15 kt vs ebb
3 kt). Outside zone: seas, wind waves, swell, short-period swell and SF Bar seas bands; any part of the
window within 1.5 h of a max ebb at the Golden Gate (or the NWS bar-listed max ebb) counts against the
return; an ebb of 2.5 kt or more with swell of 6 ft or more, or a 15 s period, = NO-GO. Following-sea
downgrade (one step) for the outside and Raccoon zones when an ebb runs under a westerly of 10 kt or more.
Outside is capped at CAUTION until the kit is ready. A missing or stale required input gives `UNCHECKED`
and names the input.

## Data sources (verified live 2026-12-10)
| Source | ID / URL | Status |
|---|---|---|
| NWS coastal + bay zone forecasts and SF Bar section | `https://www.ndbc.noaa.gov/data/Forecasts/FZUS56.KMTR.html` (PZZ530, PZZ540, PZZ545, bar section) | works, primary; cache-busted, issuance time parsed, stale after 9 h |
| NWS zone forecast API | `https://api.weather.gov/zones/forecast/PZZ530/forecast` | works; fallback only (rejects unknown query params, so no cache-buster; sends `updated`) |
| NWS alerts | `https://api.weather.gov/alerts/active?zone=PZZ530` (also 540, 545) | works. The SF Bar has no zone id of its own |
| NDBC buoys | 46026, 46013 (`.txt`), 46237 (`.txt` + `.spec`) | work; times are UTC; stale after 6 h; informational notes only |
| CO-OPS currents (MAX_SLACK) | SFB1201 Golden Gate, SFB1212 Raccoon Strait, SFB1312 Point San Pablo midchannel | all work (1212 and 1312 found via mdapi) |
| CO-OPS tides hi/lo | 9414290 San Francisco, 9415339 Marshall (Tomales Bay), 9414863 Richmond (Chevron pier) | all work |
| Open-Meteo wind | ecmwf_ifs025 + gfs_seamless at each zone point | works |
| Open-Meteo marine | ecmwf_wam025 + ncep_gfswave025 at 37.80, -122.70 | works; see gaps |

## Known gaps and guesses
- Bands are GUESS values. Seas over 6 ft = NO-GO and any ebb of 1 kt or more at the return
  (`ebb_caution_min_kt`) = CAUTION are inferences, editable in config.
- "Overlap" with an ebb is approximated as the hour being within `window_h` (1.5 h) of a max ebb of at
  least the threshold, not an exact current-speed crossing.
- Tomales uses the open-coast zone PZZ540 as an upper bound (the bay is sheltered), so it often grades
  harsher than the bay really is. `nws.wind_scale` in config scales NWS winds if that proves too strict.
- NWS periods are coarse; intra-period timing ("easing in the afternoon") is parsed from common phrases,
  and an unrecognised phrase falls back to the period maximum.
- Open-Meteo marine at 37.80, -122.62 returned land-masked zeros (the grid is 0.25 deg), and ECMWF-WAM has
  no swell split, so swell and wind waves are effectively single-model (GFS-wave). All-zero model series
  are discarded.
- Wind waves for the outside zone come from the model only (NWS gives no wind-wave height). Buoys are
  informational and do not drive grades.
- SF Bar seas and max-ebb times cover roughly the first day of the forecast; later dates note that the bar
  check was not applied.
- Alerts not yet issued cannot be seen: days 2 and 3 rely on forecast text and numbers.
- Sunrise/sunset use the NOAA solar formulas at 37.8, -122.5 (within about 2 min).
