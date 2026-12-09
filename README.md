<div align="center">

<img src="src/assets/icon-192.png" width="96" alt="Hamiltons GameLogger icon">

# Hamiltons GameLogger

**Automatic game performance logging, an overclocking lab and PC gaming tools, in one dashboard on your own PC.**

[![Latest release](https://img.shields.io/github/v/release/jasia1822/hamiltons-gamelogger?label=download&color=2f6fed)](../../releases/latest)
[![Licence: GPL-3.0](https://img.shields.io/badge/licence-GPL--3.0-blue)](LICENSE)
![Windows 10 and 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)
![NVIDIA and AMD](https://img.shields.io/badge/GPU-NVIDIA%20%7C%20AMD-76B900)
![Free](https://img.shields.io/badge/price-free-brightgreen)

[**Download**](../../releases/latest) · [Features](#features) · [Install](#install) · [Tools it uses](#tools-it-uses) · [Make it your own](#make-it-your-own) · [Build it](#build-the-installers)

</div>

![What Hamiltons GameLogger does](docs/Hamiltons-GameLogger-Features.png)

## About this project

I built GameLogger for my own gaming PC, to see how my games really run and to test my overclocks properly. It was
never meant to be shared, but people on Reddit kept asking for it, so I've put it on GitHub as open source.

Because it grew around my own setup, it may have things you don't use or need. It switches off any feature your
hardware can't support (parts that need an NVIDIA card, MSI Afterburner or a connector sensor, for example), so
you only see what works on your PC. You can also hide any part of it from **Settings, This PC**, or change the code
however you like. It's free, and it's yours to improve, change, strip
down or build on: fork it, make it your own, and send improvements back if you want to.

## Features

| | |
|---|---|
| **Automatic logging** | Spots games from Steam, Epic, GOG, Xbox, Ubisoft, EA, Battle.net, Riot, Rockstar, Amazon and your own folders, and logs every session without you pressing anything. |
| **Frame-time analysis** | Average fps, 1% and 0.1% lows, hitches per minute, a smoothness score, and whether the CPU or GPU held the game back. Menus, loading screens and alt-tabbing are left out. |
| **Hardware sensors** | GPU and CPU clocks, temperatures, power, voltages and VRAM from HWiNFO, plus per-pin 12V-2x6 connector current where your card or adapter reports it. |
| **Dashboard** | Sessions by day, per-game pages, personal bests, running costs, health trends, milestones, recap slides and share cards. Ctrl+K finds anything; the Guide explains every number. |
| **Overclock lab** | Compare MSI Afterburner profiles across games by fps, lows and watts. Curve history keeps every version of your profiles. |
| **Clock sweep** | Finds your graphics card's core-clock limit step by step in 3DMark, then puts everything back, even after a crash (NVIDIA). |
| **Stability tests** | Long benchmark or game loops that stop on the first crash or WHEA error. |
| **Per-game tools** | Afterburner profile and FPS cap per game, one-click DLSS updates with undo (RTX), shader-cache builds (SCSKiller), mod watch and backups of settings and saves. |
| **HDR** | Measures the real brightness sent to your HDR screen, reads RenoDX and Luma mod settings, and opens HDRScopes for live scopes. |
| **While you play** | In-game HUD overlay that doesn't inject into games, HDR/SDR screenshots, before/after comparisons, and alerts for temperatures, connector current and WHEA errors. |
| **Phone app** | Live stats, games and sessions on your phone over home Wi-Fi: an Android app, or Add to Home Screen on iPhone. Set it up from Settings with one QR code. |
| **Fits your PC** | Parts that need an NVIDIA card, Afterburner or a connector sensor stay hidden until they apply. Light, dark and OLED-black looks. |

## Install

1. Go to **[Releases](../../releases/latest)** and download the zip for your graphics card:

   | Download | For |
   |---|---|
   | `Hamiltons-GameLogger-3.0.0-Setup-NVIDIA.zip` | NVIDIA cards (GTX 10 series or newer) |
   | `Hamiltons-GameLogger-3.0.0-Setup-AMD.zip` | AMD Radeon cards (RX 400 series or newer) |
   | `Hamiltons-GameLogger-3.0.0-Update.zip` | Updating an existing install, keeping everything |

2. Unzip it and run the Setup inside. Setup isn't signed with a paid certificate, so Windows may say
   *"Windows protected your PC"*: click **More info**, then **Run anyway**.
3. Untick any extras you don't want and click **Next**. That's it: Setup asks nothing about your PC, switches
   GameLogger on, and your next game is logged.

Setup installs GameLogger in `C:\GameLogger` with its own private copy of Python, and HWiNFO if you don't have it.
Apps you already have are never reinstalled.

**Requirements:** Windows 10 (64-bit) or 11, an Administrator account (PresentMon and HWiNFO need admin rights while
you play), 3 GB free on `C:`, and an NVIDIA or AMD Radeon card (Intel graphics cards aren't supported).
[MSI Afterburner](https://www.msi.com/Landing/afterburner/graphics-cards) is optional, for profiles, FPS caps and Clock sweep.

> [!NOTE]
> If **Smart App Control** blocks Setup, there's no "Run anyway": it only allows signed apps, and GameLogger's
> installers aren't signed with a paid certificate, so it can't be installed while Smart App Control is on.

**Updating:** run the Update from the newest release (about 10 seconds), or Setup again. Sessions, settings and
Clock sweep results are kept. **Removing:** Windows Settings, Apps, Hamiltons GameLogger, Uninstall. It asks before
deleting your sessions.

## Tools it uses

| Tool | What GameLogger uses it for | In Setup? | Licence |
|---|---|---|---|
| [PresentMon](https://github.com/GameTechDev/PresentMon) (Intel) | Frame times of every game | Yes | MIT |
| [HWiNFO](https://www.hwinfo.com) (REALiX) | Sensors: clocks, temperatures, power, voltages | Yes, if missing | Freeware |
| [Python 3.12](https://www.python.org) with numpy, Pillow, psutil, pystray | Runs GameLogger itself (a private copy) | Yes | PSF, BSD, MIT-CMU, LGPL-3.0 |
| [HDRScopes](https://github.com/Shadetail/HDRScopes) | Live HDR scopes | Yes | GPL-3.0 |
| [hdrfix](https://github.com/bvibber/hdrfix) | SDR copies of HDR screenshots | Yes | MIT |
| [RHI](https://github.com/RankFTW/RHI) | Update DLSS (RTX cards) | Optional | GPL-3.0 |
| [SCSKiller](https://github.com/BlueHeisenberg/SCSKiller) | Shader-cache builds | Optional (NVIDIA) | GPL-3.0 |
| [MSI Afterburner](https://www.msi.com/Landing/afterburner/graphics-cards) and RivaTuner | Profiles, FPS caps, Clock sweep | No, get it from MSI | Freeware |
| [3DMark](https://store.steampowered.com/app/223850/3DMark/) | Clock sweep and stability benchmarks | No, from Steam | Commercial (free demo) |
| [mVolt+](https://github.com/b00nz/mVolt) | Advanced RTX 50 clock domains | Optional, behind a warning | See its page |

Everything Setup carries is included unmodified under its own licence: see
[THIRD-PARTY.txt](installer/files/THIRD-PARTY.txt).

## Privacy

Everything runs on your PC. There's no account, no cloud and no telemetry. GameLogger only goes online for Steam
game cover art, DLSS files when you press Update DLSS, and phone notifications if you set them up. The phone app
only talks to your own PC over your own Wi-Fi.

## Overclocking

Clock sweep and the stability tests change your graphics card's clocks through MSI Afterburner. They start from
what Afterburner has applied, use a spare profile slot, never touch your power limit, and restore your settings
when they finish or after a crash. Overclocking is still at your own risk: GameLogger comes with no warranty
(see [LICENSE](LICENSE)).

## Something not working?

1. Open GameLogger from its desktop icon, switch it off and click **Check setup**. Anything it can fix gets a button.
2. Still stuck? In the dashboard go to **Settings, Save a help file**. It puts one zip on your desktop with
   GameLogger's logs and settings (not your games, saves or recordings; your Windows user and PC names are blanked out).
3. Open a [new issue](../../issues/new/choose) and attach the zip.

## Make it your own

- **Without coding:** hide any feature in **Settings, This PC**, and change hotkeys, alerts, the HUD and the look in Settings.
- **With code:** fork this repository, change what you like and build your own installers. The dashboard is plain
  HTML, CSS and JavaScript (no build step), and the program is Python.
- **Sharing back:** pull requests are welcome, big or small. See [CONTRIBUTING.md](CONTRIBUTING.md).

| Folder | What's in it |
|---|---|
| [`src/gamelogger`](src/gamelogger) | The program: game detection, logging, analysis, dashboard server, tray and overlay (Python) |
| [`src/dashboard`](src/dashboard) | The dashboard (HTML, CSS, JavaScript) |
| [`src/ClockSweep`](src/ClockSweep) | Clock sweep and stability-test engine |
| [`installer`](installer) | Inno Setup scripts, install and update scripts, and the docs that go with Setup |
| [`phone/android`](phone/android) | The Android app (Java, no Gradle) and its build script |

## Build the installers

You need Windows with PowerShell 5.1, [Inno Setup 6](https://jrsoftware.org/isdl.php) and Python 3. The Android
app is built too when a JDK (11 or newer) and the Android SDK are found (`JAVA_HOME`, `ANDROID_HOME`); without them,
phones use GameLogger in their browser instead.

```powershell
cd installer
.\fetch-bundle.ps1     # downloads the apps Setup carries, each checked against a pinned SHA-256
.\make-release.ps1     # builds Setup (NVIDIA), Setup (AMD) and Update into installer\Output, zipped
```

`MAKE RELEASE.bat` in `installer` does both. On GitHub, the **Build installers** workflow on the Actions tab builds
the same zips for every pull request, or when you press **Run workflow**.

<details>
<summary>The Android app's signing key</summary>

The app is signed with the key in `phone/android/signing`, made on the first build and never committed. Phones only
install an update signed with the same key, so keep a backup. For GitHub Actions, add the key file in base64 as the
repository secret `GL_APK_KEYSTORE_B64` (and `GL_APK_KEYSTORE_PASS` if you gave it your own password).
</details>

<details>
<summary>Running GameLogger from a source folder</summary>

Setup won't touch a GameLogger it finds running from a folder that contains a file named `KEEP-SETUP-AWAY.txt`, so
a copy you work on can't be replaced by accident.
</details>

## Licence

Hamiltons GameLogger is free software under the [GNU General Public License v3.0](LICENSE): you can use it, study it,
change it and share it, including your changed versions, as long as they stay under the same licence with their
source available. The apps Setup carries keep their own licences
([THIRD-PARTY.txt](installer/files/THIRD-PARTY.txt)).

Thanks to the authors of PresentMon, HWiNFO, RHI, SCSKiller, HDRScopes and hdrfix, whose work GameLogger builds on.

<sub>Not affiliated with NVIDIA, AMD, Intel, MSI, REALiX or UL. Product names are trademarks of their owners.</sub>
