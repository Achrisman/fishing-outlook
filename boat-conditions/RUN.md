# Run procedure (the scheduled task follows this file)

The task prompt is a thin trigger; the method lives here. Change this file, not the prompt.

Machine-specific values live in `local.json` (git-ignored; never commit it):
`{"artifact_slug": "...", "artifact_url": "...", "notify": true}`

1. `date` (PT). Work in this folder (the one holding this file).
2. If this folder is a git checkout with a remote: `git pull --ff-only` (skip on failure, say so in the log).
3. `python3 sweep.py --selftest` must pass. If it fails, stop: log it and notify "Boat sweep selftest failed".
4. `python3 sweep.py` writes `latest.json`. Copy it to `history/YYYY-MM-DD.json` (create the folder).
5. `python3 build_page.py` writes `out/index.html`.
6. Publish: `get_artifact` on `local.json`'s slug for the live version, its read mode and its title, then
   `publish_files` with `index.html` = `out/index.html`, that slug and that base_version. If the read mode is
   not `owner`, pass it as `shared_live` (and the title as `artifact_title` when it is `public`).
   On a conflict, re-read and retry once.
7. **Trip log.** For each line in `trips.md` (git-ignored) with no `numbers:` yet, read
   `history/<that date>.json` and append the matching cell (zone, AM/PM): its grade, limit, wind,
   seas, swell, current and worst hour, as `numbers: ...`. If the felt score (1–5) disagrees with
   the grade (felt 4–5 on GO, or felt 1–2 on NO-GO), add `MISMATCH` to the line. Never change
   `config.json` yourself: list mismatches in the notification for the skipper to decide.
8. **Notify** (only if `local.json` notify is true). Compare this run's GO cells for the next 3 days
   with `state.json` (git-ignored; the previous run's GO set).
   - Send when there is at least one GO cell that was not GO last run, or when there are new MISMATCH
     lines.
   - Before the push, turn on Remote Control for this session (`set_remote_control`, "self") so the
     push reaches the phone.
   - `PushNotification`, one line under 200 characters, best first, e.g.
     "Boat: Sun AM+PM GO in San Pablo, Raccoon (wind ≤ 5 kt). Outside no-go, seas 7 ft."
   - Otherwise send nothing.
   - Write the current GO set to `state.json`.
9. Append one line to `runs.log` (git-ignored): the time, run_status, the grade grid in compact
   form, stale sources, the publish version, and notified yes/no.
10. Never commit, push, email or message anyone. The only outputs are the page, the local files
    above and the one push.
