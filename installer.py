"""Install zapret2 and the Flowseal 2.0.0 Linux manager."""

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = pathlib.Path(__file__).resolve().parent
ENGINE = pathlib.Path("/opt/zapret2")
OLD_ENGINE = pathlib.Path("/opt/zapret")
APP = pathlib.Path("/opt/flowseal-linux")


def ignore_build_artifacts(directory, names):
    parent = pathlib.Path(directory)
    ignored = {name for name in names if name in {".git", "__pycache__"} or name.endswith(".o")}
    if parent.name == "binaries" and "my" in names:
        ignored.add("my")
    generated = {"nfq2": "nfqws2", "ip2net": "ip2net", "mdig": "mdig"}
    output = generated.get(parent.name)
    if output and output in names:
        path = parent / output
        if path.is_file() or path.is_symlink():
            ignored.add(output)
    return ignored


def run(args):
    subprocess.run(list(map(str, args)), check=True)


def privileged(args):
    command = list(map(str, args))
    return command if os.geteuid() == 0 else ["sudo", *command]


def distro():
    values = {}
    for line in pathlib.Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip('"')
    return values


def dependencies(info):
    ids = {info.get("ID", ""), *info.get("ID_LIKE", "").split()}
    if ids & {"fedora", "rhel"}:
        return [[
            "dnf", "install", "-y", "python3", "gcc", "make", "zlib-ng-compat-devel",
            "libnetfilter_queue-devel", "libnfnetlink-devel", "libmnl-devel", "libcap-devel",
            "systemd-devel", "luajit-devel", "nftables", "curl", "iproute", "iputils",
            "util-linux", "binutils", "procps-ng",
        ]]
    if ids & {"debian", "ubuntu"}:
        return [
            ["apt-get", "update"],
            [
                "apt-get", "install", "-y", "python3", "build-essential", "zlib1g-dev",
                "libnetfilter-queue-dev", "libnfnetlink-dev", "libmnl-dev", "libcap-dev",
                "libsystemd-dev", "libluajit-5.1-dev", "nftables", "curl", "iproute2",
                "iputils-ping", "util-linux", "procps",
            ],
        ]
    if ids & {"arch", "manjaro"}:
        return [[
            "pacman", "-S", "--needed", "--noconfirm", "python", "gcc", "make", "zlib",
            "libnetfilter_queue", "libnfnetlink", "libmnl", "libcap", "systemd", "luajit",
            "nftables", "curl", "iproute2", "iputils", "util-linux", "procps-ng",
        ]]
    raise ValueError("Поддерживаются Fedora/dnf, Debian/Ubuntu/apt и Arch/pacman")


def valid_interface(value):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,15}", value):
        raise ValueError("Недопустимое имя сетевого интерфейса")
    return value


def detect_interface(routes, physical):
    candidates = [route for route in routes if route.get("dst") == "default" and route.get("dev") in physical]
    candidates.sort(key=lambda route: route.get("metric", 0))
    if candidates:
        return valid_interface(candidates[0]["dev"])
    if len(physical) == 1:
        return valid_interface(next(iter(physical)))
    raise ValueError("Не удалось выбрать сетевой интерфейс. Укажите --interface NAME явно.")


def interface():
    routes = json.loads(subprocess.check_output(["ip", "-j", "route", "show", "table", "main"], text=True))
    physical = {path.name for path in pathlib.Path("/sys/class/net").iterdir() if (path / "device").exists()}
    return detect_interface(routes, physical)


def configure(text, wan=None):
    wan = valid_interface(wan) if wan else ""
    values = {
        "FWTYPE": "nftables",
        "NFQWS2_ENABLE": "0",
        "MODE_FILTER": "none",
        "FLOWOFFLOAD": "none",
        "IFACE_LAN": "",
        "IFACE_WAN": wan,
        "IFACE_WAN6": wan,
        "DISABLE_IPV6": "0",
        "GETLIST": "",
        "TPWS_ENABLE": "0",
        "TPWS_SOCKS_ENABLE": "0",
    }
    for key, value in values.items():
        pattern = r"^" + re.escape(key) + r"=[^\n]*"
        if re.search(pattern, text, re.M):
            text = re.sub(pattern, lambda _: f"{key}={value}", text, flags=re.M)
        else:
            text = text.rstrip() + f"\n{key}={value}\n"
    return text


def install_app():
    with tempfile.TemporaryDirectory() as tmp:
        stage = pathlib.Path(tmp) / "app"
        stage.mkdir()
        for name in ["service.py", "manager.py", "service.sh", "LICENSE", "UPSTREAM.json"]:
            shutil.copy2(ROOT / name, stage / name)
        shutil.copytree(ROOT / "flowseal", stage / "flowseal")
        run(privileged(["mkdir", "-p", str(APP)]))
        run(privileged(["cp", "-r", str(stage) + "/.", str(APP)]))
        run(privileged(["chmod", "-R", "a+rX", str(APP)]))
        launch = pathlib.Path(tmp) / "zapret-manager"
        launch.write_text("#!/bin/sh\nexec python3 /opt/flowseal-linux/service.py \"$@\"\n")
        run(privileged(["install", "-m", "755", str(launch), "/usr/local/bin/zapret-manager"]))


def install_engine(wan=None):
    with tempfile.TemporaryDirectory() as tmp:
        stage = pathlib.Path(tmp) / "zapret2"
        shutil.copytree(
            ROOT / "upstream2",
            stage,
            ignore=ignore_build_artifacts,
        )
        run(["make", "-C", str(stage), "systemd"])
        config = stage / "config"
        config.write_text(configure((stage / "config.default").read_text(), wan))
        source_user_exclude = stage / "ipset/zapret-hosts-user-exclude.txt.default"
        if source_user_exclude.exists():
            shutil.copy2(source_user_exclude, stage / "ipset/zapret-hosts-user-exclude.txt")
        run(privileged(["cp", "-r", str(stage), str(ENGINE)]))
        run(privileged(["chmod", "-R", "a+rX", str(ENGINE)]))
    unit = ENGINE / "init.d/systemd/zapret2.service"
    run(privileged(["install", "-m", "644", str(unit), "/etc/systemd/system/zapret2.service"]))
    run(privileged(["systemctl", "daemon-reload"]))


def main():
    parser = argparse.ArgumentParser(description="Установить Flowseal 2.0.0 для Linux с движком zapret2")
    parser.add_argument("--interface", help="Сетевой интерфейс; по умолчанию обрабатываются все интерфейсы")
    parser.add_argument("--skip-deps", action="store_true", help="Не устанавливать пакеты сборки")
    parser.add_argument("--plan", action="store_true", help="Показать план установки без изменений системы")
    args = parser.parse_args()

    info = distro()
    commands = dependencies(info)
    exists = (ENGINE / "config").is_file()
    print("Flowseal Linux 2.0.0\nДистрибутив:", info.get("PRETTY_NAME", info.get("ID", "unknown")))
    if args.plan:
        print("Пакеты:", json.dumps(commands, ensure_ascii=False))
        print("Движок:", "сохранить текущую установку /opt/zapret2" if exists else "собрать zapret2 из закреплённых исходников")
        print("Служба: zapret2.service; команда: zapret-manager")
        if OLD_ENGINE.exists():
            print("Старая установка /opt/zapret сохранится для отката и будет отключена после успешного запуска zapret2.")
        return

    if os.geteuid() == 0:
        raise ValueError("Запустите ./install.sh обычным пользователем, без sudo; установщик запросит права для системных операций.")
    if not shutil.which("systemctl"):
        raise ValueError("Для установки требуется systemd")
    if not args.skip_deps:
        for command in commands:
            run(privileged(command))

    wan = valid_interface(args.interface) if args.interface else None
    if wan and not (pathlib.Path("/sys/class/net") / wan).exists():
        raise ValueError("Сетевой интерфейс не найден: " + wan)
    if exists:
        if not (ENGINE / "nfq2/nfqws2").exists():
            raise ValueError("Найдена неполная установка /opt/zapret2. Восстановите её перед повторным запуском.")
        print("Существующий движок zapret2 и его конфигурация сохраняются.")
    else:
        if ENGINE.exists():
            raise ValueError("/opt/zapret2 уже существует без config; переместите её в сторону перед повторным запуском.")
        install_engine(wan)

    install_app()
    if not exists:
        sys.path.insert(0, str(ROOT))
        import service

        service.ensure_workspace()
        state = service.settings()
        strategy = service.SRC / state["strategy"]
        if not strategy.is_file():
            strategy = service.SRC / "general.bat"
        print("Стратегия:", strategy.name)
        service.apply(strategy, enable=True)

    print("\nГотово. Откройте меню командой: zapret-manager")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit("Ошибка установки: " + str(error))
