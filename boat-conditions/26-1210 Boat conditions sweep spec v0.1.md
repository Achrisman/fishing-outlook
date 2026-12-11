---
project: boat-conditions
type: spec
date: 2026-12-10
status: draft v0.1 (not yet running)
---

# Montauk conditions sweep, spec v0.1

This sweep runs alongside the Dive window watch and the Daily fishing outlook. It grades **where and
when a 17 ft Montauk should go**, by zone and half-day. Every grade shows the numbers that
produced it, so the skipper learns what 10 kt and 15 kt look like on the water. The bands below are starting
values. They get calibrated against logged trips, the same way the dive watch's bands did.

Evidence grades follow the fishing-outlook convention:
- **PROVEN:** official or measured.
- **REPORTED:** a first-hand account from an owner.
- **GUESS:** a starting value only.

## Why these rules (sources, 26-1210 session)

- **Dec 9 2026 capsize** (26 ft boat, 4 aboard, ~7 mi W of the bridge, ~15:07 PT). The return leg
  ran into the maximum ebb at the Golden Gate (SFB1201, 3.59 kt at 15:45). It met a 9–10 ft swell at
  17–18 s, with a small craft advisory up. Light east wind meant the forecast "looked" calm.
  - **Lesson:** grade the **return**, not just the departure.
- **NWS SF Bar forecast (PROVEN).** Swell over the bar can run more than 2× the surrounding seas, and
  it breaks on strong ebbs.
- **Physics:**
  - A current against the waves steepens them in proportion to current speed over wave speed.
  - In deep water, wave speed in kt is about 3 × the period in seconds. In shallow water it is about
    3.4 × √(depth in ft).
  - Waves break at a height of about 0.78 × the depth. Four Fathom Bank is about 24 ft deep, so it
    breaks waves of about 19 ft and up. The largest single waves run about 2 × the significant height.
  - Long-period swell is the danger over the bar. Short wind chop is sensitive to the ebb anywhere.
- **Montauk owners, from ContinuousWave (REPORTED):**
  - WT's personal limits: wind under 15 mph (~13 kt), swell under 6 ft, wind waves under 3 ft.
  - lenm: 2–4 ft seas means slowing to 8–12 kt.
  - Whalerdog: avoid seas over 3 ft with 3 people aboard.
  - BillFarrel (Monterey Bay): about 6 in of freeboard at the transom notch. Adrift, the boat lies
    beam-on, so tilt the motor up and use a drift anchor.
  - garyyork (a 1980 Montauk in the Potato Patch, 35 kt S): breaking waves came aboard and drained
    aft under way.
  - jimh: the classic hull "rides like a surfboard" in a following sea.
- **Hull facts (REPORTED):**
  - A swamped Montauk stays upright, but it is tender. Keep weight on the centreline, put the bow into
    the sea, and use power to drain it.
  - Swamped capacity is listed as 2,000 lb by one source and 4,300 lb by another. **Read the boat's
    capacity plate.**
- Full reports and links: For the hull's capability, see the ContinuousWave
  threads 013519, 012603, 013113, 001233, viewtopic 25138, 41534, 17626, and Forum8/001838.

## Global rules (every zone)

1. **Daylight only.** In each zone, be in before the forecast wind crosses that zone's CAUTION line.
   On summer days the westerly fills in by early afternoon.
2. **Return check.** Grade the whole trip window: launch → spot → back to the ramp. The worst hour
   sets the grade. Name that hour.
3. **Following seas are this hull's weak point (REPORTED).** On any leg where the wind or swell is
   behind the boat and steepened by current, the grade drops one step (GO → CAUTION, CAUTION → NO-GO).
4. **Small craft advisory or gale** on the governing NWS zone = NO-GO for that zone. Skipper's rule:
   an SCA on the coastal zones keeps the boat inside the Gate.
5. **Dense fog advisory** = NO-GO outside the Gate and CAUTION inside. There is no radar, and the
   shipping lanes are close.
6. **Outside-kit gate.** Zone 4 can't be graded GO until `outside_kit_ready: true`. That means:
   - charts 18649/18645
   - rode extension
   - PLB worn
   - DSC VHF confirmed with its MMSI
   - kicker decision made
   - towing plan in place
   - capacity plate read

   Until then Zone 4 is capped at CAUTION, with the outstanding items listed.

## Zones

### Zone 1: Tomales Bay, inside only
- **Boundary.** South of a line from Tomales Point to Sand Point (Lawson's). The bar beyond it is out
  of bounds in every grade. This is fishing-outlook FG-01: an ebb against NW swell breaks there.
- **Wind.** NWS PZZ540 (an upper bound; the bay is land-sheltered). Open-Meteo point at
  38.15, −122.90. Observed: NDBC 46013 (Bodega).
- **Tides.** Inside-bay subordinate stations (Marshall, Inverness, Blakes Landing). Don't use SF
  offsets.
- **Hazards:**
  - The NW wind runs down the bay's ~12 mi axis, so chop builds in the afternoon. The return leg is
    downwind (a following sea, though short and low).
  - Minus tides expose the south-end and east-shore flats. Trim the motor up.
  - Cold water.
- **Bands (GUESS):**
  - GO: max wind ≤ 12 kt in the window.
  - CAUTION: 12–18 kt.
  - NO-GO: > 18 kt, or an SCA/gale on PZZ540.

### Zone 2: San Pablo Bay (China Camp / Rat Rock, Point San Pedro, Pinole, Petaluma flats)
- **Wind.** NWS PZZ530. Point and buoy IDs to be verified on the first run.
- **Tides and currents.** A Point San Pablo or Richmond station (verify the ID). Use the fishing
  repo's San Pablo phase table.
- **Hazards:**
  - It's shallow: an average depth of about 9 ft, and wide flats at low water. Shallow water steepens
    chop faster.
  - About 10 mi of fetch for the afternoon westerly.
  - Westerly against the ebb is worst at the narrows between Point San Pablo and Point San Pedro,
    and under the Richmond–San Rafael Bridge.
  - Ships use Pinole Shoal Channel.
- **Bands (GUESS):**
  - GO: ≤ 12 kt, and no westerly ≥ 10 kt overlapping a max ebb ≥ 2 kt at the narrows.
  - CAUTION: 12–18 kt, or that overlap.
  - NO-GO: > 18 kt, or an SCA on PZZ530.
  - Below +1 ft MLLW, stay off the flats (a flag on the call, not a grade).

### Zone 3: Raccoon Strait, Angel Island, Cavallo Point / Horseshoe Bay
- **Wind.** NWS PZZ530.
- **Currents.** Golden Gate SFB1201 (verified 26-1210) and SFB1203 (used by the dive watch). Find a
  Raccoon Strait current station on the first run.
- **Hazards:**
  - The Slot (Gate → Alcatraz → Angel Island) carries the strongest westerly in the Bay.
  - Wind against the ebb stacks up at:
    - Lime Point and Cavallo
    - the west entrance to Raccoon Strait
    - Point Blunt
    - Yellow Bluff
  - Raccoon Strait has the strongest current in the fishing range.
  - Ship traffic in the main channel.
  - On big swell days, swell refracts through the Gate onto the Lime Point corner during the ebb
    (GUESS).
- **Bands (GUESS):**
  - GO: ≤ 12 kt, and no westerly ≥ 10 kt overlapping an ebb ≥ 2.5 kt.
  - CAUTION: 12–18 kt, or that overlap, or SF Bar seas ≥ 10 ft during an ebb (Cavallo/Lime Pt only).
  - NO-GO: > 18 kt, or westerly ≥ 15 kt against an ebb ≥ 3 kt, or an SCA on PZZ530.

### Zone 4: Outside the Gate, nearshore north to Bolinas
Route: Point Bonita → Bonita Channel → Rodeo → Tennessee Cove → Muir Beach → Stinson → Duxbury →
Bolinas.

- **Forecast:**
  - NWS PZZ545
  - NWS SF Bar forecast (seas over the bar, plus its listed max-ebb times)
- **Buoys:**
  - 46026 (SF)
  - 46237 (SF Bar, CDIP 142)
  - CDIP MOP MA082 (Muir Beach, verified for the dive watch)
  - A Bolinas or Duxbury MOP point, to be found on the first run
- **Currents.** SFB1201.
- **Out of bounds in every grade:**
  - the Potato Patch / Four Fathom Bank
  - Duxbury Reef (keep well off; it reaches about 1 mi SE of Duxbury Point)
  - the Bolinas Lagoon mouth
- **Hazards:**
  - Confused water off Point Bonita.
  - Coming back east through the Gate on an ebb means a steepened following sea, the hull's weak
    point (REPORTED).
- **Bands.** These are WT's REPORTED limits plus GUESS margins.
  - **GO** needs all of these:
    - no SCA on PZZ545 or the SF Bar forecast
    - wind ≤ 10 kt through the return
    - combined seas ≤ 4 ft
    - wind waves ≤ 2 ft
    - swell ≤ 5 ft
    - SF Bar seas ≤ 5 ft
    - the return through the Gate falls on the flood or slack, not within ±1.5 h of a max ebb
      ≥ 2.5 kt
    - outside kit ready
  - **CAUTION** keeps the trip between Point Bonita and Rodeo, with no Bolinas run. Any one of these
    puts the day there:
    - wind 10–13 kt
    - seas 4–6 ft
    - wind waves 2–3 ft
    - swell 5–6 ft at ≥ 12 s
    - a return on an ebb < 2.5 kt
  - **NO-GO** on any one of these:
    - any SCA, or "hazardous seas" over the bar
    - wind > 13 kt
    - wind waves > 3 ft
    - swell > 6 ft
    - short-period windswell ≥ 4 ft at < 8 s
    - the only return falls near a max ebb with swell ≥ 6 ft or a period ≥ 15 s (the Dec 9 pattern)
    - dense fog

## Each run
1. `date` (PT).
2. Pull the NWS zones (PZZ530, 540, 545) and the SF Bar forecast.
   - Use a cache-buster and verify the issuance time. These feeds often serve stale copies; see the
     dive prompt and fishing sources.md workaround #18.
   - Mark anything more than about 9 h old as stale.
3. Pull the buoys (46026, 46237, 46013). Mark data stale if the newest row is more than 6 h old.
4. Pull the current predictions (SFB1201, Raccoon, San Pablo narrows) and the tide hi/lo (9414290 plus
   the inside-bay stations).
5. Grade each zone × AM/PM for the next 3 days (detail). Give days 4–7 as an outlook (Open-Meteo wind
   and waves, two models, confidence stated; same method as the dive watch's long range).
6. Each graded cell shows:
   - the grade
   - the **limiting number** (for example "PM westerly 16 kt (PZZ530)")
   - wind / seas / swell @ period
   - the best current window (for example "flood 07:10–12:40, max 2.1 kt")
   - the worst hour of the return
7. Output and alerting: see open questions.
8. Log one line per run. Also score any new trip reports.

## Calibration: trip log (how this teaches)
After every trip, the skipper logs one line: date, zone, on/off times, and **felt 1–5**:
- 1 = flat
- 3 = working
- 5 = scared / turned back

Add what went wrong, if anything. The sweep attaches the forecast and observed numbers for that window.
After about 10 trips per zone, the bands get refit (each change approved by hand). A "felt 4–5" on a GO
day tightens that zone at once; a GO that the trip log disagrees with is the most valuable data point.

## Deployment (decided 26-1210)
- Runs as a local scheduled task at about 5:30 pm PT: `sweep.py` → `latest.json` → `build_page.py` → publish the private page. Push a phone notification only when a zone turns GO in the next 3 days.
- Rules, code and page template live in a public repo so any machine can pull and run them. Outputs (`latest.json`, `out/`) and the trip log stay local and are git-ignored.
- Still open: per-zone launch ramps, and whether the fishing outlook's small-boat gates point here for trips in this boat.
