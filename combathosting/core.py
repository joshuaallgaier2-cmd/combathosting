"""CombatHosting core: everything that isn't UI. Works on Windows, macOS and Linux."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psutil

from . import __version__, APP_NAME, REPO_SLUG

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = not IS_WIN and not IS_MAC
OS_LABEL = "Windows" if IS_WIN else ("macOS" if IS_MAC else "Linux")
UA = f"CombatHosting/{__version__} ({OS_LABEL})"
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW


# ---------------------------------------------------------------- paths
def config_dir() -> Path:
    if os.environ.get("COMBATHOSTING_CONFIG_DIR"):
        return Path(os.environ["COMBATHOSTING_CONFIG_DIR"])
    if IS_WIN:
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.json"


def default_root() -> Path:
    return Path.home() / APP_NAME


def log_error(msg: str) -> None:
    try:
        config_dir().mkdir(parents=True, exist_ok=True)
        with open(config_dir() / "error.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
    except Exception:
        pass


# ---------------------------------------------------------------- http
def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


SSL_CTX = _ssl_ctx()


def http_get(url: str, timeout: int = 30, headers: dict | None = None) -> bytes:
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return r.read()


def get_json(url: str, timeout: int = 30, headers: dict | None = None):
    return json.loads(http_get(url, timeout, headers).decode("utf-8"))


def download(url: str, dest: Path, label: str = "Downloading", progress: dict | None = None) -> Path:
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as r:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        last = 0.0
        with open(part, "wb") as f:
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress is not None and time.time() - last > 0.2:
                    last = time.time()
                    if total:
                        progress["progress"] = int(100 * done / total)
                        progress["status"] = f"{label}  ({done / 1048576:.1f} / {total / 1048576:.1f} MB)"
                    else:
                        progress["progress"] = -1
                        progress["status"] = f"{label}  ({done / 1048576:.1f} MB)"
    os.replace(part, dest)
    if progress is not None:
        progress["progress"] = 100
    return dest


# ---------------------------------------------------------------- app config
@dataclass
class AppConfig:
    root_folder: str = ""
    linked: list = field(default_factory=list)  # [{"path":..., "name":...}]
    check_updates: bool = True
    last_server: str = ""
    skip_version: str = ""

    @classmethod
    def load(cls) -> "AppConfig":
        c = cls()
        p = config_path()
        if p.exists():
            try:
                j = json.loads(p.read_text(encoding="utf-8-sig"))
                c.root_folder = j.get("RootFolder", "") or ""
                c.linked = [{"path": x.get("Path", ""), "name": x.get("Name", "")} for x in j.get("Linked", []) if x and x.get("Path")]
                c.check_updates = bool(j.get("CheckUpdates", True))
                c.last_server = j.get("LastServer", "") or ""
                c.skip_version = j.get("SkipVersion", "") or ""
            except Exception as e:
                log_error(f"config read failed: {e}")
        return c

    def save(self) -> None:
        try:
            config_dir().mkdir(parents=True, exist_ok=True)
            j = {"RootFolder": self.root_folder, "Linked": [{"Path": x["path"], "Name": x["name"]} for x in self.linked],
                 "CheckUpdates": self.check_updates, "LastServer": self.last_server, "SkipVersion": self.skip_version,
                 "AppVersion": __version__}
            config_path().write_text(json.dumps(j, indent=2), encoding="utf-8")
        except Exception as e:
            log_error(f"config save failed: {e}")


# ---------------------------------------------------------------- server.properties
def _unescape(v: str) -> str:
    out, i = [], 0
    while i < len(v):
        ch = v[i]
        if ch == "\\" and i + 1 < len(v):
            n = v[i + 1]
            if n == "u" and i + 5 < len(v):
                try:
                    out.append(chr(int(v[i + 2:i + 6], 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
            out.append({"t": "\t", "n": "\n"}.get(n, n))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _escape(v: str) -> str:
    out = []
    for ch in v:
        if ch == "\\":
            out.append("\\\\")
        elif ord(ch) < 32 or ord(ch) > 126:
            out.append("\\u%04X" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def read_props(d: Path) -> dict:
    h = {}
    f = Path(d) / "server.properties"
    if f.exists():
        for line in f.read_text(encoding="latin-1").splitlines():
            t = line.lstrip()
            if not t or t[0] in "#!":
                continue
            idx = line.find("=")
            if idx < 1:
                continue
            h[line[:idx].strip()] = _unescape(line[idx + 1:])
    return h


def save_props(d: Path, changes: dict) -> None:
    f = Path(d) / "server.properties"
    lines = f.read_text(encoding="latin-1").splitlines() if f.exists() else []
    done, out = set(), []
    for line in lines:
        t = line.lstrip()
        idx = line.find("=")
        if t and not t.startswith("#") and idx > 0:
            k = line[:idx].strip()
            if k in changes:
                out.append(f"{k}={_escape(str(changes[k]))}")
                done.add(k)
                continue
        out.append(line)
    for k, v in changes.items():
        if k not in done:
            out.append(f"{k}={_escape(str(v))}")
    f.write_text("\n".join(out) + "\n", encoding="latin-1")


# ---------------------------------------------------------------- per-server settings
SRV_DEFAULTS = {"MinRamGB": 2, "MaxRamGB": 4, "JavaPath": "", "RequiredJava": 0, "AutoBackup": False,
                "BackupIntervalMin": 60, "BackupKeep": 10}


def read_srv_config(d: Path) -> dict:
    c = dict(SRV_DEFAULTS)
    for name in ("combathosting.json", "controlpanel.json"):  # controlpanel.json = older control window
        p = Path(d) / name
        if p.exists():
            try:
                j = json.loads(p.read_text(encoding="utf-8-sig"))
                for k in c:
                    if k in j and j[k] not in (None, ""):
                        c[k] = j[k]
            except Exception:
                pass
            break
    c["MinRamGB"] = int(c["MinRamGB"]); c["MaxRamGB"] = int(c["MaxRamGB"]); c["RequiredJava"] = int(c["RequiredJava"])
    c["AutoBackup"] = bool(c["AutoBackup"]); c["BackupIntervalMin"] = max(5, int(c["BackupIntervalMin"]))
    c["BackupKeep"] = max(1, int(c["BackupKeep"])); c["JavaPath"] = str(c["JavaPath"] or "")
    c["MinRamGB"] = min(c["MinRamGB"], c["MaxRamGB"])
    return c


# ---------------------------------------------------------------- Java
_java_cache: dict = {}


def java_info(cmd: str):
    """Return {"exe": real java binary, "major": int} or None."""
    if cmd in _java_cache:
        return _java_cache[cmd]
    res = None
    try:
        p = subprocess.run([cmd, "-XshowSettings:properties", "-version"], capture_output=True, text=True,
                           timeout=20, creationflags=NO_WINDOW, errors="replace")
        txt = (p.stderr or "") + "\n" + (p.stdout or "")
        home = re.search(r"^\s*java\.home = (.+?)\s*$", txt, re.M)
        spec = re.search(r"^\s*java\.specification\.version = (.+?)\s*$", txt, re.M)
        if spec:
            s = spec.group(1)
            major = int(s.split(".")[1]) if s.startswith("1.") else int(s.split(".")[0])
            exe = cmd
            if home:
                cand = Path(home.group(1)) / "bin" / ("java.exe" if IS_WIN else "java")
                if cand.exists():
                    exe = str(cand)
            res = {"exe": exe, "major": major}
    except Exception:
        res = None
    _java_cache[cmd] = res
    return res


def clear_java_cache():
    _java_cache.clear()


def system_java_candidates() -> list:
    c = []
    if os.environ.get("JAVA_HOME"):
        c.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / ("java.exe" if IS_WIN else "java")))
    w = shutil.which("java")
    if w:
        c.append(w)
    if IS_MAC and Path("/usr/libexec/java_home").exists():
        try:
            h = subprocess.run(["/usr/libexec/java_home"], capture_output=True, text=True, timeout=10).stdout.strip()
            if h:
                c.append(str(Path(h) / "bin" / "java"))
        except Exception:
            pass
    seen, out = set(), []
    for x in c:
        if x not in seen and Path(x).exists():
            seen.add(x); out.append(x)
    return out


def _runtime_java_bin(folder: Path) -> Path | None:
    for cand in (folder / "bin" / ("java.exe" if IS_WIN else "java"), folder / "Contents" / "Home" / "bin" / "java"):
        if cand.exists():
            return cand
    return None


def runtime_javas(root: str) -> list:
    out = []
    rt = Path(root) / "_runtime"
    if rt.is_dir():
        for d in rt.iterdir():
            m = re.match(r"^jre-(\d+)$", d.name)
            if m and d.is_dir():
                b = _runtime_java_bin(d)
                if b:
                    out.append({"exe": str(b), "major": int(m.group(1))})
    return sorted(out, key=lambda x: x["major"])


def java_fits(major: int, need: int) -> bool:
    if need <= 0:
        return True
    if need <= 8:  # Java-8-era Minecraft: use Java 8-16
        return 8 <= major <= 16
    return major >= need


def find_java(root: str, need: int):
    for c in system_java_candidates():
        i = java_info(c)
        if i and java_fits(i["major"], need):
            return i
    for r in runtime_javas(root):
        if java_fits(r["major"], need):
            return r
    return None


def install_java(root: str, need: int, progress: dict | None = None) -> dict:
    """Download Eclipse Temurin (Adoptium) for this OS into <root>/_runtime/jre-<need>."""
    rt = Path(root) / "_runtime"
    rt.mkdir(parents=True, exist_ok=True)
    os_name = "windows" if IS_WIN else ("mac" if IS_MAC else "linux")
    m = platform.machine().lower()
    arch = "aarch64" if m in ("arm64", "aarch64") else "x64"
    ext = ".zip" if IS_WIN else ".tar.gz"
    arc = rt / f"java-{need}{ext}"
    err = ""
    for kind in ("jre", "jdk"):
        try:
            download(f"https://api.adoptium.net/v3/binary/latest/{need}/ga/{os_name}/{arch}/{kind}/hotspot/normal/eclipse",
                     arc, f"Downloading Java {need}", progress)
            break
        except Exception as e:
            err = str(e)
    else:
        raise RuntimeError(f"Couldn't download Java {need} ({err})")
    if progress is not None:
        progress["status"] = f"Unpacking Java {need}..."; progress["progress"] = -1
    tmp = rt / f"tmp-{need}"
    shutil.rmtree(tmp, ignore_errors=True)
    if IS_WIN:
        with zipfile.ZipFile(arc) as z:
            z.extractall(tmp)
    else:
        with tarfile.open(arc) as t:
            try:
                t.extractall(tmp, filter="tar")
            except TypeError:
                t.extractall(tmp)
    inner = next(p for p in tmp.iterdir() if p.is_dir())
    dest = rt / f"jre-{need}"
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(str(inner), str(dest))
    shutil.rmtree(tmp, ignore_errors=True)
    arc.unlink(missing_ok=True)
    b = _runtime_java_bin(dest)
    if not b:
        raise RuntimeError("Java was downloaded but java wasn't found inside it")
    if not IS_WIN:
        os.chmod(b, 0o755)
    clear_java_cache()
    return {"exe": str(b), "major": need}


# ---------------------------------------------------------------- network helpers
def local_ips() -> list:
    """[(label, ip)] for addresses friends can use."""
    out, ts = [], None
    skip = ("vethernet", "docker", "br-", "veth", "virbr", "vmnet", "vbox", "loopback", "lo", "awdl", "llw", "zt")
    try:
        for name, addrs in psutil.net_if_addrs().items():
            low = name.lower()
            for a in addrs:
                if a.family != socket.AF_INET:
                    continue
                ip = a.address
                if ip.startswith("127.") or ip.startswith("169.254"):
                    continue
                parts = [int(x) for x in ip.split(".")]
                if parts[0] == 100 and 64 <= parts[1] <= 127 or "tailscale" in low:
                    ts = ts or ip
                    continue
                if any(low.startswith(s) for s in skip):
                    continue
                out.append(("Same network", ip))
    except Exception:
        pass
    out.sort(key=lambda x: (not x[1].startswith("192.168."), x[1]))
    if ts:
        out.append(("Tailscale", ts))
    if not out:
        out.append(("This computer", "localhost"))
    return out


def port_free(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if IS_WIN and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def port_owner(port: int) -> str:
    """Name of the program listening on a TCP port (e.g. 'java.exe (PID 1234)'), or '' when unknown."""
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                try:
                    return f"{psutil.Process(c.pid).name()} (PID {c.pid})"
                except psutil.Error:
                    return f"another program (PID {c.pid})"
    except Exception:
        pass
    return ""


def parse_port(value):
    """Whole number 1-65535 from text/int, else None."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 65535 else None


def next_free_port(start: int, used: dict, skip_bind: bool = False) -> int:
    """First port after `start` that isn't configured for another server and can be bound on this computer."""
    for p in list(range(max(1, start + 1), 65536)) + list(range(1024, max(1025, start))):
        if p not in used and (skip_bind or port_free(p)):
            return p
    return start


def port_problem(port, used: dict, props: dict | None = None, skip_bind: bool = False) -> str:
    """Why `port` can't be used for a server ("" = fine). `used` maps port -> name of the CombatHosting server that has it."""
    n = parse_port(port)
    if n is None:
        return "The port must be a whole number from 1 to 65535."
    if n in used:
        return f"Port {n} is already set for your server '{used[n]}'."
    if props and str(props.get("enable-rcon", "")).lower() == "true" and str(props.get("rcon.port", "")).strip() == str(n):
        return f"Port {n} is this server's RCON port. Pick a different game port."
    if not skip_bind and not port_free(n):
        who = port_owner(n)
        return f"Port {n} is already in use on this computer by {who or 'another program'}."
    return ""


def set_server_port(d, port: int) -> None:
    """Write server-port to server.properties. query.port is moved along when it followed the old game port."""
    d = Path(d)
    props = read_props(d)
    changes = {"server-port": str(int(port))}
    old = props.get("server-port", "25565").strip()
    if "query.port" in props and props["query.port"].strip() in (old, ""):
        changes["query.port"] = str(int(port))
    save_props(d, changes)


# ---------------------------------------------------------------- server process
class ServerProcess:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lines: "queue.Queue[str]" = queue.Queue()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, java: str, args: list, cwd: str):
        self.lines = queue.Queue()
        q = self.lines
        self.proc = subprocess.Popen([java] + args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW, bufsize=0)
        p = self.proc

        def reader():
            try:
                for raw in iter(p.stdout.readline, b""):
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not line.startswith("WARNING:"):
                        q.put(line)
            except Exception:
                pass
        threading.Thread(target=reader, daemon=True).start()

    def send(self, cmd: str):
        if self.running:
            try:
                self.proc.stdin.write((cmd + "\n").encode("utf-8"))
                self.proc.stdin.flush()
            except Exception:
                pass

    def kill(self):
        try:
            if self.proc:
                self.proc.kill()
        except Exception:
            pass


def is_java_proc(p: psutil.Process) -> bool:
    try:
        return "java" in p.name().lower()
    except Exception:
        return False


def resolve_stat_pid(pid: int) -> int:
    """Some Windows 'java' launchers start the real JVM as a child; measure that one."""
    try:
        for c in psutil.Process(pid).children():
            if is_java_proc(c):
                return c.pid
    except Exception:
        pass
    return pid


# ---------------------------------------------------------------- server state
SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-()]{0,39}$")


def valid_server_name(n: str) -> bool:
    return bool(SERVER_NAME_RE.match(n)) and not n.endswith(" ")


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _is_inside(child, parent) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def folder_in_use(folder) -> str:
    """Why a server folder can't safely be moved right now ("" = looks idle).
    Checks the server.pid marker and any Java process whose working folder, command line or open files are in the folder."""
    folder = Path(folder)
    pf = folder / "server.pid"
    try:
        if pf.exists():
            lines = pf.read_text(encoding="utf-8-sig", errors="replace").split()
            pid = int(lines[0]) if lines and lines[0].isdigit() else 0
            if pid > 0 and psutil.pid_exists(pid):
                p = psutil.Process(pid)
                if is_java_proc(p) and p.create_time() <= pf.stat().st_mtime + 15:
                    return f"A Java server is running from this folder (PID {pid})."
    except Exception:
        pass
    key = _norm(folder)
    for p in psutil.process_iter():
        try:
            if not is_java_proc(p):
                continue
            try:
                if _is_inside(p.cwd(), folder):
                    return f"A Java process (PID {p.pid}) is running in this folder."
            except (psutil.AccessDenied, OSError):
                pass
            try:
                if any(key in _norm(a) or key in os.path.normcase(a) for a in p.cmdline()):
                    return f"A Java process (PID {p.pid}) is using files from this folder."
            except (psutil.AccessDenied, OSError):
                pass
            try:
                if any(_is_inside(f.path, folder) for f in p.open_files()):
                    return f"A Java process (PID {p.pid}) has files open in this folder."
            except (psutil.AccessDenied, OSError):
                pass
        except psutil.Error:
            continue
    return ""


def unique_folder_name(root, base: str) -> str:
    """'Name' if free in root, else 'Name (2)', 'Name (3)', ... (kept within the 40 character name limit)."""
    root = Path(root)
    if not (root / base).exists():
        return base
    n = 2
    while True:
        suffix = f" ({n})"
        cand = base[: max(1, 40 - len(suffix))].rstrip() + suffix
        if not (root / cand).exists():
            return cand
        n += 1


def _snapshot(folder: Path) -> dict:
    """Relative path -> size (None for folders) for everything under folder."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(folder):
        for n in dirnames:
            out[os.path.relpath(os.path.join(dirpath, n), folder)] = None
        for n in filenames:
            fp = os.path.join(dirpath, n)
            out[os.path.relpath(fp, folder)] = os.lstat(fp).st_size
    return out


def _is_cross_device(e: OSError) -> bool:
    return getattr(e, "winerror", None) == 17 or e.errno == errno.EXDEV


def move_server_folder(src, dst) -> str:
    """Move a server folder to dst (which must not exist yet). Returns a warning text ("" when everything went fine).
    Same drive: one atomic rename. Different drive: copy to a hidden temporary folder next to dst, verify every file
    and size, rename it into place, and only then delete the original. Any failure before that point removes the
    partial copy and leaves the original untouched. Raises OSError/RuntimeError with a readable message."""
    src, dst = Path(src).resolve(), Path(dst)
    dst = dst.parent.resolve() / dst.name
    if dst.exists():
        raise RuntimeError(f"'{dst.name}' already exists in the servers folder.")
    if _is_inside(dst, src):
        raise RuntimeError("The servers folder is inside the server folder you are moving.")
    try:
        os.rename(src, dst)  # atomic on one drive; never leaves a half-moved folder
        return ""
    except OSError as e:
        if not _is_cross_device(e):
            raise OSError(f"Windows/the system wouldn't let the folder be moved ({e.strerror or e}). "
                          "Close anything that is using its files (a console window, an editor, File Explorer) and try again. Nothing was changed.") from e
    tmp = dst.parent / f".moving-{dst.name}"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        shutil.copytree(src, tmp, symlinks=True)
        if _snapshot(src) != _snapshot(tmp):
            raise RuntimeError("The copy didn't match the original, so nothing was moved.")
        os.rename(tmp, dst)
    except RuntimeError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"{e} The original folder was left exactly as it was.") from e
    except BaseException as e:
        shutil.rmtree(tmp, ignore_errors=True)
        if isinstance(e, Exception):
            reason = getattr(e, "strerror", None) or str(e)
            raise OSError(f"Copying to the new location failed ({reason}). The original folder was left exactly as it was.") from e
        raise
    failed = []
    shutil.rmtree(src, onerror=lambda f, p, ex: failed.append(p))
    if failed or src.exists():
        return (f"The server was copied and checked at its new location, but the original folder couldn't be fully deleted:\n{src}\n"
                "Delete it yourself once nothing is using it.")
    return ""


# ---------------------------------------------------------------- live player counts (Server List Ping)
def _varint(n: int) -> bytes:
    n &= 0xFFFFFFFF
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _read_varint(sock) -> int:
    n = 0
    for i in range(5):
        b = sock.recv(1)
        if not b:
            raise ConnectionError("closed")
        n |= (b[0] & 0x7F) << (7 * i)
        if not b[0] & 0x80:
            return n
    raise ValueError("bad varint")


def _read_exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return bytes(buf)


def ping_server(host: str, port: int, timeout: float = 1.5):
    """Minecraft Server List Ping (the same request the multiplayer menu sends; it does not join or log in).
    Returns {"online", "max", "names", "version"} or None when the server doesn't answer (offline, still starting, status disabled)."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as s:
            s.settimeout(timeout)
            hb = host.encode("utf-8")
            hs = b"\x00" + _varint(-1) + _varint(len(hb)) + hb + int(port).to_bytes(2, "big") + _varint(1)
            s.sendall(_varint(len(hs)) + hs + b"\x01\x00")
            _read_varint(s)  # packet length
            if _read_varint(s) != 0:
                return None
            n = _read_varint(s)
            if not 0 < n < 4_000_000:
                return None
            j = json.loads(_read_exact(s, n).decode("utf-8", errors="replace"))
        pl = j.get("players") or {}
        names = [x.get("name") for x in (pl.get("sample") or []) if isinstance(x, dict) and x.get("name")]
        names = [n for n in names if not n.startswith("\u00a7") and not n.lower().startswith("anonymous player")]
        return {"online": int(pl.get("online", 0)), "max": int(pl.get("max", 0)), "names": names,
                "version": str((j.get("version") or {}).get("name", ""))}
    except Exception:
        return None


class PlayerPoller(threading.Thread):
    """Background thread: every few seconds pings each server that is running (here or elsewhere) and stores the answer in
    server.live. Never touches the UI and never talks to the server beyond the list ping."""

    def __init__(self, get_servers, interval: float = 3.0):
        super().__init__(daemon=True, name="player-poller")
        self.get_servers, self.interval = get_servers, interval
        self.stop_event = threading.Event()

    def poll_one(self, s) -> None:
        try:
            if not (s.running or s.external_pid):
                s.live = None
                return
            props = s.props()
            ip = (props.get("server-ip") or "").strip()
            host = "127.0.0.1" if ip in ("", "0.0.0.0", "::") else ip
            port = parse_port(props.get("server-port", "25565")) or 25565
            r = ping_server(host, port)
            if r is None:
                s.live = None
            else:
                r["ts"] = time.time()
                s.live = r
        except Exception:
            s.live = None

    def run(self):
        with ThreadPoolExecutor(max_workers=4) as ex:
            while not self.stop_event.is_set():
                t0 = time.time()
                try:
                    list(ex.map(self.poll_one, list(self.get_servers())))
                except Exception:
                    pass
                self.stop_event.wait(max(0.5, self.interval - (time.time() - t0)))

    def stop(self):
        self.stop_event.set()


class Server:
    def __init__(self, d: str, name: str, linked: bool):
        self.dir = str(d)
        self.name = name
        self.linked = linked
        self.proc = ServerProcess()
        self.log: list[str] = []
        self.ready = False
        self.stopping = False
        self.stop_deadline = 0.0
        self.was_running = False
        self.restart_after_stop = False
        self.online: list[str] = []
        self.live: dict | None = None  # latest list-ping answer (set by PlayerPoller)
        self.backup: dict | None = None
        self.last_backup_msg = ""
        self.refresh_at = 0.0
        self.history: list[str] = []
        self.hist_index = 0
        self.stat_pid = 0
        self.cpu = 0.0
        self.ram = 0
        self._ps: psutil.Process | None = None
        self.external_pid = 0
        self.external_mine = False
        self.last_auto_backup = time.time()
        self.java_job: dict | None = None
        self.cfg = read_srv_config(Path(d))
        hf = Path(d) / "command-history.txt"
        try:
            if hf.exists():
                self.history = [l for l in hf.read_text(encoding="utf-8-sig", errors="replace").splitlines() if l.strip()]
        except Exception:
            pass
        self.hist_index = len(self.history)

    # --- files
    @property
    def path(self) -> Path:
        return Path(self.dir)

    def props(self) -> dict:
        return read_props(self.path)

    def prop(self, k, default=""):
        return self.props().get(k, default)

    def port(self) -> int:
        try:
            return int(self.prop("server-port", "25565"))
        except ValueError:
            return 25565

    def jar(self) -> str | None:
        for n in ("fabric-server-launch.jar", "server.jar"):
            if (self.path / n).exists():
                return n
        jars = sorted(self.path.glob("*.jar"))
        return jars[0].name if jars else None

    def software(self) -> str:
        sw = ""
        try:
            sw = (self.path / "software.txt").read_text(encoding="utf-8-sig").strip().splitlines()[0]
        except Exception:
            pass
        j = self.jar()
        if j == "fabric-server-launch.jar":
            return sw or "Fabric"
        if j == "server.jar":
            return "Vanilla"
        return sw or "Custom"

    LIVE_MAX_AGE = 15.0

    def live_info(self):
        """Latest ping answer if it is fresh, else None."""
        lv = self.live
        if not (self.running or self.external_pid):
            return None
        return lv if lv and time.time() - lv.get("ts", 0) <= self.LIVE_MAX_AGE else None

    def online_count(self):
        """Players online right now, or None when unknown (offline, starting, or the server doesn't answer)."""
        lv = self.live_info()
        if lv:
            return lv["online"]
        return len(self.online) if (self.running and self.ready) else None

    def max_players(self) -> str:
        lv = self.live_info()
        if lv and lv["max"] > 0:
            return str(lv["max"])
        return self.prop("max-players", "20")

    def players_now(self) -> list:
        """Names of the players online. The console log (complete) wins when it agrees with the live count; otherwise the
        ping's sample (vanilla shows at most 12; some servers hide names)."""
        lv = self.live_info()
        if lv:
            if self.running and self.online and len(self.online) == lv["online"]:
                return list(self.online)
            return list(lv["names"])
        return list(self.online) if self.running else []

    def is_fabric(self) -> bool:
        return self.jar() == "fabric-server-launch.jar"

    def mc_version(self) -> str:
        try:
            return (self.path / "version.txt").read_text(encoding="utf-8-sig").strip().splitlines()[0]
        except Exception:
            return "?"

    def world_dir(self) -> Path:
        return self.path / (self.prop("level-name", "world") or "world")

    def backup_dir(self) -> Path:
        return self.path / "backups"

    def save_cfg(self):
        (self.path / "combathosting.json").write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")
        jar = self.jar() or "server.jar"
        line = f'java -Xms{self.cfg["MinRamGB"]}G -Xmx{self.cfg["MaxRamGB"]}G -jar {jar} nogui'
        try:
            if IS_WIN:
                (self.path / "start-server.bat").write_text(f'@echo off\r\ncd /d "%~dp0"\r\n{line}\r\npause\r\n', encoding="ascii")
            else:
                sh = self.path / "start-server.sh"
                sh.write_text(f'#!/bin/sh\ncd "$(dirname "$0")"\n{line}\n', encoding="ascii")
                os.chmod(sh, 0o755)
        except Exception:
            pass

    def add_history(self, c: str):
        if not self.history or self.history[-1] != c:
            self.history.append(c)
        self.history = self.history[-100:]
        self.hist_index = len(self.history)
        try:
            (self.path / "command-history.txt").write_text("\n".join(self.history) + "\n", encoding="utf-8")
        except Exception:
            pass

    # --- process state
    @property
    def running(self) -> bool:
        return self.proc.running

    def update_external(self) -> bool:
        """A server started by something else (another app) is detected via server.pid and never touched."""
        if self.running:
            self.external_pid = 0
            return False
        ext, mine = 0, False
        pf = self.path / "server.pid"
        try:
            if pf.exists():
                lines = pf.read_text(encoding="utf-8-sig", errors="replace").split()
                pid = int(lines[0]) if lines and lines[0].isdigit() else 0
                if pid > 0 and psutil.pid_exists(pid):
                    p = psutil.Process(pid)
                    if is_java_proc(p) and p.create_time() <= pf.stat().st_mtime + 15:
                        ext, mine = pid, "CombatHosting" in lines
        except Exception:
            pass
        if ext != self.external_pid:
            self.external_pid, self.external_mine = ext, mine
            self._ps = None
            self.stat_pid = resolve_stat_pid(ext) if ext else 0
            if not ext:
                self.cpu, self.ram = 0.0, 0
        return bool(ext)

    def update_stats(self):
        if self.stat_pid <= 0:
            self.cpu, self.ram, self._ps = 0.0, 0, None
            return
        try:
            if self._ps is None or self._ps.pid != self.stat_pid:
                self._ps = psutil.Process(self.stat_pid)
                self._ps.cpu_percent(None)
                return
            self.cpu = min(100.0, self._ps.cpu_percent(None) / (psutil.cpu_count() or 1))
            self.ram = self._ps.memory_info().rss
        except Exception:
            self.cpu, self.ram, self._ps = 0.0, 0, None


def read_json_list(s: Server, file: str) -> list:
    p = s.path / file
    try:
        if p.exists():
            t = p.read_text(encoding="utf-8-sig").strip()
            if t:
                v = json.loads(t)
                return v if isinstance(v, list) else [v]
    except Exception:
        pass
    return []


def write_json_list(s: Server, file: str, items: list):
    (s.path / file).write_text(json.dumps(items, indent=2), encoding="utf-8")


def mc_profile(name: str):
    for u in (f"https://api.mojang.com/users/profiles/minecraft/{name}",
              f"https://api.minecraftservices.com/minecraft/profile/lookup/name/{name}"):
        try:
            r = get_json(u, timeout=10)
            if r and r.get("id"):
                i = r["id"].replace("-", "")
                return {"name": r["name"], "uuid": f"{i[:8]}-{i[8:12]}-{i[12:16]}-{i[16:20]}-{i[20:]}"}
        except Exception:
            pass
    return None


def fmt_size(b: float) -> str:
    if b >= 1 << 30:
        return f"{b / (1 << 30):.2f} GB"
    if b >= 1 << 20:
        return f"{b / (1 << 20):.1f} MB"
    return f"{b / 1024:.0f} KB"


def total_ram_gb() -> int:
    try:
        return int(psutil.virtual_memory().total // (1 << 30))
    except Exception:
        return 8


# ---------------------------------------------------------------- versions
MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


def mc_versions(snapshots=False) -> list:
    m = get_json(MANIFEST_URL, timeout=20)
    return [v["id"] for v in m["versions"] if v["type"] == "release" or (snapshots and v["type"] == "snapshot")]


def fabric_versions(snapshots=False) -> list:
    g = get_json("https://meta.fabricmc.net/v2/versions/game", timeout=20)
    return [v["version"] for v in g if v.get("stable") or snapshots]


# ---------------------------------------------------------------- create a server (runs in a thread)
def create_server(o: dict, prog: dict):
    """o: dir, root, version, fabric, fabric_api, min_ram, max_ram, seed, port, motd."""
    d = Path(o["dir"])
    created = False
    try:
        prog["status"] = f"Looking up Minecraft {o['version']}..."
        man = get_json(MANIFEST_URL)
        v = next((x for x in man["versions"] if x["id"] == o["version"]), None)
        if not v:
            raise RuntimeError(f"Minecraft version {o['version']} was not found in Mojang's version list.")
        vj = get_json(v["url"])
        srv = vj.get("downloads", {}).get("server")
        if not srv:
            raise RuntimeError(f"Minecraft {o['version']} doesn't have a server download.")
        need = int(vj.get("javaVersion", {}).get("majorVersion", 8))
        loader = inst = None
        if o["fabric"]:
            prog["status"] = "Looking up Fabric..."
            loaders = get_json(f"https://meta.fabricmc.net/v2/versions/loader/{urllib.parse.quote(o['version'])}")
            if not loaders:
                raise RuntimeError(f"Fabric doesn't support Minecraft {o['version']} yet.")
            loader = next((x for x in loaders if x["loader"].get("stable")), loaders[0])["loader"]["version"]
            insts = get_json("https://meta.fabricmc.net/v2/versions/installer")
            inst = next((x for x in insts if x.get("stable")), insts[0])["version"]
        d.mkdir(parents=True, exist_ok=False)
        created = True
        jar = d / "server.jar"
        download(srv["url"], jar, f"Downloading Minecraft {o['version']} server", prog)
        if srv.get("sha1"):
            h = hashlib.sha1(jar.read_bytes()).hexdigest()
            if h != srv["sha1"]:
                raise RuntimeError("The server download was corrupted (checksum mismatch). Try again.")
        software = "Vanilla"
        if o["fabric"]:
            download(f"https://meta.fabricmc.net/v2/versions/loader/{o['version']}/{loader}/{inst}/server/jar",
                     d / "fabric-server-launch.jar", f"Downloading Fabric {loader}", prog)
            software = f"Fabric {loader}"
            mods = d / "mods"
            mods.mkdir(exist_ok=True)
            if o.get("fabric_api"):
                try:
                    prog["status"] = "Looking up Fabric API..."
                    q = urllib.parse.urlencode({"game_versions": json.dumps([o["version"]]), "loaders": json.dumps(["fabric"])})
                    mv = get_json(f"https://api.modrinth.com/v2/project/fabric-api/version?{q}")
                    if not mv:
                        raise RuntimeError(f"no Fabric API build for {o['version']} yet")
                    f = next((x for x in mv[0]["files"] if x.get("primary")), mv[0]["files"][0])
                    download(f["url"], mods / f["filename"], "Downloading Fabric API", prog)
                except Exception as e:
                    prog["warn"] = f"Fabric API couldn't be downloaded ({e}). You can add it to the mods folder later."
        prog["status"] = "Writing server files..."; prog["progress"] = -1
        (d / "eula.txt").write_text("#By changing the setting below to TRUE you are indicating your agreement to the Minecraft EULA "
                                    f"(https://aka.ms/MinecraftEULA).\n#Accepted in CombatHosting on {datetime.now():%Y-%m-%d %H:%M}\neula=true\n", encoding="ascii")
        props = ["#Minecraft server properties (created by CombatHosting)", f"motd={_escape(o['motd'])}", f"server-port={o['port']}",
                 f"level-seed={_escape(o['seed'])}", "max-players=20", "white-list=false", "enable-command-block=false", "difficulty=normal"]
        (d / "server.properties").write_text("\n".join(props) + "\n", encoding="latin-1")
        (d / "version.txt").write_text(o["version"], encoding="ascii")
        (d / "software.txt").write_text(software, encoding="ascii")
        cfg = dict(SRV_DEFAULTS, MinRamGB=int(o["min_ram"]), MaxRamGB=int(o["max_ram"]), RequiredJava=need, AutoBackup=True)
        (d / "combathosting.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        try:
            prog["status"] = "Checking Java..."
            if not find_java(o["root"], need):
                install_java(o["root"], need, prog)
        except Exception as e:
            prog["warn"] = f"Java {need} couldn't be installed automatically ({e}). CombatHosting will offer it again when you press Start."
        prog["status"] = "Done!"; prog["progress"] = 100
    except Exception as e:
        prog["error"] = str(e)
        if created:
            shutil.rmtree(d, ignore_errors=True)
    prog["done"] = True


# ---------------------------------------------------------------- backups (zip in a thread)
def zip_world(src: Path, dest: Path, result: dict):
    tmp = dest.with_name(dest.name + ".partial")
    count = skipped = 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(Path(src).rglob("*")):
                if not p.is_file() or p.name == "session.lock":
                    continue
                try:
                    z.write(p, p.relative_to(src).as_posix())
                    count += 1
                except Exception:
                    skipped += 1
        os.replace(tmp, dest)
        result["msg"] = f"{count} files backed up" + (f", {skipped} skipped (in use)" if skipped else "")
    except Exception as e:
        result["error"] = str(e)
        try:
            tmp.unlink()
        except Exception:
            pass
    result["done"] = True


# ---------------------------------------------------------------- self-update
def asset_name_for_os() -> str:
    return {"Windows": "CombatHosting-Windows.exe", "macOS": "CombatHosting-macOS.zip", "Linux": "CombatHosting-Linux"}[OS_LABEL]


def parse_ver(s: str):
    nums = re.findall(r"\d+", s or "")
    return tuple(int(x) for x in nums[:4]) if nums else None


def check_latest_release() -> dict:
    r = get_json(f"https://api.github.com/repos/{REPO_SLUG}/releases/latest", timeout=20,
                 headers={"Accept": "application/vnd.github+json"})
    want = asset_name_for_os()
    asset = next((a for a in r.get("assets", []) if a.get("name") == want), None)
    return {"tag": r.get("tag_name", ""), "url": r.get("html_url", ""), "notes": r.get("body") or "",
            "asset": asset["browser_download_url"] if asset else "", "size": asset["size"] if asset else 0,
            "digest": (asset.get("digest") or "") if asset else ""}


def is_newer(tag: str) -> bool:
    a, b = parse_ver(tag), parse_ver(__version__)
    return bool(a and b and a > b)


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_install_path() -> Path | None:
    """The file/bundle that an update replaces: the .exe, the Linux binary or the macOS .app."""
    if not frozen():
        return None
    exe = Path(sys.executable).resolve()
    if IS_MAC:
        for p in exe.parents:
            if p.suffix == ".app":
                return p
        return None
    if IS_LINUX and os.environ.get("APPIMAGE"):
        return Path(os.environ["APPIMAGE"])
    return exe


def verify_download(path: Path, info: dict) -> None:
    """Check the downloaded update against the size and SHA-256 that GitHub publishes for the release asset."""
    size = int(info.get("size") or 0)
    if size and Path(path).stat().st_size != size:
        raise RuntimeError(f"The download is incomplete or damaged ({Path(path).stat().st_size} of {size} bytes). Try again.")
    digest = (info.get("digest") or "").lower()
    if digest.startswith("sha256:"):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != digest[7:]:
            raise RuntimeError("The download doesn't match the checksum published with the release. Try again.")


def clean_launch_env(base: dict | None = None) -> dict:
    """Environment for starting the new app: without the variables a PyInstaller one-file app leaves behind.
    If they leak into the new exe it reuses the old app's _MEI temp folder (deleted when the old app exits) and fails with
    'Failed to load Python DLL'. PYINSTALLER_RESET_ENVIRONMENT=1 makes it a fresh top-level app."""
    env = dict(os.environ if base is None else base)
    for k in list(env):
        if k.upper().startswith(("_MEI", "_PYI")) or k.upper() in ("_MEIPASS2", "PYINSTALLER_RESET_ENVIRONMENT"):
            env.pop(k, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def processes_to_wait_for() -> list:
    """This process plus its one-file bootloader parent(s): the parent owns the _MEI folder and is the same exe."""
    pids = [os.getpid()]
    try:
        me = psutil.Process()
        exe = os.path.normcase(me.exe())
        par = me.parent()
        while par is not None and os.path.normcase(par.exe()) == exe and par.pid not in pids:
            pids.append(par.pid)
            par = par.parent()
    except Exception:
        pass
    return pids


def download_update(info: dict, prog: dict):
    try:
        target = app_install_path()
        if not target:
            raise RuntimeError("This copy can't update itself.")
        stage = Path(str(target) + ".new")
        try:
            stage.parent.joinpath(".ch-write-test").write_text("x")
            stage.parent.joinpath(".ch-write-test").unlink()
        except Exception:
            stage = Path(os.environ.get("TEMP", "/tmp")) / ("CombatHosting.new" + (".exe" if IS_WIN else ""))
        if IS_MAC:
            z = Path("/tmp") / "CombatHosting-update.zip"
            download(info["asset"], z, "Downloading update", prog)
            verify_download(z, info)
            out = Path("/tmp") / "CombatHosting-update"
            shutil.rmtree(out, ignore_errors=True)
            subprocess.run(["ditto", "-x", "-k", str(z), str(out)], check=True)
            app = next(out.glob("*.app"))
            prog["staged"] = str(app)
        else:
            download(info["asset"], stage, "Downloading update", prog)
            try:
                verify_download(stage, info)
            except Exception:
                stage.unlink(missing_ok=True)
                raise
            data = stage.read_bytes()[:4]
            ok = data[:2] == b"MZ" if IS_WIN else data == b"\x7fELF"
            if not ok or stage.stat().st_size < 1_000_000:
                stage.unlink(missing_ok=True)
                raise RuntimeError("The downloaded file doesn't look right.")
            if not IS_WIN:
                os.chmod(stage, 0o755)
            prog["staged"] = str(stage)
    except Exception as e:
        prog["error"] = str(e)
    prog["done"] = True


def build_windows_update_script(me_pids: list, target, staged, script_path) -> str:
    """The .cmd that waits for the old app, swaps the exe (with retries and rollback) and starts the new one."""
    waits = []
    for i, pid in enumerate(me_pids):
        waits += [f":wait{i}", f'tasklist /FI "PID eq {pid}" 2>nul | find " {pid} " >nul', f"if errorlevel 1 goto done{i}",
                  "ping -n 2 127.0.0.1 >nul", f"goto wait{i}", f":done{i}"]
    return "\n".join(["@echo off", "setlocal", "set PYINSTALLER_RESET_ENVIRONMENT=1", 'set "_MEIPASS2="'] + waits + [
        "rem the old one-file bootloader needs a moment to delete its temp folder",
        "ping -n 3 127.0.0.1 >nul",
        "set tries=0",
        ":swap",
        f'move /y "{target}" "{target}.old" >nul 2>&1',
        "if not errorlevel 1 goto place",
        "set /a tries+=1",
        "if %tries% geq 20 goto restart_old",
        "ping -n 2 127.0.0.1 >nul",
        "goto swap",
        ":place",
        f'move /y "{staged}" "{target}" >nul 2>&1',
        "if not errorlevel 1 goto launch",
        f'move /y "{target}.old" "{target}" >nul 2>&1',
        ":restart_old",
        ":launch",
        f'start "" "{target}"',
        '(goto) 2>nul & del "%~f0"']) + "\n"


def apply_update(staged: str):
    """Swap in the new version after this process exits, then start it. Only the app restarts."""
    target = app_install_path()
    me = os.getpid()
    env = clean_launch_env()
    if IS_WIN:
        cmd = Path(os.environ.get("TEMP", ".")) / f"combathosting-update-{me}.cmd"
        cmd.write_text(build_windows_update_script(processes_to_wait_for(), target, staged, cmd), encoding="mbcs", newline="\r\n")
        # Run hidden and detached; break away from any job object so the swap survives this process exiting.
        for flags in (NO_WINDOW | 0x00000200 | 0x01000000, NO_WINDOW | 0x00000200):  # NEW_PROCESS_GROUP, BREAKAWAY_FROM_JOB
            try:
                subprocess.Popen(["cmd.exe", "/c", str(cmd)], creationflags=flags, close_fds=True, env=env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                break
            except OSError:
                continue
    else:
        sh = Path("/tmp") / f"combathosting-update-{me}.sh"
        waits = "\n".join(f"while kill -0 {pid} 2>/dev/null; do sleep 1; done" for pid in processes_to_wait_for())
        if IS_MAC:
            swap = f'rm -rf "{target}.old"; mv "{target}" "{target}.old" && mv "{staged}" "{target}" || mv "{target}.old" "{target}"; open "{target}"'
        else:
            swap = f'cp -f "{target}" "{target}.old" 2>/dev/null; mv -f "{staged}" "{target}" || mv -f "{target}.old" "{target}"; chmod +x "{target}"; nohup "{target}" >/dev/null 2>&1 &'
        sh.write_text(f'#!/bin/sh\n{waits}\nsleep 2\n{swap}\nrm -f "$0"\n', encoding="utf-8")
        os.chmod(sh, 0o755)
        subprocess.Popen(["/bin/sh", str(sh)], start_new_session=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cleanup_old_update():
    t = app_install_path()
    if t:
        old = Path(str(t) + ".old")
        try:
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            elif old.exists():
                old.unlink()
        except Exception:
            pass


def open_path(p):
    p = str(p)
    try:
        if IS_WIN:
            os.startfile(p)  # noqa
        elif IS_MAC:
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log_error(f"open {p}: {e}")
