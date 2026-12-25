#!/usr/bin/env python3
"""Checks the checks: plants one mistake at a time in a copy of a configuration file and expects check.py's steps to find it.

  python3 tests/self_test.py --ebusd /path/to/ebusd

The first two mistakes are real ones: the message of pull request 7 that neither ebusd version loaded, and the accented
message names that ebusd 26.1 refused until pull request 10.
"""

import argparse
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ebusd_process  # noqa: E402
import ha_check  # noqa: E402
from check import language_problems, load_file, simulate  # noqa: E402
from config_file import KNOWN_DIR, REPO, ConfigFile  # noqa: E402
from unit_check import MQTT_CONFIG, RANGE_SINCE  # noqa: E402

SKY300 = os.path.join(REPO, KNOWN_DIR, 'en', '3c.Sky300.csv')
SKY300_DE = os.path.join(REPO, KNOWN_DIR, 'de', '3c.Sky300.csv')
VALVE = os.path.join(REPO, KNOWN_DIR, 'en', '09.ValveT01.csv')


def replace(old: str, new: str):
    def change(text: str) -> str:
        if old not in text:
            raise SystemExit(f'self test out of date: "{old}" is no longer in the file')
        return text.replace(old, new, 1)
    return change


def in_line(start: str, old: str, new: str):
    """Replaces within the line that starts with `start`."""
    def change(text: str) -> str:
        lines = text.split('\n')
        for index, line in enumerate(lines):
            if line.startswith(start) and old in line:
                lines[index] = line.replace(old, new)
                return '\n'.join(lines)
        raise SystemExit(f'self test out of date: no line starts with "{start}" and holds "{old}"')
    return change


def append(line: str):
    return lambda text: text.rstrip('\n') + '\n' + line + '\n'


class Case:
    def __init__(self, title: str, file: str, change, expect: str, since: tuple[int, int] = (0, 0), mqtt_change=None):
        self.title = title
        self.file = file
        self.change = change
        self.expect = expect  # part of the finding the mistake must cause
        self.since = since  # the first ebusd version that can notice it
        self.mqtt_change = mqtt_change  # a change to mqtt-hassio.cfg instead of the file


CASES = [
    Case('pull request 7: 0xffff as a value of UIR', SKY300,
         replace('w,,FanModeAlternativeRelease,FanModeAlternativeRelease,,,40cb,0100ffff',
                 'w,,FanModeAlternativeRelease,FanModeAlternativeRelease,,,40cb,0100,,,UIR,0xffff=Release,,'),
         'argument value out of valid range'),
    Case('before pull request 10: accented message name', SKY300,
         replace('r,,InsideTemperature,', 'r,,Innentemperatür,'), 'invalid argument', since=(26, 1)),
    Case('a message name used twice', SKY300,
         replace('r,,OutsideTemperature,', 'r,,InsideTemperature,'), 'duplicate name'),
    Case('unsigned type for a value that can be negative', SKY300,
         in_line('r,,FixedImbalance,', 'SIR', 'UIR'), 'reads 65436'),
    Case('a duct pressure read as an unsigned number', SKY300,
         in_line('r,,ActualInletPressure,', 'SIR,10,Pa', 'UIR,10,Pa'), 'reads 6541.6'),
    Case('wrong divisor', SKY300,
         in_line('r,,BypassTemperature,', 'SIR,10,', 'SIR,100,'), 'reads 2.4'),
    Case('two sensors with swapped IDs', SKY300,
         lambda text: replace('InsideTemperature,,,4022,XX', 'InsideTemperature,,,4022,08')(
             replace('OutsideTemperature,,,4022,08', 'OutsideTemperature,,,4022,07')(
                 replace('InsideTemperature,,,4022,07', 'InsideTemperature,,,4022,XX')(text))),
         'in the Service Tool'),
    Case('a field missing at the end of an answer', SKY300,
         replace(',,unknown,,HEX:2,,,Not decoded yet', ''), 'the device answers with 6'),
    Case('range wider than the limits of the Service Tool', SKY300,
         in_line('w,,BypassTemperature,', '15-35:0.5', '15-45:0.5'), 'ebusd sends 35.5 to the device', since=RANGE_SINCE),
    Case('range missing', SKY300,
         in_line('w,,FixedImbalance,', ',-100-100:1', ''), 'ebusd sends', since=RANGE_SINCE),
    Case('a value offered that the Service Tool does not allow', SKY300,
         in_line('w,,OperationBypassValve,', '2=Open', '2=Open;3=Boost'), 'outside of the limits'),
    Case('a telegram nobody has sent to a real unit (control type 1)', SKY300,
         in_line('w,,ControlType,', '0=Standard;2=CO2', '0=Standard;1=TimeProgram;2=CO2'), 'COMMANDS in tests/brink_unit.py'),
    Case('the error reset with two data bytes, which a Sky300 takes for slave 1', SKY300,
         in_line('w,,ResetNotifications,', 'U3R,0x000001=Errors;0x000100=Filter;0x000101=ErrorsAndFilter;0x000000=NoResetRequested',
                 'UIR,0x0100=Errors;0x0001=Filter;0x0101=ErrorsAndFilter;0x0000=NoResetRequested'),
         'COMMANDS in tests/brink_unit.py'),
    Case('the status of two errors swapped in the error list', SKY300,
         in_line('r,,ErrorHistory,', 'status3,,BI0:4', 'status3,,BI4:4'), 'ebusd shows'),
    Case('pull request 12: reading the zone valve with a telegram that moves it', VALVE,
         append('r,,ZoneValveStatus,ZoneValveStatus,,,40a1,,,,HEX:7,,,'), 'does not know 40a1'),
    Case('a translation that differs in more than names', SKY300_DE,
         replace('4022,07,,,SIR,10,', '4022,07,,,SIR,100,'), 'differs from the en file'),
    Case('mqtt-hassio.cfg: a device class that does not fit the unit', SKY300,
         None, 'Home Assistant rejects the entity',
         mqtt_change=replace('sensor,temperature,measurement = temp|,°C$|,K$', 'sensor,humidity,measurement = temp|,°C$|,K$')),
    Case('mqtt-hassio.cfg: a state class that does not fit the device class', SKY300,
         None, 'is not valid for device class',
         mqtt_change=replace('sensor,volume,total = m³$', 'sensor,volume,measurement = m³$')),
    Case('mqtt-hassio.cfg: the same name for every field of a message', SKY300,
         None, 'is also used by',
         mqtt_change=replace('"name":"%name %fieldname"', '"name":"%name"')),
]


def problems_of(ebusd: str, version: tuple[int, int], original: str, text: str, mqtt_text: str | None) -> list[str]:
    """What check.py would report for a file with this content."""
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, os.path.basename(original))
        with open(path, 'w', encoding='utf-8') as file:
            file.write(text)
        mqtt_config = MQTT_CONFIG
        if mqtt_text is not None:
            mqtt_config = os.path.join(directory, 'mqtt-hassio.cfg')
            with open(mqtt_config, 'w', encoding='utf-8') as file:
                file.write(mqtt_text)
        config = ConfigFile(path, stands_for=original)
        _, problems, messages = load_file((ebusd, config))
        if problems or messages is None:
            return [text for _, text in problems]
        if config.language != 'en':
            _, _, reference = load_file((ebusd, ConfigFile(config.twin('en'))))
            return [text for _, text in language_problems(config, messages, reference)]
        _, problems, _, _ = simulate((ebusd, version, config, messages, mqtt_text is not None, mqtt_config))
        return [text for _, text in problems]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ebusd', required=True)
    options = parser.parse_args()
    ebusd = os.path.abspath(options.ebusd)
    version = ebusd_process.version(ebusd)
    with open(MQTT_CONFIG, encoding='utf-8') as file:
        mqtt_text = file.read()
    failed = 0

    for original in (SKY300, VALVE, SKY300_DE):
        with open(original, encoding='utf-8') as file:
            problems = problems_of(ebusd, version, original, file.read(), None)
        print(f'{"ok  " if not problems else "FAIL"} unchanged {os.path.relpath(original, REPO)}: {len(problems)} findings')
        for problem in problems[:5]:
            print(f'       {problem}')
        failed += bool(problems)

    for case in CASES:
        if version < case.since:
            print(f'skip {case.title}: ebusd {version[0]}.{version[1]} cannot notice it')
            continue
        if case.mqtt_change and ha_check.rules() is None:
            print(f'skip {case.title}: the homeassistant package is not installed')
            continue
        with open(case.file, encoding='utf-8') as file:
            text = file.read()
        problems = problems_of(ebusd, version, case.file, case.change(text) if case.change else text,
                               case.mqtt_change(mqtt_text) if case.mqtt_change else None)
        hits = [problem for problem in problems if case.expect in problem]
        if hits:
            print(f'ok   {case.title}: {hits[0][:150]}')
        else:
            failed += 1
            print(f'FAIL {case.title}: expected a finding with "{case.expect}", got {len(problems)}')
            for problem in problems[:5]:
                print(f'       {problem[:200]}')
    print(f'\nself test with ebusd {version[0]}.{version[1]}: {"FAILED" if failed else "passed"}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
