# Contributing

Thanks for wanting to improve Hamiltons GameLogger. It started as one person's tool for his own PC, so there's
plenty of room to make it better for everyone.

## Reporting a problem

1. In GameLogger's dashboard: **Settings, Save a help file**. It saves one zip on your desktop with GameLogger's
   logs and settings, with your Windows user and PC names blanked out.
2. Open a [bug report](../../issues/new/choose), say what happened and what you expected, and attach the zip.

## Suggesting something

Open a [feature request](../../issues/new/choose). Say what you'd like and why; a screenshot or sketch helps.

## Changing the code

1. Fork the repository and make a branch for your change.
2. Make the change. Keep it focused: one fix or feature per pull request is easiest to review.
3. Test it on a real install if you can: build the installers (see the README) or copy your changed files into
   `C:\GameLogger` and switch GameLogger off and on.
4. Open a pull request saying what it changes and how you tested it. The **Build installers** check runs on it
   automatically.

### Good to know

- **Python 3.12** for the program (`src/gamelogger`, `src/ClockSweep`). Only numpy, Pillow, psutil and pystray
  beyond the standard library; new packages also have to be added to `installer/fetch-bundle.ps1`.
- **Plain HTML, CSS and JavaScript** for the dashboard (`src/dashboard`): no framework and no build step. The
  scripts share one page, so give new top-level functions names that aren't already used.
- **PowerShell 5.1** for the install scripts (`installer/scripts`), since that's what every Windows PC has.
- English only, and nothing personal: no names, paths, IP addresses or hardware serials from your own PC.
- Settings that change a graphics card's clocks must always be restorable and never touch the power limit.

By contributing, you agree that your work is released under the project's licence, the
[GNU GPL v3.0](LICENSE).
