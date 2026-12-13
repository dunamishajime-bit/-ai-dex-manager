#!/usr/bin/env python3
"""Keep HP serving while its normal systemd service changes release."""

from pathlib import Path
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


MAIN = "ai-dex-manager-ui.service"
STANDBY = "disdex-hp-standby.service"
STANDBY_UNIT = Path("/run/systemd/system") / STANDBY
STANDBY_ENV = Path("/run/disdex-hp-standby.env")
SITE = Path("/etc/nginx/sites-enabled/ai-dex-manager")
UI_ROOT = Path("/home/deploy/disdex-trading/ui-releases")
BACKUPS = Path("/var/lib/disdex-hp-deploy")
HOST = "professional-dismanager.net"
ROUTES = (
    ("/", 200),
    ("/production-approval", 200),
    ("/api/system/owner-session-probe", 401),
    ("/api/system/realtime-ranking", 401),
    ("/api/system/live-portfolio", 401),
)
UPSTREAM = b"disdex_hp_continuity"
PROXY = re.compile(rb"(?m)^([ \t]*proxy_pass[ \t]+)http://127\.0\.0\.1:3001(?=[;/])")


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def trusted_file(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022,
            "HP_CONTINUITY_UNTRUSTED_FILE")
    return s


def command(*argv):
    # Never emit a captured systemd fragment or process environment.
    return subprocess.run(argv, check=True, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=32).stdout.strip()


def set_file(path, content, mode):
    fd, name = tempfile.mkstemp(prefix=".disdex-hp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def standby_site(original):
    require(UPSTREAM not in original and b"127.0.0.1:3002" not in original,
            "HP_CONTINUITY_UPSTREAM_ALREADY_PRESENT")
    require(original.count(b"auth_request /__disdex_auth_probe_protected_readonly;") == 7,
            "HP_CONTINUITY_PROTECTED_LOCATIONS_CHANGED")
    require(b"proxy_pass http://127.0.0.1:3001/api/system/owner-session-probe;" in original,
            "HP_CONTINUITY_AUTH_UPSTREAM_CHANGED")
    updated, count = PROXY.subn(rb"\g<1>http://" + UPSTREAM, original)
    require(count == 9, "HP_CONTINUITY_PROXY_COUNT_CHANGED")
    return (
        b"upstream " + UPSTREAM + b" {\n"
        b"    server 127.0.0.1:3002 max_fails=1 fail_timeout=2s;\n"
        b"    server 127.0.0.1:3001 backup;\n"
        b"}\n" + updated
    )


def main_service(sha):
    require(command("systemctl", "is-active", MAIN) == "active", "HP_CONTINUITY_MAIN_INACTIVE")
    cwd = Path(command("systemctl", "show", MAIN, "-p", "WorkingDirectory", "--value"))
    require(cwd.parent == UI_ROOT and cwd == cwd.resolve()
            and (cwd / ".disdex-release-sha").read_text().strip() == sha,
            "HP_CONTINUITY_MAIN_SHA_MISMATCH")
    pid = int(command("systemctl", "show", MAIN, "-p", "MainPID", "--value"))
    require(pid > 1 and Path(f"/proc/{pid}/cwd").resolve() == cwd,
            "HP_CONTINUITY_MAIN_PROCESS_MISMATCH")


def status(port, route):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{route}",
        headers={"Host": HOST, "X-Forwarded-Proto": "https"},
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as res:
            return res.status
    except urllib.error.HTTPError as ex:
        return ex.code


def healthy(port):
    return all(status(port, route) == wanted for route, wanted in ROUTES)


def wait_ready(port):
    for _ in range(14):
        try:
            if healthy(port):
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("HP_CONTINUITY_LOCAL_HTTP_FAILED")


def public_ready():
    for route, want in (("/", 200), ("/production-approval", 200), ("/api/system/live-portfolio", 401)):
        code = command(
            "curl", "--silent", "--show-error", "--output", "/dev/null", "--max-time", "5",
            "--resolve", f"{HOST}:443:127.0.0.1", "--write-out", "%{http_code}", f"https://{HOST}{route}",
        )
        require(code == str(want), "HP_CONTINUITY_PUBLIC_HTTP_FAILED")


def nginx_pid():
    return int(command("systemctl", "show", "nginx.service", "-p", "MainPID", "--value"))


def workers(master):
    require(master > 1, "HP_CONTINUITY_NGINX_INACTIVE")
    result = set()
    for pid in Path(f"/proc/{master}/task/{master}/children").read_text().split():
        try:
            proc = Path(f"/proc/{pid}")
            if b"nginx: worker process" in (proc / "cmdline").read_bytes():
                result.add((pid, (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]))
        except FileNotFoundError:
            continue
    return result


def reload_and_drain(master):
    prior = workers(master)
    require(prior, "HP_CONTINUITY_NGINX_WORKERS_MISSING")
    command("nginx", "-t")
    command("systemctl", "reload", "nginx.service")
    deadline = time.monotonic() + 24
    while prior & workers(master):
        require(nginx_pid() == master and time.monotonic() < deadline,
                "HP_CONTINUITY_NGINX_DRAIN_TIMEOUT")
        time.sleep(0.25)
    require(nginx_pid() == master, "HP_CONTINUITY_NGINX_MASTER_CHANGED")
    public_ready()


def load_route(previous, replacement):
    mode = stat.S_IMODE(trusted_file(SITE).st_mode)
    require(SITE.read_bytes() == previous, "HP_CONTINUITY_NGINX_CHANGED")
    master = nginx_pid()
    set_file(SITE, replacement, mode)
    try:
        reload_and_drain(master)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        require(SITE.read_bytes() == replacement, "HP_CONTINUITY_CONCURRENT_NGINX_UPDATE")
        set_file(SITE, previous, mode)
        reload_and_drain(master)
        raise


def standby_unit_text(active_unit):
    # Never duplicate lifecycle hooks or named writable service directories.
    unsafe = re.compile(
        r"(?m)^\s*(ExecStartPre|ExecStartPost|ExecStop|ExecStopPost|ExecReload|"
        r"RuntimeDirectory|StateDirectory|CacheDirectory|LogsDirectory|PartOf|BindsTo)\s*=\s*\S"
    )
    require(not unsafe.search(active_unit), "HP_CONTINUITY_UNSUPPORTED_SERVICE_LIFECYCLE")
    return (active_unit + "\n[Service]\n"
            f"EnvironmentFile={STANDBY_ENV.as_posix()}\n"
            "Restart=no\nSuccessExitStatus=143\nMemoryHigh=192M\nMemoryMax=256M\nMemorySwapMax=0\nCPUQuota=50%\n").encode()


def stop_standby():
    command("systemctl", "stop", STANDBY)
    STANDBY_UNIT.unlink()
    STANDBY_ENV.unlink()
    command("systemctl", "daemon-reload")


def start(backup, sha):
    main_service(sha)
    wait_ready(3001)
    public_ready()
    require(not STANDBY_UNIT.exists() and not STANDBY_ENV.exists()
            and not command("ss", "-Hltn", "sport = :3002"),
            "HP_CONTINUITY_STANDBY_OCCUPIED")
    available = re.search(r"(?m)^MemAvailable:\s+(\d+)\s+kB$", Path("/proc/meminfo").read_text())
    require(available and int(available[1]) >= 384 * 1024, "HP_CONTINUITY_MEMORY_PRECHECK")
    trusted_file(SITE)
    previous = SITE.read_bytes()
    replacement = standby_site(previous)
    unit = standby_unit_text(command("systemctl", "cat", MAIN))
    with (backup / "continuity-nginx-before.conf").open("xb") as file:
        file.write(previous)
    set_file(STANDBY_UNIT, unit, 0o600)
    set_file(STANDBY_ENV, b"PORT=3002\nHOSTNAME=127.0.0.1\n", 0o600)
    routing_attempted = False
    try:
        command("systemctl", "daemon-reload")
        command("systemctl", "start", STANDBY)
        wait_ready(3002)
        socket = command("ss", "-Hltn", "sport = :3002").splitlines()
        require(len(socket) == 1 and socket[0].split()[-2] == "127.0.0.1:3002",
                "HP_CONTINUITY_STANDBY_NOT_LOOPBACK")
        main_service(sha)
        routing_attempted = True
        load_route(previous, replacement)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # After a reload attempt retain standby until nginx drain is confirmed.
        if not routing_attempted and SITE.read_bytes() == previous:
            public_ready()
            stop_standby()
        raise
    print("HP_CONTINUITY_STANDBY_SERVING", flush=True)


def finish(backup, sha):
    main_service(sha)
    wait_ready(3001)
    old = backup / "continuity-nginx-before.conf"
    trusted_file(old)
    original = old.read_bytes()
    standby = standby_site(original)
    load_route(standby, original)
    # The old nginx workers have drained before the temporary app stops.
    try:
        stop_standby()
    except (OSError, subprocess.SubprocessError):
        print("HP_CONTINUITY_STANDBY_CLEANUP_REQUIRED", flush=True)
    print("HP_CONTINUITY_CANONICAL_SERVING", flush=True)


def main():
    operation, backup_raw, sha = sys.argv[1:]
    backup = Path(backup_raw)
    require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{40}", sha)
            and backup == backup.resolve() and backup.parent == BACKUPS
            and re.fullmatch(r"hp-approval-[0-9]+", backup.name),
            "HP_CONTINUITY_ARGUMENTS")
    s = backup.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and stat.S_IMODE(s.st_mode) == 0o700,
            "HP_CONTINUITY_BACKUP_UNTRUSTED")
    require(operation in ("start", "finish"), "HP_CONTINUITY_ARGUMENTS")
    (start if operation == "start" else finish)(backup, sha)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, IndexError, subprocess.SubprocessError) as failure:
        msg = str(failure)
        sys.exit(msg if re.fullmatch(r"HP_CONTINUITY_[A-Z_]+", msg) else "HP_CONTINUITY_COMMAND_FAILED")

