# Xiaomi Home Integration (Mod) for Home Assistant

[![GitHub Release](https://img.shields.io/github/v/release/raphael1688dev/ha_xiaomi_home?style=flat-square)](https://github.com/raphael1688dev/ha_xiaomi_home/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.11%2B-blue?style=flat-square)](https://www.home-assistant.io/)
[![HACS](https://img.shields.io/badge/HACS-Custom-orange?style=flat-square)](https://hacs.xyz/)
[![License](https://img.shields.io/badge/License-Xiaomi%20non--commercial-lightgrey?style=flat-square)](./LICENSE.md)

A maintained fork of the official [Xiaomi Home integration](https://github.com/XiaoMi/ha_xiaomi_home) for Home Assistant, by [@raphael1688dev](https://github.com/raphael1688dev). It keeps up with current Home Assistant releases, takes in worthwhile upstream fixes that are still waiting for review there, and adds steadier connections, local control and stable entity IDs.

The official repository has had no release since v0.5.0; this fork has carried on from there. See [what has changed](#-release-history) or the full [CHANGELOG](./CHANGELOG.md).

---

## 🚀 Key Mod Features

### 1. Current Home Assistant Compliance
- **Follows Home Assistant 2026.11 practice**: entity naming with `has_entity_name`, entity IDs that match their domain (mismatches are rejected from 2027.5), `DeviceInfo`, config entry only setup, and standard event types such as the doorbell `ring`.
- **Ready for announced deprecations**: climate and water heater entities use the `native_*` temperature properties on cores that have them (Home Assistant 2026.11), and the device tracker no longer uses `location_name` (removed in 2027.7).
- **Python 3.14 safe**: background asyncio tasks are kept referenced so they are not garbage collected before they finish.
- **Recorder friendly**: large, frequently changing attributes (such as the full value of long strings) are kept out of the history database.

### 2. Steadier Connections
- **Cloud broker failover**: the cloud MQTT broker name resolves to several nodes. When one of them fails the TLS handshake, the integration moves on to the next address instead of retrying the broken node.
- **Calm reconnects**: one failed attempt schedules one retry with exponential backoff. Short drops stay at DEBUG; if the connection stays down for 2 minutes, a single warning names the cause, and the recovery is logged.
- **Fast disconnect teardown**: when a gateway connection drops, in-flight requests and queued property reads are resolved at once instead of each timing out after 10 seconds.
- **Gateway discovery backoff**: device list sync retries with exponential backoff (3 s up to 60 s) while a hub reboots.

### 3. Local Control
- **LAN control on every region**: Wi-Fi devices registered on overseas servers (Europe, Singapore, USA and others) can be controlled over the LAN, not only China mainland accounts.
- **Unicast probing and polling**: devices are probed by unicast as well as broadcast, so they are found across VLANs where broadcasts are blocked, and LAN-capable entities poll their state locally. In Auto mode, **Polling Priority** chooses whether cloud or local polling comes first.
- **Native MIIO control**: 19 popular devices that do not speak MIoT over the LAN (Yeelight desk, floor and bedside lamps, Smartmi `zhimi.fan.*` and Dmaker `dmaker.fan.p5` fans) are controlled locally through a built-in Python MIIO layer.

### 4. Stable Entity IDs
- **Switching from the official integration**: replace only the integration's files: remove the official integration in HACS or the Marketplace, install this one and restart. Do not delete the Xiaomi Home entry under **Settings > Devices & services**: that deletes its entities, and the new ones get new entity IDs. At the first start, the entities of the official integration are taken over with their entity IDs, names, areas and history, so dashboards and automations keep working. A duplicate created by an earlier version of this fork within the last 30 days is removed in favour of the official entity; an older one is kept, as automations may already use it.
- **Entity IDs are never renamed**: an ID you set in Home Assistant, an ID of the official integration and an ID built from a name that changed later all stay. New entities get IDs in the form `{domain}.{did}_{model}_{name}`.

### 5. Diagnostics
- **Control Path** sensor: shows whether a device is reached through the `Cloud`, `LAN` or a `Gateway`.
- **IP Address** sensor: shows the device's local IP address.
- Both are diagnostic entities and are disabled by default.

### 6. Security
- **No `eval()` on spec data**: value expressions from device specs are evaluated by a restricted AST evaluator.
- **No credentials in logs**: OAuth token refreshes and API errors never log tokens or raw account responses.
- **Verified cloud TLS**: the public cloud broker's certificate and hostname are verified.

### 7. English Only
- The integration ships English translations only. Entries created with another language are migrated to English on setup; entity IDs are unchanged.

---

## 📦 Installation

> **Requirements**: Home Assistant 2026.11.0 or later (tested on 2026.11.1).

### Method 1: HACS (Recommended)

1. Open **HACS** in your Home Assistant instance.
2. Click the three dots in the upper right corner and select **Custom repositories**.
3. Enter the repository URL:
   ```text
   https://github.com/raphael1688dev/ha_xiaomi_home
   ```
4. Set the Type to **Integration** and click **Add**.
5. Search for **Xiaomi Home(Mod)**, click **Download**, and restart Home Assistant.

> The fork uses the `xiaomi_home` domain, like the official integration, so install one or the other, not both.

### Method 2: Manual Download

1. Download `xiaomi_home.zip` from the latest [Release](https://github.com/raphael1688dev/ha_xiaomi_home/releases).
2. Extract the archive into your `config/custom_components/` directory such that `config/custom_components/xiaomi_home/manifest.json` exists.
3. Restart Home Assistant.

### Method 3: Git Clone

```bash
cd config/custom_components
git clone https://github.com/raphael1688dev/ha_xiaomi_home.git temp_xiaomi
cp -r temp_xiaomi/custom_components/xiaomi_home ./xiaomi_home
rm -rf temp_xiaomi
```
Restart Home Assistant after copying. This installs the development version from `main`, which may be ahead of the latest release.

---

## ⚙️ Configuration

### 1. Add the Integration
1. Go to **Settings > Devices & Services > Add Integration**.
2. Search for **Xiaomi Home(Mod)**.
3. Select your Xiaomi account region (China Mainland, Europe, India, Russia, Singapore or United States).
4. Follow the OAuth 2.0 login to link your account.

### 2. Devices & Options
- Choose the homes and devices to add, optionally filtered by room, device type or model.
- **Control Mode**:
  - **Auto**: use a Xiaomi Central Hub Gateway when one is available, then LAN control, and the cloud otherwise.
  - **Cloud**: send every command through the cloud.
  - **Pure Local**: use only the central hub gateway and LAN control, never the cloud.
- **Polling Priority** (Auto mode): **Cloud First** (default) or **Local First** for state polling.
- In the integration's **Configure** page you can also update the device list and entity conversion rules, change the LAN control network interfaces, and set:
  - **Action Debug Mode**: adds a text input entity for each device action, to send raw MIoT action arguments.
  - **Hide Non-Standard Generated Entities**: hides entities whose name starts with `*`.
  - **Binary Sensor Display Mode**: show binary values as text sensors or binary sensors.
  - **Cover Dead Zone Width**: position margin for curtains that stop short of fully open or closed.

---

## 🔄 How It Connects

### Cloud Control (MQTT Push + HTTP Control)
<div align="center">
<img src="./doc/images/cloud_control.jpg" width="400" alt="Cloud Control Architecture">
</div>

1. The integration subscribes to device updates through the Xiaomi cloud MQTT broker for your region.
2. Property changes and events are pushed to Home Assistant as they happen.
3. Commands are sent through the Xiaomi cloud HTTP API.

### Local Gateway Control (Xiaomi Central Hub Gateway)
<div align="center">
<img src="./doc/images/local_control.jpg" width="400" alt="Local Gateway Architecture">
</div>

1. The Xiaomi Central Hub Gateway (firmware 3.3.0_0023 or later) hosts a local MQTT broker.
2. Home Assistant discovers it over mDNS and connects over TLS.
3. Subscriptions and commands stay on your local network.

Central hub gateway control is available for China mainland accounts only; this is a Xiaomi restriction.

### LAN Control (Wi-Fi Devices)
- Wi-Fi devices that support the MIoT OT protocol are controlled directly over UDP on the local network.
- When both are available, the central hub gateway takes priority over LAN control.
- LAN control applies to IP devices only. Some devices made before 2020 do not support it.

---

## 📊 MIoT-Spec-V2 Entity Mappings

MIoT-Spec-V2 describes each device as services with properties, events and actions. Whole devices and services that match a known type (vacuum, air conditioner, humidifier, light and so on) become the matching Home Assistant entity. Everything else is converted per instance:

### Properties
| Access | Format | Value List | Value Range | Home Assistant Platform |
|---|---|---|---|---|
| Writable | `string` | - | - | **Text** |
| Writable | `bool` | - | - | **Switch** |
| Writable | Numeric | Present | - | **Select** |
| Writable | Numeric | Absent | Present | **Number** |
| Read-only | Any | - | - | **Sensor** / **Binary Sensor** |

### Events & Actions
- **Events**: become **Event** entities, with the event arguments as attributes.
- **Actions**: become **Button** entities, or **Notify** entities when the action takes input arguments.

---

## 🛠️ Troubleshooting

Turn on debug logging in `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.xiaomi_home: debug
```

- **`mips connection remains unavailable (...)`**: the cloud MQTT connection has been down for over 2 minutes and the integration keeps retrying. The text in brackets is the last error. Recovery is logged at INFO as `mips connection recovered`.
- **The page after the Xiaomi login does not open**: the login returns to `http://homeassistant.local:8123`, the only redirect address Xiaomi accepts for this integration, so it cannot be changed. That name works only when Home Assistant's host name is `homeassistant`, it listens on port 8123, and your computer resolves `.local` names. Otherwise, in the browser's address bar replace `homeassistant.local:8123` with an address that opens your Home Assistant on the local network, such as `192.168.1.10:8123`, keep the rest of the address (`/api/webhook/...?code=...&state=...`) and open it right away, before the code expires. You can also add `homeassistant.local` with Home Assistant's IP address to your computer's hosts file.
- **A function of a device has no entity**: turn off **Hide Non-Standard Generated Entities** on the **Configure** page. Some devices have main functions in services that their vendor added, such as the four single sockets of the power strip `cuco.plug.cp5d`, and this option hides those too.
- **Entities missing or wrong after editing spec files**: restart Home Assistant; devices whose entries in `spec_filter.yaml`, `spec_add.json`, `spec_modify.yaml` or `multi_lang.json` changed are converted again. To convert every device again, open the integration's **Configure** page and run **Update entity conversion rules**.

Report problems in the [issue tracker](https://github.com/raphael1688dev/ha_xiaomi_home/issues). Include the device model, your region and a debug log, with account details removed.

---

## 📝 Release History

The most recent releases are listed below. Older versions are in the [CHANGELOG](./CHANGELOG.md) and on the [Releases](https://github.com/raphael1688dev/ha_xiaomi_home/releases) page.

### Version 20261231r76 (v0.5.43 Mod) — Latest
- **No Warnings on Home Assistant 2027.1**: That version, now in beta, logged 16 warnings about this integration at every start, because it replaces the constants that the climate, cover, light and water heater platforms used.
- **Reason of an Outage**: The log warning about a cloud or gateway connection that stays down also says why when the other side does not answer the login, stops answering, or closes the connection without an error.

### Version 20261230r75 (v0.5.42 Mod)
- **Humidity Range of Xiaomi Air Conditioners**: The humidity range sensor of many models, such as `xiaomi.airc.r24r00`, shows its value, for example `40-70`, instead of staying Unknown.

### Version 20261229r74 (v0.5.41 Mod)
- **Helpers Survive a Restart**: A History Stats or Statistics helper on a binary sensor of this integration was deleted at every restart of Home Assistant. Please create the ones that were lost again.
- **Notify Entities Are Back**: Actions that need input values have their Notify entity again without Action Debug Mode.
- **Values at Start**: With Polling Priority on Local First, or in Pure Local mode, devices that the central hub gateway lists but cannot read get their values from the cloud or over the LAN. When the cloud does not answer, the gateway and LAN take over after one request.
- **Cloud Connection and Login**: The cloud connection comes back after a restart of the router and after short outages, and the Configure page no longer breaks a pending request to log in again. A connection that keeps breaking is now reported in the log, thanks to a report by @JoernHoppe.

### Version 20261228r73 (v0.5.40 Mod)
- **Media Player for `xiaomi.wifispeaker.l06a`**: This speaker gets a media player, which replaces its playing state sensor and its Play, Pause, Next and Previous buttons. Automations that use those need the media player instead. Contributed by @gdjsnjachdn-lang.
- **Top Probe of the Water Sensor**: The top probe of `xiaomi.flood.oh83w` is shown as wet or dry, like the bottom probe. Contributed by @maydaychen.

### Version 20261224r72 (v0.5.39 Mod)
- **Unfinished Logins No Longer Block New Ones**: When the browser tab was closed after the Xiaomi login but before the setup was done, every later login of the same account ended with `already_in_progress` until Home Assistant was restarted. The new login now replaces the unfinished one.

### Version 20261223r71 (v0.5.38 Mod)
- **Correct TVOC Unit**: TVOC sensors of devices whose spec names no unit, such as the air purifier `xiaomi.airp.ua3` and the bath heater `xiaomi.bhf_light.na2`, are now in μg/m³ instead of mg/m³, which made them 1000 times too high. Found by @YangXuran.

### Version 20261222r70 (v0.5.37 Mod)
- **Camera Values at Start**: The entities of the camera `chuangmi.camera.81ac1` get their values at start instead of staying Unknown. The cloud fails every value of this camera when asked for more than 8 at once, so they are now asked for in smaller batches. Contributed by @maydaychen.

### Version 20261220r69 (v0.5.36 Mod)
- **No False Vacuum Errors**: A robot vacuum that goes back to its dock in the middle of a job, to charge and then finish cleaning, shows Returning and then Docked instead of Error, so error automations no longer fire at every mid-clean recharge. Found by @dkppp.

### Version 20261215r68 (v0.5.35 Mod)
- **Switch Without Losing Entities**: Switching from the official Xiaomi Home integration keeps your entities and their entity IDs, so dashboards and automations keep working. If you switched recently and have each entity twice, update and restart: the original entity takes over again. Entity IDs are no longer renamed at start.

### Version 20261214r67 (v0.5.34 Mod)
- **Right State From the Start**: A device that goes online or offline while Home Assistant is adding its entities is shown in its new state instead of the old one until its next change. Found by @neavo. The login form also explains what to do when the page after the Xiaomi login does not open, and a bath heater without an off mode logs how to fix it.

### Version 20261209r66 (v0.5.33 Mod)
- **Gateway Reconnects After Certificate Renewal**: The connection to a central hub gateway comes back after the integration renews its certificate. It kept using the certificate loaded at start, so once that one expired, every reconnect was refused with "certificate expired" until the integration was reloaded.

### Version 20261208r65 (v0.5.32 Mod)
- **Cloud Events Keep Coming**: Devices that report through the Xiaomi cloud, such as gateway sub-devices, keep sending events after the cloud connection drops, and the connection no longer drops right after connecting in homes with many devices. Contributed by @BluerexLi.

### Version 20261207r64 (v0.5.31 Mod)
- **Fish Tank in Sync**: The Xiaomi smart fish tank M200 shows the same switch state as the Mi Home app when a central hub gateway is set up. While the tank is reachable on the local network, it is read and controlled over the local network instead of through the gateway, which reported old values for it.

### Version 20261207r63 (v0.5.30 Mod)
- **Quieter Log for a Silent Gateway**: A central hub gateway that does not return its device list no longer logs a warning every minute. The fourth failure is logged as a warning, later ones at debug level, and an info message says when the list arrives again.

### Version 20261203r62 (v0.5.29 Mod)
- **Your Entity IDs Stay**: Entity IDs you set in Home Assistant are no longer renamed back at the next start, and a changed name or translation no longer renames an entity. Only IDs still in the legacy format of the official integration are moved to the current one.

### Version 20261203r61 (v0.5.28 Mod)
- **Rule Fixes Reach Existing Devices**: A fix to the conversion rules of a device model now applies at the next start, without running **Update entity conversion rules**. After updating, the devices that have such a rule are converted again once; their entity names and IDs can change where a rule fix or a newer Xiaomi translation renames them.

### Version 20261201r60 (v0.5.27 Mod)
- **Complete Event Arguments**: Event arguments that share a description, such as the "NA" arguments of `xiaomi.lock.d100e`, no longer overwrite each other. A central hub gateway disconnect notification is dismissed when the entry is unloaded. Both from XiaoMi/ha_xiaomi_home#1881 and #1882 by @Alexander683.

### Version 20261130r59 (v0.5.26 Mod)
- **Shorter Cloud Errors**: When the Xiaomi cloud answers with an HTTP error, the log no longer lists the whole request, which for a property refresh held every queried device ID. Only a real 5xx answer is reported as a cloud server error.

### Version 20261126r58 (v0.5.25 Mod)
- **Quieter Connection Losses**: A lost MQTT connection, for example a central hub gateway that restarts or keeps rejecting the TLS handshake, is no longer logged as an ERROR by `paho.mqtt.client` on every retry. The warning about a lasting outage gives the reason instead, and for a "certificate expired" alert it suggests checking the clocks.

### Version 20261124r57 (v0.5.24 Mod)
- **No OAuth State in the Log**: When the login callback arrives with the wrong state, the error no longer contains the expected or the received state value (from XiaoMi/ha_xiaomi_home#1873 by @sheva-di).

### Version 20261121r56 (v0.5.23 Mod)
- **Quieter Gateway Notifications**: A central hub gateway that reconnects within two minutes no longer leaves a persistent notification behind. A longer disconnect is still notified, and the notification is dismissed when the gateway reconnects (XiaoMi/ha_xiaomi_home#1868).

### Version 20261119r55 (v0.5.22 Mod)
- **Fewer Unknown States and a Feeder Button**: A property the cloud does not return is now read through the central hub gateway or LAN, and each queued property gets its own retries (from XiaoMi/ha_xiaomi_home#1862 by @Wuty-zju). Pet feeders get a button that feeds one portion (from XiaoMi/ha_xiaomi_home#1858 by @mutlutekir).

### Version 20261115r54 (v0.5.21 Mod)
- **Steadier Gateway Reconnects**: When a central hub gateway's mDNS announcement changes, its connection is replaced cleanly. Before, Home Assistant logged "Task exception was never retrieved" with a `KeyError` or `AttributeError`, and the newest gateway address could be lost.

### Version 20261113r53 (v0.5.20 Mod)
- **Fans Start at the Requested Speed**: A fan turned on with a speed no longer runs at its previous speed first (raphael1688dev/ha_xiaomi_home#5). Entry diagnostics also show whether the cloud MQTT connection is up, and why not.

### Version 20261113r52 (v0.5.19 Mod)
- **Ready for 2027**: Devices whose model ends in an uppercase letter (such as the `xiaomi.watch.band1A` band) get valid entity IDs before Home Assistant 2027.2 starts refusing invalid ones. Their IDs do not change. The MQTT connections move to paho-mqtt's callback API version 2, and a refused MQTT login now names the broker's reason in the log.

### Version 20261113r51 (v0.5.18 Mod)
- **Log In Again and Diagnostics**: When Xiaomi rejects the stored login, Home Assistant asks you to re-authenticate the entry instead of making you remove and add it again. Entries and devices offer Download diagnostics, with the account, names, device IDs, tokens and addresses left out. Also fixed: cloud refresh errors, a login webhook left registered by an abandoned flow, and shared services that kept running after the last entry was removed.

### Version 20261113r50 (v0.5.17 Mod)
- **More Code Review Fixes**: Retrying a failed login, cleaning up entries that were not set up, translated flow errors, climate modes and fan state, readable errors from failed commands, atomic storage writes and a LAN memory leak. The unused `ffmpeg` dependency and the `construct` and `numpy` requirements are removed.

### Version 20261113r49 (v0.5.16 Mod)
- **Code Review Fixes**: A review against Home Assistant 2026.11.1 found ten problems, all fixed here: lights with brightness levels, the lowest speed of range-based fans, bath heaters without an off mode, sensor units that changed between restarts, commands and polling that could hang after a gateway or LAN disconnect, failed unloads, token and certificate refreshes that gave up after one error, secrets in the log, Home Assistant freezing while a connection attempt hung, and the missing `webhook` dependency.

### Version 20261112r48 (v0.5.15 Mod)
- **Listed Target Humidities**: Humidifiers and dehumidifiers that list their allowed target humidities, such as `nwt.derh.330ef`, can show and set the target humidity again, with a slider that moves in the device's own steps. Contributed by @lidicn.

### Version 20261111r47 (v0.5.14 Mod)
- **Home Assistant 2026.11 Required**: The minimum Home Assistant version is now 2026.11.0. The integration follows the 2026.11 rules for setting up and unloading entries, and the code paths for older versions are gone. Stay on v0.5.13 with an older Home Assistant.

### Version 20261110r46 (v0.5.13 Mod)
- **Stable Mode Lists**: Updating the conversion rules no longer changes the internal names of customized mode lists, which could make a standard mode such as `auto` disappear. If a device lost a mode this way, update the conversion rules once more.

### Version 20261110r45 (v0.5.12 Mod)
- **Humidifier Air-Dry Mode**: The Xiaomi evaporative humidifiers `xiaomi.humidifier.600ek` and `xiaomi.humidifier.600` show and offer their air-dry mode on spec version 1, as Xiaomi's spec version 2 does.

### Version 20261108r44 (v0.5.11 Mod)
- **No State Flicker After Restart**: The flicker fixed in v0.5.10 could still appear once, for example on the first command after a restart. Values read by any poll are now ignored for two seconds after a command; values the device pushes still apply at once.

### Version 20261108r43 (v0.5.10 Mod)
- **No State Flicker After Commands**: Devices controlled over LAN, such as fans and lights, no longer flip back to the previous state for a moment about one second after a command.

### Version 20261107r42 (v0.5.9 Mod)
- **Quieter Setup Retries**: Adding the integration again no longer logs a misleading `invalid COMMON_NAME` certificate error; the certificate from the earlier attempt is replaced, as before.

### Version 20261105r41 (v0.5.8 Mod)
- **CHINT Power Readings**: The CHINT ZTY2002 smart power controller (`chint1.valve.lcd`) shows its voltage, current and power consumption at the right scale; they were 10 and 100 times too high.
- **Home Assistant 2026.11**: Tested on the 2026.11.0 release; no further changes were needed.

### Version 20261031r40 (v0.5.7 Mod)
- **Home Assistant 2026.11 Entity ID Renames**: Renaming an entity ID updates the entity in place, keeping its subscriptions and state, instead of removing and adding it again.
- **Marketplace Category**: The integration is listed under Smart home hubs in the Home Assistant Marketplace, which replaces HACS in 2026.11.

### Version 20261030r39 (v0.5.6 Mod)
- **Climate Fan Modes From a Range**: Climate entities whose fan level is a numeric range, such as some bathroom heaters, offer each step as a fan mode. Contributed by @gaofeng21cn.
- **Quieter Light Adjustments**: Changing the brightness, color temperature, color or effect of a light that is on no longer sends the on command again, so lights that beep on it stay silent. Contributed by @jackjinke.
- **MQTT Loop Errors**: An error in the MQTT loop is logged once instead of being raised again. Contributed by @rz467fzs7d.

### Version 20261024r38 (v0.5.5 Mod)
- **Cloud Broker Failover**: When one node behind the cloud MQTT broker name fails the TLS handshake (seen on the Singapore broker as `UNEXPECTED_EOF_WHILE_READING`), the integration connects through the next address instead of staying offline.
- **Clearer Outage Logs**: Connection errors during an outage log at DEBUG, and the single "connection remains unavailable" warning names the last error. Subscribing while disconnected is no longer reported as an error.
- **README**: Rewritten to match the current fork, with troubleshooting tips and a corrected license description.

### Version 20261024r37 (v0.5.4 Mod)
- **Cloud Devices With `#` in Their ID**: These devices can subscribe to property, event and state updates again. Contributed by @Blueve.
- **Steadier MQTT Reconnects**: One failed attempt schedules one retry, transient losses stay at DEBUG, and a lasting outage warns after 120 seconds and logs its recovery. Contributed by @Wuty-zju; disconnect codes are now classified by their actual meaning.
- **Long String Values**: Sensor and text entities keep the full value of strings over 255 characters in a `value` attribute, excluded from the recorder. Contributed by @MGrin.

### Version 20261024r36 (v0.5.3 Mod)
- **Security**: OAuth token refresh no longer logs credentials, and token and user profile errors no longer embed raw responses that could reach logs and diagnostics. Contributed by @Wuty-zju, extended in this fork.
- **Doorbell Events**: Doorbell event entities declare and fire the standard `ring` event type required from Home Assistant 2027.4. Automations matching the old event type name need to use `ring`. Contributed by @reginaldalfret.
- **Device Fixes**: `uwize.plug.yzs01` power consumption is no longer 100 times too high (contributed by @xuilen), and `miaomiaoce.airm.co2` CO2 readings are no longer rounded to 100 ppm (contributed by @Wuty-zju).
- **Setup Text**: The device filter instructions describe the subtraction in the right order. Contributed by @0xSixtos.
- **Code Quality**: CI is fully green; pylint reports no findings.

### Version 20261016r35 (v0.5.2 Mod)
- **Setup Crash Fix**: Robot vacuums, speakers, TVs, air conditioners and other whole-device entities no longer make the integration fail to load (`TypeError` on `frozenset` action sets, `AttributeError` on `MIoTSpecInstance`). Contributed by @theodorx7.
- **MQTT Loop Guard**: Event loop handlers no longer touch a closed socket after a disconnect. Contributed by @theodorx7.
- **Quieter Gateway Logs**: Known unsupported models are skipped before device info validation. Contributed by @theodorx7.

### Version 20261016r34 (v0.5.1 Mod)
- **Home Assistant 2026.10 Compliance**: Fixed entity IDs with mismatched domains (deprecated, rejected from 2027.5), migrated off the deprecated `DeviceRegistry.async_get_device`, and register devices via `DeviceInfo.as_dict()` when available.
- **HA 2026.11 Readiness**: Climate and water heater entities implement `native_*` temperature properties on cores that provide them, keeping the legacy names on older cores.
- **Device Tracker**: Battery level moved to a dedicated battery sensor; dropped the deprecated `location_name` (removed in 2027.7) and fixed latitude/longitude lagging one update.
- **Humidifier Modes**: Chinese mode names now match, duplicate standard modes no longer hide device values, and legacy mode names still work in automations.
- **English Only**: Removed the remaining Chinese translations; existing entries using another language are migrated to English on setup (entity IDs are unchanged).
- **Hidden Crash Fixes**: Fixed `NameError`s in the HTTP helper error path and the OAuth refresh handler, and removed the `cryptography` requirement rejected by hassfest.
- **Housekeeping**: `async_schedule_reload` in the options flow, quieter MQTT/cloud error logs, corrected manifest metadata, and hardened upstream tracker / quality audit CI.

### Version 20261011r33 (v0.5.0 Mod)
- **Cloud Batch Resilience**: Added safe future draining with `None` upon batch request exceptions in `__get_prop_handler` (upstream PR #1723).
- **MIoT Spec Value Precision**: Corrected integer step alignment for non-zero `min_` value ranges: `(value - min_) / step * step + min_` (upstream PR #1623). Added test in `tests/test_miot_spec.py`.
- **MIPS TLS & Unicode Guard**: Enabled public cloud broker hostname verification (`tls_insecure_set(False)`) while maintaining insecure TLS for local hubs, and dropped non-UTF-8 cloud MQTT messages (upstream PR #1750, #1774).
- **Humidifier Mode Translations**: Mapped MIoT humidifier spec mode strings to standard Home Assistant constants (`MODE_NORMAL`, `MODE_ECO`, etc.) using unicode escape sequences (upstream PR #1658).
- **CO2 Sensor Statistics**: Mapped `co2-density` with `SensorDeviceClass.CO2` and `SensorStateClass.MEASUREMENT` (upstream PR #1631).
- **Device Spec Overrides**: Adopted upstream specification overrides for Daikin ACs, Xiaomi ACs, Aupu bath heaters, and relays (upstream PR #1805).
- **Hassfest Compliance**: Defined `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` in `__init__.py` and added URL placeholders in config flows and `en.json` (upstream PR #1800).
- **Blood Glucose Unit Escaping**: Escaped Chinese blood glucose unit strings in `miot_device.py`.

---

## 🙏 Credits

Thanks to the people whose fixes were reviewed and merged here, many of them first proposed upstream: @theodorx7, @Wuty-zju, @Blueve, @MGrin, @reginaldalfret, @xuilen, @0xSixtos, @gaofeng21cn, @jackjinke, @rz467fzs7d, @lidicn, @mutlutekir, @sheva-di, @Alexander683, @BluerexLi, @neavo, @dkppp, @maydaychen, @YangXuran, @gdjsnjachdn-lang and @JoernHoppe, and to the Xiaomi team for the original integration.

## 📄 License & Attribution

- Based on the official [XiaoMi/ha_xiaomi_home](https://github.com/XiaoMi/ha_xiaomi_home) repository.
- Distributed under Xiaomi's license, see [LICENSE.md](./LICENSE.md). It allows use, modification and distribution only for your own non-commercial use of Home Assistant.
- Xiaomi and Mi Home are trademarks of Xiaomi Inc. This fork is not affiliated with or endorsed by Xiaomi.
