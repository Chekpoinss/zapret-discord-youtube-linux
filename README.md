<div align="center">

# zapret-discord-youtube · Linux

**Стратегии Flowseal. Знакомое меню. Установка без длинного опроса.**

[![Linux checks](https://github.com/Chekpoinss/zapret-discord-youtube-linux/actions/workflows/test.yml/badge.svg)](https://github.com/Chekpoinss/zapret-discord-youtube-linux/actions/workflows/test.yml)
[![Latest release](https://img.shields.io/github/v/release/Chekpoinss/zapret-discord-youtube-linux)](https://github.com/Chekpoinss/zapret-discord-youtube-linux/releases/latest)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)

Адаптация [Flowseal/zapret-discord-youtube 2.0.0](https://github.com/Flowseal/zapret-discord-youtube/releases/tag/2.0.0) для Linux на базе [bol-van/zapret2](https://github.com/bol-van/zapret2).

</div>

## Установка

Скачайте репозиторий, откройте его папку и выполните:

```bash
./install.sh
```

Или через Git:

```bash
git clone https://github.com/Chekpoinss/zapret-discord-youtube-linux.git
cd zapret-discord-youtube-linux
./install.sh
```

Запускайте **от обычного пользователя**, без `sudo` перед командой. Установщик запросит системные права, поставит зависимости, соберёт zapret2, настроит nftables и службу systemd. По умолчанию zapret2 обрабатывает все интерфейсы; при необходимости можно указать физический интерфейс параметром `--interface`. После перезагрузки включённая служба запускается автоматически.

При применении стратегии менеджер, как оригинальный `service.bat`, проверяет TCP timestamps. Если параметр выключен, он включает его и сохраняет настройку в `/etc/sysctl.d/99-zapret-flowseal.conf`; существующий файл с таким именем предварительно копируется в резервную копию.

Открыть меню из любого каталога:

```bash
zapret-manager
```

При переходе с Flowseal Linux v1 установщик оставляет `/opt/zapret` на месте. После успешного запуска `zapret2` старая служба `zapret` отключается; старые файлы сохраняются для отката. Настройки и выбранная стратегия переносятся в пользовательскую папку.

## Обновление

Если репозиторий уже клонирован, перейдите в его папку и выполните:

```bash
git pull --ff-only
./install.sh --skip-deps
```

Установщик обновит менеджер и файлы Flowseal в `/opt/flowseal-linux`, сохранив конфигурацию `/opt/zapret2` и пользовательские настройки. Чтобы применить обновлённые файлы стратегии, откройте `zapret-manager` и выберите пункт 1.

## То самое меню

Это пример установленной службы. Названия пункта 1 и значения настроек могут отличаться в зависимости от состояния системы.

```text
  ZAPRET SERVICE MANAGER v2.0.0
  Strategy: general (ALT13)
  ----------------------------------------

  :: SERVICE
     1. Install Service
     2. Remove Services
     3. Check Status

  :: SETTINGS
     4. Game Filter            [disabled]
     5. IPSet Filter           [none]
     6. Auto-Update Check      [disabled]
     7. YouTube WS             [ws-disorder]
     8. Replace Active Fakes

  :: UPDATES
     9. Update IPSet List
     10. Update Hosts File
     11. Check for Updates

  :: TOOLS
     12. Run Diagnostics
     13. Run Tests

  :: NETWORK
     14. Roblox Image DNS (all apps) [enabled]

  ----------------------------------------
     0. Exit
```

## Что перенесено

- **24 оригинальные стратегии** `general*.bat`, включая новые варианты ALT14 и FAKE TLS AUTO ALT4. Адаптер читает команды BAT как данные и переводит их параметры для нативного `nfqws2` и nftables.
- **YouTube WS**: четыре режима из Flowseal 2.0.0 - `disabled`, `ws-fake`, `ws-disorder`, `ws-disorder2`.
- Оригинальные профили Discord Voice и Discord Media входят в стратегии Flowseal; они больше не добавляются поверх выбранной стратегии отдельной принудительной настройкой.
- **Game Filter**: TCP/UDP вместе или отдельно, собственные диапазоны портов.
- **IPSet Filter**: `loaded → none → any → loaded` с сохранением списка.
- **Replace active fakes**: выбор шаблонов Discord UDP и GameFilter UDP.
- **Обновления IPSet и hosts** из исходных URL Flowseal. Изменения hosts показываются перед применением и сохраняется резервная копия.
- **Проверка релизов**, диагностика systemd/nftables, журнал, HTTP/ping и DPI-тесты текущей или выбранных стратегий.
- **Roblox Image DNS**: переключатель Quad9 DNS-over-TLS для активного подключения NetworkManager с сохранением и восстановлением прежних DNS-настроек. Он меняет DNS для всех приложений этого подключения.
- **Резервные копии и откат**. Каждая применённая стратегия получает отдельную копию своих списков и шаблонов.

Это независимая адаптация. Windows-драйверы и исполняемые файлы не используются. Меню повторяет оригинал, а службы, сетевые правила и тесты выполняются средствами Linux. `Remove Services` останавливает и отключает службу; файлы остаются для повторного запуска через пункт 1.

## Совместимость

| Система | Статус |
| --- | --- |
| Fedora Workstation с systemd | Установка и переход на zapret2 проверены |
| Debian / Ubuntu с systemd | Поддержаны зависимости apt; сборка и проверки выполняются в CI |
| Arch / Manjaro с systemd | Поддержаны зависимости pacman; практическая установка не проверена |
| OpenWrt, macOS, системы без systemd | Этот установщик не поддерживает |

Python 3.10+ нужен для запуска установщика. На системах без него сначала установите `python3` средствами дистрибутива. Движок собирается локально, поэтому не привязан к заранее собранному x86-бинарнику; другие архитектуры отдельно не проверялись.
Переключатель Roblox Image DNS требует NetworkManager и systemd-resolved с поддержкой DNS-over-TLS.

## Если что-то не работает

**Стратегия не подходит провайдеру.** В пункте **1. Install Service** выберите другой вариант. Успешный запуск службы сам по себе не гарантирует обход.

**Включён Happ или другой VPN.** Для подбора стратегий отключите VPN/TUN. Через туннель трафик может идти другим маршрутом. Установщик выбирает физический WAN, а не VPN-интерфейс.

**Несколько сетевых карт.** Укажите нужную при первой установке:

```bash
ip -brief link
./install.sh --interface enp3s0
```

По умолчанию сетевой фильтр работает на всех интерфейсах. Для явного выбора используйте `./install.sh --interface enp3s0`; повторная установка уже настроенного `/opt/zapret2` не переписывает конфигурацию.

**Изменили фильтр или шаблон.** Повторно выберите текущую стратегию в пункте 1, чтобы применить изменения.

**Проверить состояние:**

```bash
systemctl status zapret2 --no-pager
journalctl -u zapret2 -n 40 --no-pager
```

**Временно отключить:**

```bash
sudo systemctl stop zapret2
```

В пункте **13. Run Tests** HTTP-код показывает ответ сервера, а не работу видео или голосовой связи. Ответы CDN `403` и `404` могут быть нормальны. Полный тест временно меняет стратегии и затем восстанавливает конфигурацию; отключите VPN перед запуском.

## Файлы и резервные копии

| Путь | Содержимое |
| --- | --- |
| `/opt/zapret2` | Движок, конфигурация и снимки применённых стратегий |
| `/opt/zapret` | Старая установка zapret1, сохраняемая при миграции |
| `/opt/flowseal-linux` | Менеджер и исходный набор Flowseal |
| `~/.local/state/zapret-manager` | Ваши настройки, редактируемые списки, шаблоны и отчёты |
| `/opt/zapret2/config.backup-*` | Резервные копии конфигурации |
| `/etc/hosts.flowseal-backup-*` | Резервные копии hosts при его изменении |

Учитывается `XDG_STATE_HOME`. В исходной папке проекта пользовательские настройки не сохраняются. Обновление менеджера не сбрасывает личные списки.

Для отката введите **`r`** в главном меню и выберите резервную копию. Старые снимки автоматически не удаляются. Подробности — [в руководстве](docs/usage.md).

## Для разработки

[Как собрать и проверить](CONTRIBUTING.md) · [Исходные проекты и лицензии](THIRD_PARTY.md)

Коммиты Flowseal и bol-van закреплены в [UPSTREAM.json](UPSTREAM.json). Установщик собирает zapret2 из приложенного исходного кода, а не скачивает непроверенный «самый новый» движок.
