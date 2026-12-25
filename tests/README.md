# Checks

Every pull request is checked with ebusd 23.3 and ebusd 26.1 (`.github/workflows/check.yml`). The same checks run on your machine:

```sh
sudo apt-get install mosquitto mosquitto-clients libmosquitto-dev libssl-dev cmake g++
tests/build_ebusd.sh 26.1 ~/ebusd-26.1          # once; the binary is ~/ebusd-26.1/ebusd
pip install -r tests/requirements.txt          # optional, needs Python 3.14: Home Assistant's own rules
python3 tests/check.py --ebusd ~/ebusd-26.1/ebusd
```

Give file names after the options to check only those. `--no-mqtt` leaves out the Home Assistant part and takes a third of the time; `--no-unit` only reads the files, which takes seconds.

## What is checked

| Step | Files | What |
|---|---|---|
| 1. Load | all | ebusd reads the file with `--checkconfig` and the way a running ebusd reads it. No error, and as many messages as the file defines. The two ways differ: a running ebusd stops at a message name or telegram that is defined twice, `--checkconfig` does not. |
| 2. Languages | all but `en` | The file holds the same telegrams with the same fields as its English twin. Only names and comments may differ. |
| 3. Simulated device | `en` | ebusd runs on a simulated bus with a simulated Brink device. Every message is read, and the value ebusd shows is compared with the value the device holds. Every writable message is written: the limits and a value between them must arrive at the device as the right number; a value outside of the limits must be refused by ebusd (25.1 and newer). |
| 4. Home Assistant | `en` | ebusd announces the messages over MQTT with `ebusd-mqtt/mqtt-hassio.cfg`. Each entity must pass Home Assistant's own schema and its rules for device classes, have a unique name, and show a value that fits it. Each writable entity is set over MQTT, and the telegram must arrive at the device. |

The simulated device (`brink_unit.py`) does not learn anything from the CSV files:

- sensors (`4022`) and parameters (`4050`, `4080`) with their type, multiplier and limits come from `dump/`, the data parsed from the Brink Service Tool, for the software version of the file;
- sensors that the Service Tool reads in its views but has not in its table of sensors are listed in `VIEW_SENSORS` in `brink_unit.py`, with a made-up answer of the length the tool expects;
- all other telegrams are listed in `COMMANDS` in `brink_unit.py`. Only telegrams that somebody saw on a real device belong there.

The device does not answer a telegram it does not know, so a new message outside of the Service Tool data fails until its telegram is added to `COMMANDS`, with a note where it was seen. That is on purpose: a message nobody tried on a device is how the zone valve got a "read" that moved it.

## When a check fails

The log lists each finding as `FILE:LINE: text`, and the summary of the run groups them.

- A mistake in the file: fix the file.
- A new telegram seen on a real device: add it to `COMMANDS`.
- Something that cannot be fixed in the same pull request: add a line to `known_issues.txt`. Known findings are reported but do not fail the run.

`self_test.py` checks the checks. It plants one mistake at a time in a copy of a file, for example the message of pull request 7 and an accented name from before pull request 10, and expects a finding for each. Add a case there when a check is added.

## Files

| File | |
|---|---|
| `check.py` | runs the four steps and reports |
| `self_test.py` | plants mistakes and expects them to be found |
| `ebus_sim.py` | the simulated bus: echo, SYN, ACK, CRC, escaping |
| `brink_unit.py` | the simulated Brink device |
| `unit_check.py` | step 3 and the MQTT side of step 4 |
| `ha_check.py` | step 4 with Home Assistant's code |
| `ebusd_process.py` | starting ebusd |
| `config_file.py` | what the name and place of a file say about it |
| `known_issues.txt` | findings that do not fail the run |
| `build_ebusd.sh` | builds a released ebusd from source |
| `requirements.txt` | the Home Assistant version whose rules are used |
