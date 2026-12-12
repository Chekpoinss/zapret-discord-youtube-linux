"""Linux terminal manager matching the Flowseal 2.0.0 menu."""

import concurrent.futures
import datetime
import difflib
import ipaddress
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

import service as core


ROOT, SRC = core.ROOT, core.SRC
VERSION_MATCH = re.search(r'LOCAL_VERSION=([^"\s]+)', (SRC / "service.bat").read_text())
VERSION = VERSION_MATCH.group(1) if VERSION_MATCH else "unknown"
SYSTEMD_UNIT = pathlib.Path("/etc/systemd/system/zapret2.service")
BASE = "https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/refs/heads/main/"
DPI_SUITE_URL = "https://hyperion-cs.github.io/dpi-checkers/ru/tcp-16-20/suite.v2.json"


def clear():
    if os.isatty(1):
        print("\033[2J\033[H", end="")


def pause():
    message = "Press any key to continue . . ."
    if not sys.stdin.isatty():
        input("\n" + message)
        return
    import termios
    import tty

    print("\n" + message, end="", flush=True)
    descriptor = sys.stdin.fileno()
    saved = termios.tcgetattr(descriptor)
    try:
        tty.setraw(descriptor)
        sys.stdin.read(1)
    finally:
        termios.tcsetattr(descriptor, termios.TCSADRAIN, saved)
    print()


def set_terminal_title():
    if os.isatty(1):
        print(f"\033]0;ZAPRET SERVICE MANAGER v{VERSION}\007", end="", flush=True)


def files():
    return sorted(
        SRC.glob("general*.bat"),
        key=lambda path: re.sub(r"\d+", lambda match: match[0].zfill(8), path.name),
    )


def select(items, prompt="Input option (default: 0): "):
    for index, item in enumerate(items, 1):
        print(f"  {index}. {item}")
    print("  0. Back\n")
    value = input(prompt).strip() or "0"
    if value == "0":
        return None
    if not value.isdigit() or not 1 <= int(value) <= len(items):
        raise ValueError("Invalid choice")
    return int(value) - 1


def service_installed():
    if unit_fragment(core.SERVICE):
        return True
    return core._systemctl_state("is-active", core.LEGACY_SERVICE) or core._systemctl_state("is-enabled", core.LEGACY_SERVICE)


def unit_fragment(unit):
    result = subprocess.run(
        ["systemctl", "show", "-p", "FragmentPath", "--value", unit],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def pending():
    _report("warn", "Reapply the selected strategy with option 1 to apply the changes")


def ipstatus():
    path = SRC / "lists/ipset-all.txt"
    if not path.exists():
        return "none"
    lines = path.read_text().strip()
    if not lines:
        return "any"
    if "203.0.113.113/32" in lines:
        return "none"
    return "loaded"


def menu():
    state = core.settings()
    roblox_dns = core.roblox_dns_status()
    mode = state["mode"]
    game = "disabled" if mode == "disabled" else "enabled (" + {
        "all": "TCP and UDP",
        "tcp": "TCP",
        "udp": "UDP",
    }[mode] + ")"
    installed = service_installed()
    current = state["strategy"].removesuffix(".bat")
    strategy = f"Strategy: {current}" if installed else ""
    action = "Reinstall Service" if installed else "Install Service"
    print(f"""
  ZAPRET SERVICE MANAGER v{VERSION}
  {strategy}
  ----------------------------------------

  :: SERVICE
     1. {action}
     2. Remove Services
     3. Check Status

  :: SETTINGS
     4. Game Filter            [{game}]
     5. IPSet Filter           [{ipstatus()}]
     6. Auto-Update Check      [{'enabled' if state['updates'] else 'disabled'}]
     7. YouTube WS             [{state['youtube_ws']}]
     8. Replace Active Fakes

  :: UPDATES
     9. Update IPSet List
     10. Update Hosts File
     11. Check for Updates

  :: TOOLS
     12. Run Diagnostics
     13. Run Tests

  :: NETWORK
     14. Roblox Image DNS (all apps) [{roblox_dns}]

  ----------------------------------------
     0. Exit
""")


def install():
    print("Pick one of the options:")
    strategies = files()
    index = select([path.name for path in strategies], f"Select option (0-{len(strategies)}, default: 0): ")
    if index is not None:
        core.apply(strategies[index], enable=True)


def remove():
    units = [unit for unit in (core.SERVICE, core.LEGACY_SERVICE) if unit_fragment(unit)]
    if not units:
        print(f'Service "{core.SERVICE}" is not installed.')
    for unit in units:
        core.run(core.privileged(["systemctl", "disable", "--now", unit]))
    timer = "zapret2-list-update.timer"
    if unit_fragment(timer):
        subprocess.run(core.privileged(["systemctl", "disable", "--now", timer]), check=False)

    if unit_fragment(core.SERVICE) == str(SYSTEMD_UNIT) and SYSTEMD_UNIT.exists():
        core.run(core.privileged(["rm", "-f", SYSTEMD_UNIT]))
        core.run(core.privileged(["systemctl", "daemon-reload"]))
    if shutil.which("pkill"):
        for process in ("nfqws2", "nfqws"):
            subprocess.run(core.privileged(["pkill", "-x", process]), check=False)
    print("Services stopped and removed. Program files retained for reinstallation.")


def status():
    if service_installed():
        strategy = core.settings()["strategy"].removesuffix(".bat")
        print(f'Service strategy installed from "{strategy}"')
    subprocess.run(["systemctl", "status", core.SERVICE, "--no-pager"])
    print("\nnfqws2 process:")
    subprocess.run(["pgrep", "-af", "nfqws2"])
    if subprocess.run(["systemctl", "is-active", "--quiet", core.LEGACY_SERVICE]).returncode == 0:
        print("Warning: the previous zapret service is still active.")


def ports(value):
    value = value.replace(" ", "") or "1024-65535"
    if not re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", value):
        raise ValueError("Invalid ports/ranges")
    for item in value.split(","):
        numbers = list(map(int, item.split("-")))
        if not 1 <= numbers[0] <= numbers[-1] <= 65535:
            raise ValueError("Invalid ports/ranges")
    return value


def _save_game(state):
    core.save(state)


def game():
    while True:
        clear()
        state = core.settings()
        print("Select game filter option:")
        for index, (mode, label) in enumerate(
            zip(["disabled", "all", "tcp", "udp"], ["Disable", "TCP and UDP", "TCP", "UDP"]), 1
        ):
            print(f"  {index}. {'* ' if state['mode'] == mode else '  '}{label}")
        print(
            f"\n  5. Change TCP port range (current: {state['tcp']})"
            f"\n  6. Change UDP port range (current: {state['udp']})"
            "\n  7. Change TCP and UDP port ranges\n\n  0. Back\n"
        )
        choice = input("Select option (0-7, default: 0): ").strip() or "0"
        if choice == "0":
            return
        if choice in ("1", "2", "3", "4"):
            state["mode"] = ["disabled", "all", "tcp", "udp"][int(choice) - 1]
        elif choice in ("5", "6", "7"):
            print("Changing ports (example: 1024-1934,1936-65535, default: 1024-65535)")
            try:
                value = ports(input("Enter ports/ranges: "))
            except ValueError:
                _report("error", "Invalid input. Please enter valid ports/ranges.")
                pause()
                continue
            for key in (["tcp", "udp"] if choice == "7" else ["tcp"] if choice == "5" else ["udp"]):
                state[key] = value
        else:
            return
        _save_game(state)
        pending()
        pause()


def ip_switch():
    path = SRC / "lists/ipset-all.txt"
    backup = path.with_suffix(".txt.backup")
    mode = ipstatus()
    if mode == "loaded":
        print("Switching to none mode...")
        shutil.copy2(path, backup)
        path.write_text("203.0.113.113/32\n")
    elif mode == "none":
        print("Switching to any mode...")
        path.write_text("")
    elif backup.exists():
        print("Switching to loaded mode...")
        shutil.copy2(backup, path)
    else:
        raise ValueError("No backup to restore. Update list from service menu first")
    pending()


def toggle_updates():
    state = core.settings()
    state["updates"] = not state["updates"]
    core.save(state)
    print("Enabling check updates..." if state["updates"] else "Disabling check updates...")


def youtube_ws_switch():
    while True:
        clear()
        state = core.settings()
        print(f"\n  YouTube WS [{state['youtube_ws']}]\n")
        for index, mode in enumerate(core.YOUTUBE_WS_MODES, 1):
            print(f"  {index}. {mode}")
        print("  0. Back\n")
        choice = input(f"Select option (0-{len(core.YOUTUBE_WS_MODES)}, default: 0): ").strip() or "0"
        if choice == "0":
            return
        if not choice.isdigit() or not 1 <= int(choice) <= len(core.YOUTUBE_WS_MODES):
            return
        state["youtube_ws"] = core.YOUTUBE_WS_MODES[int(choice) - 1]
        core.save(state)
        print("Reapply the selected strategy with option 1 to apply the change")
        pause()
        return


def replace_fakes():
    candidates = sorted(
        path for path in (SRC / "bin").glob("*.bin") if not path.name.startswith("ACTIVE_")
    )
    active_files = ["ACTIVE_DISCORD_UDP.bin", "ACTIVE_GAME_UDP.bin"]

    if not (SRC / "bin").is_dir():
        print("Error: bin folder not found.")
        pause()
        return
    if not candidates:
        print("No .bin files were found in the bin folder.")
        pause()
        return

    def current(name):
        active_path = SRC / "bin" / name
        if not active_path.is_file():
            return "(not found)"
        active = active_path.read_bytes()
        return next((path.stem for path in candidates if path.read_bytes() == active), "(custom)")

    while True:
        clear()
        print(
            "Enter the fake type number and the fake file number to replace it with.\n"
            "Example: 1 4 (replaces Discord UDP with fake file under number 4)\n"
            "         2 1 (replaces GameFilter UDP with fake file under number 1)\n\n"
            "  ----------------------------------------\n\nFake types:"
        )
        print("  1. Discord UDP     (current: " + current(active_files[0]) + ")")
        print("  2. GameFilter UDP  (current: " + current(active_files[1]) + ")\n\nFake files:")
        for index, path in enumerate(candidates, 1):
            print(f"  {index}. {path.stem}")
        print("\n  0. Back (or press Enter)\n")
        value = input("Enter choice: ").strip()
        if not value or value == "0":
            return
        parts = value.split()
        try:
            fake_type, fake_index = int(parts[0]), int(parts[1])
        except (IndexError, ValueError):
            _report("error", "Invalid fake type or file number.")
            pause()
            continue
        if fake_type not in (1, 2):
            _report("error", "Invalid fake type.")
            pause()
            continue
        if not 1 <= fake_index <= len(candidates):
            _report("error", "Invalid fake file number.")
            pause()
            continue
        target = SRC / "bin" / active_files[fake_type - 1]
        shutil.copy2(target, target.with_suffix(".bin.backup"))
        shutil.copy2(candidates[fake_index - 1], target)
        _report("ok", "Active fake file replaced successfully.")
        pending()
        pause()


def fetch(url, timeout=25, no_cache=False):
    command = [
        "curl", "--fail", "--location", "--silent", "--show-error",
        "--connect-timeout", str(min(8, timeout)), "--max-time", str(timeout),
    ]
    if no_cache:
        command.extend(["--header", "Cache-Control: no-cache"])
    command.append(url)
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace"))
    return result.stdout


def ip_update():
    if ipstatus() != "loaded":
        print(f"[WARNING] A successful update will reset the IPSet filter from '{ipstatus()}' to 'loaded'.")
    print("Updating ipset-all...")
    data = fetch(BASE + ".service/ipset-service.txt").decode("utf-8-sig")
    count = 0
    for line in data.splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            ipaddress.ip_network(value, strict=False)
            count += 1
    if not count:
        raise ValueError("Downloaded IP list is empty")
    path = SRC / "lists/ipset-all.txt"
    shutil.copy2(path, path.with_suffix(".txt.backup"))
    temp = path.with_suffix(".tmp")
    temp.write_text(data)
    temp.replace(path)
    print("Updated", count, "networks")
    pending()


def hosts_update():
    print("Downloading hosts entries...")
    data = fetch(BASE + ".service/hosts").decode("utf-8-sig")
    entries = []
    for line in data.splitlines():
        clean = line.split("#", 1)[0].strip()
        if not clean:
            continue
        parts = clean.split()
        ipaddress.ip_address(parts[0])
        if len(parts) < 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", value) for value in parts[1:]):
            raise ValueError("Invalid hosts file")
        entries.append(clean)
    if not entries:
        raise ValueError("Downloaded hosts entries are empty")
    start, end = "# BEGIN Flowseal Linux", "# END Flowseal Linux"
    target = pathlib.Path("/etc/hosts")
    old = target.read_text()
    base = re.sub(re.escape(start) + r".*?" + re.escape(end) + r"\n?", "", old, flags=re.S)
    new = base.rstrip() + "\n\n" + start + "\n" + "\n".join(entries) + "\n" + end + "\n"
    print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile="/etc/hosts", tofile="proposed /etc/hosts")))
    if input("Apply these hosts entries? (Y/N, default: N): ").lower() != "y":
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"/etc/hosts.flowseal-backup-{stamp}"
    core.run(core.privileged(["cp", "/etc/hosts", backup]))
    with tempfile.NamedTemporaryFile(mode="w") as temp:
        temp.write(new)
        temp.flush()
        core.run(core.privileged(["install", "-m", "644", temp.name, "/etc/hosts"]))
    subprocess.run(["resolvectl", "flush-caches"], check=False)


def updates():
    version = fetch(BASE + ".service/version.txt", timeout=5, no_cache=True).decode("utf-8-sig").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", version):
        raise ValueError("Invalid version received from Flowseal")
    if version == VERSION:
        print("Latest version installed:", VERSION)
    else:
        print("New version available:", version)
        print("Release page:", "https://github.com/Flowseal/zapret-discord-youtube/releases/tag/" + version)
        print("Opening the download page...")
        webbrowser.open("https://github.com/Flowseal/zapret-discord-youtube/releases/latest")


def _soft_update_check():
    try:
        updates()
    except ValueError as error:
        print("Warning: failed to fetch the latest version. This warning does not affect zapret:", error)


def _report(level, message):
    colors = {"ok": "32", "error": "31", "warn": "33", "info": "36"}
    if os.isatty(1):
        print(f"\033[{colors[level]}m{message}\033[0m")
    else:
        print(message)


def _systemd_units():
    result = subprocess.run(
        ["systemctl", "list-unit-files", "--type=service", "--no-legend", "--no-pager"],
        capture_output=True,
        text=True,
    )
    return {line.split()[0] for line in result.stdout.splitlines() if line.split()}


def _process_lines():
    if not shutil.which("ps"):
        return []
    result = subprocess.run(["ps", "-eo", "pid=,comm=,args="], capture_output=True, text=True)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _matching_items(items, pattern):
    regex = re.compile(pattern, re.I)
    return [item for item in items if regex.search(item)]


def _safe_proxy(value):
    parsed = urllib.parse.urlsplit(value if "://" in value else "//" + value)
    if parsed.hostname:
        return parsed.hostname + (f":{parsed.port}" if parsed.port else "")
    return "configured"


def _proxy_settings():
    values = [
        f"{key}={_safe_proxy(value)}"
        for key in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        if (value := os.environ.get(key))
    ]
    if shutil.which("gsettings"):
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.system.proxy", "mode"],
            capture_output=True,
            text=True,
        )
        mode = result.stdout.strip().strip("'") if result.returncode == 0 else "none"
        if mode != "none":
            values.append("GNOME proxy mode=" + mode)
            if mode == "manual":
                for kind in ("http", "https", "socks"):
                    host = subprocess.run(
                        ["gsettings", "get", f"org.gnome.system.proxy.{kind}", "host"],
                        capture_output=True,
                        text=True,
                    )
                    port = subprocess.run(
                        ["gsettings", "get", f"org.gnome.system.proxy.{kind}", "port"],
                        capture_output=True,
                        text=True,
                    )
                    host_value = host.stdout.strip().strip("'") if host.returncode == 0 else ""
                    port_value = port.stdout.strip() if port.returncode == 0 else "0"
                    if host_value and host_value not in ("''", ""):
                        values.append(f"{kind}={host_value}:{port_value}")
    return values


def _discord_profiles():
    home = pathlib.Path.home()
    return [
        ("Discord", [home / ".config/discord", home / ".var/app/com.discordapp.Discord/config/discord", home / "snap/discord/current/.config/discord"]),
        ("Discord PTB", [home / ".config/discordptb", home / ".var/app/com.discordapp.DiscordPTB/config/discordptb"]),
        ("Discord Canary", [home / ".config/discordcanary", home / ".var/app/com.discordapp.DiscordCanary/config/discordcanary"]),
        ("Discord Development", [home / ".config/discorddevelopment", home / ".var/app/com.discordapp.DiscordDevelopment/config/discorddevelopment"]),
    ]


def clear_discord_cache():
    processes = _process_lines()
    app_pattern = re.compile(r"(?:^|[/\s])(?:discord|discordptb|discordcanary|discorddevelopment)(?:$|[/\s])", re.I)
    running_apps = {}
    for line in processes:
        match = re.match(r"(\d+)\s+\S+\s+(.*)$", line)
        if match and app_pattern.search(match.group(2)):
            pid = int(match.group(1))
            command = match.group(2).lower()
            if "canary" in command:
                name = "Discord Canary"
            elif "development" in command:
                name = "Discord Development"
            elif "ptb" in command:
                name = "Discord PTB"
            else:
                name = "Discord"
            running_apps.setdefault(name, []).append(pid)
    pids = [pid for group in running_apps.values() for pid in group]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError:
            _report("error", f"Unable to close Discord process {pid}")
    deadline = time.monotonic() + 5
    while pids and time.monotonic() < deadline:
        pids = [pid for pid in pids if pathlib.Path(f"/proc/{pid}").exists()]
        if pids:
            time.sleep(0.1)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if pids:
        time.sleep(0.2)

    found = False
    for name, profile_paths in _discord_profiles():
        profiles = [path for path in profile_paths if path.is_dir()]
        if not profiles:
            continue
        found = True
        remaining = [pid for pid in running_apps.get(name, []) if pathlib.Path(f"/proc/{pid}").exists()]
        if remaining:
            _report("error", f"Unable to close {name}")
        elif name in running_apps:
            _report("ok", f"{name} was successfully closed")
        for profile in profiles:
            for cache_name in ("Cache", "Code Cache", "GPUCache"):
                cache = profile / cache_name
                if cache.is_dir() and not cache.is_symlink():
                    try:
                        shutil.rmtree(cache)
                        _report("ok", f"Successfully deleted {cache}")
                    except OSError:
                        _report("error", f"Failed to delete {cache}")
                else:
                    _report("error", f"{cache} does not exist")
    if not found:
        _report("error", "Discord installations were not found")


def diagnostics():
    _report("ok", f"Zapret is installed in: '{ROOT}'")
    print()

    nfqws = pathlib.Path(core.NF)
    if nfqws.is_file() and os.access(nfqws, os.X_OK):
        _report("ok", "zapret2 nfqws2 check passed")
    else:
        _report("error", f"[X] nfqws2 executable not found: {nfqws}")
    module = pathlib.Path("/sys/module/nfnetlink_queue")
    if module.exists():
        _report("ok", "NFQUEUE kernel module check passed")
    elif shutil.which("modprobe"):
        _report("warn", "[?] NFQUEUE module is not loaded. Attempting to load nfnetlink_queue...")
        result = subprocess.run(core.privileged(["modprobe", "nfnetlink_queue"]), check=False)
        if result.returncode == 0:
            _report("ok", "NFQUEUE module successfully loaded")
        else:
            _report("error", "[X] Failed to load NFQUEUE module")
    else:
        _report("error", "[X] NFQUEUE module and modprobe were not found")
    print()

    proxies = _proxy_settings()
    if proxies:
        _report("warn", "[?] System proxy is enabled: " + ", ".join(proxies))
        _report("warn", "Make sure it is valid or disable it if you do not use a proxy")
    else:
        _report("ok", "Proxy check passed")
    print()

    timestamp = subprocess.run(["sysctl", "-n", "net.ipv4.tcp_timestamps"], capture_output=True, text=True)
    if timestamp.returncode == 0 and timestamp.stdout.strip() == "1":
        _report("ok", "TCP timestamps check passed")
    elif timestamp.returncode == 0:
        _report("warn", "[?] TCP timestamps are disabled. Enabling timestamps...")
        if core.enable_tcp_timestamps():
            _report("ok", "TCP timestamps successfully enabled")
        else:
            _report("error", "[X] Failed to enable TCP timestamps")
    else:
        _report("warn", "[?] Could not read the TCP timestamp setting")
    print()

    units = _systemd_units()
    processes = _process_lines()
    check_warnings = [
        ("Adguard", r"adguard", "[X] Adguard process found. Adguard may cause problems with Discord"),
        ("Killer", r"killer", "[X] Killer services found. Killer conflicts with zapret"),
        ("Intel Connectivity", r"intel.*connectivity.*network|connectivity.*network.*intel", "[X] Intel Connectivity Network Service found. It may conflict with zapret"),
        ("Check Point", r"tracsrvwrapper|\bepwd\b|check.?point", "[X] Check Point services found. Check Point may conflict with zapret"),
        ("SmartByte", r"smartbyte", "[X] SmartByte services found. SmartByte may conflict with zapret"),
    ]
    for label, pattern, message in check_warnings:
        matches = _matching_items(units | set(processes), pattern)
        if matches:
            _report("error", message)
            _report("info", "  " + ", ".join(matches[:5]))
        else:
            _report("ok", label + " check passed")
    print()

    if any(character in str(ROOT) for character in "\u0430\u044f\u0451\u0410\u042f\u0401"):
        _report("info", "Linux supports Unicode paths; this does not limit zapret2")
    else:
        _report("ok", "Unicode path check passed")
    synced = _matching_items([str(ROOT)], r"(?:onedrive|dropbox|google drive|nextcloud)")
    if synced:
        _report("warn", "[?] Zapret is installed in a synchronized folder. Move it to a local folder if file updates fail")
    else:
        _report("ok", "Cloud-synced folder check passed")
    print()

    interfaces = subprocess.run(["ip", "-brief", "link"], capture_output=True, text=True)
    tun_devices = [line.split()[0] for line in interfaces.stdout.splitlines() if re.search(r"\b(?:tun|tap|wg|tailscale|awg|ppp|zt)[\w.-]*\b", line, re.I)]
    vpn_units = _matching_items(units, r"vpn|happ|openvpn|wireguard|tailscale|mullvad|proton|nordvpn|amnezia|tun2socks")
    if vpn_units or tun_devices:
        detail = ", ".join(vpn_units + tun_devices)
        _report("warn", f"[?] VPN interfaces/services found: {detail}. Some VPNs can conflict with zapret")
        _report("warn", "Make sure that all VPNs are disabled while choosing a strategy")
    else:
        _report("ok", "VPN check passed")
    print()

    dns = subprocess.run(["resolvectl", "status", "--no-pager"], capture_output=True, text=True)
    if dns.returncode == 0 and re.search(r"DNSOverTLS:\s+(?:yes|opportunistic)", dns.stdout, re.I):
        _report("ok", "Secure DNS check passed")
    else:
        _report("warn", "[?] Make sure you have configured secure DNS in a browser with a non-default DNS provider")
    print()

    hosts = pathlib.Path("/etc/hosts")
    if hosts.exists() and re.search(r"youtube\.com|youtu\.be", hosts.read_text(errors="replace"), re.I):
        _report("warn", "[?] Your hosts file contains entries for youtube.com or youtu.be. This may cause problems with YouTube access")

    active = core._systemctl_state("is-active", core.SERVICE)
    if active:
        _report("ok", "zapret2 service is RUNNING")
    else:
        _report("error", "[X] zapret2 service is NOT running")
    if core._systemctl_state("is-active", core.LEGACY_SERVICE):
        _report("warn", "[?] The previous zapret service is active alongside zapret2")
    print("\nRecent service log:")
    subprocess.run(["journalctl", "-u", core.SERVICE, "-n", "25", "--no-pager"])
    print("\nFirewall rules:")
    firewall = subprocess.run(core.privileged(["nft", "list", "table", "inet", "zapret"]))
    if firewall.returncode:
        _report("warn", "[?] Could not read the zapret nftables table")

    conflict_patterns = r"^(?:goodbyedpi|discordfix.?zapret|winws1|winws2)(?:@[^.]*)?\.service$"
    conflicts = sorted(unit for unit in units if re.search(conflict_patterns, unit, re.I))
    if core.LEGACY_SERVICE + ".service" in units and core.LEGACY_SERVICE != core.SERVICE:
        conflicts.append(core.LEGACY_SERVICE + ".service")
    if conflicts:
        _report("error", "[X] Conflicting bypass services found: " + " ".join(conflicts))
        choice = input("Do you want to stop and disable these services? (Y/N) (default: N) ").strip()
        if choice.lower() == "y":
            for unit in conflicts:
                name = unit.removesuffix(".service")
                _report("warn", "Stopping and disabling service: " + name)
                result = subprocess.run(core.privileged(["systemctl", "disable", "--now", name]), check=False)
                _report("ok" if result.returncode == 0 else "error", "Service update completed: " + name)
        print()
    else:
        _report("ok", "Conflicting bypass service check passed")
        print()

    print("\nProfile validation:")
    validate_all()
    choice = input("Do you want to clear the Discord cache (Stable, PTB, Canary, Development)? (Y/N) (default: Y) ").strip()
    if choice.lower() in ("", "y"):
        clear_discord_cache()


def validate_all():
    failed = 0
    for path in files():
        try:
            core.check(path, True)
            print("PASS", path.name)
        except (ValueError, OSError) as error:
            failed += 1
            print("FAIL", path.name, error)
    return failed


def endpoints():
    text = (SRC / "utils/targets.txt").read_text() if (SRC / "utils/targets.txt").exists() else ""
    return re.findall(r'^\s*(\w+)\s*=\s*"([^"]+)"', text, re.M)


def _http_probe(url, label, timeout):
    args = [
        "curl", "-q", "--noproxy", "*", "-I", "-s", "--show-error",
        "--max-time", str(timeout), "--connect-timeout", str(min(2, timeout)),
        "-o", os.devnull, "-w", "%{http_code}",
    ]
    if label == "HTTP":
        args.append("--http1.1")
    elif label == "TLS1.2":
        args.extend(["--tlsv1.2", "--tls-max", "1.2"])
    else:
        args.extend(["--tlsv1.3", "--tls-max", "1.3"])
    result = subprocess.run(args + [url], capture_output=True, text=True)
    error = result.stderr.lower()
    if re.search(r"could not resolve host|certificate|ssl certificate|self[- ]?signed|issuer certificate", error):
        token = f"{label}:SSL"
    elif result.returncode == 35 or re.search(r"not supported|unsupported|unknown option|schannel", error):
        token = f"{label}:UNSUP"
    elif result.returncode == 0:
        token = f"{label}:OK"
    else:
        token = f"{label}:ERROR"
    return token


def _ping(host):
    result = subprocess.run(["ping", "-c", "1", "-W", "1", host], capture_output=True, text=True)
    if result.returncode:
        return "Timeout"
    match = re.search(r"time[=<]([\d.]+)\s*ms", result.stdout)
    return f"{round(float(match.group(1))):.0f} ms" if match else "0 ms"


def _standard_target(item, timeout):
    name, value = item
    if value.startswith("PING:"):
        host = value[5:].strip()
        return {"Name": name, "HttpTokens": [], "PingResult": _ping(host), "IsUrl": False}
    parsed = urllib.parse.urlsplit(value)
    tokens = [_http_probe(value, label, timeout) for label in ("HTTP", "TLS1.2", "TLS1.3")]
    return {"Name": name, "HttpTokens": tokens, "PingResult": _ping(parsed.hostname or value), "IsUrl": True}


def _load_standard_targets():
    targets = endpoints()
    if targets:
        print("[INFO] Loaded targets from targets.txt")
        print("[INFO] Targets loaded:", len(targets))
        return targets
    print("[INFO] targets.txt missing or empty. Using defaults.")
    return [
        ("Discord Main", "https://discord.com"),
        ("Discord Gateway", "https://gateway.discord.gg"),
        ("Discord CDN", "https://cdn.discordapp.com"),
        ("Discord Updates", "https://updates.discord.com"),
        ("YouTube Web", "https://www.youtube.com"),
        ("YouTube Short", "https://youtu.be"),
        ("YouTube Image", "https://i.ytimg.com"),
        ("YouTube Video Redirect", "https://redirector.googlevideo.com"),
        ("Google Main", "https://www.google.com"),
        ("Google Gstatic", "https://www.gstatic.com"),
        ("Cloudflare Web", "https://www.cloudflare.com"),
        ("Cloudflare CDN", "https://cdnjs.cloudflare.com"),
        ("Cloudflare DNS 1.1.1.1", "PING:1.1.1.1"),
        ("Cloudflare DNS 1.0.0.1", "PING:1.0.0.1"),
        ("Google DNS 8.8.8.8", "PING:8.8.8.8"),
        ("Google DNS 8.8.4.4", "PING:8.8.4.4"),
        ("Quad9 DNS 9.9.9.9", "PING:9.9.9.9"),
    ]


def _dpi_targets(timeout):
    custom = os.environ.get("MONITOR_HOST")
    if custom:
        return [{"Id": "CUSTOM", "Provider": "Custom", "Country": "💡", "Host": custom}]
    try:
        request = urllib.request.Request(DPI_SUITE_URL, headers={"User-Agent": "zapret-manager/2.0.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            suite = json.load(response)
        return [
            {"Id": entry["id"], "Provider": entry["provider"], "Country": entry["country"], "Host": entry["host"]}
            for entry in suite
        ]
    except (OSError, ValueError, KeyError) as error:
        print("[WARN] Fetch dpi suite failed:", error)
        return []


def _env_int(name, default, minimum=1):
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _dpi_request(target, label, payload_path, timeout, range_bytes):
    args = [
        "curl", "-q", "--noproxy", "*", "--range", f"0-{range_bytes - 1}",
        "-m", str(timeout), "--connect-timeout", str(min(3, timeout)),
        "-w", "%{http_code} %{size_upload} %{size_download} %{time_total}",
        "-o", os.devnull, "-X", "POST", "--data-binary", "@" + str(payload_path), "-s",
    ]
    if label == "HTTP":
        args.append("--http1.1")
    elif label == "TLS1.2":
        args.extend(["--tlsv1.2", "--tls-max", "1.2"])
    else:
        args.extend(["--tlsv1.3", "--tls-max", "1.3"])
    result = subprocess.run(args + ["https://" + target["Host"]], capture_output=True, text=True)
    text = result.stdout.strip()
    code, up, down, elapsed = "NA", 0, 0, -1.0
    match = re.match(r"^(\d{3})\s+(\d+)\s+(\d+)\s+([\d.]+)$", text)
    if match:
        code, up, down, elapsed = match.group(1), int(match.group(2)), int(match.group(3)), float(match.group(4))
    elif result.returncode == 35 or re.search(
        r"not supported|does not support|unsupported protocol|unknown option|unsupported option|schannel|SSL",
        result.stderr,
        re.I,
    ):
        code = "UNSUP"
    elif result.stderr.strip():
        code = "ERR"
    status = "OK"
    if code == "UNSUP":
        status = "UNSUPPORTED"
    elif result.returncode or code in ("ERR", "NA"):
        status = "FAIL"
    if up > 0 and down == 0 and elapsed >= timeout and result.returncode:
        status = "LIKELY_BLOCKED"
    return {
        "TestLabel": label,
        "Code": code,
        "UpBytes": up,
        "UpKB": round(up / 1024, 1),
        "DownBytes": down,
        "DownKB": round(down / 1024, 1),
        "Time": elapsed,
        "Status": status,
    }


def _dpi_target(target, payload_path, timeout, range_bytes):
    lines = [_dpi_request(target, label, payload_path, timeout, range_bytes) for label in ("HTTP", "TLS1.2", "TLS1.3")]
    return {**target, "Lines": lines, "Warned": any(line["Status"] == "LIKELY_BLOCKED" for line in lines)}


def _restore_interrupted_ipset_test():
    marker = SRC / "ipset_switched.flag"
    backup = SRC / "lists/ipset-all.test-backup.txt"
    if not marker.exists():
        return
    print("[INFO] Detected leftover ipset switch flag. Restoring ipset...")
    if backup.exists():
        backup.replace(SRC / "lists/ipset-all.txt")
    else:
        print("[WARN] No test backup was found; keeping the current IPSet file.")
    marker.unlink(missing_ok=True)


def _select_test_configs(all_files):
    while True:
        print("\nSelect test run mode:")
        print("  [1] All configs")
        print("  [2] Selected configs")
        mode = input("Enter 1 or 2: ").strip()
        if mode == "1":
            return all_files
        if mode != "2":
            print("Incorrect input. Please try again.")
            continue
        while True:
            print("\nAvailable configs:")
            for index, path in enumerate(all_files, 1):
                print(f"  [{index}] {path.name}")
            value = input("Enter numbers (e.g. 1,3,5), ranges (e.g. 2-7), or mixed. '0' for all: ").strip()
            if value == "0":
                return all_files
            tokens = re.split(r"[,\s]+", value)
            indices = set()
            valid_format = True
            for token in tokens:
                match = re.fullmatch(r"(\d+)(?:-(\d+))?", token)
                if not match:
                    valid_format = False
                    continue
                start = int(match.group(1))
                end = int(match.group(2) or start)
                if start > end:
                    print(f"  [WARN] Invalid range '{token}' (start > end). Skipping.")
                    continue
                if start < 1 or end > len(all_files):
                    print(f"  [WARN] Range '{token}' out of bounds (valid: 1-{len(all_files)}). Skipping invalid parts.")
                indices.update(index for index in range(max(1, start), min(len(all_files), end) + 1))
            if not valid_format:
                print("Invalid input format. Use numbers, ranges (1-5), or combinations (1,3-7,10). Try again.")
            if not indices:
                print("No valid configs selected. Try again.")
                continue
            selected = [all_files[index - 1] for index in sorted(indices)]
            print("Selected configs:", ", ".join(str(index) for index in sorted(indices)))
            return selected


def _analytics(results):
    summary = {}
    for result in results:
        config = result["Config"]
        if result["Type"] == "standard":
            current = summary.setdefault(config, {"OK": 0, "ERROR": 0, "UNSUP": 0, "PingOK": 0, "PingFail": 0})
            for target in result["Results"]:
                for token in target["HttpTokens"]:
                    if token.endswith(":OK"):
                        current["OK"] += 1
                    elif token.endswith(":UNSUP"):
                        current["UNSUP"] += 1
                    else:
                        current["ERROR"] += 1
                if target["PingResult"] not in ("Timeout", "n/a"):
                    current["PingOK"] += 1
                else:
                    current["PingFail"] += 1
        else:
            current = summary.setdefault(config, {"OK": 0, "FAIL": 0, "UNSUPPORTED": 0, "LIKELY_BLOCKED": 0})
            for target in result["Results"]:
                for line in target["Lines"]:
                    if line["Status"] == "OK":
                        current["OK"] += 1
                    elif line["Status"] == "UNSUPPORTED":
                        current["UNSUPPORTED"] += 1
                    elif line["Status"] == "LIKELY_BLOCKED":
                        current["LIKELY_BLOCKED"] += 1
                    else:
                        current["FAIL"] += 1
    return summary


def _write_test_report(results, summary, test_type, ipset_before, selected_count, targets_count, failed_configs):
    report_dir = SRC / "utils/test results"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report = report_dir / f"test_results_{stamp}.txt"
    started = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [
        "=== ZAPRET TEST REPORT ===",
        f"Zapret     : {VERSION}",
        f"Started    : {started}",
        f"Test type  : {test_type}",
        f"IPSet      : {ipset_before}",
        f"Configs    : {len(results)} of {selected_count} tested",
        f"Targets    : {targets_count} per config",
        f"Linux      : {pathlib.Path('/etc/os-release').read_text().splitlines()[0] if pathlib.Path('/etc/os-release').exists() else 'unknown'}",
        f"Python     : {subprocess.run(['python3', '--version'], capture_output=True, text=True).stdout.strip()}",
        f"curl       : {subprocess.run(['curl', '--version'], capture_output=True, text=True).stdout.splitlines()[0] if shutil.which('curl') else 'not found'}",
        "",
    ]
    if failed_configs:
        lines.extend(["=== STRATEGIES THAT FAILED TO START ===", *failed_configs, ""])
    for result in results:
        lines.append(f"Config: {result['Config']} (Type: {result['Type']})")
        if result["Type"] == "standard":
            for target in result["Results"]:
                tokens = " ".join(target["HttpTokens"])
                lines.append(f"  {target['Name']} : {tokens} | Ping: {target['PingResult']}")
        else:
            for target in result["Results"]:
                lines.append(f"  Target: [{target.get('Country', '')}] {target['Id']} ({target['Provider']})")
                for item in target["Lines"]:
                    lines.append(
                        f"    {item['TestLabel']}: code={item['Code']}  up={item['UpKB']} KB  "
                        f"down={item['DownKB']} KB  time={item['Time']}s  status={item['Status']}"
                    )
        lines.append("")
    lines.append("=== ANALYTICS ===")
    best = None
    best_score = -1
    best_ping = -1
    for config, counts in summary.items():
        if "PingOK" in counts:
            lines.append(
                f"{config} : HTTP OK: {counts['OK']:3}, ERR: {counts['ERROR']:3}, "
                f"UNSUP: {counts['UNSUP']:3}, Ping OK: {counts['PingOK']:3}, Fail: {counts['PingFail']:3}"
            )
            ping_score = counts["PingOK"]
        else:
            lines.append(
                f"{config} : OK: {counts['OK']:3}, FAIL: {counts.get('FAIL', 0):3}, "
                f"UNSUP: {counts.get('UNSUPPORTED', 0):3}, BLOCKED: {counts.get('LIKELY_BLOCKED', 0):3}"
            )
            ping_score = 0
        score = counts["OK"]
        if score > best_score or (score == best_score and ping_score > best_ping):
            best, best_score, best_ping = config, score, ping_score
    lines.extend(["", f"Best strategy: {best}"])
    report.write_text("\n".join(lines) + "\n")
    print("Results saved to", report)
    return report


def tests():
    _restore_interrupted_ipset_test()
    if not shutil.which("curl"):
        print("[ERROR] curl not found. Install curl and rerun.")
        return
    if not pathlib.Path(core.NF).is_file() or not core.CONFIG.is_file() or not service_installed():
        print("[ERROR] zapret2 is not installed. Run ./install.sh before testing strategies.")
        return

    original_ipset = ipstatus()
    if original_ipset != "any":
        print(f"[INFO] Current ipset status: {original_ipset}")
        print("[WARNING] Ipset will be switched to 'any' for accurate DPI tests.")
        print("[WARNING] If you close the window with the X button, ipset will NOT restore immediately.")
        print("[WARNING] It will be restored automatically on the next script run.")

    while True:
        print("\nSelect test type:")
        print("  [1] Standard tests (HTTP/ping)")
        print("  [2] DPI checkers (TCP 16-20 freeze)")
        test_choice = input("Enter 1 or 2: ").strip()
        if test_choice in ("1", "2"):
            break
        print("Incorrect input. Please try again.")
    test_type = "standard" if test_choice == "1" else "dpi"
    selected = _select_test_configs(files())
    if not selected:
        print("[ERROR] No general*.bat files found")
        return

    standard_targets = _load_standard_targets() if test_type == "standard" else []
    timeout = _env_int("MONITOR_TIMEOUT", 5) if test_type == "dpi" else _env_int("TEST_CURL_TIMEOUT", 4)
    range_bytes = _env_int("MONITOR_RANGE", 65536, 1024)
    max_parallel = _env_int(
        "MONITOR_MAX_PARALLEL" if test_type == "dpi" else "TEST_MAX_PARALLEL",
        min(16, max(8, (os.cpu_count() or 4) * 2)),
    )
    dpi_targets = _dpi_targets(timeout) if test_type == "dpi" else []
    if test_type == "dpi" and not dpi_targets:
        print("[ERROR] The DPI checker suite could not be loaded.")
        return

    original_state = core.settings()
    original_config = core.CONFIG.read_bytes()
    assets_before = set(core.ENGINE.glob("flowseal-*"))
    v2_unit_was_installed = bool(unit_fragment(core.SERVICE))
    was_active = core._systemctl_state("is-active", core.SERVICE)
    was_enabled = core._systemctl_state("is-enabled", core.SERVICE)
    legacy_was_active = core._systemctl_state("is-active", core.LEGACY_SERVICE)
    legacy_was_enabled = core._systemctl_state("is-enabled", core.LEGACY_SERVICE)
    list_path = SRC / "lists/ipset-all.txt"
    list_backup = SRC / "lists/ipset-all.test-backup.txt"
    results = []
    failed_configs = []
    test_list = None
    payload_file = None
    list_backup_created = False

    print("\n============================================================")
    print("                 ZAPRET CONFIG TESTS")
    print(f"                 Mode: {test_type.upper()}")
    print(f"                 Total configs: {len(selected):2}")
    print("============================================================")
    print("[WARNING] Tests may take several minutes to complete. Please wait...")

    try:
        if test_type == "dpi" and original_ipset != "any":
            print(f"[WARNING] Ipset is in '{original_ipset}' mode. Switching to 'any' for accurate DPI tests...")
            if list_path.exists():
                shutil.copy2(list_path, list_backup)
            else:
                list_backup.write_text("")
            list_backup_created = True
            test_list = SRC / "ipset_switched.flag"
            test_list.write_text("\n")
            list_path.write_text("")

        if test_type == "dpi":
            with tempfile.NamedTemporaryFile(prefix="zapret2-dpi-", delete=False) as temp:
                payload_file = pathlib.Path(temp.name)
                temp.write(os.urandom(range_bytes))

        for index, strategy in enumerate(selected, 1):
            print("\n------------------------------------------------------------")
            print(f"  [{index}/{len(selected)}] {strategy.name}")
            print("------------------------------------------------------------")
            try:
                print("  > Starting config...")
                core.apply(strategy, retain_history=False)
                if not core._systemctl_state("is-active", core.SERVICE):
                    raise ValueError("nfqws2 process not found")
            except (ValueError, OSError, subprocess.CalledProcessError) as error:
                failed_configs.append(strategy.name)
                print("  > Strategy failed to start. Skipping:", error)
                continue

            if test_type == "standard":
                print("  > Running tests...")
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_parallel) as pool:
                    target_results = list(pool.map(lambda item: _standard_target(item, timeout), standard_targets))
                max_name = max(10, *(len(item["Name"]) for item in target_results))
                for item in target_results:
                    print(f"  {item['Name']:<{max_name}}    {' '.join(item['HttpTokens'])} | Ping: {item['PingResult']}")
                results.append({"Config": strategy.name, "Type": "standard", "Results": target_results})
            else:
                print("  > Running DPI checkers...")
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_parallel) as pool:
                    target_results = list(
                        pool.map(
                            lambda target: _dpi_target(target, payload_file, timeout, range_bytes),
                            dpi_targets,
                        )
                    )
                for target in target_results:
                    print(f"\n=== [{target.get('Country', '')}][{target['Provider']}] {target['Id']} ===")
                    for item in target["Lines"]:
                        print(
                            f"[{item['TestLabel']}] code={item['Code']} buf_up={item['UpBytes']} bytes "
                            f"({item['UpKB']} KB) buf_down={item['DownBytes']} bytes "
                            f"({item['DownKB']} KB) time={item['Time']}s status={item['Status']}"
                        )
                results.append({"Config": strategy.name, "Type": "dpi", "Results": target_results})

        summary = _analytics(results)
        print("\n=== ANALYTICS ===")
        for config, counts in summary.items():
            print(config, counts)
        best = max(summary, key=lambda config: (summary[config]["OK"], summary[config].get("PingOK", 0)), default=None)
        print("\nBest strategy:", best)
        _write_test_report(results, summary, test_type, original_ipset, len(selected), len(dpi_targets or standard_targets), failed_configs)
        if test_type == "dpi":
            if any(target.get("Warned") for item in results for target in item["Results"]):
                print("[WARNING] Detected possible DPI TCP 16-20 blocking on one or more targets. Consider changing strategy/SNI/IP.")
            else:
                print("[OK] No 16-20KB freeze pattern detected across targets.")
        print("All tests finished.")
    finally:
        if payload_file and payload_file.exists():
            payload_file.unlink()
        if list_backup_created and list_backup.exists():
            list_backup.replace(list_path)
        if test_list and test_list.exists():
            test_list.unlink()

        core.save(original_state)
        with tempfile.NamedTemporaryFile(mode="wb", dir=core.DATA, delete=False) as temp:
            temp.write(original_config)
            staged_config = pathlib.Path(temp.name)
        try:
            core.run(core.privileged(["install", "-m", "644", str(staged_config), str(core.CONFIG)]))
        finally:
            staged_config.unlink(missing_ok=True)

        if was_active:
            core.run(core.privileged(["systemctl", "restart", core.SERVICE]))
        else:
            subprocess.run(core.privileged(["systemctl", "stop", core.SERVICE]), check=False)
        if legacy_was_active:
            core.run(core.privileged(["systemctl", "start", core.LEGACY_SERVICE]))
        if was_enabled:
            core.run(core.privileged(["systemctl", "enable", core.SERVICE]))
        else:
            subprocess.run(core.privileged(["systemctl", "disable", core.SERVICE]), check=False)
        if legacy_was_enabled:
            core.run(core.privileged(["systemctl", "enable", core.LEGACY_SERVICE]))

        if not v2_unit_was_installed and unit_fragment(core.SERVICE) == str(SYSTEMD_UNIT):
            core.run(core.privileged(["rm", "-f", SYSTEMD_UNIT]))
            core.run(core.privileged(["systemctl", "daemon-reload"]))

        restored = (
            core._systemctl_state("is-active", core.SERVICE) == was_active
            and core._systemctl_state("is-enabled", core.SERVICE) == was_enabled
            and core._systemctl_state("is-active", core.LEGACY_SERVICE) == legacy_was_active
            and core._systemctl_state("is-enabled", core.LEGACY_SERVICE) == legacy_was_enabled
            and bool(unit_fragment(core.SERVICE)) == v2_unit_was_installed
        )
        if restored:
            for asset in sorted(set(core.ENGINE.glob("flowseal-*")) - assets_before):
                result = subprocess.run(
                    core.privileged(["rm", "-rf", "--", asset]),
                    capture_output=True,
                    text=True,
                )
                if result.returncode:
                    _report("warn", f"Temporary test assets were kept: {asset}")
        else:
            _report("warn", "Service state was not fully restored; temporary assets were kept for recovery.")


def rollback():
    backups = sorted(core.ENGINE.glob("config.backup-*"), reverse=True)
    index = select([path.name for path in backups])
    if index is not None:
        core.run(core.privileged(["cp", str(backups[index]), str(core.CONFIG)]))
        core.run(core.privileged(["systemctl", "restart", core.SERVICE]))


def main():
    state = core.settings()
    core.sync_option_files(state)
    set_terminal_title()
    if state["updates"]:
        threading.Thread(target=_soft_update_check, name="flowseal-update-check", daemon=True).start()
    actions = {
        "1": install,
        "2": remove,
        "3": status,
        "5": ip_switch,
        "6": toggle_updates,
        "8": replace_fakes,
        "9": ip_update,
        "10": hosts_update,
        "11": updates,
        "12": diagnostics,
        "13": tests,
        "14": core.toggle_roblox_dns,
        "r": rollback,
    }
    while True:
        try:
            clear()
            menu()
            choice = input("   Select option (0-14): ").strip()
            if choice == "0":
                return 0
            if choice == "4":
                game()
                continue
            if choice == "7":
                youtube_ws_switch()
                continue
            if choice == "8":
                replace_fakes()
                continue
            if choice in actions:
                clear()
                actions[choice]()
                pause()
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            print("Error:", error)
            pause()
        except KeyboardInterrupt:
            print("\nCancelled.")
            pause()
        except EOFError:
            return 0
