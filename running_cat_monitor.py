#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Running Cat Monitor (走る猫モニター) — single-file Linux tray monitor.

Ubuntu (GNOME) / Linux Mint (Cinnamon) system tray app.
CPU / Temperature / Power / Memory -> animation speed & label display.
No network, no shell=True.

Inspired by RunCat (© Takuto Nakamura / @Kyome22).
This is an independent project and is not affiliated with the original RunCat.
"""

import os
import sys
import json
import re
import signal
import glob
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import psutil
except ImportError:
    psutil = None

try:
    from PIL import Image, ImageSequence
except ImportError:
    Image = None
    ImageSequence = None

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

AppIndicator = None
try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator
except Exception:
    try:
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3 as AppIndicator
    except Exception:
        AppIndicator = None

XApp = None
try:
    gi.require_version("XApp", "1.0")
    from gi.repository import XApp
except Exception:
    XApp = None


APP_ID = "running_cat_monitor"
HOME = Path(os.environ.get("HOME", "/tmp"))
CONFIG_DIR = HOME / ".config" / "running_cat_monitor"
CONFIG_PATH = CONFIG_DIR / "config.json"
BASE_DIR = Path(__file__).resolve().parent
ICON_CACHE_DIR = Path(f"/tmp/running_cat_monitor_icons_{os.getuid()}")

SEARCH_DIRS = [
    BASE_DIR / "themes",
    HOME / ".local/share/running_cat_monitor/themes",
]

METRICS = {
    "cpu": "CPU (%)",
    "temp": "温度 (℃)",
    "power": "電力 (W)",
    "mem": "メモリ (%)",
}

COLORS = {
    "白": "#ffffff",
    "黒": "#000000",
    "オレンジ": "#ff8800",
    "シアン": "#00cfff",
    "ピンク": "#ff69b4",
}

SIZES = {
    "極小 (65%)": 0.65,
    "小 (80%)": 0.80,
    "標準 (100%)": 1.00,
    "大 (115%)": 1.15,
    "特大 (130%)": 1.30,
}

DEFAULT_CONFIG = {
    "theme": "cat_mono",
    "visible_metrics": ["cpu"],
    "show_label": True,
    "interval_ms": 500,
    "color": "#ffffff",
    "icon_scale": 1.00,
}

DEFAULT_THEME_NAME = "default"
DEFAULT_MANIFEST = {
    "name": "白黒ねこ",
    "color": "currentColor",
    "sleep_threshold": 5.0,
}

DEFAULT_SVGS = {
    "frame_0.svg": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        'viewBox="0 0 24 24">'
        '<circle cx="8" cy="12" r="4" fill="currentColor"/>'
        '<circle cx="16" cy="12" r="4" fill="currentColor"/>'
        '<rect x="7" y="16" width="10" height="2" rx="1" fill="currentColor"/>'
        "</svg>"
    ),
    "frame_1.svg": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        'viewBox="0 0 24 24">'
        '<circle cx="8" cy="10" r="4" fill="currentColor"/>'
        '<circle cx="16" cy="14" r="4" fill="currentColor"/>'
        '<rect x="7" y="15" width="10" height="2" rx="1" fill="currentColor"/>'
        "</svg>"
    ),
    "sleep.svg": (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        'viewBox="0 0 24 24">'
        '<text x="12" y="17" font-size="14" text-anchor="middle" '
        'fill="currentColor">Z</text>'
        "</svg>"
    ),
}


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def ensure_private_dir(path: Path) -> Path:
    try:
        if path.is_symlink():
            return Path(tempfile.mkdtemp(prefix="running_cat_monitor_icons_"))
    except OSError:
        pass

    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError:
        return Path(tempfile.mkdtemp(prefix="running_cat_monitor_icons_"))

    try:
        st = path.stat()
        if st.st_uid != os.getuid() or (st.st_mode & 0o777) != 0o700:
            os.chmod(path, 0o700)
            st = path.stat()
        if st.st_uid != os.getuid() or (st.st_mode & 0o777) != 0o700:
            return Path(tempfile.mkdtemp(prefix="running_cat_monitor_icons_"))
    except OSError:
        return Path(tempfile.mkdtemp(prefix="running_cat_monitor_icons_"))

    return path


def is_relative_to(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def safe_theme_name(name: Any) -> Optional[str]:
    if not isinstance(name, str) or not name:
        return None
    if name != Path(name).name or name in (".", ".."):
        return None
    if "/" in name or "\\" in name:
        return None
    return name


def safe_child(root: Path, name: str) -> Optional[Path]:
    if not isinstance(name, str) or not name:
        return None
    if "/" in name or "\\" in name:
        return None
    try:
        root_resolved = root.resolve()
        child = (root_resolved / name).resolve()
    except OSError:
        return None
    if not is_relative_to(child, root_resolved):
        return None
    return child


def safe_theme_path(root: Path, name: str) -> Optional[Path]:
    clean = safe_theme_name(name)
    if not clean:
        return None
    try:
        root_resolved = root.resolve()
        target = (root_resolved / clean).resolve()
    except OSError:
        return None
    if not is_relative_to(target, root_resolved):
        return None
    return target


def sanitize_component(value: str) -> str:
    value = str(value)
    value = re.sub(r"[^A-Za-z0-9_.-]", "_", value)
    return value[:80] or "_"


def validate_color(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}", value):
        return value
    if value.lower() == "currentcolor":
        return "currentColor"
    return None


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        raw = {}

    if isinstance(raw, dict):
        theme = safe_theme_name(raw.get("theme"))
        if theme:
            cfg["theme"] = theme

        visible = raw.get("visible_metrics")
        if isinstance(visible, list):
            cfg["visible_metrics"] = [m for m in visible if isinstance(m, str) and m in METRICS]
        elif isinstance(raw.get("label_mode"), str):
            lm = raw["label_mode"]
            if lm == "all":
                cfg["visible_metrics"] = list(METRICS.keys())
            elif lm == "hidden":
                cfg["visible_metrics"] = []
            elif lm in METRICS:
                cfg["visible_metrics"] = [lm]

        if isinstance(raw.get("show_label"), bool):
            cfg["show_label"] = raw["show_label"]

        try:
            interval = int(raw.get("interval_ms", cfg["interval_ms"]))
            cfg["interval_ms"] = int(clamp(interval, 50, 1000))
        except Exception:
            pass

        color = validate_color(raw.get("color"))
        if color:
            cfg["color"] = color

        try:
            scale = float(raw.get("icon_scale", cfg["icon_scale"]))
            cfg["icon_scale"] = round(clamp(scale, 0.5, 1.5), 2)
        except Exception:
            pass

    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    try:
        if ensure_private_dir(CONFIG_DIR) != CONFIG_DIR:
            return
        tmp = CONFIG_DIR / ".config.json.tmp"
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, CONFIG_PATH)
        os.chmod(CONFIG_PATH, 0o600)
    except Exception as exc:
        print(f"config save failed: {exc}", file=sys.stderr)


def write_default_theme(target: Path) -> bool:
    try:
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(target, 0o700)
        except OSError:
            pass

        manifest_path = target / "manifest.json"
        manifest_path.write_text(
            json.dumps(DEFAULT_MANIFEST, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        try:
            os.chmod(manifest_path, 0o600)
        except OSError:
            pass

        for name, svg in DEFAULT_SVGS.items():
            path = target / name
            path.write_text(svg, encoding="utf-8")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        return True
    except OSError:
        return False


def ensure_default_theme() -> None:
    for root in SEARCH_DIRS:
        try:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            continue

        target = safe_theme_path(root, DEFAULT_THEME_NAME)
        if target is None:
            continue

        if target.is_dir() and load_frames(target):
            return

        write_default_theme(target)
        if load_frames(target):
            return

    try:
        cache_root = ensure_private_dir(ICON_CACHE_DIR)
        root = cache_root / "themes"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass

        target = safe_theme_path(root, DEFAULT_THEME_NAME)
        if target is not None:
            write_default_theme(target)
            if load_frames(target) and root not in SEARCH_DIRS:
                SEARCH_DIRS.append(root)
    except Exception:
        pass


def load_frames(theme_path: Path) -> List[Path]:
    frames: List[Tuple[int, Path]] = []
    try:
        entries = list(theme_path.iterdir())
    except OSError:
        return []

    for entry in entries:
        try:
            if not entry.is_file():
                continue
            m = re.fullmatch(r"frame_(\d+)\.(svg|png)", entry.name, re.IGNORECASE)
            if not m:
                continue
            path = safe_child(theme_path, entry.name)
            if path and path.is_file():
                frames.append((int(m.group(1)), path))
        except Exception:
            continue

    frames.sort(key=lambda x: x[0])
    return [path for _, path in frames]


def load_sleep(theme_path: Path) -> Optional[Path]:
    for fname in ("sleep.svg", "sleep.png"):
        path = safe_child(theme_path, fname)
        if path and path.is_file():
            return path
    return None


def load_manifest(theme_path: Path) -> Dict[str, Any]:
    name = theme_path.name
    color = "currentColor"
    threshold = 5.0

    manifest_path = safe_child(theme_path, "manifest.json")
    if manifest_path and manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if isinstance(data.get("name"), str) and data["name"].strip():
                    name = data["name"].strip()[:80]
                c = validate_color(data.get("color") or data.get("default_color"))
                if c:
                    color = c
                try:
                    threshold = clamp(float(data.get("sleep_threshold", 5.0)), 0.0, 100.0)
                except Exception:
                    pass
        except Exception:
            pass

    return {"name": name, "color": color, "sleep_threshold": threshold}


def scan_themes() -> List[Tuple[str, Path]]:
    themes: List[Tuple[str, Path]] = []
    seen = set()

    for root in SEARCH_DIRS:
        try:
            if not root.is_dir():
                continue
            entries = sorted(root.iterdir(), key=lambda p: p.name)
        except OSError:
            continue

        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                name = safe_theme_name(entry.name)
                if not name or name in seen:
                    continue
                path = safe_theme_path(root, name)
                if not path or not path.is_dir():
                    continue
                if not load_frames(path):
                    continue
                themes.append((name, path))
                seen.add(name)
            except Exception:
                continue

    return themes


def apply_color(svg: str, base_color: str, target_color: str) -> str:
    if not isinstance(svg, str):
        return ""
    if base_color and base_color.lower() != "currentcolor" and base_color != target_color:
        svg = svg.replace(base_color, target_color)
    svg = svg.replace("currentColor", target_color)
    return svg


def apply_scale(svg: str, scale: float) -> str:
    if not isinstance(svg, str) or abs(scale - 1.0) < 1e-3:
        return svg
    scale = clamp(float(scale), 0.5, 1.5)
    m = re.search(r'viewBox="([^"]+)"', svg)
    if not m:
        return svg
    parts = m.group(1).replace(",", " ").split()
    if len(parts) != 4:
        return svg
    try:
        x, y, w, h = (float(v) for v in parts)
    except ValueError:
        return svg
    nw, nh = w / scale, h / scale
    nx, ny = x + (w - nw) / 2.0, y + (h - nh) / 2.0
    new_vb = f'viewBox="{nx:.2f} {ny:.2f} {nw:.2f} {nh:.2f}"'
    return svg[:m.start()] + new_vb + svg[m.end():]


def import_theme_from_file(src_path: Path, theme_name: Optional[str] = None) -> str:
    if Image is None or ImageSequence is None:
        raise RuntimeError("Pillow (PIL) is required to import GIF/image themes")
    if not src_path.is_file():
        raise FileNotFoundError(f"File not found: {src_path}")
    if src_path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("Image file exceeds 20 MB limit")

    raw_name = theme_name or src_path.stem
    safe_name = sanitize_component(raw_name).strip("._") or "custom_gif"
    clean_name = safe_theme_name(safe_name)
    if not clean_name:
        raise ValueError("Invalid theme name")

    user_themes_dir = HOME / ".local/share/running_cat_monitor/themes"
    user_themes_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    target_dir = safe_theme_path(user_themes_dir, clean_name)
    if target_dir is None:
        raise ValueError("Invalid target theme directory")
    target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target_dir, 0o700)

    for old in target_dir.glob("frame_*.png"):
        try:
            old.unlink()
        except OSError:
            pass

    size = 64
    count = 0
    with Image.open(src_path) as im:
        for idx, frame in enumerate(ImageSequence.Iterator(im)):
            if idx >= 60:
                break
            rgba = frame.convert("RGBA")
            rgba.thumbnail((size, size), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ox = (size - rgba.width) // 2
            oy = (size - rgba.height) // 2
            canvas.paste(rgba, (ox, oy), rgba)
            out_frame = target_dir / f"frame_{idx}.png"
            canvas.save(out_frame, format="PNG")
            os.chmod(out_frame, 0o600)
            count += 1

    if count == 0:
        raise ValueError("No frames extracted from image")

    manifest_path = target_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps({"name": clean_name, "default_color": "currentColor", "sleep_threshold": 0.0}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(manifest_path, 0o600)
    return clean_name


def render_icon(
    theme_name: str,
    frame_path: Path,
    base_color: str,
    target_color: str,
    scale: float = 1.0,
) -> Optional[Path]:
    if not frame_path or not frame_path.is_file():
        return None

    try:
        if frame_path.stat().st_size > 10_000_000:
            return None
    except OSError:
        return None

    cache_root = ensure_private_dir(ICON_CACHE_DIR)
    scale_key = f"{clamp(float(scale), 0.5, 1.5):.2f}"
    icon_dir = (
        cache_root
        / "icons"
        / sanitize_component(theme_name)
        / sanitize_component(f"{target_color}_{scale_key}")
    )

    try:
        icon_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(icon_dir, 0o700)
        except OSError:
            pass
    except OSError:
        return None

    safe_name = sanitize_component(frame_path.name)
    out = icon_dir / safe_name
    try:
        if out.is_file() and out.stat().st_mtime >= frame_path.stat().st_mtime:
            return out
    except OSError:
        pass
    tmp = icon_dir / (safe_name + ".tmp")

    if frame_path.suffix.lower() == ".png":
        if Image is None:
            return frame_path
        try:
            canvas_sz = 64
            with Image.open(frame_path) as im:
                rgba = im.convert("RGBA")
                scaled_sz = max(16, int(round(canvas_sz * clamp(float(scale), 0.5, 1.5))))
                resized = rgba.resize((scaled_sz, scaled_sz), Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
                ox = (canvas_sz - scaled_sz) // 2
                oy = (canvas_sz - scaled_sz) // 2
                if scaled_sz <= canvas_sz:
                    canvas.paste(resized, (ox, oy), resized)
                else:
                    crop_x = (scaled_sz - canvas_sz) // 2
                    crop_y = (scaled_sz - canvas_sz) // 2
                    canvas = resized.crop((crop_x, crop_y, crop_x + canvas_sz, crop_y + canvas_sz))
                canvas.save(tmp, format="PNG")
                os.chmod(tmp, 0o600)
                os.replace(tmp, out)
                os.chmod(out, 0o600)
                return out
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            return frame_path

    try:
        svg = frame_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    svg = apply_color(svg, base_color, target_color)
    svg = apply_scale(svg, scale)

    try:
        tmp.write_text(svg, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, out)
        os.chmod(out, 0o600)
        return out
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return None


def get_cpu_percent() -> float:
    if psutil is None:
        return 0.0
    try:
        return float(psutil.cpu_percent(interval=None))
    except Exception:
        return 0.0


_TEMP_CACHE_TTL_S = 2.0
_TEMP_CACHE_TS = 0.0
_TEMP_CACHE_VAL: Optional[float] = None
_CORETEMP_PATH: Optional[Path] = None
_CORETEMP_SCANNED = False

_BAT_CACHE_TTL_S = 10.0
_BAT_CACHE_TS = 0.0
_BAT_CACHE_VAL: Tuple[Optional[float], str] = (None, "AC")


def _find_direct_cpu_temp_path() -> Optional[Path]:
    base = Path("/sys/class/hwmon")
    if not base.exists():
        return None
    for preferred_name in ("coretemp", "k10temp"):
        for d in sorted(base.glob("hwmon*")):
            try:
                if (d / "name").read_text(encoding="utf-8", errors="ignore").strip() != preferred_name:
                    continue
                for lf in sorted(d.glob("temp*_label")):
                    label = lf.read_text(encoding="utf-8", errors="ignore").strip()
                    if label in ("Package id 0", "Tctl", "Tdie"):
                        cand = Path(str(lf).replace("_label", "_input"))
                        if cand.exists():
                            return cand
                for tf in sorted(d.glob("temp*_input")):
                    return tf
            except OSError:
                continue
    return None


def get_cpu_temp() -> Optional[float]:
    global _TEMP_CACHE_TS, _TEMP_CACHE_VAL, _CORETEMP_PATH, _CORETEMP_SCANNED
    now = time.monotonic()
    if _TEMP_CACHE_TS > 0.0 and (now - _TEMP_CACHE_TS) < _TEMP_CACHE_TTL_S:
        return _TEMP_CACHE_VAL

    if not _CORETEMP_SCANNED:
        _CORETEMP_PATH = _find_direct_cpu_temp_path()
        _CORETEMP_SCANNED = True

    val: Optional[float] = None
    if _CORETEMP_PATH is not None:
        try:
            raw = _CORETEMP_PATH.read_text(encoding="utf-8", errors="ignore").strip()
            val = int(raw) / 1000.0
        except (OSError, ValueError):
            _CORETEMP_SCANNED = False
            _CORETEMP_PATH = None

    if val is None and psutil is not None:
        try:
            temps = psutil.sensors_temperatures()
            if temps:
                preferred = ("coretemp", "k10temp", "acpitz")
                for key in preferred:
                    entries = temps.get(key)
                    if not entries:
                        continue
                    for entry in entries:
                        if entry.current is not None:
                            val = float(entry.current)
                            break
                    if val is not None:
                        break
                if val is None:
                    for entries in temps.values():
                        for entry in entries:
                            if entry.current is not None:
                                val = float(entry.current)
                                break
                        if val is not None:
                            break
        except Exception:
            pass

    _TEMP_CACHE_VAL = val
    _TEMP_CACHE_TS = now
    return val


def get_battery_power() -> Tuple[Optional[float], str]:
    global _BAT_CACHE_TS, _BAT_CACHE_VAL
    now = time.monotonic()
    if _BAT_CACHE_TS > 0.0 and (now - _BAT_CACHE_TS) < _BAT_CACHE_TTL_S:
        return _BAT_CACHE_VAL

    result: Tuple[Optional[float], str] = (None, "AC")
    try:
        found = False
        for power_path in sorted(glob.glob("/sys/class/power_supply/BAT*/power_now")):
            try:
                value = int(Path(power_path).read_text().strip())
                status_path = Path(power_path).parent / "status"
                status = "Unknown"
                if status_path.exists():
                    status = Path(status_path).read_text().strip()
                result = (abs(value) / 1_000_000.0, status)
                found = True
                break
            except Exception:
                continue

        if not found:
            for status_path in sorted(glob.glob("/sys/class/power_supply/BAT*/status")):
                try:
                    result = (None, Path(status_path).read_text().strip())
                    break
                except Exception:
                    continue
    except Exception:
        pass

    _BAT_CACHE_VAL = result
    _BAT_CACHE_TS = now
    return result


def get_mem_percent() -> float:
    if psutil is None:
        return 0.0
    try:
        return float(psutil.virtual_memory().percent)
    except Exception:
        return 0.0


def compute_combined_load(
    visible: List[str],
    cpu: float,
    temp: Optional[float],
    power: Optional[float],
    power_status: str,
    mem: float,
) -> float:
    scores: List[float] = []
    for m in visible:
        if m == "cpu":
            scores.append(clamp(cpu, 0.0, 100.0))
        elif m == "mem":
            scores.append(clamp(mem, 0.0, 100.0))
        elif m == "temp" and temp is not None:
            scores.append(clamp((temp - 35.0) / 60.0 * 100.0, 0.0, 100.0))
        elif m == "power" and power is not None and power_status == "Discharging":
            scores.append(clamp((power - 4.0) / 31.0 * 100.0, 0.0, 100.0))
    if not scores:
        return clamp(cpu, 0.0, 100.0)
    return sum(scores) / len(scores)


def format_metrics_label(
    visible: List[str],
    cpu: float,
    temp: Optional[float],
    power: Optional[float],
    power_status: str,
    mem: float,
) -> str:
    if not visible:
        return ""
    multi = len(visible) > 1
    parts: List[str] = []
    for m in METRICS:
        if m not in visible:
            continue
        if m == "cpu":
            parts.append(f"{cpu:.0f}%")
        elif m == "temp":
            parts.append((f"!{temp:.0f}℃" if temp >= 85 else f"{temp:.0f}℃") if temp is not None else "N/A")
        elif m == "power":
            parts.append("AC" if (power is None or power_status != "Discharging") else f"{power:.1f}W")
        elif m == "mem":
            parts.append(f"M{mem:.0f}%" if multi else f"{mem:.0f}%")
    return " ".join(parts)


class RunningCatMonitor:
    def __init__(self) -> None:
        desktop = (
            os.environ.get("XDG_CURRENT_DESKTOP", "")
            + " "
            + os.environ.get("XDG_SESSION_DESKTOP", "")
        ).lower()
        use_xapp = XApp is not None and any(d in desktop for d in ("cinnamon", "x-cinnamon", "mate", "xfce"))
        if not use_xapp and AppIndicator is None:
            if XApp is not None:
                use_xapp = True
            else:
                raise RuntimeError("AyatanaAppIndicator3/AppIndicator3/XApp is unavailable")

        self.config = load_config()
        self.running = True
        self.timeout_id: Optional[int] = None
        self.frame_index = 0
        self.cpu = 0.0
        self.load_score = 0.0

        if psutil is not None:
            try:
                psutil.cpu_percent(interval=None)
            except Exception:
                pass

        ensure_default_theme()
        self.themes = scan_themes()
        if not self.themes:
            raise RuntimeError("No usable theme found")

        self.theme_name, self.theme_path = self._resolve_theme(self.config["theme"])
        self.manifest = load_manifest(self.theme_path)
        self.frames = load_frames(self.theme_path)
        self.sleep_path = load_sleep(self.theme_path)
        if not self.frames:
            raise RuntimeError("Selected theme has no frame_*.svg")

        self.visible_metrics: List[str] = list(self.config.get("visible_metrics", ["cpu"]))
        self.show_label: bool = bool(self.config.get("show_label", True))
        self.color = self.config["color"]
        self.icon_scale = float(self.config.get("icon_scale", 1.0))

        self.settings_win: Optional[Gtk.Window] = None
        self._syncing_ui = False
        self._boost_until = 0.0
        self._last_icon_dir: Optional[Path] = None

        self.menu = Gtk.Menu()
        self._build_menu()

        self.xapp_icon = None
        self.indicator = None
        if use_xapp and XApp is not None:
            self.xapp_icon = XApp.StatusIcon()
            self.xapp_icon.set_name(APP_ID)
            self.xapp_icon.set_primary_menu(self.menu)
            self.xapp_icon.set_secondary_menu(self.menu)
            self.xapp_icon.set_visible(True)
        else:
            self.indicator = AppIndicator.Indicator.new(
                APP_ID,
                "application-x-executable",
                AppIndicator.IndicatorCategory.APPLICATION_STATUS,
            )
            self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
            self.indicator.set_menu(self.menu)

        self.update_icon()
        self._schedule_next()

    def _resolve_theme(self, name: str) -> Tuple[str, Path]:
        clean = safe_theme_name(name)
        for theme_name, theme_path in self.themes:
            if clean and theme_name == clean:
                return theme_name, theme_path
        return self.themes[0]

    def _menu_label(self, text: str, active: bool) -> str:
        return ("✓ " if active else "") + text

    def _build_menu(self) -> None:
        self.theme_menu = Gtk.Menu()
        self.theme_items: List[Gtk.MenuItem] = []
        self.color_menu = Gtk.Menu()
        self.color_items: List[Gtk.MenuItem] = []
        self.size_menu = Gtk.Menu()
        self.size_items: List[Gtk.MenuItem] = []
        self.label_menu = Gtk.Menu()
        self.label_items: List[Gtk.MenuItem] = []

        settings_item = Gtk.MenuItem(label="設定...")
        settings_item.connect("activate", self.open_settings_window)
        self.menu.append(settings_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="終了")
        quit_item.connect("activate", self.quit)
        self.menu.append(quit_item)

        self.menu.show_all()

    def _populate_themes(self) -> None:
        for item in self.theme_items:
            self.theme_menu.remove(item)
        self.theme_items = []

        for name, _ in self.themes:
            item = Gtk.MenuItem(label=self._menu_label(name, name == self.theme_name))
            item.connect("activate", lambda w, n=name: self.set_theme(n))
            self.theme_menu.append(item)
            self.theme_items.append(item)

        self.theme_menu.show_all()

    def _populate_colors(self) -> None:
        for item in self.color_items:
            self.color_menu.remove(item)
        self.color_items = []
        self.color_list = list(COLORS.items())

        for label, color in self.color_list:
            item = Gtk.MenuItem(label=self._menu_label(label, color == self.color))
            item.connect("activate", lambda w, c=color: self.set_color(c))
            self.color_menu.append(item)
            self.color_items.append(item)

        self.color_menu.show_all()

    def _populate_sizes(self) -> None:
        for item in self.size_items:
            self.size_menu.remove(item)
        self.size_items = []
        self.size_list = list(SIZES.items())

        for label, scale in self.size_list:
            item = Gtk.MenuItem(label=self._menu_label(label, abs(scale - self.icon_scale) < 1e-2))
            item.connect("activate", lambda w, s=scale: self.set_size(s))
            self.size_menu.append(item)
            self.size_items.append(item)

        self.size_menu.show_all()

    def _populate_labels(self) -> None:
        for item in self.label_items:
            self.label_menu.remove(item)
        self.label_items = []
        self.label_list = list(METRICS.items())

        for key, label in self.label_list:
            item = Gtk.CheckMenuItem(label=label)
            item.set_active(key in self.visible_metrics)
            item.connect("toggled", lambda w, k=key: self.toggle_metric(k, w.get_active()))
            self.label_menu.append(item)
            self.label_items.append(item)

        self.label_menu.show_all()

    def _update_menu_labels(self) -> None:
        for item, (name, _) in zip(self.theme_items, self.themes):
            item.set_label(self._menu_label(name, name == self.theme_name))

        for item, (label, color) in zip(self.color_items, getattr(self, "color_list", [])):
            item.set_label(self._menu_label(label, color == self.color))

        for item, (label, scale) in zip(self.size_items, getattr(self, "size_list", [])):
            item.set_label(self._menu_label(label, abs(scale - self.icon_scale) < 1e-2))

    def set_theme(self, name: str) -> None:
        clean = safe_theme_name(name)
        if not clean:
            return

        found = None
        for theme_name, theme_path in self.themes:
            if theme_name == clean:
                found = (theme_name, theme_path)
                break
        if not found:
            return

        theme_name, theme_path = found
        frames = load_frames(theme_path)
        if not frames:
            return

        self.theme_name = theme_name
        self.theme_path = theme_path
        self.manifest = load_manifest(theme_path)
        self.frames = frames
        self.sleep_path = load_sleep(theme_path)
        self.frame_index = 0
        self.config["theme"] = theme_name
        save_config(self.config)

        self.update_icon()
        self._schedule_next()
        self._update_menu_labels()

    def set_color(self, color: str) -> None:
        clean = validate_color(color)
        if not clean:
            return
        self.color = clean
        self.config["color"] = clean
        save_config(self.config)
        self.update_icon()
        self._update_menu_labels()

    def set_size(self, scale: float) -> None:
        clean = round(clamp(float(scale), 0.5, 1.5), 2)
        self.icon_scale = clean
        self.config["icon_scale"] = clean
        save_config(self.config)
        self.update_icon()
        self._update_menu_labels()

    def _sync_menu_checks(self) -> None:
        self._syncing_ui = True
        try:
            for item, (key, _) in zip(self.label_items, getattr(self, "label_list", [])):
                if isinstance(item, Gtk.CheckMenuItem):
                    item.set_active(key in self.visible_metrics)
        finally:
            self._syncing_ui = False

    def open_settings_window(self, *_args: Any) -> None:
        if self.settings_win is not None:
            self.settings_win.present()
            return

        win = Gtk.Window(title="走る猫モニター 設定")
        win.set_default_size(340, 360)
        win.set_border_width(14)
        win.set_resizable(False)
        win.set_keep_above(True)
        win.set_position(Gtk.WindowPosition.CENTER)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        win.add(vbox)

        show_cb = Gtk.CheckButton(label="パネルに数値を表示する (ON/OFF)")
        show_cb.set_active(self.show_label)
        show_cb.connect("toggled", lambda w: self.set_show_label(w.get_active()))
        vbox.pack_start(show_cb, False, False, 0)

        lbl_m = Gtk.Label(label="対象・表示項目（複数選択可・平均速度連動）")
        lbl_m.set_xalign(0.0)
        vbox.pack_start(lbl_m, False, False, 0)

        for key, text in METRICS.items():
            cb = Gtk.CheckButton(label=text)
            cb.set_active(key in self.visible_metrics)
            cb.connect("toggled", lambda w, k=key: self.toggle_metric(k, w.get_active()))
            vbox.pack_start(cb, False, False, 0)

        vbox.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

        lbl_t = Gtk.Label(label="テーマ")
        lbl_t.set_xalign(0.0)
        vbox.pack_start(lbl_t, False, False, 0)
        theme_combo = Gtk.ComboBoxText()
        for idx, (tname, _) in enumerate(self.themes):
            theme_combo.append_text(tname)
            if tname == self.theme_name:
                theme_combo.set_active(idx)
        theme_combo.connect("changed", lambda w: self.set_theme(w.get_active_text() or ""))
        vbox.pack_start(theme_combo, False, False, 0)

        import_btn = Gtk.Button(label="GIF / 画像からテーマ追加...")
        import_btn.connect("clicked", lambda *_: self._on_import_gif_clicked(win, theme_combo))
        vbox.pack_start(import_btn, False, False, 0)

        lbl_c = Gtk.Label(label="アイコン色")
        lbl_c.set_xalign(0.0)
        vbox.pack_start(lbl_c, False, False, 0)
        color_combo = Gtk.ComboBoxText()
        color_entries = list(COLORS.items())
        for idx, (clabel, cval) in enumerate(color_entries):
            color_combo.append_text(clabel)
            if cval == self.color:
                color_combo.set_active(idx)
        color_combo.connect(
            "changed",
            lambda w: self.set_color(COLORS.get(w.get_active_text() or "", self.color)),
        )
        vbox.pack_start(color_combo, False, False, 0)

        lbl_s = Gtk.Label(label="アイコン大きさ")
        lbl_s.set_xalign(0.0)
        vbox.pack_start(lbl_s, False, False, 0)
        size_combo = Gtk.ComboBoxText()
        size_entries = list(SIZES.items())
        for idx, (slabel, sval) in enumerate(size_entries):
            size_combo.append_text(slabel)
            if abs(sval - self.icon_scale) < 1e-2:
                size_combo.set_active(idx)
        size_combo.connect(
            "changed",
            lambda w: self.set_size(SIZES.get(w.get_active_text() or "", self.icon_scale)),
        )
        vbox.pack_start(size_combo, False, False, 0)

        boost_btn = Gtk.Button(label="3秒 全力疾走テスト (100%負荷)")
        boost_btn.connect("clicked", lambda *_: self.trigger_boost(3.0))
        vbox.pack_end(boost_btn, False, False, 0)

        close_btn = Gtk.Button(label="閉じる")
        close_btn.connect("clicked", lambda *_: win.destroy())
        vbox.pack_end(close_btn, False, False, 0)

        self.status_lbl = Gtk.Label(label=f"現在の総合負荷: {self.load_score:.1f}% / 間隔: {self._compute_interval()} ms")
        self.status_lbl.set_xalign(0.0)
        vbox.pack_end(self.status_lbl, False, False, 4)

        def _on_destroy(*_a: Any) -> None:
            self.settings_win = None
            self.status_lbl = None

        win.connect("destroy", _on_destroy)
        win.show_all()
        self.settings_win = win

    def _on_import_gif_clicked(self, parent: Gtk.Window, theme_combo: Gtk.ComboBoxText) -> None:
        dlg = Gtk.FileChooserDialog(
            title="アニメーションGIF・画像を選択",
            parent=parent,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("GIF / 画像 (gif, png, webp)")
        for pat in ("*.gif", "*.GIF", "*.png", "*.PNG", "*.webp", "*.WEBP"):
            flt.add_pattern(pat)
        dlg.add_filter(flt)

        resp = dlg.run()
        chosen = dlg.get_filename()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK or not chosen:
            return

        try:
            new_name = import_theme_from_file(Path(chosen))
        except Exception as exc:
            err = Gtk.MessageDialog(
                transient_for=parent,
                flags=0,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.OK,
                text=f"テーマ追加に失敗しました: {exc}",
            )
            err.run()
            err.destroy()
            return

        self.themes = scan_themes()
        self._populate_themes()
        theme_combo.remove_all()
        for idx, (tname, _) in enumerate(self.themes):
            theme_combo.append_text(tname)
            if tname == new_name:
                theme_combo.set_active(idx)
        self.set_theme(new_name)

    def set_show_label(self, active: bool) -> None:
        self.show_label = bool(active)
        self.config["show_label"] = self.show_label
        save_config(self.config)
        self._set_panel_label("" if not self.show_label else format_metrics_label(
            self.visible_metrics, self.cpu, get_cpu_temp(), *get_battery_power(), get_mem_percent()
        ))

    def _set_panel_label(self, label: str) -> None:
        if self.xapp_icon is not None:
            self.xapp_icon.set_label(label)
        elif self.indicator is not None:
            self.indicator.set_label(label, "")

    def toggle_metric(self, key: str, active: bool) -> None:
        if self._syncing_ui or key not in METRICS:
            return
        if active and key not in self.visible_metrics:
            self.visible_metrics.append(key)
        elif not active and key in self.visible_metrics:
            self.visible_metrics.remove(key)
        self.config["visible_metrics"] = list(self.visible_metrics)
        save_config(self.config)
        self._sync_menu_checks()

    def trigger_boost(self, seconds: float = 3.0) -> None:
        import time
        self._boost_until = time.monotonic() + max(0.5, float(seconds))
        self.load_score = 100.0
        self._schedule_next()

    def _compute_interval(self) -> int:
        import time
        if time.monotonic() < getattr(self, "_boost_until", 0.0):
            return 45
        try:
            base = int(self.config.get("interval_ms", 500))
        except Exception:
            base = 500
        base = int(clamp(base, 80, 1000))
        load = clamp(self.load_score, 0.0, 100.0)
        ratio = (load / 100.0) ** 0.55
        return int(max(45, base - (base - 45) * ratio))

    def update_icon(self) -> None:
        if not self.frames:
            return

        threshold = float(self.manifest.get("sleep_threshold", 5.0))
        use_sleep = bool(self.sleep_path and self.load_score < threshold)

        if use_sleep:
            src = self.sleep_path
        else:
            src = self.frames[self.frame_index % len(self.frames)]
            self.frame_index = (self.frame_index + 1) % len(self.frames)

        icon = render_icon(
            self.theme_name,
            src,
            str(self.manifest.get("color", "currentColor")),
            self.color,
            self.icon_scale,
        )
        if not icon:
            return

        if self.xapp_icon is not None:
            try:
                self.xapp_icon.set_icon_name(str(icon))
            except Exception as exc:
                print(f"xapp icon update failed: {exc}", file=sys.stderr)
            return

        if getattr(self, "_last_icon_dir", None) != icon.parent:
            try:
                self.indicator.set_icon_theme_path(str(icon.parent))
                self._last_icon_dir = icon.parent
            except Exception:
                pass

        try:
            self.indicator.set_icon_full(
                str(icon),
                str(self.manifest.get("name", self.theme_name)),
            )
        except Exception as exc:
            print(f"icon update failed: {exc}", file=sys.stderr)

    def _schedule_next(self) -> None:
        if self.timeout_id is not None:
            try:
                GLib.source_remove(self.timeout_id)
            except Exception:
                pass
            self.timeout_id = None

        if not self.running:
            return

        try:
            self.timeout_id = GLib.timeout_add(self._compute_interval(), self._on_timeout)
        except Exception as exc:
            print(f"timer failed: {exc}", file=sys.stderr)
            self.running = False

    def _on_timeout(self) -> bool:
        self.timeout_id = None
        if not self.running:
            return False

        try:
            import time
            self.cpu = get_cpu_percent()
            temp = get_cpu_temp()
            power, power_status = get_battery_power()
            mem = get_mem_percent()
            if time.monotonic() < getattr(self, "_boost_until", 0.0):
                self.load_score = 100.0
            else:
                self.load_score = compute_combined_load(
                    self.visible_metrics, self.cpu, temp, power, power_status, mem
                )
            label = (
                format_metrics_label(
                    self.visible_metrics, self.cpu, temp, power, power_status, mem
                )
                if self.show_label
                else ""
            )
            self._set_panel_label(label)
            self.update_icon()
            if getattr(self, "status_lbl", None) is not None:
                self.status_lbl.set_text(
                    f"現在の総合負荷: {self.load_score:.1f}% / 間隔: {self._compute_interval()} ms"
                )
        except Exception as exc:
            print(f"update failed: {exc}", file=sys.stderr)
        finally:
            if self.running:
                self._schedule_next()

        return False

    def quit(self, *_args: Any) -> None:
        self.running = False
        if self.timeout_id is not None:
            try:
                GLib.source_remove(self.timeout_id)
            except Exception:
                pass
            self.timeout_id = None
        try:
            Gtk.main_quit()
        except Exception:
            pass


def main() -> int:
    try:
        Gtk.init()
    except Exception as exc:
        print(f"GTK init failed: {exc}", file=sys.stderr)
        return 1

    try:
        app = RunningCatMonitor()
    except Exception as exc:
        print(f"startup failed: {exc}", file=sys.stderr)
        return 1

    try:
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, app.quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, app.quit)
    except Exception:
        pass

    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
