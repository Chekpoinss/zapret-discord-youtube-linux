#!/usr/bin/env python3
"""Linux adapter for Flowseal 2.0.0 strategies and zapret2."""

import datetime
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid


ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "flowseal"
DATA = pathlib.Path(
    os.environ.get(
        "ZAPRET_MANAGER_STATE_DIR",
        str(pathlib.Path(os.environ.get("XDG_STATE_HOME", pathlib.Path.home() / ".local/state")) / "zapret-manager"),
    )
)
STATE = DATA / "settings.json"
ROBLOX_DNS_STATE = DATA / "roblox-dns.json"
ENGINE = pathlib.Path(os.environ.get("ZAPRET_ENGINE_DIR", "/opt/zapret2"))
NF = os.environ.get("ZAPRET_NFQWS", str(ENGINE / "nfq2/nfqws2"))
CONFIG = pathlib.Path(os.environ.get("ZAPRET_CONFIG", str(ENGINE / "config")))
SERVICE = "zapret2"
LEGACY_SERVICE = "zapret"
SERVICE_UNIT = pathlib.Path("/etc/systemd/system/zapret2.service")
SERVICE_UNIT_SOURCE = ENGINE / "init.d/systemd/zapret2.service"
TCP_TIMESTAMPS_DROPIN = pathlib.Path("/etc/sysctl.d/99-zapret-flowseal.conf")
TCP_TIMESTAMPS_KEY = "net.ipv4.tcp_timestamps"

YOUTUBE_WS_MODES = ("disabled", "ws-fake", "ws-disorder", "ws-disorder2")
ROBLOX_DNS_PROPERTIES = (
    "ipv4.dns",
    "ipv4.ignore-auto-dns",
    "ipv6.dns",
    "ipv6.ignore-auto-dns",
    "connection.dns-over-tls",
)
ROBLOX_DNS_SETTINGS = {
    "ipv4.dns": "9.9.9.9#dns.quad9.net,149.112.112.112#dns.quad9.net",
    "ipv4.ignore-auto-dns": "yes",
    "ipv6.dns": "",
    "ipv6.ignore-auto-dns": "yes",
    "connection.dns-over-tls": "yes",
}


def run(args):
    return subprocess.run(list(map(str, args)), check=True)


def privileged(args):
    command = list(map(str, args))
    return command if os.geteuid() == 0 else ["sudo", *command]


def enable_tcp_timestamps():
    current = subprocess.run(
        ["sysctl", "-n", TCP_TIMESTAMPS_KEY],
        capture_output=True,
        text=True,
    )
    if current.returncode == 0 and current.stdout.strip() == "1":
        return True

    try:
        old = TCP_TIMESTAMPS_DROPIN.read_text() if TCP_TIMESTAMPS_DROPIN.is_file() else ""
        configured = re.findall(
            r"^\s*" + re.escape(TCP_TIMESTAMPS_KEY) + r"\s*=\s*([^\s#]+)",
            old,
            re.M,
        )
        if not configured or configured[-1] != "1":
            desired = (old.rstrip() + "\n" if old.strip() else "") + f"{TCP_TIMESTAMPS_KEY} = 1\n"
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8") as staged:
                staged.write(desired)
                staged.flush()
                if TCP_TIMESTAMPS_DROPIN.exists():
                    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                    backup = pathlib.Path(str(TCP_TIMESTAMPS_DROPIN) + ".backup-" + stamp)
                    run(privileged(["cp", "--", str(TCP_TIMESTAMPS_DROPIN), str(backup)]))
                run(privileged(["install", "-m", "644", staged.name, str(TCP_TIMESTAMPS_DROPIN)]))
        enabled = subprocess.run(
            privileged(["sysctl", "-w", TCP_TIMESTAMPS_KEY + "=1"]),
            capture_output=True,
            text=True,
        )
        return enabled.returncode == 0
    except (OSError, subprocess.CalledProcessError):
        return False


def _load_saved_state():
    if not STATE.exists():
        return {}
    return json.loads(STATE.read_text())


def _source_version(directory):
    version_file = directory / ".service/version.txt"
    if version_file.is_file():
        return version_file.read_text().strip()
    service_file = directory / "service.bat"
    if service_file.is_file():
        match = re.search(r'LOCAL_VERSION=([^"\s]+)', service_file.read_text(errors="replace"))
        if match:
            return match.group(1)
    return "unknown"


def _write_user_list_defaults(directory):
    defaults = {
        "ipset-exclude-user.txt": "203.0.113.113/32\n",
        "list-general-user.txt": "# Never leave this file empty\ndomain.example.abc\n",
        "list-exclude-user.txt": "domain.example.abc\n",
    }
    lists = directory / "lists"
    lists.mkdir(parents=True, exist_ok=True)
    for name, content in defaults.items():
        path = lists / name
        if not path.exists():
            path.write_text(content)


def _copy_preserved_workspace_files(old, staged):
    preserve = [
        "lists/ipset-exclude-user.txt",
        "lists/list-general-user.txt",
        "lists/list-exclude-user.txt",
        "utils/targets.txt",
        "utils/youtube_ws.enabled",
        "bin/ACTIVE_DISCORD_UDP.bin",
        "bin/ACTIVE_GAME_UDP.bin",
    ]
    for relative in preserve:
        source = old / relative
        if source.is_file():
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    # Keep user-supplied fake blobs and extra strategy files across an upgrade.
    for source in (old / "bin").glob("*.bin"):
        if not (staged / "bin" / source.name).exists():
            shutil.copy2(source, staged / "bin" / source.name)
    for source in old.glob("general*.bat"):
        if not (staged / source.name).exists():
            shutil.copy2(source, staged / source.name)


def sync_option_files(data):
    game_flag = SRC / "utils/game_filter.enabled"
    game_flag.parent.mkdir(parents=True, exist_ok=True)
    game_flag.write_text(
        "mode=" + str(data.get("mode", "disabled")) + "\n"
        + "tcp=" + str(data.get("tcp", "1024-65535")) + "\n"
        + "udp=" + str(data.get("udp", "1024-65535")) + "\n"
    )

    updates = bool(data.get("updates", False))
    update_flag = SRC / "utils/check_updates.enabled"
    update_flag.parent.mkdir(parents=True, exist_ok=True)
    if updates:
        update_flag.write_text("ENABLED\n")
    elif update_flag.exists():
        update_flag.unlink()

    mode = data.get("youtube_ws", "ws-disorder")
    if mode not in YOUTUBE_WS_MODES:
        mode = "ws-disorder"
    youtube_flag = SRC / "utils/youtube_ws.enabled"
    youtube_flag.write_text(f"mode={mode}\n")


def ensure_workspace():
    global SRC
    DATA.mkdir(parents=True, exist_ok=True)
    destination = DATA / "flowseal"
    source_version = _source_version(ROOT / "flowseal")
    legacy_workspace = None

    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            staged = pathlib.Path(tmp) / "flowseal"
            shutil.copytree(ROOT / "flowseal", staged)
            _write_user_list_defaults(staged)
            staged.rename(destination)
    elif _source_version(destination) != source_version:
        old_version = _source_version(destination)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = DATA / f"flowseal-{old_version}-backup-{stamp}"
        shutil.copytree(destination, backup)
        legacy_workspace = backup
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            staged = pathlib.Path(tmp) / "flowseal"
            shutil.copytree(ROOT / "flowseal", staged)
            _copy_preserved_workspace_files(destination, staged)
            _write_user_list_defaults(staged)
            old_path = DATA / f".flowseal-old-{uuid.uuid4().hex}"
            destination.rename(old_path)
            try:
                staged.rename(destination)
            except BaseException:
                old_path.rename(destination)
                raise
            shutil.rmtree(old_path)

    SRC = destination
    data = _load_saved_state()
    if legacy_workspace is not None:
        game_flag = legacy_workspace / "utils/game_filter.enabled"
        if game_flag.is_file():
            for line in game_flag.read_text().splitlines():
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                if key in ("mode", "tcp", "udp"):
                    data.setdefault(key, value)
        if "updates" not in data:
            data["updates"] = (legacy_workspace / "utils/check_updates.enabled").exists()
        if "youtube_ws" not in data:
            marker = legacy_workspace / "utils/youtube_ws.enabled"
            match = re.search(r"^mode=([a-z0-9-]+)$", marker.read_text(), re.M) if marker.exists() else None
            if match and match.group(1) in YOUTUBE_WS_MODES:
                data["youtube_ws"] = match.group(1)
    if "updates" not in data:
        data["updates"] = (SRC / "utils/check_updates.enabled").exists()
    if "youtube_ws" not in data:
        marker = SRC / "utils/youtube_ws.enabled"
        match = re.search(r"^mode=([a-z0-9-]+)$", marker.read_text(), re.M) if marker.exists() else None
        data["youtube_ws"] = match.group(1) if match else "ws-disorder"
    sync_option_files(data)


def settings():
    data = _load_saved_state()
    game_flag = SRC / "utils/game_filter.enabled"
    game_data = {}
    if game_flag.exists():
        for line in game_flag.read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                game_data[key] = value
    data.setdefault("mode", game_data.get("mode", "all" if data.get("game") else "disabled"))
    data.setdefault("tcp", game_data.get("tcp", "1024-65535"))
    data.setdefault("udp", game_data.get("udp", "1024-65535"))
    data.setdefault("strategy", "general.bat")
    data.setdefault("updates", (SRC / "utils/check_updates.enabled").exists())
    marker = SRC / "utils/youtube_ws.enabled"
    match = re.search(r"^mode=([a-z0-9-]+)$", marker.read_text(), re.M) if marker.exists() else None
    data.setdefault("youtube_ws", match.group(1) if match else "ws-disorder")
    if data["youtube_ws"] not in YOUTUBE_WS_MODES:
        data["youtube_ws"] = "ws-disorder"
    return data


def save(data):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(STATE)
    sync_option_files(data)


def _nmcli(args):
    if not shutil.which("nmcli"):
        raise ValueError("Roblox DNS switch requires NetworkManager (nmcli)")
    try:
        result = subprocess.run(
            ["nmcli", *map(str, args)],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("NetworkManager did not respond in time") from error
    if result.returncode:
        raise ValueError(result.stderr.strip() or "NetworkManager rejected the DNS change")
    return result.stdout


def _require_dns_over_tls():
    resolved = pathlib.Path("/etc/resolv.conf").resolve()
    if not shutil.which("resolvectl") or "/systemd/resolve/" not in str(resolved):
        raise ValueError("Roblox DNS switch requires systemd-resolved with DNS-over-TLS support")
    result = subprocess.run(
        ["resolvectl", "status"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode:
        raise ValueError("systemd-resolved is not available")


def _active_network_profile():
    try:
        routes = json.loads(
            subprocess.check_output(["ip", "-json", "route", "show", "default"], text=True, timeout=10)
        )
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        raise ValueError("Could not identify the active network connection") from error

    active = {}
    for line in _nmcli(["-t", "-f", "UUID,TYPE,DEVICE", "connection", "show", "--active"]).splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[2]:
            active[parts[2]] = {"uuid": parts[0], "type": parts[1], "device": parts[2]}

    physical_types = {"802-3-ethernet", "802-11-wireless"}
    route_devices = []
    for route in sorted(routes, key=lambda item: item.get("metric", 0)):
        device = route.get("dev")
        if device and device not in route_devices:
            route_devices.append(device)
    for device in route_devices:
        profile = active.get(device)
        if profile and profile["type"] in physical_types:
            return profile
    for profile in active.values():
        if profile["type"] in physical_types:
            return profile
    raise ValueError("No active Ethernet or Wi-Fi NetworkManager connection was found")


def _nm_profile_settings(profile_uuid):
    values = {}
    for key in ROBLOX_DNS_PROPERTIES:
        value = _nmcli(["-g", key, "connection", "show", profile_uuid]).strip()
        values[key] = "" if value == "--" else value
    return values


def _canonical_nm_value(key, value):
    value = str(value or "").strip()
    if key in ("ipv4.dns", "ipv6.dns"):
        return ",".join(part.strip().lower() for part in re.split(r"[,;\s]+", value) if part.strip() and part.strip() != "--")
    if key == "connection.dns-over-tls":
        return {"2": "yes", "1": "opportunistic", "0": "no", "-1": "default", "": "default"}.get(value.lower(), value.lower())
    return value.lower()


def _nm_settings_match(actual, expected):
    return all(
        _canonical_nm_value(key, actual.get(key, "")) == _canonical_nm_value(key, value)
        for key, value in expected.items()
    )


def _roblox_dns_profiles():
    if not ROBLOX_DNS_STATE.exists():
        return {}
    try:
        data = json.loads(ROBLOX_DNS_STATE.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("Roblox DNS backup file is unreadable") from error
    profiles = data.get("profiles", {}) if isinstance(data, dict) else {}
    if not isinstance(profiles, dict):
        raise ValueError("Roblox DNS backup file has an invalid format")
    return profiles


def _save_roblox_dns_profiles(profiles):
    DATA.mkdir(parents=True, exist_ok=True)
    if not profiles:
        ROBLOX_DNS_STATE.unlink(missing_ok=True)
        return
    temp = ROBLOX_DNS_STATE.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema": 1, "profiles": profiles}, indent=2) + "\n")
    os.chmod(temp, 0o600)
    temp.replace(ROBLOX_DNS_STATE)


def _nm_set_profile_settings(profile_uuid, values):
    args = ["connection", "modify", profile_uuid]
    for key in ROBLOX_DNS_PROPERTIES:
        value = str(values.get(key, ""))
        if key in ("ipv4.dns", "ipv6.dns"):
            value = value.replace(",", " ")
        if key == "connection.dns-over-tls" and value in ("", "-1", "default"):
            value = "default"
        args.extend((key, value))
    _nmcli(args)


def _active_device_for_profile(profile_uuid):
    for line in _nmcli(["-t", "-f", "UUID,DEVICE", "connection", "show", "--active"]).splitlines():
        parts = line.split(":", 1)
        if len(parts) == 2 and parts[0] == profile_uuid and parts[1]:
            return parts[1]
    return None


def _reapply_network_device(device):
    if device and shutil.which("nmcli"):
        _nmcli(["device", "reapply", device])
    if shutil.which("resolvectl"):
        subprocess.run(["resolvectl", "flush-caches"], capture_output=True, text=True, timeout=10)


def roblox_dns_status():
    try:
        current = _active_network_profile()
        current_settings = _nm_profile_settings(current["uuid"])
        if _nm_settings_match(current_settings, ROBLOX_DNS_SETTINGS):
            return "enabled"
        profiles = _roblox_dns_profiles()
        for profile_uuid, backup in profiles.items():
            if profile_uuid == current["uuid"]:
                continue
            try:
                if _nm_settings_match(_nm_profile_settings(profile_uuid), backup.get("applied", {})):
                    return "enabled on another connection"
            except ValueError:
                continue
        return "disabled"
    except (ValueError, OSError, subprocess.SubprocessError):
        return "unavailable"


def toggle_roblox_dns():
    _require_dns_over_tls()
    current = _active_network_profile()
    current_uuid = current["uuid"]
    current_settings = _nm_profile_settings(current_uuid)
    profiles = _roblox_dns_profiles()
    current_matches = _nm_settings_match(current_settings, ROBLOX_DNS_SETTINGS)

    managed = []
    for profile_uuid, backup in profiles.items():
        try:
            settings = _nm_profile_settings(profile_uuid)
        except ValueError:
            continue
        applied = backup.get("applied", ROBLOX_DNS_SETTINGS)
        if _nm_settings_match(settings, applied):
            managed.append((profile_uuid, backup))

    if current_matches and current_uuid not in profiles:
        raise ValueError("This connection already uses Quad9, but its original DNS settings were not saved")

    if managed:
        restored = []
        skipped = []
        for profile_uuid, backup in managed:
            try:
                _nm_set_profile_settings(profile_uuid, backup["original"])
                _reapply_network_device(_active_device_for_profile(profile_uuid))
                restored.append(backup.get("name", profile_uuid))
                profiles.pop(profile_uuid, None)
            except (KeyError, ValueError, OSError, subprocess.SubprocessError):
                skipped.append(backup.get("name", profile_uuid))
        _save_roblox_dns_profiles(profiles)
        if skipped:
            raise ValueError("Could not restore DNS on: " + ", ".join(skipped))
        print("Restored the previous DNS settings for: " + ", ".join(restored))
        return

    previous = profiles.get(current_uuid)
    if previous and not _nm_settings_match(current_settings, previous.get("applied", {})):
        # Preserve any DNS changes made after the last toggle.
        previous["original"] = current_settings
    elif not previous:
        previous = {"name": _nmcli(["-g", "connection.id", "connection", "show", current_uuid]).strip(), "original": current_settings}
    previous["applied"] = ROBLOX_DNS_SETTINGS
    profiles[current_uuid] = previous
    _save_roblox_dns_profiles(profiles)
    try:
        _nm_set_profile_settings(current_uuid, ROBLOX_DNS_SETTINGS)
        _reapply_network_device(current["device"])
    except (ValueError, OSError, subprocess.SubprocessError):
        try:
            _nm_set_profile_settings(current_uuid, previous["original"])
            _reapply_network_device(current["device"])
        except (ValueError, OSError, subprocess.SubprocessError) as rollback_error:
            raise ValueError(
                f"DNS change failed and rollback also failed; previous settings remain saved in {ROBLOX_DNS_STATE}"
            ) from rollback_error
        profiles.pop(current_uuid, None)
        _save_roblox_dns_profiles(profiles)
        raise
    print("Roblox CDN DNS-over-TLS enabled for " + current.get("device", current_uuid) + ". It affects all apps on this connection.")


def _youtube_ws_args(mode):
    if mode == "disabled":
        return [], []

    options = [
        "--wf-tcp-empty=1",
        "--ipcache-hostname=1",
        "--lua-init=@../lua/wssize-compensate.lua",
        "--lua-init=@../lua/wssize-retry.lua",
    ]
    actions = {
        "ws-fake": [
            "--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:ip_id=zero:repeats=5",
            "--lua-desync=multidisorder:pos=1,midsld:ip_id=zero",
        ],
        "ws-disorder": ["--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero"],
        "ws-disorder2": [
            "--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero"
        ],
    }
    if mode == "ws-fake":
        options.append("--blob=gz:0x00000000")

    profile = [
        "--name=GooglevideoWS",
        "--filter-tcp=443",
        "--hostlist-domains=googlevideo.com",
        "--payload=all",
        "--in-range=-s1",
        "--lua-desync=wssize_first_retry",
        "--lua-desync=wssize_compensate",
        "--in-range=x",
        "--lua-desync=wssize:wsize=1:scale=1",
        "--payload=tls_client_hello",
        *actions[mode],
        "--new",
    ]
    return options, profile


def _strategy_command(file, state, asset_root):
    lines = file.read_text(encoding="utf-8-sig").splitlines()
    first = None
    start_index = None
    for index, line in enumerate(lines):
        if re.match(r"\s*start\b", line, re.I) and re.search(r"winws2\.exe", line, re.I):
            match = re.search(r"winws2\.exe\"?\s*(.*)$", line, re.I)
            if match:
                first = match.group(1)
                start_index = index
                break
    if first is None:
        raise ValueError("Не удалось найти команду winws2.exe в стратегии")

    parts = []

    def append_line(line):
        line = line.strip()
        continued = line.endswith("^")
        if continued:
            line = line[:-1].rstrip()
        if line:
            parts.append(line)
        return continued

    continued = append_line(first)
    index = start_index + 1
    while continued and index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        continued = append_line(line)
    if continued:
        raise ValueError("Команда winws2.exe в стратегии обрезана")

    mode = state["mode"]
    game_tcp = state["tcp"] if mode in ("all", "tcp") else "12"
    game_udp = state["udp"] if mode in ("all", "udp") else "12"
    youtube_options, youtube_profile = _youtube_ws_args(state["youtube_ws"])
    replacements = {
        "%BIN%": "./",
        "%LISTS%": "../lists/",
        "%LUA%": "../lua/",
        "%GameFilterTCP%": game_tcp,
        "%GameFilterUDP%": game_udp,
        "%YoutubeWSOptions%": " ".join(youtube_options),
        "%YoutubeWSProfile%": " ".join(youtube_profile),
    }
    text = " ".join(parts)
    for before, after in replacements.items():
        text = text.replace(before, after)
    text = text.replace("\\", "/")
    tokens = shlex.split(text)

    ports = {"tcp": None, "udp": None}
    args = [f"--chdir={asset_root / 'bin'}"]
    for arg in tokens:
        if arg.startswith("--wf-tcp-out="):
            ports["tcp"] = arg.split("=", 1)[1]
        elif arg.startswith("--wf-udp-out="):
            ports["udp"] = arg.split("=", 1)[1]
        elif arg.startswith("--wf-"):
            # WinDivert capture filters are translated into NFQUEUE firewall rules.
            continue
        elif arg.startswith("--name="):
            # The upstream SysV launcher tokenizes NFQWS2_OPT as a shell string.
            # Keep profile labels as one argument while retaining their meaning.
            args.append("--name=" + re.sub(r"\s+", "_", arg.split("=", 1)[1]))
        else:
            args.append(arg)

    if any(value is None for value in ports.values()):
        raise ValueError("Стратегия не задаёт TCP- и UDP-порты для NFQUEUE")
    if any("%" in arg for arg in args):
        raise ValueError("Неизвестная BAT-переменная")
    if any(re.search(r"[\s\'\"$`*?\n]", arg) for arg in args):
        raise ValueError("Аргумент стратегии содержит символ, не поддерживаемый оболочкой Linux")
    return ports, args


def convert(file, state=None, asset_root=None):
    state = state or settings()
    asset_root = pathlib.Path(asset_root or SRC)
    return _strategy_command(pathlib.Path(file), state, asset_root)


def check(file, quiet=False):
    ports, args = convert(file)
    result = subprocess.run(
        [NF, "--qnum=300", "--dry-run", *args],
        capture_output=True,
        text=True,
        cwd=SRC / "bin",
    )
    if not quiet:
        print(result.stdout + result.stderr)
    if result.returncode:
        raise ValueError("Стратегия несовместима с установленным nfqws2")
    return ports, args


def _replace_config_value(text, key, value):
    pattern = r"^" + re.escape(key) + r"=(?:\"[\s\S]*?\"|[^\n]*)"
    replacement = key + "=" + value
    if re.search(pattern, text, re.M):
        return re.sub(pattern, lambda _: replacement, text, count=1, flags=re.M)
    return text.rstrip() + "\n" + replacement + "\n"


def _systemctl_state(action, service):
    result = subprocess.run(["systemctl", action, "--quiet", service], capture_output=True)
    return result.returncode == 0


def ensure_service_unit():
    result = subprocess.run(["systemctl", "cat", SERVICE], capture_output=True, text=True)
    if result.returncode == 0:
        return
    if not SERVICE_UNIT_SOURCE.is_file():
        raise ValueError(f"Не найден systemd unit zapret2: {SERVICE_UNIT_SOURCE}")
    run(privileged(["install", "-m", "644", SERVICE_UNIT_SOURCE, SERVICE_UNIT]))
    run(privileged(["systemctl", "daemon-reload"]))


def apply(file, enable=False, retain_history=True):
    file = pathlib.Path(file)
    ports, source_args = check(file)
    if enable and not enable_tcp_timestamps():
        print("Warning: TCP timestamps could not be enabled; this may affect strategy performance.")
    ensure_service_unit()
    asset = ENGINE / ("flowseal-" + uuid.uuid4().hex[:12])

    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        staged_assets = pathlib.Path(tmp) / "assets"
        for folder in ("bin", "lists", "lua"):
            staged_folder = staged_assets / folder
            staged_folder.mkdir(parents=True, exist_ok=True)
            for source in (SRC / folder).iterdir():
                if not source.is_file():
                    continue
                if folder == "bin" and source.suffix != ".bin":
                    continue
                shutil.copy2(source, staged_folder / source.name)

        run(privileged(["mkdir", "-p", str(asset)]))
        for folder in ("bin", "lists", "lua"):
            run(privileged(["mkdir", "-p", str(asset / folder)]))
            for source in (staged_assets / folder).iterdir():
                run(privileged(["install", "-m", "644", str(source), str(asset / folder / source.name)]))

    source_prefix = f"--chdir={SRC / 'bin'}"
    asset_args = [arg.replace(source_prefix, f"--chdir={asset / 'bin'}") for arg in source_args]
    if not CONFIG.is_file():
        raise ValueError(f"Не найден конфиг zapret2: {CONFIG}. Сначала выполните ./install.sh")

    old = CONFIG.read_text()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = (
        pathlib.Path(str(CONFIG) + ".backup-" + stamp)
        if retain_history
        else DATA / (".config-test-backup-" + uuid.uuid4().hex)
    )
    staged_config = DATA / "config.pending"
    staged_config.parent.mkdir(parents=True, exist_ok=True)

    config = old
    config_values = {
        "NFQWS2_ENABLE": "1",
        "NFQWS2_PORTS_TCP": ports["tcp"],
        "NFQWS2_PORTS_UDP": ports["udp"],
        "NFQWS2_OPT": '"\n' + " ".join(asset_args) + "\n\"",
    }
    for key, value in config_values.items():
        config = _replace_config_value(config, key, value)
    staged_config.write_text(config)
    subprocess.run(["bash", "-n", str(staged_config)], check=True)

    legacy_active = _systemctl_state("is-active", LEGACY_SERVICE)
    legacy_enabled = _systemctl_state("is-enabled", LEGACY_SERVICE)
    v2_active = _systemctl_state("is-active", SERVICE)
    config_installed = False

    backup_created = False
    try:
        run(privileged(["cp", "--", str(CONFIG), str(backup)]))
        backup_created = True
        if legacy_active:
            run(privileged(["systemctl", "stop", LEGACY_SERVICE]))
        run(privileged(["install", "-m", "644", str(staged_config), str(CONFIG)]))
        config_installed = True
        run(privileged(["systemctl", "restart", SERVICE]))
        if not _systemctl_state("is-active", SERVICE):
            raise ValueError("Служба zapret2 не запустилась; проверьте journalctl -u zapret2")
        if enable or legacy_enabled:
            run(privileged(["systemctl", "enable", SERVICE]))
        if legacy_enabled:
            run(privileged(["systemctl", "disable", LEGACY_SERVICE]))
    except BaseException:
        if config_installed and backup_created:
            run(privileged(["install", "-m", "644", str(backup), str(CONFIG)]))
            if v2_active:
                subprocess.run(privileged(["systemctl", "restart", SERVICE]), check=False)
            else:
                subprocess.run(privileged(["systemctl", "stop", SERVICE]), check=False)
        if legacy_active:
            subprocess.run(privileged(["systemctl", "start", LEGACY_SERVICE]), check=False)
        if legacy_enabled:
            subprocess.run(privileged(["systemctl", "enable", LEGACY_SERVICE]), check=False)
        raise
    finally:
        if not retain_history:
            backup.unlink(missing_ok=True)

    state = settings()
    state["strategy"] = file.name
    save(state)
    if retain_history:
        print(f"Применено: {file.stem}; резервная копия: {backup}")
    else:
        print(f"Применено для теста: {file.stem}")
    if retain_history and (legacy_active or legacy_enabled):
        print("Старая служба zapret отключена; файлы /opt/zapret сохранены для отката.")


if __name__ == "__main__":
    ensure_workspace()
    sys.modules["service"] = sys.modules[__name__]
    import manager

    sys.exit(manager.validate_all() if "--check-all" in sys.argv else manager.main())
