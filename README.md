# ebusd-brink-hru
Collection of Brink HRU configuration files for ebusd

Questions: ask in [Discussions](https://github.com/pvyleta/ebusd-brink-hru/discussions).

What changed, and what to check before you update: [Releases](https://github.com/pvyleta/ebusd-brink-hru/releases). v2 and v3 have breaking changes.

ebusd's own [configuration](https://github.com/john30/ebusd-configuration) also has Brink files, one generic file per slave address. The files here are made for each model and software version. [john30/ebusd-configuration#785](https://github.com/john30/ebusd-configuration/pull/785) proposes to add part of what was found here to the generic ones.

The configuration files were created by parsing the [Brink Service Tool](https://www.brinkclimatesystems.nl/tools/software-brink-service-tool-en) decompiled through [JetBrains dotPeek](https://www.jetbrains.com/decompiler/). The decompiled source code is not distributed in this repo for it likely being a violation of the license agreement, though decompiling SW with the intention of interfacing to it can be considered legal. This is also a reason why parsing the code through independent python script was used, rather than re-using portions of the decompiled source code in a new C# binary.

For a few parameters, other sources than the decompiled Brink Service Tool were used, such as datasheets, random internet forums etc. This is always noted in the source code, or even in the produced files.

# Supported devices

Currently, the ebusd-configuration for these heat recovery units is present:

 - Brink CWLF250
 - Brink CWLF350
 - Brink CWLTower300
 - Brink CO2 sensors (eBUS, demand ventilation)
 - Brink ConstantRPM400
 - Brink DecentralAir70
 - Brink Elan10
 - Brink Elan4
 - Brink Renovent Excellent180
 - Brink Renovent Excellent300
 - Brink Renovent Excellent400
 - Brink Renovent Excellent450
 - Brink Flair200
 - Brink Flair225
 - Brink Flair300
 - Brink Flair325
 - Brink Flair400
 - Brink Flair450
 - Brink Flair600
 - Brink MultiRoomCtrlT01
 - Brink Nather300
 - Brink RenoventElan300
 - Brink Renovent Sky150
 - Brink Renovent Sky200
 - Brink Renovent Sky300
 - Brink ValveT01
 - Viessmann Vitovent200W
 - Viessmann Vitovent300C
 - Viessmann Vitovent300W300
 - Viessmann Vitovent300W400
 - Viessmann Vitovent300WH32SA225
 - Viessmann Vitovent300WH32SA600
 - Viessmann Vitovent300WH32SC400
 - Viessmann Vitovent300WH32SC325

 Note, that Brink devices are re-branded as Viessmann, Wolf, VisionAIR, Ubbink and maybe others, so these configuration files are (mostly) applicable for those as well.

# How to use a file

 1. Take the file for your unit from `ebusd-configuration-known-slave-address`, or prepare one from `ebusd-configuration-unknown-slave-address` as described below.
 2. Put it in a folder `encon` inside your ebusd configuration directory, e.g. `/path/to/config/encon/3c.Sky300.csv`. The file name has to start with the slave address of the device.
 3. Start ebusd with `--scanconfig --configpath=/path/to/config`.
 4. For Home Assistant, also use [mqtt-hassio.cfg](ebusd-mqtt/mqtt-hassio.cfg) with `--mqttint=/path/to/mqtt-hassio.cfg --mqttjson`.

# repo structure

## ebusd-configuration-known-slave-address
If you find your device in this folder, you may consider yourself lucky - these files can be used verbatim in ebusd. The files contain parameters for the latest SW version, for the 'Plus' variant of the HRU unit, so not all parameters might be applicable for your device. If you want a .csv file that matches your device perfectly, you need to look into `ebusd-configuration-unknown-slave-address`

All files are provided with language mutations for English, German, French, Italian, Spanish, Dutch and Polish in the respective subdirectories.

Besides the HRUs, there is one file per Brink eBUS CO2 sensor (`0a`, `0b`, `0d`, `0e` for sensors 1-4). Copy only those you have. These are the CO2 values when the sensors are wired for demand ventilation; the `CO2Sensor[1-4]Level` values of the HRU stay empty in that setup. The zone valve is `09.ValveT01.csv`; both users who reported its address found it at `09`. If yours is elsewhere, use the file from the folder below.

## ebusd-configuration-unknown-slave-address
This folder contains all known Brink devices in all known SW versions and basic/plus variants of HW. 

All files are provided with language mutations for English, German, French, Italian, Spanish, Dutch and Polish in the respective subdirectories.

The naming format is [device].[first_sw_version].[last_sw_version].[plus].csv (Files for basic devices, or for devices that do not have a 'plus' variant, have no 'plus' suffix)

The use is simple: 

 1. Find out your device type and SW version (e.g. from the wall controller) and pick the appropriate file.
 2. Figure out the slave address of your device (can be easily found from ebusd logs - Brink devices respond as manufacturer ENCON to the 0704 id scan message, which might help you to find it)
 3. Rename the file to that address (in hexa, e.g. `3c.csv`)
 4. In the file, replace `[fill_your_slave_address_here]` with slave address of your device (e.g. `3c`)
 5. Now you can [use the file](#how-to-use-a-file) in ebusd

## Message names
A message is named by the translation of its name in the Brink Service Tool, and its comment holds the name the Service Tool uses internally. ebusd reads a file only up to a second message with the same name or the same telegram, so the files differ from the Service Tool data where it has such a pair:

 - Sensors of one device that the Service Tool shows under the same name are named by their internal name in every language. These are the temperature and humidity of the two fan sensors and the versions of the modules of Flair and Vitovent 300-W H32S (e.g. `InletFanSensorTemperature`, `SoftwareVersionUIFModule`).
 - A common counter (`4050` `22`-`25`) is left out where the device has a sensor with the same name, e.g. the operating time of Flair (`4022 83`).
 - `WTWActiveFunction` and `HardwareVersionUIFModule` of Flair and Vitovent 300-W H32S are read with `4022 26` and `4022 f3`, which is what the Service Tool sends for them. Its table of sensors gives them the ID of another sensor.

## Messages that follow what the Service Tool does
The table of sensors in the Service Tool has mistakes, so these messages follow what the tool does with the answer when it shows the value. None of them was compared with a real device. If you have one, please tell us in [Discussions](https://github.com/pvyleta/ebusd-brink-hru/discussions) what it sends.

| Message | Devices | In the files |
|---|---|---|
| duct pressures (`4022 14`, `15`) | all units | signed number; as an unsigned one, -0.1 Pa showed as 6553.5 |
| `WTWActiveFunction`, `HardwareVersionUIFModule` | Flair, Vitovent 300-W H32S | `4022 26` and `4022 f3` |
| `FilterDaysLeft` | Elan 4, Elan 10 | the device sends hours, shown as days |
| `EBusAddressing` (`4022 50`) | zone valve, multi room controller, Flair, Vitovent 300-W H32S | four values: address pool group, slave number, master address, slave address |
| `MRCStatus` | multi room controller | one byte, as the states of the zone valve |
| `MRCConfigurationStatus` | multi room controller | state of the valve and of the CO2 sensor of each zone |
| `PresenceSwitches`, `CO2Switches`, `KitchenBoostSwitches`, `BathroomSwitches`, `ValvePositions` (`4022 a1`-`a5`) | multi room controller from SW 1.01.02 | not in the table of sensors at all |
| `CO2SensorValues` (`4022 a6`) | multi room controller from SW 1.01.03 | the same |

## Known from the Service Tool, but not in the files
The Service Tool sends more than the files hold. The telegrams below change how a device runs or move its parts, and nobody has reported sending them with ebusd, so they stay out of the files until somebody tries them on a device they can watch. Bytes are hex after the length byte, `hi lo` is a 16-bit number.

| Telegram | Device | What the Service Tool does with it |
|---|---|---|
| `40A3 00 ff 00 00` | HRU | "heartbeat". Defined in the tool, never sent by it |
| `40A1 ff` | zone valve | "heartbeat": the valve answers with the 7 bytes it returns for `ZoneValve`, and the tool reads from them whether it is turning. A read without data moves the valve ([#3](https://github.com/pvyleta/ebusd-brink-hru/issues/3)); `ff` should not, but nobody has tried |
| `40C2 05 hi lo` | zone valve | turn to an angle of 0-90 degrees. The tool sends it to `0a` and `0b`, where it expects the two valves of a multi room system |
| `40C2 01 00`, `40C2 01 01` | multi room controller | mode 0 when the tool starts to calibrate, mode 1 when it is done |
| `40C2 00 xx` | multi room controller | reset |
| `4080 64 00 01`, `4080 64 00 00` | Renovent Excellent, Sky and the units built like them | service test mode on and off. In it: `65`, `66` PWM of the supply and exhaust fan (0-4000), `6a`, `6b` preheater mode and power, `6c` bypass (1 open, 0 close), `68`, `69` display. `4022 19` reads the buttons (bits: menu, down, up, reset) |
| `40C4 ...` | Flair, Elan, DecentralAir70 | test mode and tests of fans, bypass and preheater |
| `40C2 00` | Elan, DecentralAir70, Air Control | soft reset |
| `40CC 02 01`, `40CC 02 02` | Flair | filter reset and appliance reset. Defined in the tool, never sent by it |

The Service Tool also has a table for Brink Air Control (state of its time program in `4022 a0`-`b0`, settings `4050 a0`-`a2`) and one for the Allure air heater (`4023`-`4027`). There is no file for them: the one Air Control we tried did not answer on its slave address.

## Error list and reset
`ErrorHistory` shows up to ten error codes (`error1`-`error10`) and the state of each (`status1`-`status10`: `NotActive`, `Active`, `ActiveBlocking`). `ResetNotifications` clears the error list (`Errors`), the filter warning (`Filter`) or both (`ErrorsAndFilter`). `Errors` was tested on a Sky300, `ErrorsAndFilter` was not tried on a device.

## Messages tried on real units
The Service Tool sends control type Demand and `FlowDemand`. The other fan and control messages below are not in its data; they were decoded from what Brink Air Control sends. Not every unit reacts to them. A unit acknowledges them even when it does nothing.

| Message | Telegram | Works on | No effect on |
|---|---|---|---|
| `FanModeAlternative` | `40CB 0101` + mode | Sky300, one Excellent 400 | another Excellent 400 ([#5](https://github.com/pvyleta/ebusd-brink-hru/issues/5)) |
| `FanModeAlternativeRelease` | `40CB 0100FFFF` | Excellent 400 | Sky300 (nothing visible when sent in High) |
| `FanModeDemand` | `40A3 01` + mode | Excellent 400 | Sky300 |
| `FlowDemand` | `40A3 0200` + m³/h | Excellent 400, Sky300 in control type Demand | Sky300 in control type Standard |
| `ControlType` | `40A2` + type | Excellent 400 (Standard, CO2), Sky300 (Standard, Demand) | not tried elsewhere |
| `ControlStatus` (read) | `40CA 01` | Excellent 300, Excellent 400, Sky300 | |

Control type Demand (`40A2 03`) is what the Service Tool sets before it sends flow demands while it calibrates a multi room system; it repeats the demand every 50 seconds and never sets the control type back. On the Sky300 the unit kept its flow until the first `FlowDemand`, then ran the exhaust at the demand and the supply with the imbalance setting on top, and `FanMode` read Auto. Back in Standard the unit ran in Reduced, not in the fan mode it had before.

| In control type Demand | What the Sky300 did |
|---|---|
| a demand is not repeated | dropped after a little more than 3 minutes (held after 191 s, gone after 201 s). The unit then ran in Reduced, whatever fan mode was written last, and stayed in control type Demand |
| `FanModeAlternative` while a demand is held | replaced the demand within 10 s; the next demand replaced the fan mode again |
| demand of 50, 40 or 0 m³/h | all taken as 50, the fans do not stop. With an imbalance of -10 the unit then set 50 in and 60 out |
| demand of 150 to 300 m³/h | taken as sent |
| demand of 350 m³/h | taken as 300 |

The answer to a demand carries the value the unit took. The demands above 120 m³/h were held for 12 seconds each, so the flow the unit really reaches at 300 was not measured. Not tried: frost protection in this control type.

Sky300 means a Sky300 Basic with SW S1.08.18. If you try one of these on another unit, please tell us the result in [Discussions](https://github.com/pvyleta/ebusd-brink-hru/discussions).

## What Brink Air Control sends
Recorded on a Sky300 Basic (SW S1.08.18) with a Brink Air Control connected next to ebusd. The Air Control is master `1F`.

| When | Telegram | |
|---|---|---|
| all the time | `0704` to about 80 addresses in turn, four tries each | looks for devices at `00`, `08`-`0E`, `12`, `18`-`1E`, `20`-`2F`, `32`, `34`, `38`-`3E`, `40`-`5E`, `78`, `7C`-`87` |
| after it found the unit | reads `4050` `01` `02` `03` `21` and `4022 00`, writes `4080 01` | flow of the four modes and SW version; it wrote the flow of mode 1 back with the value it had read |
| every 5 s | `4022 01` | reads `FanMode` |
| every 31 s | `40CB 0101` + mode, then `40CA 01` | `FanModeAlternative` with the mode of its timer programme, then `ControlStatus` |
| once at start | `40A3 01` + mode + `0000` | `FanModeDemand`; the unit answers 11 bytes, `15 20 00 00 00 MM 00 00 04 00 00`, where `MM` followed the fan mode (3 in High, 1 in Reduced) |
| every 5 min | `4090 00` | reads the error list |
| Info screen | `4022` `00` `07` `08` `0E` `16` `14` `15` `0B` `0C` `20` `29` `2B` `2D` `2F` | SW version, temperatures, bypass, frost, pressures, flows, RH, CO2 sensors 1-4 |
| Installer, Device settings | `4050` `01`-`04` `07`-`1B` `21` `30`-`3C` `3F`-`44` and `05` `1E` `4A`-`4F` `61` `62` `74` | reads only. The Sky300 answers `05` (1, limits 0-1) and `1E` (0), which the Service Tool does not list for it, and `FF` bytes for `4A`-`4F`, `61`, `62` and `74` |

It did not send `40A1` or `FanModeAlternativeRelease` there. Because it repeats its fan mode every 31 s, a mode written by ebusd in between lasts half a minute at most while the Air Control is connected.

The unit itself (master `37`) sends `40A0` + supply and extract flow setting (two bytes each, m³/h) every 5 s to the addresses `56`-`5E` in turn, for linked units. Nothing answers when there are none.

## Recording the bus with ebusd
ebusd can record every telegram on the bus, also the ones between other devices and the ones it has no definition for. `ebusctl raw` switches it on and off while ebusd runs; nothing is sent to the bus. The log then holds lines like `[bus notice] <1f3c40cb040101000125000200012d00`. [tools/decode_raw.py](tools/decode_raw.py) turns such a log into one line per telegram with sender, target, command, data and answer, checks the CRCs and adds the message names of the CSV files you give it:

```sh
python3 tools/decode_raw.py ebusd.log --csv 3c.Sky300.csv --not-from 31 --summary   # each telegram of the other masters once, with counts
python3 tools/decode_raw.py ebusd.log --from 1f --max-repeat 12                     # timeline of one master without its periodic telegrams
```

If you record a Brink controller, note the time of each thing you press, and share what you find in [Discussions](https://github.com/pvyleta/ebusd-brink-hru/discussions).

## Limits of written values
Writable numbers carry their limits from the Brink Service Tool in the `range` column, in the unit of the value (e.g. `15-35:0.5` for the bypass temperature). ebusd 25.1 and newer refuse a write outside of these limits and pass min, max and step on to Home Assistant; older versions ignore the column. The limits belong to the SW version the file is made for, so with a file from `ebusd-configuration-known-slave-address` (latest SW, 'Plus' variant) they may differ from your unit. The `min` and `max` fields of the read message show what your unit reports itself.

## ebusd-mqtt
Contains useful adaptation of the `mqtt-hassio.cfg` file from the ebus repo, that is suitable for controlling Brink HRUs. The original is aimed mostly at water heaters and not ventilation units, so it was extended.

It is the file shipped with ebusd 26.1 with these changes: more message names pass the filter, writable messages are included, and air flow (m³/h), volume (m³), pressure (Pa), CO2 (ppm) and counters of hours and days get a matching Home Assistant device class. The entity name is built with `%fieldname` instead of `%fieldnamemult`, which ebusd 23.3 does not know; for these files both give the same names.

`ErrorHistory` is not announced to Home Assistant, because it would add 24 entities, most of them `unknown` while the list is short. Add `|error` to `filter-name` if you want them.

## ebusd-scan
This is not finished, and nobody has worked on it since March 2024. The hope was that we would be able to automate the selection of right file in ebusd through properly scanning various fields in this file, however, after several tries, this looks like a far more difficult thing to achieve than originally thought. 
 
<!---
## ebusd-configuration-deprecated
** The files in this folder should not be needed to be used. They are kept mostly for reference **

Contains the config files for individual Brink devices. There are two types of files - sensors and params. Sensors are read only, while params are almost in all instances writable. For params, each message contains five fields: [current, min, max, step_size, default]. This is reflected in the generated .csv files.

The naming format is [device].[first_sw_version].[last_sw_version].[sensors|params.basic|params.plus].csv, where the range first-last SW versions is the range of versions this file is applicable for, sensors is for sensors, params.plus are params for plus version of device and params.basic is for basic version of the device. Note, that not all devices have basic/plus version, but for simplicity we write out bot for every device - sometimes those files are just identical.

Since Brink uses non-standard identification response (0704h message), it is not that straightforward to fabricate the .csv files so that they can be directly consumed by ebusd. Therefore, we just create 'blocks' of CSV data for the given device, which you then need to adjust to match the ebus slave address of your device. Unfortunately, the default slave address of a device is a parameter not foudn in Brink Service Tool. Please, report those numbers, and we can gradually build the files for those devices, that would be directly consumable by ebusd.
-->

## src
Contains the python scripts used to parse the decompiled Brink Service Tool. They are not exactly pretty, but they do the job and they contain reasonable number of sanity checks. The scripts are expected to be run from the root repo directory, i.e. `python .\src\main.py`

## tests
Checks that run on every pull request with ebusd 23.3 and 26.1: every file is loaded, the English files are run against a simulated Brink device, and what ebusd announces to Home Assistant is checked with Home Assistant's own rules. See [tests/README.md](tests/README.md) for how to run them yourself and what to do when one fails.

## BCSServiceTool
This folder is expected to be filled in with the decompiled binary.

The version of tool used and tested with the parsing scripts is 'S1_04_11_0002'

## dump
Contains dump of the parsed data in fairly re-usable JSON and CSV formats. If you plan to integrate Brink HRUs in other software than ebusd, this is the place to go.

# Future work
- structure config files better with using !include instructions and conditions
- find out slave IDs for more Brink HRUs
