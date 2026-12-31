# CHANGELOG
## v0.5.43 (Mod)
### Fixed
- Home Assistant 2027.1 no longer logs warnings about this integration at every start. That version gives the `ATTR_*` constants of the climate, cover, light and water heater platforms new names, and logs a warning for each use of an old one: 16 lines per start. The old names stop working in Home Assistant 2028.2. The new names already exist in Home Assistant 2026.11, the minimum version, so nothing changes there. Found on Home Assistant 2027.1.0b0.
- The log warning about a lasting outage of a cloud or gateway connection (`mips connection remains unavailable`) also gives the reason when the other side accepted the connection but did not answer the login, stopped answering, or closed the connection without an error. The entry's diagnostics show the same reason for the cloud (`cloud_mqtt_failure_reason`).

## v0.5.42 (Mod)
### Fixed
- The humidity range sensor of many Xiaomi air conditioners, such as `xiaomi.airc.r24r00`, shows its value, for example `40-70`. The device specs give this text the unit %, and Home Assistant takes a sensor with a unit for a number, so the sensor stayed Unknown and an error was logged when the value arrived. Text sensors no longer get a unit, whatever the model. Reported in XiaoMi/ha_xiaomi_home#1685.

## v0.5.41 (Mod)
### Fixed
- Restarting Home Assistant no longer deletes helpers that use a binary sensor of this integration. An on/off property can be shown as a binary sensor or as text. At every start the integration removed the form that is not in use, and took the other one with it. The entity came back at once with its ID, name and area, so nothing seemed wrong, but Home Assistant deletes a helper when its source entity is removed: a History Stats or Statistics helper on such a binary sensor was gone after each restart. Please create the helpers that were lost this way again. The feed button of pet feeders was removed and created again in the same way.
- Actions that need input values have their **Notify** entity again without **Action Debug Mode**, as the README describes and as in the official integration. Since `20260530r22` they had it only in that mode.
- Devices that the central hub gateway lists but cannot read get their values at start when **Polling Priority** is **Local First**, or over the LAN in **Pure Local** mode. Their properties were given up after three tries at the gateway while other devices were still being read, before the cloud or the LAN was asked, so their entities stayed Unknown until the device reported a change. With **Local First**, a gateway device that does not answer no longer holds up the others either, because the cloud reads it instead.
- When the Xiaomi cloud does not answer, the gateway and LAN take over after the first request. Until now each property that they read waited 30 seconds for the cloud first.
- The connection to the Xiaomi cloud comes back by itself in two more cases: when the login had to be renewed while the network was only just returning, for example after a restart of the router, and when the network returned while the old connection was still closing. In both cases state changes stopped arriving from the cloud until the network changed again or Home Assistant was restarted.
- Opening and closing the **Configure** page no longer breaks a pending request to log in again. That login failed with an OAuth error from then on, until Home Assistant was restarted.
- When LAN control stops, every device on the LAN goes back to its other connection. A device that had been added to the Xiaomi account but not to Home Assistant could stop this halfway.
- A device whose state changes move from the cloud to the gateway or LAN right after the start no longer gets them from the cloud as well.
- A cloud or gateway connection that is accepted and closed again seconds later, over and over, is reported in the log after two minutes, with the reason. Until now it left no message at the default log level while the devices kept becoming unavailable. Found through a report by @JoernHoppe in XiaoMi/ha_xiaomi_home#1910.

### Changed
- The entry's diagnostics count the devices that are online at the gateway and on the LAN (`gateway_devices_online`, `lan_devices_online`) instead of all known devices.

## v0.5.40 (Mod)
### Fixed
- The speaker `xiaomi.wifispeaker.l06a` gets a media player. Its device spec says that the playing state is only pushed and cannot be read, so the media player was not created. The spec rules now correct this, as they already did for `l04m`, `lx04`, `lx06` and `x08c`. The media player replaces the playing state sensor and the Play, Pause, Next and Previous buttons of this speaker, so automations that use those need the media player instead. Contributed by @gdjsnjachdn-lang in XiaoMi/ha_xiaomi_home#1915, tested there on two speakers.
- The top probe of the water sensor `xiaomi.flood.oh83w` is now a moisture sensor like its bottom probe, so Home Assistant shows it as wet or dry instead of on or off. Its state in automations stays `on` and `off`, and its entity ID does not change. Contributed by @maydaychen in XiaoMi/ha_xiaomi_home#1919.

## v0.5.39 (Mod)
### Fixed
- Adding a Xiaomi account works again after an earlier attempt was left unfinished. When the browser tab was closed after the Xiaomi login but before the setup was done, that attempt stayed open in Home Assistant without being shown anywhere, and every later login of the same account ended with `already_in_progress` until Home Assistant was restarted. The new login now replaces the unfinished one. Reported in XiaoMi/ha_xiaomi_home#806.

## v0.5.38 (Mod)
### Fixed
- TVOC sensors whose device spec names no unit are now in μg/m³ instead of mg/m³, which made them 1000 times too high: 21 μg/m³ was shown as 21 mg/m³, or as 21000 μg/m³. This affects the air purifiers `xiaomi.airp.ua3`, `ua3a`, `ua3b` and `sa6`, the bath heaters `xiaomi.bhf_light.na2`, `na2a` and `na4`, and a few other models. Devices whose spec names a unit are not affected. Automations that compare such a sensor keep working when it was shown in mg/m³, because the number stays the same; long-term statistics recorded before the update keep the wrong, higher values. Found by @YangXuran in XiaoMi/ha_xiaomi_home#1909, first reported in XiaoMi/ha_xiaomi_home#1795.

## v0.5.37 (Mod)
### Fixed
- The entities of the camera `chuangmi.camera.81ac1` get their values at start. When one cloud request asked for more than 8 of this camera's properties, the cloud returned an error for all of them, and the entities stayed Unknown until the camera reported a change. Its properties are now asked for at most 8 at a time, and one the cloud misses or returns with an error is asked for again, up to three times, instead of taking the value that came with the error. Other devices are not affected. Contributed by @maydaychen in XiaoMi/ha_xiaomi_home#1908.

## v0.5.36 (Mod)
### Fixed
- A robot vacuum that goes back to its dock in the middle of a job, to charge and then finish cleaning, no longer shows Error. Going back to charge is now Returning, and charging is Docked. Both states were treated as errors, so automations that warn about vacuum errors fired at every mid-clean recharge. This applies to every vacuum whose spec uses these states, such as the Xiaomi Robot Vacuum 5 Pro and Narwal vacuums. Found by @dkppp in XiaoMi/ha_xiaomi_home#1906.

## v0.5.35 (Mod)
### Fixed
- Switching from the official Xiaomi Home integration keeps your entities and their entity IDs, so dashboards, automations and scripts keep working. The official integration registers its entities under IDs this fork did not recognise, so after the switch every entity was created again under a new entity ID, and the old one was left unavailable. Now the official entities are taken over at the first start, with their entity IDs, names, areas and history. Keep the Xiaomi Home entry when switching: deleting it first also deletes its entities. Reported in raphael1688dev/ha_xiaomi_home#9.
  - If you switched recently and now have each entity twice, update and restart: the official entity takes over again and the newer duplicate is removed, as long as the duplicate is less than 30 days old. An older duplicate is kept, because your automations may use it by now.
  - Entity IDs are no longer renamed at start. Until now, IDs in the official integration's format, such as `sensor.miaomiaoc_cn_123456_t2_temperature_p_2_1`, were moved to this fork's format.

## v0.5.34 (Mod)
### Fixed
- A device that goes online or offline while Home Assistant is adding its entities is shown in its new state. Each entity took the device's state when it was built but heard of changes only once it was added, so a change in between was missed, and the entity stayed unavailable (or available) until the device's next change. An entity of a device that comes online in that moment also reads its values now. Found by @neavo in XiaoMi/ha_xiaomi_home#1896.

### Changed
- The login form and the README's troubleshooting section say what to do when the page after the Xiaomi login does not open: the login returns to `http://homeassistant.local:8123`, which Xiaomi requires and which cannot be changed, so replace that part of the address with an address of your Home Assistant and keep the rest. Asked in XiaoMi/ha_xiaomi_home#1898.
- A bath heater whose mode list has no off or idle item now logs a warning that says how to fix the usual cause, instead of an error that only said "no idle mode". The entity is still added (since v0.5.16) but cannot be turned off from Home Assistant. This happens when the device's spec was cached by an older version and its off item was lost; **Update entity conversion rules** in the integration options converts it again. Reported in XiaoMi/ha_xiaomi_home#1894.

## v0.5.33 (Mod)
### Fixed
- The connection to a central hub gateway comes back after the gateway's certificate for Home Assistant is renewed. The integration renews that certificate a few days before it expires and stores the new one, but the gateway connection kept using the certificate loaded at start. Once the old one expired, the next time the connection dropped, every reconnect was refused with "certificate expired", and the devices behind the gateway used the cloud until the integration was reloaded or Home Assistant restarted. The renewed certificate is now used at the next reconnect. Reported in XiaoMi/ha_xiaomi_home#1680 and XiaoMi/ha_xiaomi_home#1791.

## v0.5.32 (Mod)
### Fixed
- Devices that report through the Xiaomi cloud keep sending their events and changes after the cloud connection drops. When the connection to the cloud broker was lost while the integration subscribed to its devices, the subscriptions could stop for good: gateway sub-devices such as motion sensors sent no events until the entry was reloaded, and the log filled with "retry mips sub internal" errors. The integration now reconnects in that case and keeps trying a subscription that fails instead of giving it up, logging it once. Contributed by @BluerexLi (raphael1688dev/ha_xiaomi_home#6).
- The cloud connection no longer drops right after it connects in homes with many devices. Since 2026-12-06 the Xiaomi cloud broker closes a connection that subscribes to about 140 devices at once, so in a large home the connection was dropped and reopened every 10 seconds and no events arrived. Subscriptions are now sent at most 30 per second. Contributed by @BluerexLi (raphael1688dev/ha_xiaomi_home#6).

## v0.5.31 (Mod)
### Fixed
- The Xiaomi smart fish tank M200 (`xiaomi.fishbowl.m200`) shows the same state as the Mi Home app when it is controlled through a central hub gateway. The gateway answered with an old value of its switch and did not pass on the changes the tank reported, so the switch in Home Assistant went back to an earlier state a few seconds to minutes after it was changed, and a change made in the app did not reach Home Assistant. While the tank is reachable on the local network, Home Assistant now reads, receives and sends its changes over the local network instead of through the gateway; its control path shows LAN. When it is not reachable there, the gateway is used as before. Other devices keep using the gateway first.

## v0.5.30 (Mod)
### Fixed
- A central hub gateway that does not return its device list no longer fills the log. The integration retried every minute and logged a warning each time, for as long as the gateway did not answer; meanwhile its devices are controlled through the cloud. The first three failures are still logged at info level and the fourth as a warning; later failures are logged at debug level, and an info message says when the device list is received again. Reported in XiaoMi/ha_xiaomi_home#1888.

## v0.5.29 (Mod)
### Fixed
- Entity IDs you set in Home Assistant are kept. At every start the integration renamed each of its entities to the ID built from the entity's current name, so an ID changed in the entity settings went back at the next start, and a name change (a newer Xiaomi translation, a conversion rule fix, or **Update entity conversion rules**) renamed the entity and broke the automations, scripts and dashboards that used its ID. Now only IDs in a legacy format are moved to the current one: the format of the official integration and of this fork before r17, such as `sensor.miaomiaoc_cn_123456_t2_temperature_p_2_1`.
  - After updating, no entity is renamed except those still in that legacy format, for example when coming from the official integration. An entity whose name changes keeps its ID; new entities get IDs from their current names as before.
  - IDs that earlier versions already reverted or renamed stay as they are now. Set them again in the entity settings, and they are kept from now on.

## v0.5.28 (Mod)
### Fixed
- Fixes to the conversion rules (`spec_modify.yaml`, `spec_filter.yaml`, `spec_add.json`, `multi_lang.json`) reach devices that are already set up. A parsed device spec was cached for good, so a fix shipped in a release, such as the scaled values of `chint1.valve.lcd` (v0.5.8), the air-dry mode of `xiaomi.humidifier.600` (v0.5.12) or the 1 ppm CO2 of `miaomiaoce.airm.co2`, only applied after **Update entity conversion rules** in the integration's options. Each cached spec now records the rules that applied to it, and a device whose rules changed is converted again at the next start. Reported in XiaoMi/ha_xiaomi_home#1887.
  - After updating to this version, the devices that have such a rule are converted again once at the first start, which downloads their spec. Their entity names, and with them their entity IDs, can change where a rule fix or a newer Xiaomi translation renames them, as with **Update entity conversion rules**. Other devices keep their cached conversion.
  - If a spec cannot be downloaded, for example while offline, the cached conversion is kept and tried again at the next start.

## v0.5.27 (Mod)
### Fixed
- Event arguments that share a description no longer overwrite each other. Devices whose cloud spec has no translations, such as `xiaomi.lock.d100e`, describe every argument as "NA", so a lock event kept only its last argument and lost, for example, the operation ID. Arguments with a shared description are now named after their spec name, with the argument's ID added when that is shared too; arguments with a unique description keep their name. Contributed by @Alexander683 (from XiaoMi/ha_xiaomi_home#1881).
- A central hub gateway disconnect notification that is shown when the entry is unloaded is dismissed. Before, it stayed until Home Assistant restarted. Contributed by @Alexander683 (from XiaoMi/ha_xiaomi_home#1882).

## v0.5.26 (Mod)
### Fixed
- When the Xiaomi cloud answers an API request with an HTTP error, the warning or error in the log no longer contains the whole request. For a property refresh that was every queried device ID, often dozens of them. The log keeps the status and the API path; the request is logged at debug level.
- A cloud refresh failure is reported as a cloud server error (5xx) only when the cloud answered with a 5xx status. Before, any error whose message contained 500 to 504, for example inside a device ID, was reported that way.

## v0.5.25 (Mod)
### Fixed
- A lost MQTT connection is no longer logged as an ERROR by `paho.mqtt.client` ("failed to receive on socket"). A central hub gateway that kept rejecting the TLS handshake logged one on every retry, about once a minute; an ordinary gateway restart logged one too. The connection is retried as before, the error is logged at debug level, and the warning about a lasting outage now gives it as the reason. Other messages from paho still reach `paho.mqtt.client`.
- When that reason is a "certificate expired" TLS alert, the warning suggests checking the clocks of the broker and of Home Assistant: a gateway whose clock is wrong, for example after a power cut, sends this alert for a certificate that is still valid (reported in XiaoMi/ha_xiaomi_home#1700).

## v0.5.24 (Mod)
### Fixed
- When the OAuth callback arrives with the wrong `state`, the error no longer contains the expected or the received state value. It was logged at ERROR with its traceback, and the expected state stayed valid for the rest of the login. Contributed by @sheva-di (XiaoMi/ha_xiaomi_home#1873); the fork already stopped logging the authorization code in v0.5.3.

## v0.5.23 (Mod)
### Fixed
- A central hub gateway that reconnects within two minutes no longer leaves a persistent notification behind. Before, every disconnect and every reconnect created one, so brief network glitches piled up "Connected" notifications. A disconnect that lasts two minutes is still notified, and that notification is dismissed when the gateway reconnects (XiaoMi/ha_xiaomi_home#1868).

## v0.5.22 (Mod)
### Fixed
- A property the cloud does not return when entities are refreshed (left out, or returned with an error code) is now read through the central hub gateway or LAN when one of them can reach the device. Before, it was dropped until the device pushed a change. Each queued property also gets its own three attempts: one that kept failing could use up a shared limit and clear properties that had not been read yet. Rewritten from XiaoMi/ha_xiaomi_home#1862 by @Wuty-zju.

### Added
- Pet feeders whose manual feed action (`pet-food-out`) takes a portion count get a button that feeds one portion, next to the existing notify entity, which still takes any count. The button works on a dashboard, through HomeKit Bridge and with voice assistants. Contributed by @mutlutekir (XiaoMi/ha_xiaomi_home#1858, fixes XiaoMi/ha_xiaomi_home#1734).

## v0.5.21 (Mod)
### Fixed
- When a central hub gateway's mDNS announcement changes, Home Assistant no longer logs "Task exception was never retrieved" with a `KeyError` from `unsub_mips_state` or an `AttributeError` from closing the connection's event loop. Two announcements close together used to replace the same gateway connection at once, so the second one failed and its address could be lost. They are now applied one after the other. A gateway whose current address is still announced, in any order, keeps its connection.
- A gateway device list request that is cut off by such a reconnect is logged at debug level instead of as a "mips disconnected" warning. The list is fetched again when the gateway reconnects.

## v0.5.20 (Mod)
### Fixed
- A fan that is off and is turned on with a speed (`fan.turn_on` with `percentage`, or `fan.set_percentage`) can start at that speed, instead of running at its previous speed until the new one arrived (raphael1688dev/ha_xiaomi_home#5). The speed is now sent before power-on and again after it. A device that ignores a speed while off behaves as before.

### Added
- Entry diagnostics show whether the cloud MQTT connection is up. If it keeps failing, they also show why, for example "Not authorized" from the broker or the network error. Before, only the central hub gateway connections were shown.

## v0.5.19 (Mod)
### Fixed
- Devices whose model ends in an uppercase letter (for example `xiaomi.watch.band1A` and `band1S`) no longer make Home Assistant report invalid entity IDs, and the integration no longer logs a failed entity ID migration for them on every start. Their entity IDs stay as they are. From Home Assistant 2027.2, these entities would not have been added. Entity IDs of other devices do not change.
- When the cloud or a central hub gateway refuses the MQTT login, the log no longer shows "__on_connect, but mqtt is disconnected" as an error. The warning about a lasting outage now gives the broker's reason, for example "Not authorized".

### Changed
- The MQTT connections use paho-mqtt's callback API version 2. Version 1 is deprecated and logged a deprecation warning. Disconnect log levels are unchanged: a lost connection is logged at debug level, rejected credentials as a warning.
- Each loaded entry keeps its devices and client in the entry's `runtime_data`, which Home Assistant clears on unload, instead of in `hass.data`. Nothing changes for users.
- The Control Path and IP Address diagnostic sensors take their names from the translation file and their icons from `icons.json`. The names and icons are the same as before.

## v0.5.18 (Mod)
### Added
- When Xiaomi rejects the stored login, Home Assistant asks you to re-authenticate the entry under Settings. Logging in there with the same Xiaomi account updates the login and reloads the entry, keeping its devices and settings. Before, you had to remove the entry and add it again. Logging in with another account is refused and nothing is changed.
- Diagnostics for an entry and for each device (Download diagnostics). They show the control path (cloud, gateway or LAN), connection states, models, firmware versions and entity counts. They leave out the account, home and device names, device IDs and tokens, IP addresses and Wi-Fi names.

### Fixed
- Cloud errors in the property refresh (expired login, server errors) are now logged as short warnings. A wrong exception type had sent them to the generic error path.
- Closing the login step of the configuration or options flow without finishing it now unregisters its login webhook. Before, the webhook stayed registered until Home Assistant restarted.
- Removing or unloading the last entry stops the shared network check, gateway discovery and LAN control. They kept running until Home Assistant restarted.

### Changed
- Code that only older Home Assistant versions needed is removed: the vacuum `state` fallback and the fallback unit constants.
- Every platform sets `PARALLEL_UPDATES` explicitly. The value keeps the current behaviour.

## v0.5.17 (Mod)
### Fixed
- A failed login in the configuration flow can be retried with "Next"; it used to show the same error again until the dialog was closed.
- Removing an entry that was not set up since Home Assistant started now deletes its stored login, certificate and device list; it failed with an error and left them on disk. A failed setup reports its real error, and a device of an entry that is not loaded can be deleted when the entry no longer has it.
- Configuration and options flow errors show translated messages instead of raw identifiers or "Unknown error", and the "Polling priority" field has a label.
- `climate.set_temperature` with an `hvac_mode` sets the mode too. Air conditioners no longer list Off twice, and climate fans with an on/off switch show Off while off and turn on when a speed is picked.
- Failed device commands show their message in Home Assistant instead of "Unknown error" with a stack trace in the log, and invalid input to text and notify actions is reported to the caller instead of being ignored.
- Storage files are written atomically, so a power loss during a write no longer leaves a device list that fails to load, and two writes to one file no longer run at once.
- LAN control no longer keeps every acknowledgement it sends, which grew memory over time and could drop a later device message.

### Changed
- The unused `ffmpeg` dependency and the `construct` and `numpy` requirements are removed. Home Assistant no longer sets up its ffmpeg integration for this integration.

## v0.5.16 (Mod)
### Fixed
- Lights whose brightness is a list of levels instead of a range no longer fail every state update while on; the levels stay available as effects.
- Fans whose speed is a value range can select their lowest speed again: on a 1 to 3 range, 33 % sent 0, below the range. Percentages now map onto the range's own steps, like Home Assistant's own fans.
- Bath heaters without an off or idle mode are added again; their entity used to fail with an error when it was created.
- Sensors that have a device class but no unit from the device get a stable default unit (seconds for durations, Celsius for temperatures). The unit could change between restarts, which broke long-term statistics.
- A command or property refresh that was in flight when a central hub gateway or LAN connection went away now ends with an error instead of waiting forever. That could stop property polling for good in local control mode, or with local polling first.
- A failed unload of one platform no longer reports the entry as unloaded, which made the next reload fail until Home Assistant restarted.
- Refreshing the Xiaomi login token or the gateway certificate retries after a network error, timeout or server error, from one minute up to 30 minutes, instead of stopping and asking you to log in again. A rejected login still asks.
- Device tokens, the OAuth code and the gateway certificate are no longer written to the log.
- Disconnecting from the cloud or a gateway, and the network check in the configuration and options flows, no longer block Home Assistant while a connection attempt is hanging.
- The integration now depends on `webhook`, which the login redirect needs; without `default_config` the login never completed.

## v0.5.15 (Mod)
### Fixed
- Humidifiers and dehumidifiers that list their allowed target humidities instead of giving a range (for example `nwt.derh.330ef`, 30 to 70 % in steps of 10) can show and set the target humidity again. The integration logged `invalid target-humidity value_range format` and left the target unavailable. A requested value is set to the closest listed one, and evenly spaced lists give the slider the same step. Contributed by @lidicn (XiaoMi/ha_xiaomi_home#1856).

## v0.5.14 (Mod)
### Changed
- The minimum Home Assistant version is now 2026.11.0 (was 2026.5.0). Setting up and unloading an entry no longer return a boolean, which Home Assistant 2026.11 only tolerates from custom integrations and older versions require. Stay on v0.5.13 with an older Home Assistant.

## v0.5.13 (Mod)
### Fixed
- Updating the conversion rules from the integration options no longer changes the internal names of customized mode lists. A second parse in the same Home Assistant session took the names from the translated descriptions, which could drop standard modes such as `auto` (for example on `qdhkl.airc.a42`) and affected `opple.bhf_light.acmoto`, `linp.magnet.m1` and `xiaomi.humidifier.600ek`. If a device lost a mode after updating the conversion rules, update them once more on this version.

## v0.5.12 (Mod)
### Fixed
- `xiaomi.humidifier.600ek` and `xiaomi.humidifier.600` with spec version 1: air-dry mode (value 3) is now a humidifier mode. These devices report it during the air-dry cycle, but spec version 1 lists only modes 0 to 2, so the mode showed as empty. The mode list now matches Xiaomi's spec version 2. Reported in XiaoMi/ha_xiaomi_home#1855.

## v0.5.11 (Mod)
### Fixed
- The state flicker after a command could still happen once, for example on the first command after a restart, when another refresh landed right after the command. For two seconds after a successful write, an entity now ignores values read by any poll of the cloud, the central hub gateway or LAN; values the device pushes still apply at once (raphael1688dev/ha_xiaomi_home#4).

## v0.5.10 (Mod)
### Fixed
- Devices controlled over LAN no longer flip back to the previous state for a moment about one second after a command (seen on `zhimi.fan.za5` and `zhimi.fan.fb1` for speed and on/off). Home Assistant polls these entities right after each command, and that read could return the value from before the command; the poll is now skipped for two seconds after a successful write, and the device's own report confirms the new value. Regular polling is unchanged (raphael1688dev/ha_xiaomi_home#4).

## v0.5.9 (Mod)
### Fixed
- Adding the integration again no longer logs `load_pem_x509_certificate failed, invalid COMMON_NAME` as an error. Each setup uses a new virtual device, so the certificate left by an earlier attempt does not match and is replaced; this is now logged at INFO. The error was misleading when setup failed for an unrelated reason (XiaoMi/ha_xiaomi_home#1853).

## v0.5.8 (Mod)
### Fixed
- `chint1.valve.lcd` (CHINT ZTY2002 smart power controller): voltage was reported 10 times too high, and current and power consumption 100 times too high. Reported in XiaoMi/ha_xiaomi_home#1851.

## v0.5.7 (Mod)
### Changed
- Home Assistant 2026.11: renaming an entity ID now updates the entity in place. Its subscriptions and state carry over, instead of the entity being removed and added again, the legacy path that Home Assistant 2027.11 removes. Older Home Assistant versions are unaffected.
- `manifest.json` lists the `hubs_protocols.smart_home_hubs` category, which the Home Assistant Marketplace (replacing HACS in 2026.11) uses to browse integrations.

## v0.5.6 (Mod)
### Fixed
- Climate entities whose `fan-level` property uses a value range instead of a value list (e.g. `opple.bhf_light.fhbath`) get fan modes again: each step of the range is a fan mode, and float steps keep their last value. Contributed by @gaofeng21cn (XiaoMi/ha_xiaomi_home#1843).
- Adjusting the brightness, color temperature, color or effect of a light that is already on no longer sends the on command first, so lights that beep on every on command stay silent. A plain turn on is always sent, in case the known state is out of date. Contributed by @jackjinke (XiaoMi/ha_xiaomi_home#1844).
- An error in the MQTT loop handler is logged once instead of being raised again from the loop callback. Contributed by @rz467fzs7d (XiaoMi/ha_xiaomi_home#1842).

## v0.5.5 (Mod)
### Fixed
- The cloud MQTT connection no longer stays down when one node behind the broker name fails the TLS handshake (seen on `sg-ha.mqtt.io.mi.com`, which logged `UNEXPECTED_EOF_WHILE_READING`): every resolved address is tried, least recently failed first, with SNI and certificate checks still on the broker name.
- Connection errors during an outage log at DEBUG, and the single "connection remains unavailable" warning now names the last error. Subscribing while disconnected is no longer logged as an error, since those topics are subscribed when the connection is back.

### Changed
- The README is rewritten to match the current fork: features, control modes, troubleshooting and credits. Its license section now describes Xiaomi's non-commercial license in LICENSE.md instead of Apache 2.0; the license itself is unchanged.

## v0.5.4 (Mod)
### Fixed
- Cloud devices whose ID contains a literal `#` can subscribe again: the Xiaomi cloud client accepts the hash inside the device ID segment of its topic filters, while all other MQTT validation stays unchanged. Contributed by @Blueve (XiaoMi/ha_xiaomi_home#1823).
- MQTT reconnects are coalesced: two failure callbacks for one attempt no longer replace the scheduled retry and double the backoff, and a connection exception no longer falls through to an unrelated error. Transient connection losses log at DEBUG, a lasting outage warns after 120 seconds (at most every 30 minutes) and its recovery is logged once. Contributed by @Wuty-zju (XiaoMi/ha_xiaomi_home#1836).
- Disconnect codes are classified by their meaning: client code 4 ("no connection") and broker reason code 4 are no longer reported as rejected credentials.
- Sensor and text entities keep the full value of strings longer than 255 characters in a `value` attribute (the state is still cut at 255), for JSON properties such as a vacuum's cleaning records. The attribute is excluded from the recorder. Contributed by @MGrin (XiaoMi/ha_xiaomi_home#1814).

## v0.5.3 (Mod)
### Fixed
- Security: OAuth token refresh no longer logs the new credentials, and token endpoint and user profile errors no longer embed the raw response body (tokens, personal data) that could reach logs and diagnostics. Contributed by @Wuty-zju (XiaoMi/ha_xiaomi_home#1835), extended to the remaining error paths of this fork.
- Doorbell event entities declare and fire the standard `ring` event type, which Home Assistant requires from 2027.4. Automations matching the old event type name (e.g. `Doorbell Ring`) need to use `ring`. Contributed by @reginaldalfret (XiaoMi/ha_xiaomi_home#1815).
- Device filter instructions described the subtraction in the wrong order; the result is the included set minus the excluded set. Contributed by @0xSixtos (XiaoMi/ha_xiaomi_home#1838).
- `uwize.plug.yzs01`: power consumption was reported 100 times too high. Contributed by @xuilen (XiaoMi/ha_xiaomi_home#1825).
- `miaomiaoce.airm.co2`: CO2 readings were rounded to 100 ppm steps. Contributed by @Wuty-zju (XiaoMi/ha_xiaomi_home#1812).

### Changed
- CI is fully green: pylint reports no findings (trailing whitespace, unused imports, long lines, quote style, docstrings and a few real issues such as a never-called private method and a closure over a loop variable), and the HACS license check is skipped because Xiaomi's custom license has no SPDX identifier.

## v0.5.2 (Mod)
### Fixed
- Fix integration setup failing for devices converted as a whole-device entity (robot vacuums, speakers, TVs, TV boxes, air conditioners, and others): `set.union()` raised `TypeError` on the `frozenset` action sets of `SPEC_DEVICE_TRANS_MAP`, and the entity filter and entity ID migration accessed `need_filter` / `iid` on `MIoTSpecInstance`, raising `AttributeError`. Contributed by @theodorx7.
- Guard the MQTT event loop handlers against a closed socket (`fd == -1`) after a disconnect inside the read handler, which could raise in `add_writer` and keep a timer polling a disconnected client. Contributed by @theodorx7.
- Check `UNSUPPORTED_MODELS` before validating central gateway device info, so known unsupported devices without a `urn` no longer log an "invalid device info" error. Contributed by @theodorx7.

## v0.5.1 (Mod)
### Changed
- The integration is English only: the `zh-Hans` / `zh-Hant` translations and i18n files are removed, `bool_trans.yaml` and `multi_lang.json` keep English only, and existing entries using another language are migrated to English (device and entity names switch to English; entity IDs are unchanged).

### Fixed
- Home Assistant 2026.10 compliance: entities no longer set an `entity_id` whose domain differs from their platform (dehumidifiers, binary sensors shown as text sensors, debug action text entities), which HA deprecates and rejects from 2027.5.
- Replace the deprecated `DeviceRegistry.async_get_device` with `async_get_device_by_identifier` (fallback kept for older cores), and register devices with `DeviceInfo.as_dict()` when available (HA 2026.11 dataclass).
- Prepare for HA 2026.11: climate and water heater entities implement the `native_*` temperature properties on cores that provide them, and keep the legacy names on older cores. Water heaters without a unit now default to Celsius.
- Device tracker: drop the deprecated `location_name` and `battery_level` usage (removed in HA 2027.7). Battery level is now a separate battery sensor, `area-id` stays available as the `location_name` attribute, and latitude/longitude are read live instead of lagging one update.
- Humidifier modes: Chinese mode names now match (value-list names are slugified to pinyin), duplicate standard modes no longer hide device values, and the legacy description-based mode names keep working in existing automations.
- Options flow reloads the entry through `async_schedule_reload` instead of an untracked task.
- Demote non-UTF-8 MQTT payload and cloud batch read failures to WARNING, with a truncated payload dump and the exception type name.
- Manifest: `iot_class` is `cloud_push`, remove the invalid `loggers` entry, and point `documentation` to this fork.
- Fix `NameError` crashes hidden in error paths: `MIoTHttp` logged through an undefined `_LOGGER` on network errors, and the OAuth refresh handler caught an un-imported `MIoTOauthError`.
- Remove `cryptography` from the manifest requirements; it ships with Home Assistant and hassfest rejects it.
- CI: the upstream tracker only @-mentions GitHub logins, no longer recreates closed tracking issues, and runs with read-only contents permission; the quality audit prunes excluded directories by exact name and also runs the offline `test/` suite.

## v0.5.0 (Mod)
### Fixed
- Adopt upstream 0.5.0 fixes: safe future draining on cloud batch request errors, integer step alignment for non-zero `min_` value ranges, cloud MQTT broker hostname verification, dropping non-UTF-8 cloud messages, humidifier standard mode mapping, `co2-density` CO2 sensor mapping, device spec overrides, and `CONFIG_SCHEMA` / config flow URL placeholders.

## v0.4.14 (Mod)
### Fixed
- Abort in-flight requests immediately on MIPS socket disconnection in `MipsLocalClient._on_mips_disconnect` and cancel pending timers, preventing hanging requests from cascading into 10-second timeout error logs.
- Clear pending property requests in `_get_prop_queue` upon disconnection to immediately resolve awaiting futures and prevent integration task stalls.
- Demote `on_request_timeout` internal log from ERROR to DEBUG level to avoid flooding Home Assistant system logs when sub-devices or local proxy queries time out.
- Demote routine MQTT disconnection and reconnect scheduling logs in `_MipsClient` from WARNING to INFO level, reserving WARNING for persistent authentication/authorization errors.
- Fix empty string formatting for `TimeoutError` and `aiohttp.ClientError` in `MIoTClient` and `MIoTCloudManager` by including exception type names when `str(err)` is empty.
- Expand unit test suite with test coverage for in-flight request cleanup and property queue clearing upon disconnection (20 passing tests).

## v0.4.13 (Mod)
### Fixed
- Fix Python 3.14+ aggressive garbage collection bug causing `Error doing job: Task was destroyed but it is pending! coro=<MIoTClient.__refresh_props_handler()...>` by retaining strong references to background asyncio tasks in `MIoTClient._background_tasks`.
- Fix JSON serialization error `TypeError: Type is not JSON serializable: coroutine` in cloud property polling: decouple coroutines from request dictionaries in `MIoTLanManager`, sanitize request parameters to pure `{did, siid, piid}` dicts before calling `get_props_async`, and add defense-in-depth sanitization in `MIoTHttpClient.get_props_async`.
- Prevent unhandled task exceptions `Task exception was never retrieved ... MIoTMipsError('invalid result')` by wrapping `mips.get_dev_list_async` calls in `try...except (MIoTMipsError, Exception)`.
- Improve MIPS central gateway device list refresh resilience: provide detailed error reporting (timeout and gateway response codes) instead of opaque 'invalid result', add exponential backoff retry mechanism (3s up to 60s max) to prevent log flooding when gateway is re-initializing, and support nested result.devList response formats.
- Optimize logging levels during temporary network disconnects/reconnects and timeouts in `MIoTMips`, `MIoTCloudManager`, and `MIoTClient` from ERROR to WARNING to eliminate log flooding.

## v0.4.12 (Mod)
### Fixed
- Fix the `DeviceTracker` `location_name` deprecation warning in HA Core 2026.8+ by updating the `_attr_*` instance attributes dynamically instead of overriding the property getters.

## v0.4.11 (Mod)
### Fixed
- Resolve Home Assistant Core 2026.8+ deprecation warnings regarding legacy concentration constants (`CONCENTRATION_MICROGRAMS_PER_CUBIC_METER`, `CONCENTRATION_MILLIGRAMS_PER_CUBIC_METER`, `CONCENTRATION_PARTS_PER_BILLION`, `CONCENTRATION_PARTS_PER_MILLION`) by using dynamic fallback imports for `UnitOfDensity` and `UnitOfRatio`.
- Fix `DeviceTracker` deprecation warning in HA Core 2026.8+ by removing the overridden `battery_level` property getter and exposing battery status cleanly via `extra_state_attributes`.

## v0.4.10 (Mod)
### Added
- Add a highly secure AST-based mathematical safe evaluator `safe_eval` in `miot_spec.py` to replace `eval()` and completely eliminate potential RCE vulnerabilities, with thorough unit tests in `tests/test_miot_spec.py`.
- Split the monolithic 150-line `__check_oauth_async` in `config_flow.py` into 7 single-responsibility private helper methods to improve modularity and testability.

## v0.4.9 (Mod)
### Added
- Add `translate_str` helper method to `MIoTI18n` class to obtain type-safe string translations and remove over a dozen `# type: ignore` comments in `miot_client.py` and `oauth.py`.
- Add `is_lan_capable` property on `MIoTDevice` class to encapsulate and deduplicate capability connection checks.
### Changed
- Move `tests/` directory from `custom_components/xiaomi_home/tests/` to the repository root directory `tests/` to optimize packaging footprint and prevent packaging tests into custom component release bundles.

## v0.4.8 (Mod)
### Added
- Add CtrlMode (Auto, Cloud, Local) and poll priority configurations to Integration Config Flow.
- Add `MIoTControlPathSensor` to expose real-time device control paths (Cloud / LAN / Gateway).
- Enable Unicast LAN probing for non-China Wi-Fi devices, overcoming VLAN/Subnet broadcast limitations.
### Changed
- Disable Gateway suicide logic in `miot_lan` for non-China servers to ensure Wi-Fi direct fallback.

## v0.4.7
### Added
- Add turkish language in multi_lang.json. [#1593](https://github.com/XiaoMi/ha_xiaomi_home/pull/1593)
### Changed
- Remove unused info getting from central hub gateway. [#1574](https://github.com/XiaoMi/ha_xiaomi_home/pull/1574)
- Remove xiaomi.router.rd03 from `UNSUPPORTED_MODELS` and add era.airp.cwb03, k0918.toothbrush.t700 into it. [#1567](https://github.com/XiaoMi/ha_xiaomi_home/pull/1567)
### Fixed
- Update the BLE mesh device online state from the central hub gateway. Partially fix the BLE mesh device online state. [#1579](https://github.com/XiaoMi/ha_xiaomi_home/pull/1579)
- Add unit for xiaomi.toothbrush.p001 brush-head-left-level property. [#1588](https://github.com/XiaoMi/ha_xiaomi_home/pull/1588)
- Fix the playing-state property's access field of xiaomi.wifispeaker.lx04, xiaomi.wifispeaker.lx06, xiaomi.wifispeaker.x08c and xiaomi.wifispeaker.l04m. [#1567](https://github.com/XiaoMi/ha_xiaomi_home/pull/1567)
- Fix the MIoT-Spec-V2 of xiaomi.airc.h09h00 humidity-range unit. [#1567](https://github.com/XiaoMi/ha_xiaomi_home/pull/1567)

## v0.4.6
### Added
- Add tv-box device as the media player entity. [#1562](https://github.com/XiaoMi/ha_xiaomi_home/pull/1562)
- Set play-control service's play-loop-mode property as the sound mode. [#1562](https://github.com/XiaoMi/ha_xiaomi_home/pull/1562)
### Changed
- Use constant value to indicate the cloud MQTT broker host domain. [#1530](https://github.com/XiaoMi/ha_xiaomi_home/pull/1530)
- Use constant value to indicate the timer delay of refreshing devices. [#1555](https://github.com/XiaoMi/ha_xiaomi_home/pull/1555)
- Set the playing-state property as the required property in the play-control service of the speaker device. [#1552](https://github.com/XiaoMi/ha_xiaomi_home/pull/1552)
- Set the playing-state property as the required property in the optional play-control service of the television. [#1562](https://github.com/XiaoMi/ha_xiaomi_home/pull/1562)
### Fixed
- Catch paho-mqtt subscribe error properly. [#1551](https://github.com/XiaoMi/ha_xiaomi_home/pull/1551)
- After the network resumes, keep retrying to fetch the device list until it succeeds. [#1555](https://github.com/XiaoMi/ha_xiaomi_home/pull/1555)
- Catch the http post error properly. [#1555](https://github.com/XiaoMi/ha_xiaomi_home/pull/1555)
- Fix the format and the access field of daikin.aircondition.k2 and daikin.airfresh.k33 string value properties. [#1561](https://github.com/XiaoMi/ha_xiaomi_home/pull/1561)

## v0.4.5
### Changed
- Ignore mdns REMOVED package. [#1296](https://github.com/XiaoMi/ha_xiaomi_home/pull/1296)
- Format value type first, then evaluate by expression, and set precision at last. [#1516](https://github.com/XiaoMi/ha_xiaomi_home/pull/1516)
### Fixed
- Fix xiaomi.derh.lite temperature precision. [#1505](https://github.com/XiaoMi/ha_xiaomi_home/pull/1505)
- Fix xiaomi.waterpuri.s1200g filter property unit, lxzn.valve.02 electricity property unit, xiaomi.aircondition.c24 power consumption device class, and cuco.plug.cp7pd power consumption and power value precision. [#1517](https://github.com/XiaoMi/ha_xiaomi_home/pull/1517)

## v0.4.4
### Added
- Add Turkish language support. [#1468](https://github.com/XiaoMi/ha_xiaomi_home/pull/1468)
### Fixed
- Stop MQTT internal loop immediately when main loop is closed. [#1465](https://github.com/XiaoMi/ha_xiaomi_home/pull/1465)
- Fix the float value precision. [#1485](https://github.com/XiaoMi/ha_xiaomi_home/pull/1485)
- Fix the climate entity swing mode setting. [#1486](https://github.com/XiaoMi/ha_xiaomi_home/pull/1486)
- Fix the MIoT-Spec-V2 of cykj.hood.jyj22 urn version 4, lumi.motion.bmgl01 siid=2 piid=2 value-list, ykcn.valve.cbcs power property value unit, ainice.sensor_occupy.3b people-number property and qdhkl.airc.a42 hvac mode. [#1496](https://github.com/XiaoMi/ha_xiaomi_home/pull/1496)

## v0.4.3
### Changed
- Remove `VacuumEntityFeature.BATTERY` from the vacuum entity. [#1433](https://github.com/XiaoMi/ha_xiaomi_home/pull/1433)
- Subscribe the proxy gateway child device up messages even though the device is offline. [#1393](https://github.com/XiaoMi/ha_xiaomi_home/pull/1393)
### Fixed
- Fix the integer value step. [#1388](https://github.com/XiaoMi/ha_xiaomi_home/pull/1388)
- Fix the contact-state property value format. [#1387](https://github.com/XiaoMi/ha_xiaomi_home/pull/1387)
- Fix the MIoT-Spec-V2 of xiaomi.airc.rr0r00 swing mode and hyd.airer.lyjpro current-position. [#1394](https://github.com/XiaoMi/ha_xiaomi_home/pull/1394)
- Fix roidmi.vacuum.v60 siid=2 aiid=3 out field format.
- Ignore unsupported properties of xiaomi.wifispeaker.l15a and 759413.aircondition.iez.
- Add an alongside button entity for xiaomi.wifispeaker.l05b play action.
- Add zhimi.fan.za1 fan mode description in zh_Hans.
- Fix the error reported by pylint-4.0.0. [#1455](https://github.com/XiaoMi/ha_xiaomi_home/pull/1455)

## v0.4.2
### Changed
- Set the battery service's start-charge action as the fallback action to support RETURN_HOME feature of the vacuum entity. [#1344](https://github.com/XiaoMi/ha_xiaomi_home/pull/1344)
### Fixed
- Correct the property value format after expression calculation. [#1366](https://github.com/XiaoMi/ha_xiaomi_home/pull/1366)
- Fix the MIoT-Spec-V2 of xiaomi.fan.p70 and xiaomi.fan.p76 fan level, xiaomi.airc.rr0r00 and xiaomi.airc.h43h00 humidity-range, and zhimi.humidifier.ca4 water level. [#1367](https://github.com/XiaoMi/ha_xiaomi_home/pull/1367)
- Ignore the unsupported model hmpace.motion.v6nfc.
- Delete all unsupported MIoT-Spec-V2 instances of narwa.vacuum.001 and narwa.vacuum.ax11. [#1355](https://github.com/XiaoMi/ha_xiaomi_home/pull/1355)

## v0.4.1
### Changed
- The setting option "Cover closed position" in CONFIGURE is changed to "Cover dead zone width". [#1301](https://github.com/XiaoMi/ha_xiaomi_home/pull/1301)
- Add an alongside switch entity for 090615.aircondition.ktf and juhl.aircondition.hvac. [#1303](https://github.com/XiaoMi/ha_xiaomi_home/pull/1303)
### Fixed
- Fix the vacuum status so that the vacuum activity will not always be idle. [#1299](https://github.com/XiaoMi/ha_xiaomi_home/pull/1299)
- Set the device on when the switch status is False or None. [#1303](https://github.com/XiaoMi/ha_xiaomi_home/pull/1303)
- Hide sensitive info in printing logs. [#1328](https://github.com/XiaoMi/ha_xiaomi_home/pull/1328)
- Fix the MIoT-Spec-V2 of cuco.plug.cp2d electric current, xiaomi.fan.p45 fan level, sanmei.valve.s1 power consumption, current and voltage, xiaomi.aircondition.c17, xiaomi.aircondition.m16 and xiaomi.airc.h40h00 humidity-range unit. [#1329](https://github.com/XiaoMi/ha_xiaomi_home/pull/1329)

## v0.4.0
### Added
- Add the watch as the device tracker entity. [#1189](https://github.com/XiaoMi/ha_xiaomi_home/pull/1189)
- Add the wifi speaker and the television as the media player entity. [#706](https://github.com/XiaoMi/ha_xiaomi_home/pull/706)
- Add an option in CONFIGURE to set the cover closed position. [#1242](https://github.com/XiaoMi/ha_xiaomi_home/pull/1242)
- Add notifications to show the status of the local connection to the central hub gateway. [#1280](https://github.com/XiaoMi/ha_xiaomi_home/pull/1280)
- Import the device from the third party cloud. [#1258](https://github.com/XiaoMi/ha_xiaomi_home/pull/1258)
### Changed
- Add an alongside switch entity for viomi.waterheater.m1. [#1255](https://github.com/XiaoMi/ha_xiaomi_home/pull/1255)
- Do not subscribe BLE device online/offline state message. [#1264](https://github.com/XiaoMi/ha_xiaomi_home/pull/1264)
### Fixed
- Keep the first element of the discovered ip address list as the recently added address when getting mdns result. [#1250](https://github.com/XiaoMi/ha_xiaomi_home/pull/1250)
- Subscribe local topics every time when connected to the central hub gateway. [#1266](https://github.com/XiaoMi/ha_xiaomi_home/pull/1266)
- Record the "closing" and "closed" status that occur frequently in the motor-controller, the window-opener and the curtain service. [#1262](https://github.com/XiaoMi/ha_xiaomi_home/pull/1262)
- Fix xiaomi.aircondition.c24 total power consumption unit, adp.motor.adswb4 motor switch, cgllc.airm.cgd1st environment temperature, and shhf.light.sflt11 fan switch status. [#1256](https://github.com/XiaoMi/ha_xiaomi_home/pull/1256)

## v0.3.4
### Added
- Exclude the unsupported device models. [#1205](https://github.com/XiaoMi/ha_xiaomi_home/pull/1205)
### Changed
- Subscribe the BLE device upstream messages even though the device is offline. [#1207](https://github.com/XiaoMi/ha_xiaomi_home/pull/1207)
- Record "opening", "closing" and "closed" status of the airer service that occur frequently and do not record "stop" status for the cover entity. [#1235](https://github.com/XiaoMi/ha_xiaomi_home/pull/1235)
- Modify README about spec_filter.yaml and the event attributes. [#1237](https://github.com/XiaoMi/ha_xiaomi_home/pull/1237)
### Fixed
- Fix the reconnect delay time to be reset when the client is connected to the broker. [#1200](https://github.com/XiaoMi/ha_xiaomi_home/pull/1200)
- Fix the HA warning in the logs related to vacuum state setting. [#694](https://github.com/XiaoMi/ha_xiaomi_home/pull/694)
- Fix the operation mode when the device does not have a mode property. [#1199](https://github.com/XiaoMi/ha_xiaomi_home/pull/1199)
- Fix 090615.aircondition.ktf environment temperature. [#1210](https://github.com/XiaoMi/ha_xiaomi_home/pull/1210)
- Fix a missing variable in translation it.json. [#1215](https://github.com/XiaoMi/ha_xiaomi_home/pull/1215)
- Fix yutai.plug.fsov8m power consumption and ignore bjkcz.curtain.kczble curtain status. [#1236](https://github.com/XiaoMi/ha_xiaomi_home/pull/1236)

## v0.3.3
### Changed
- Change the log level of error "mips unsub internal error, 4, None". [#1135](https://github.com/XiaoMi/ha_xiaomi_home/pull/1135)
- Add necessary logs for distinguishing the set_properties command source. [#1160](https://github.com/XiaoMi/ha_xiaomi_home/pull/1160)
### Fixed
- Fix tofan.airrtc.wk01 thermostat and air conditioner service. [#1160](https://github.com/XiaoMi/ha_xiaomi_home/pull/1160)
- Fix mrbond.airer.m1t closing status. [#1134](https://github.com/XiaoMi/ha_xiaomi_home/pull/1134)
- Fix the MIoT-Spec-V2 of xiaomi.fan.p69 fan service, ainice.sensor_occupy.3b people number, cykj.hood.jyj22 ventilation switch status, xiaomi.fan.p43 fan level, zhimi.airp.ua1a pm10 density, 090615.switch.x1tpm switch status, dmaker.fan.p33 fan-level. [#1132](https://github.com/XiaoMi/ha_xiaomi_home/pull/1132)
- Fix cubee.airrtc.th123e and cubee.airrtc.th123w MIoT-Spec-V2 instance descriptions in Russian.
- Fix ijai.vacuum.v1 suction-state value-list descriptions in Chinese.
- Fix the misuse of Chinese brackets in multi_lang.json.
- The unit of the humidity-range property of xiaomi.aircondition.mt0, xiaomi.aircondition.c35, xiaomi.aircondition.c24 and xiaomi.aircondition.c20 is "none". [#1187](https://github.com/XiaoMi/ha_xiaomi_home/pull/1187)

## v0.3.2
> Xiaomi Home has been added to the Home Assistant Community Store (HACS) as a default since May 8, 2025.
### Added
- Modify MIoT-Spec-V2 property format by spec_modify.yaml. [#1111](https://github.com/XiaoMi/ha_xiaomi_home/pull/1111)
### Changed
- Update the instructions of Xiaomi Home integration installation from HACS. [#102](https://github.com/XiaoMi/ha_xiaomi_home/pull/102) [#1088](https://github.com/XiaoMi/ha_xiaomi_home/pull/1088)
- Add an alongside switch entity for zimi.waterheater.h03 and xiaomi.waterheater.yms2. [#1115](https://github.com/XiaoMi/ha_xiaomi_home/pull/1115)
### Fixed
- Fix Chinese encoding in LAN Control. [#1114](https://github.com/XiaoMi/ha_xiaomi_home/pull/1114)
- Fix the MIoT-Spec-V2 of lxzn.switch.jcbcsm power consumption, voltage and current, shhf.light.sfla10 fan direction, zhimi.fan.za4 fan-level, zhimi.fan.sa1 fan-level. [#1110](https://github.com/XiaoMi/ha_xiaomi_home/pull/1110)
- Revise the Chinese descriptions of loock.lock.t2pv1 door state value-list. [#1110](https://github.com/XiaoMi/ha_xiaomi_home/pull/1110)

## v0.3.1
### Changed
- Setting the fan speed level when the fan is off will turning the fan on first. [#1031](https://github.com/XiaoMi/ha_xiaomi_home/pull/1031)
### Fixed
- Fix update device list error when there is no shared devices. [#1024](https://github.com/XiaoMi/ha_xiaomi_home/pull/1024)
- Fix the humidifier get_prop_value error when the property is None. [#1035](https://github.com/XiaoMi/ha_xiaomi_home/pull/1035)
- Fix the MIoT-Spec-V2 of zhimi.fan.v3 fan-level, cuco.plug.cp1md voltage and current, zimi.plug.zncz01 electric-power, giot.plug.v8icm power-consumption unit, yunmi.kettle.r3 tds unit, and dmaker.fan.p5 fan-level. [#1037](https://github.com/XiaoMi/ha_xiaomi_home/pull/1037)

## v0.3.0
CAUTION: v0.3.0 changes the unique_id of some entities. If you check the option `xiaomi_home > CONFIGURE > Update entity conversion rules`, it may cause the automation settings for these entities to fail. To avoid having to reconfigure a large number of automation settings, you can use this [patch](https://github.com/XiaoMi/ha_xiaomi_home/pull/972).
### Added
- Import the devices in the shared homes and the separated shared devices. [#1021](https://github.com/XiaoMi/ha_xiaomi_home/pull/1021)
- Support _attr_hvac_action of the climate entity. [#956](https://github.com/XiaoMi/ha_xiaomi_home/pull/956)
- Add custom defined MIoT-Spec-V2 instance via spec_add.json. [#953](https://github.com/XiaoMi/ha_xiaomi_home/pull/953)
### Fixed
- Ignore 'Event loop is closed' when unsub a closed event loop. [#991](https://github.com/XiaoMi/ha_xiaomi_home/pull/991)
- Fix contact-state for linp.magnet.m1 and loock.safe.v1. [#977](https://github.com/XiaoMi/ha_xiaomi_home/pull/977)
- Fix the mode initialization error of aupu.bhf_light.s368m. [#955](https://github.com/XiaoMi/ha_xiaomi_home/pull/955)
- Fix the MIoT-Spec-V2 of lumi.gateway.mcn001, qmi.plug.psv3, lumi.motion.acn001, izq.sensor_occupy.24, linp.sensor_occupy.hb01 and yunmi.waterpuri.s20. [#949](https://github.com/XiaoMi/ha_xiaomi_home/pull/949)

## v0.2.4
### Added
- Convert the submersion-state, the contact-state and the occupancy-status property to the binary_sensor entity. [#905](https://github.com/XiaoMi/ha_xiaomi_home/pull/905)
### Changed
- suittc.airrtc.wk168 mode descriptions are set to strings of numbers from 1 to 16. [#921](https://github.com/XiaoMi/ha_xiaomi_home/pull/921)
- Do not set _attr_suggested_display_precision when the spec.expr is set in spec_modify.yaml [#929](https://github.com/XiaoMi/ha_xiaomi_home/pull/929)
- Set "unknown event msg" log to info level.
### Fixed
- hhcc.plantmonitor.v1 soil moisture and soil ec icon and unit. [#927](https://github.com/XiaoMi/ha_xiaomi_home/pull/27)
- cuco.plug.cp2 voltage and power value ratio.
- cgllc.airmonitor.s1 unit ppb.
- roswan.waterpuri.lte01 tds unit.
- lumi.relay.c2acn01 power consumption unit
- xiaomi.bhf_light.s1 fan level of ventilation.

## v0.2.3
### Changed
- Specify the service name and the property name during the climate entity's on/off feature initialization. [#899](https://github.com/XiaoMi/ha_xiaomi_home/pull/899)
- Remove the useless total-battery property from `SPEC_PROP_TRANS_MAP`.
### Fixed
- Fix the hvac mode setting error when changing the preset mode of the ptc-bath-heater.
- Fix the ambiguous descriptions of yeelink.bhf_light.v10 ptc-bath-heater mode value-list.
- Fix the power consumption value of chuangmi.plug.212a01. [#910](https://github.com/XiaoMi/ha_xiaomi_home/pull/910)

## v0.2.2
This version has modified the conversion rules of the climate entity, which will have effect on the devices with the ptc-bath-heater, the air-conditioner and the air-fresh service. After updating, you need to restart Home Assistant and check `xiaomi_home > CONFIGURE >
Update entity conversion rules > NEXT` to reload the integration.
### Added
- Add conversion rules for the air-conditioner service and the air-fresh service. [#879](https://github.com/XiaoMi/ha_xiaomi_home/pull/879)
### Changed
- Convert the mode of the ptc bath heater to the preset mode of the climate entity. [#874](https://github.com/XiaoMi/ha_xiaomi_home/pull/874)
- Use Home Assistant default icon when device_class is set. [#855](https://github.com/XiaoMi/ha_xiaomi_home/pull/855)
### Fixed
- Fix xiaomi.aircondition.m9 humidity-range unit. [#878](https://github.com/XiaoMi/ha_xiaomi_home/pull/878)
- Fix MIoT-Spec-V2 conflicts of xiaomi.fan.p5 and mike.bhf_light.2. [#866](https://github.com/XiaoMi/ha_xiaomi_home/pull/866)

## v0.2.1
### Added
- Add the preset mode for the thermostat. [#833](https://github.com/XiaoMi/ha_xiaomi_home/pull/833)
### Changed
- Change paho-mqtt version to adapt Home Assistant 2025.03. [#839](https://github.com/XiaoMi/ha_xiaomi_home/pull/839)
- Revert to use multi_lang.json. [#834](https://github.com/XiaoMi/ha_xiaomi_home/pull/834)
### Fixed
- Fix the opening and the closing status of linp.wopener.wd1lb. [#826](https://github.com/XiaoMi/ha_xiaomi_home/pull/826)
- Fix the format type of the wind-reverse property. [#810](https://github.com/XiaoMi/ha_xiaomi_home/pull/810)
- Fix the fan-level property without value-list but with value-range. [#808](https://github.com/XiaoMi/ha_xiaomi_home/pull/808)

## v0.2.0
This version has modified some default units of sensors. After updating, it may cause Home Assistant to pop up some compatibility warnings. You can re-add the integration to resolve it.

### Added
- Add prop trans rule for surge-power. [#595](https://github.com/XiaoMi/ha_xiaomi_home/pull/595)
- Support modify spec and value conversion. [#663](https://github.com/XiaoMi/ha_xiaomi_home/pull/663)
- Support the electric blanket. [#781](https://github.com/XiaoMi/ha_xiaomi_home/pull/781)
- Add device with motor-control service as cover entity. [#688](https://github.com/XiaoMi/ha_xiaomi_home/pull/688)
### Changed
- Update README file. [#681](https://github.com/XiaoMi/ha_xiaomi_home/pull/681) [#747](https://github.com/XiaoMi/ha_xiaomi_home/pull/747)
- Update CONTRIBUTING.md. [#681](https://github.com/XiaoMi/ha_xiaomi_home/pull/681)
- Refactor climate.py. [#614](https://github.com/XiaoMi/ha_xiaomi_home/pull/614)
### Fixed
- Fix variable name or comment errors & fix test_lan error. [#678](https://github.com/XiaoMi/ha_xiaomi_home/pull/678) [#690](https://github.com/XiaoMi/ha_xiaomi_home/pull/690)
- Fix water heater error & some type error. [#684](https://github.com/XiaoMi/ha_xiaomi_home/pull/684)
- Fix fan level with value-list & fan reverse [#689](https://github.com/XiaoMi/ha_xiaomi_home/pull/689)
- Fix sensor display precision [#708](https://github.com/XiaoMi/ha_xiaomi_home/pull/708)
- Fix event:motion-detected without arguments [#712](https://github.com/XiaoMi/ha_xiaomi_home/pull/712)

## v0.1.5b2
### Added
- Support binary sensors to be displayed as text sensor entities and binary sensor entities. [#592](https://github.com/XiaoMi/ha_xiaomi_home/pull/592)
- Add miot cloud test case. [#620](https://github.com/XiaoMi/ha_xiaomi_home/pull/620)
- Add test case for user cert. [#638](https://github.com/XiaoMi/ha_xiaomi_home/pull/638)
- Add mips test case & Change mips reconnect logic. [#641](https://github.com/XiaoMi/ha_xiaomi_home/pull/641)
- Support remove device. [#622](https://github.com/XiaoMi/ha_xiaomi_home/pull/622)
- Support italian translation. [#183](https://github.com/XiaoMi/ha_xiaomi_home/pull/183)
### Changed
- Refactor miot spec. [#592](https://github.com/XiaoMi/ha_xiaomi_home/pull/592)
- Refactor miot mips & fix type errors. [#365](https://github.com/XiaoMi/ha_xiaomi_home/pull/365)
- Using logging for test case log print. [#636](https://github.com/XiaoMi/ha_xiaomi_home/pull/636)
- Add power properties trans. [#571](https://github.com/XiaoMi/ha_xiaomi_home/pull/571)
- Move web page to html. [#627](https://github.com/XiaoMi/ha_xiaomi_home/pull/627)
### Fixed
- Fix miot cloud and mdns error. [#637](https://github.com/XiaoMi/ha_xiaomi_home/pull/637)
- Fix type error

## v0.1.5b1
This version will cause some Xiaomi routers that do not support access (#564) to become unavailable. You can update the device list in the configuration or delete it manually.
### Added
- Fan entity support direction ctrl [#556](https://github.com/XiaoMi/ha_xiaomi_home/pull/556)
### Changed
- Filter miwifi.* devices and xiaomi.router.rd03 [#564](https://github.com/XiaoMi/ha_xiaomi_home/pull/564)
### Fixed
- Fix multi ha instance login [#560](https://github.com/XiaoMi/ha_xiaomi_home/pull/560)
- Fix fan speed [#464](https://github.com/XiaoMi/ha_xiaomi_home/pull/464)
- The number of profile models updated from 660 to 823. [#583](https://github.com/XiaoMi/ha_xiaomi_home/pull/583)

## v0.1.5b0
### Added
- Add missing parameter state_class  [#101](https://github.com/XiaoMi/ha_xiaomi_home/pull/101)
### Changed
- Make git update guide more accurate [#561](https://github.com/XiaoMi/ha_xiaomi_home/pull/561)
### Fixed
- Limit *light.mode count (value-range) [#535](https://github.com/XiaoMi/ha_xiaomi_home/pull/535)
- Update miot cloud raise error msg [#551](https://github.com/XiaoMi/ha_xiaomi_home/pull/551)
- Fix table header misplacement [#554](https://github.com/XiaoMi/ha_xiaomi_home/pull/554)

## v0.1.4
### Added
- Refactor miot network, add network detection logic, improve devices filter logic. [458](https://github.com/XiaoMi/ha_xiaomi_home/pull/458) [#191](https://github.com/XiaoMi/ha_xiaomi_home/pull/191)
### Changed
- Remove tev dependency for lan control & fixs. [#333](https://github.com/XiaoMi/ha_xiaomi_home/pull/333)
- Use yaml to parse action params. [#447](https://github.com/XiaoMi/ha_xiaomi_home/pull/447)
- Update issue template. [#445](https://github.com/XiaoMi/ha_xiaomi_home/pull/445)
- Remove duplicate dependency(aiohttp) [#390](https://github.com/XiaoMi/ha_xiaomi_home/pull/390)
### Fixed

## v0.1.4b1
### Added
- Support devices filter, and device changed notify logical refinement. [#332](https://github.com/XiaoMi/ha_xiaomi_home/pull/332)
### Changed
- Readme amend HACS installation. [#404](https://github.com/XiaoMi/ha_xiaomi_home/pull/404)
### Fixed
- Fix unit_convert AttributeError, Change to catch all Exception. [#396](https://github.com/XiaoMi/ha_xiaomi_home/pull/396)
- Ignore undefined piid and keep processing following arguments. [#377](https://github.com/XiaoMi/ha_xiaomi_home/pull/377)
- Fix some type error, wrong use of any and Any. [#338](https://github.com/XiaoMi/ha_xiaomi_home/pull/338)
- Fix lumi.switch.acn040 identify service translation of zh-Hans [#412](https://github.com/XiaoMi/ha_xiaomi_home/pull/412)

## v0.1.4b0
### Added
### Changed
### Fixed
- Fix miot cloud token refresh logic. [#307](https://github.com/XiaoMi/ha_xiaomi_home/pull/307)
- Fix lan ctrl filter logic. [#303](https://github.com/XiaoMi/ha_xiaomi_home/pull/303)

## v0.1.3
### Added
### Changed
- Remove default bug label. [#276](https://github.com/XiaoMi/ha_xiaomi_home/pull/276)
- Improve multi-language translation actions. [#256](https://github.com/XiaoMi/ha_xiaomi_home/pull/256)
- Use aiohttp instead of waiting for blocking calls. [#227](https://github.com/XiaoMi/ha_xiaomi_home/pull/227)
- Language supports dt. [#237](https://github.com/XiaoMi/ha_xiaomi_home/pull/237)
### Fixed
- Fix local control error. [#271](https://github.com/XiaoMi/ha_xiaomi_home/pull/271)
- Fix README_zh and miot_storage. [#270](https://github.com/XiaoMi/ha_xiaomi_home/pull/270)

## v0.1.2
### Added
- Support Xiaomi Heater devices. https://github.com/XiaoMi/ha_xiaomi_home/issues/124 https://github.com/XiaoMi/ha_xiaomi_home/issues/117
- Language supports pt, pt-BR.
### Changed
- Adjust the minimum version of HASS core to 2024.4.4 and above versions.
### Fixed

## v0.1.1
### Added
### Changed
### Fixed
- Fix humidifier trans rule. https://github.com/XiaoMi/ha_xiaomi_home/issues/59
- Fix get homeinfo error.  https://github.com/XiaoMi/ha_xiaomi_home/issues/22
- Fix air-conditioner switch on. https://github.com/XiaoMi/ha_xiaomi_home/issues/37 https://github.com/XiaoMi/ha_xiaomi_home/issues/16
- Fix invalid cover status. https://github.com/XiaoMi/ha_xiaomi_home/issues/11  https://github.com/XiaoMi/ha_xiaomi_home/issues/85
- Water heater entity add STATE_OFF. https://github.com/XiaoMi/ha_xiaomi_home/issues/105 https://github.com/XiaoMi/ha_xiaomi_home/issues/17

## v0.1.0
### Added
- First version
### Changed
### Fixed
