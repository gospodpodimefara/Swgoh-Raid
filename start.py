"""
One script that does everything:  python start.py

  1. checks Docker is installed (and starts Docker Desktop if it isn't running)
  2. creates / starts the swgoh-comlink container
  3. installs flask + requests if missing
  4. waits for comlink to answer
  5. starts app.py and opens http://localhost:8000

Press Ctrl+C in this window to stop the site (comlink keeps running in Docker).
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
CONTAINER = "swgoh-comlink"
IMAGE = "ghcr.io/swgoh-utils/swgoh-comlink:latest"
COMLINK_PORT = 3000
SITE_URL = "http://localhost:8000"


def say(msg):
    print(f"[raid hub] {msg}", flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def die(msg):
    say(f"ERROR: {msg}")
    input("Press Enter to close...")
    sys.exit(1)


# ---------------------------------------------------------------- 1. docker
def docker_ready():
    try:
        return run(["docker", "info"]).returncode == 0
    except FileNotFoundError:
        return False


def find_docker_desktop():
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Docker", "Docker", "Docker Desktop.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Docker", "Docker", "Docker Desktop.exe"),
    ]
    return next((p for p in candidates if os.path.exists(p)), None)


def ensure_docker():
    if shutil.which("docker") is None:
        die("Docker isn't installed (or you need to restart your PC / open a new terminal after installing it).")
    if docker_ready():
        return
    exe = find_docker_desktop()
    if exe:
        say("Starting Docker Desktop...")
        subprocess.Popen([exe])
    else:
        say("Docker isn't running. Please start Docker Desktop.")
    for i in range(60):                      # wait up to ~3 minutes
        if docker_ready():
            return
        if i % 5 == 0:
            say("Waiting for Docker to finish starting...")
        time.sleep(3)
    die("Docker didn't start in time. Open Docker Desktop, wait until it says it's running, then try again.")


# ---------------------------------------------------------------- 2. comlink container
def ensure_comlink():
    state = run(["docker", "ps", "-a", "--filter", f"name=^{CONTAINER}$", "--format", "{{.State}}"]).stdout.strip()
    if state == "running":
        say("comlink container already running.")
        return
    if state:
        say("Starting existing comlink container...")
        r = run(["docker", "start", CONTAINER])
    else:
        say("Creating comlink container (first run downloads the image, this can take a minute)...")
        r = run([
            "docker", "run", "--name", CONTAINER, "-d",
            "-p", f"{COMLINK_PORT}:3000", "--restart", "unless-stopped",
            "-e", "APP_NAME=raidhub", IMAGE,
        ])
    if r.returncode != 0:
        die(f"Couldn't start comlink:\n{r.stderr.strip()}")


def wait_for_comlink():
    say("Waiting for comlink to answer...")
    req = urllib.request.Request(
        f"http://localhost:{COMLINK_PORT}/metadata",
        data=b'{"payload":{},"enums":false}',
        headers={"Content-Type": "application/json"},
    )
    for _ in range(40):                      # up to ~80 seconds
        try:
            urllib.request.urlopen(req, timeout=5)
            say("comlink is up.")
            return
        except urllib.error.HTTPError:
            say("comlink is up.")            # any HTTP reply means the service is alive
            return
        except Exception:
            time.sleep(2)
    die("comlink didn't respond. Check it with:  docker logs swgoh-comlink")


def wait_for_site(server, timeout=180):
    """Wait only for Flask to accept requests; game assets warm in the background."""
    say("Waiting for Raid Hub to start...")
    started = time.monotonic()
    last_notice = started
    while time.monotonic() - started < timeout:
        if server.poll() is not None:
            die("Raid Hub stopped before the web server became ready. Check the messages above.")
        try:
            with urllib.request.urlopen(SITE_URL, timeout=3) as response:
                if response.status < 500:
                    say("Raid Hub is ready.")
                    return True
        except Exception:
            pass
        now = time.monotonic()
        if now - last_notice >= 30:
            say("Still waiting for the web server to accept requests...")
            last_notice = now
        time.sleep(1)
    die("Raid Hub did not become ready in time. Check the startup messages for icon-cache errors.")


# ---------------------------------------------------------------- 3. python deps
def ensure_python_deps():
    try:
        import flask  # noqa: F401
        import requests  # noqa: F401
        import brotli  # noqa: F401
        return
    except ImportError:
        pass
    say("Installing flask, requests and brotli...")
    r = run([sys.executable, "-m", "pip", "install", "-r", os.path.join(HERE, "requirements.txt")])
    if r.returncode != 0:
        die(f"pip install failed:\n{r.stderr.strip()}")


# ---------------------------------------------------------------- 5. run site
def disable_quickedit():
    """On Windows, clicking in the console pauses the program until Esc. Turn that off."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value | 0x80) & ~0x40)
    except Exception:
        pass


def main():
    disable_quickedit()
    ensure_docker()
    ensure_comlink()
    ensure_python_deps()
    wait_for_comlink()
    say(f"Starting the site at {SITE_URL}  (Ctrl+C to stop)")
    server = subprocess.Popen([sys.executable, os.path.join(HERE, "app.py")], cwd=HERE)
    wait_for_site(server)
    webbrowser.open(SITE_URL)
    try:
        server.wait()
    except KeyboardInterrupt:
        say("Stopping...")
        server.terminate()


if __name__ == "__main__":
    main()
