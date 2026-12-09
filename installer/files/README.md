# Hamiltons GameLogger 3.0

GameLogger notices when you start a game, records how it runs (frame rate, smoothness, stutter, temperatures,
power) with PresentMon and HWiNFO, and shows every session on your own dashboard when you quit. Everything runs
on your PC with no account and no telemetry; it only goes online for Steam game cover art, DLSS files when you
press Update DLSS, and phone notifications if you set them up.

## Installing

Double-click **Hamiltons GameLogger Setup.exe**. If Windows says "Windows protected your PC", click **More info**, then
**Run anyway**, and click **Yes** when it asks to make changes. Untick any extras you don't want and click Next.
Setup asks nothing else.

Setup installs GameLogger in `C:\GameLogger` with its own private copy of Python, plus HWiNFO if you don't have
it, and HDRScopes for live HDR scopes (open it from Tools in the dashboard's side bar). The extras (only offered
if you don't already have them):

| Extra | What it adds |
|---|---|
| RHI (RTX cards) | Update DLSS on each game's page |
| SCSKiller | Builds a game's shaders before you play, so it stutters less |
| mVolt+ (RTX 50 only, advanced) | Off unless you choose it on its warning page |

**MSI Afterburner** isn't inside Setup (its licence doesn't allow that). It tags each session with your overclock
profile and is needed for FPS caps and Clock sweep: get it from MSI (GameLogger's "Get MSI Afterburner" button
opens its page) and those features switch on by themselves.

Apps you already have are never reinstalled and your Afterburner profiles are never changed (HWiNFO may be set to open straight to its sensors, which GameLogger needs). RHI is set up to
leave ReShade alone; the first time it opens it looks through all your games, which can take several minutes.

Already have GameLogger? **Hamiltons GameLogger Update.exe** updates it in about 10 seconds, or run Setup again (it also
repairs anything missing). Your sessions, settings, Clock sweep results and helper apps are kept.

## New in 3.0

- **A redesigned dashboard**: recap slides for your week, month or year, a trophy cabinet of milestones, a full
  **Guide**, share cards for sessions and comparisons, and a live cockpit while you play.
- **Your look**: light, dark or pure black for OLED, seven accent colours, as much or as little motion as you like
  (Settings, Appearance).
- **Ctrl+K finds anything**: games, sessions, pages, actions and every setting.
- **Sessions by day**, **health trend lines**, and a pop-up after every game saying how it ran.
- **Automatic FPS caps**: an FPS cap of 0 means a few fps under the refresh rate of the screen the game is on.
- **Overclock lab**: a profile scoreboard, the best profile for each game, and **Curve history** (every version of
  your Afterburner profiles, read-only).

## Using it

- Just play. A session appears on the dashboard a few seconds after you quit the game.
- The GameLogger icon on your desktop switches it on or off and opens the dashboard.
- The home page's **Finish setting up** list shows anything that needs an app or a click.
- **Settings, This PC** lists what GameLogger found on your PC, with buttons to add the rest, and can show or hide any part.
- **Settings, Power & Cost** is optional: your currency, electricity price and power supply, for exact running costs.
- **In-game HUD overlay** (Settings → Overlay & Display): crisp glass HUD over borderless/windowed games without injecting into the game. Toggle with **Ctrl+Alt+Shift+O**, cycle layouts with **Ctrl+Alt+Shift+M**.
- **HDR / SDR screenshots & comparisons** (Screenshots page): snap a screenshot with **Ctrl+Alt+Shift+S** (with automatic SDR copies for Discord) or press **Ctrl+Alt+Shift+C** twice to build an interactive before/after slider comparison.
- **Smart backups** (Settings → Backups & Data): lightweight automatic backups of GameLogger's settings, database, game configs and latest saves, with selective one-click restore.
- In a game, **Ctrl+Alt+Shift+B** starts and stops a marked benchmark run (you'll hear a beep).
- Press **?** anywhere in the dashboard for all keyboard shortcuts, **Ctrl+K** to find anything, or open the **Guide** page to see what every number means.

## Clock sweep and overclocking

Clock sweep tests your graphics card's core clock step by step with 3DMark (the free version is fine for
**Find my limit**; scored sweeps need 3DMark Advanced). It always starts from what Afterburner has applied,
tests in a spare profile slot, never changes your power limit, and puts everything back when it finishes or if
the PC crashes. It only saves a result into a slot you pick. If RivaTuner caps your frame rate, a sweep turns
the cap off while 3DMark runs and puts it back afterwards (NVIDIA's own limiter, V-Sync and G-SYNC too).

## If something isn't working

Open GameLogger from its desktop icon, switch it off and click **Check setup**. Anything it can fix itself gets a
button next to it (set HWiNFO's hotkey, repair a missing part by running Setup again, and so on).

Still stuck? Settings, **Save a help file**: it runs GameLogger's self-test and puts one zip on your desktop. Attach it to an issue on
Hamiltons GameLogger's GitHub page. It holds GameLogger's logs and settings, not your games, saves or
recordings, and your Windows user name and PC name are blanked out.

## Removing it

Windows Settings, Apps, **Hamiltons GameLogger**, Uninstall. It asks before deleting your saved sessions. The helper apps
stay installed; remove them the same way if you don't want them.

See THIRD-PARTY.txt for the apps that come with Setup and their licences.
