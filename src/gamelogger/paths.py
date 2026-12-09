from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SESSIONS = DATA / "sessions"
LOGS = DATA / "logs"
HWINFO_LIVE = DATA / "hwinfo_live"      # HWiNFO writes its hotkey-started logs here when GameLogger launches it
ART = DATA / "art"                      # cached game artwork
SCREENSHOTS = DATA / "screenshots"      # captured HDR & SDR screenshots
CONTROL = DATA / "control"              # on/off state + requests between the panel and the elevated agent
DB_PATH = DATA / "gamelogger.db"
TOOLS = ROOT / "tools"
ASSETS = ROOT / "assets"
DASHBOARD = ROOT / "dashboard"
CONFIG_PATH = ROOT / "config.json"


def ensure_dirs():
    for p in (DATA, SESSIONS, LOGS, HWINFO_LIVE, ART, SCREENSHOTS, CONTROL, TOOLS):
        p.mkdir(parents=True, exist_ok=True)


def fix_mimetypes():
    """Windows reads MIME types from the registry, where some installers map .js or .css to text/plain -
    browsers then refuse the dashboard's scripts and styles. Pin the types the dashboard serves."""
    import mimetypes
    for ext, typ in ((".js", "text/javascript"), (".css", "text/css"), (".html", "text/html"), (".svg", "image/svg+xml"),
                     (".png", "image/png"), (".jpg", "image/jpeg"), (".jpeg", "image/jpeg"), (".webp", "image/webp"),
                     (".avif", "image/avif"), (".jxr", "image/jxr"), (".ico", "image/x-icon"), (".json", "application/json"),
                     (".webmanifest", "application/manifest+json"), (".csv", "text/csv")):
        mimetypes.add_type(typ, ext)
