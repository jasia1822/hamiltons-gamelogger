# Clock Sweep

Runs a 3DMark benchmark again and again while stepping one GPU setting, then shows whether each step helped.
It's controlled from **GameLogger > Clock sweep**. `Clock Sweep.bat` just opens that tab.

The engine (`sweep.py`) is started by GameLogger, which already runs as admin, so restarting Afterburner needs no UAC prompt.

## Files
| File | What it does |
| --- | --- |
| `sweep.py` | The engine. `python sweep.py selftest` runs read-only checks; `python sweep.py restore` restores an interrupted sweep |
| `settings.json` | Profiles used, runs per step, cooldown and safety limits |
| `calibration.json` | Where to click in 3DMark. Made by the Calibrate button on the tab |
| `status.json`, `stop.flag`, `continue.flag` | How the engine and the tab talk to each other |
| `sweeps\<id>\` | One folder per sweep: `sweep.json` (raw data), `report.html` and the Afterburner backup |
| `stability.py` | Stability tests: loops benchmarks/games for a set time and stops at the first crash |
| `stabdata.py` | The stability test list (`stability_games.json`) and results (`stability\<id>\test.json`) |
| `gameinput.py` | Key presses, clicks and camera turns sent to games (only while the game is in front) |
| `save-backups\<game>\` | Copies of your newest saves, taken before every roam turn (newest 6 kept) |

## How a sweep works
1. Closes Afterburner and backs up your profile file to the sweep's folder.
2. For each step, copies Profile1 into Profile5 (scratch) with the change applied, then restarts Afterburner on Profile5.
   - **Core:** shifts the V/F curve by +N MHz, either all of it or only from a chosen voltage upward.
   - **VRAM:** sets the memory offset.
   - **Manual:** pauses until you press Continue, for things like XBAR or SYS in mVolt+.
3. For each run: cools the GPU down, opens 3DMark, clicks your calibrated buttons, waits for the auto-saved result, then closes 3DMark.
4. During each run it watches GameLogger's live HWiNFO log. It aborts if a 12V pin goes over 9.5 A, the connector over 67 C, the hotspot over 94 C or VRAM junction over 92 C.
5. Stops at the first failed run, after 2 steps in a row that score 1% below the best, or when you press Stop.
6. Always restores the original Afterburner file and ends on Profile1.

## Stability tests
Clock sweep tab > **Stability test**. Pick one test and a time, or tick several and **Cycle through** them.
- **3DMark**: any saved calibration, run again and again.
- **Cyberpunk 2077**: started with `-benchmark` (no clicks), relaunched for every run; average fps read from its `summary.json`.
- **Gears of War: E-Day**: its benchmark is in the menus, so press **Teach** once: click through to it, F9 when it starts, F10 when it ends.
- **FF7 Remake / Rebirth**: no benchmark, so **Teach** once (the presses from launch until you're in control, then F9). Each turn loads your save the same way, then walks about at random while turning the camera. Your newest saves are backed up first.

A test stops straight away, sounds an alarm and shows a Windows notification if a game crashes or closes by itself, stops
responding, shows an error box or a crash reporter, 3DMark marks a run failed, the NVIDIA driver resets, Windows logs a
WHEA error, the GPU sits idle for a minute mid-run, or a safety limit trips. If the whole PC goes down, GameLogger records
it on its next start. Ctrl + Alt + End on the PC takes back control at any time. Afterburner and mVolt+ aren't changed:
it tests whatever you have applied, and records it.

### Extras (Nov 2026)
- **Find my limit**: runs the ticked tests at a setting (core curve, VRAM or XBAR); on a crash it lowers it a step and tries again until a level passes, then offers **Apply**. Uses the scratch slot like a sweep and puts your settings back.
- **Was it the overclock?**: on a failed test, re-runs it at stock clocks (or a saved profile). Clean at stock = the overclock; crashes at stock too = the game or its mods.
- **Light-load swings** (roam turns pause or look at the sky now and then) and **capped runs** (every other game run starts with the driver frame limiter set; `cap_saved.json` keeps your own value until it's put back).
- **Coverage**: each run shows the time spent at the top of your V/F curve, the peak clock, big load swings and clock stretch, from HWiNFO.
- **Frame times**: PresentMon logs each game run (`stability\<id>\frames-*.csv.gz`): average, 1% low, stutters.
- **After a driver reset** Afterburner and mVolt+ are restarted so your overclock is back.
- **Phone alerts** via the ntfy app (`stability_push.json`), optionally for GameLogger's sensor alerts too. **Ask Claude** on any test.
- Taught steps can be edited (waits, holds, remove), with **Dry run** to check them; loads wait for the game to respond, long waits are stretched (`slack`), and a roam that doesn't seem to get in-game is loaded once more.
- Saved **plans**, plus "Quick 15-min check" and "Overnight cycle".
