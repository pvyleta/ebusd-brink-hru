"""A simulated Brink device for the bus simulator.

What it knows does not come from the CSV files under test:
 - sensors (4022) and parameters (4050 read, 4080 write) come from dump/, the data parsed from the Brink Service Tool,
 - a few more sensors come from VIEW_SENSORS below: the Service Tool reads them in its views but has them not in its table of sensors,
 - everything else comes from the tables below, which hold only telegrams that were seen on a real device.

A telegram the device does not know gets no answer, as on a real bus, and the check of that message fails.
To add a message that is not in the Service Tool, add the telegram you saw on your device to COMMANDS.
"""

import json
import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LATEST = 99999
UINT16_NONE = 0xFFFF  # ebusd shows these two as 'no value'
INT16_NONE = -0x8000


ANYTHING = object()  # for a value the checks cannot predict


class Item:
    """One value in an answer: where it is, and what ebusd should show for it (None: no value, ANYTHING: not checked)."""

    def __init__(self, offset: int, length: int, expected):
        self.offset = offset
        self.length = length
        self.expected = expected


# Sensors whose answer holds more than one value (sensor_fields in src/ebus_message.py): a made-up answer with a different value in every
# part, and what it means: an Item per part, or the line ebusd should show where parts share a byte.
# The multi room controller: valve and CO2 sensor of the kitchen OK, then every other state once, and two bytes without meaning.
SENSOR_ANSWERS: dict[str, tuple[str, list[Item], str | None]] = {
    'EBusAddressing': ('0102373c', [Item(0, 1, 1), Item(1, 1, 2), Item(2, 1, '37'), Item(3, 1, '3c')], None),
    'MRCConfigurationStatus': ('33' '13' '02' '30' '21' '00' '33' 'a5a5', [],
                               'OK;OK;OK;NotFound;Error;NotInConfig;NotInConfig;OK;NotFound;Error;NotInConfig;NotInConfig;OK;OK'),
}


class Sensor:
    def __init__(self, record: dict):
        self.name: str = record['name']
        self.id = int(record['id'], 16)
        self.length = int(record['length'])
        self.multiplier = float(record['multiplier'])
        self.datatype: str | None = record['datatype']
        self.values = parse_values(record['values'])
        self.fixed = SENSOR_ANSWERS.get(self.name)
        self.shown = self.fixed[2] if self.fixed else None  # as in Command

    def raw(self):
        """A value that tells a wrong type apart: negative where the device sends a signed number, large where unsigned.
        It differs from sensor to sensor, so that a mixed up ID shows."""
        if self.opaque():
            return ('V1.08.06' + ' ' * self.length)[:self.length]
        if self.values:
            return max(self.values)
        if self.datatype == 'Int16' and self.length == 2:
            return -100 - self.id
        if self.datatype == 'UInt16' and self.length > 1:
            return 40000 + self.id
        return 100 + self.id % 100  # one byte, or the Service Tool does not say whether it is signed

    def opaque(self) -> bool:
        """Text, or bytes the Service Tool gives no number format for."""
        return self.datatype == 'String' or (self.datatype is None and self.length not in (1, 2, 4))

    def answer(self) -> bytes:
        if self.fixed:
            return bytes.fromhex(self.fixed[0])
        raw = self.raw()
        if isinstance(raw, str):
            return raw.encode('ascii')
        return raw.to_bytes(self.length, 'big', signed=raw < 0)

    def items(self) -> list[Item]:
        if self.fixed:
            return self.fixed[1]
        raw = self.raw()
        if self.datatype is None and isinstance(raw, str):
            return [Item(0, self.length, ANYTHING)]
        return [Item(0, self.length, raw.strip() if isinstance(raw, str) else raw * self.multiplier)]


class Parameter:
    FIELDS = ['current', 'min', 'max', 'step', 'default']
    shown = None  # as in Command

    def __init__(self, record: dict):
        self.name: str = record['name']
        self.id = int(record['id'], 16)
        self.multiplier = float(record['multiplier'])
        self.signed = record['datatype'] == 'Int16'
        self.values = parse_values(record['values'])
        self.raw = {field: int(record['field_' + field]) for field in self.FIELDS}

    def answer(self) -> bytes:
        return b''.join(self.raw[field].to_bytes(2, 'big', signed=self.signed) for field in self.FIELDS)

    def items(self) -> list[Item]:
        return [Item(2 * index, 2, self.shown(self.raw[field])) for index, field in enumerate(self.FIELDS)]

    def shown(self, raw: int):
        if raw == (INT16_NONE if self.signed else UINT16_NONE):
            return None
        return raw * self.multiplier

    def accepts(self, raw: int) -> bool:
        return self.raw['min'] <= raw <= self.raw['max']


def parse_values(values: str | None) -> dict[int, str]:
    result: dict[int, str] = {}
    for pair in (values or '').split(';'):
        if '=' in pair:
            number, name = pair.split('=', 1)
            result[int(number, 0)] = name
    return result


class Command:
    """A telegram outside of the Service Tool data: PBSB, a pattern for the data in hex, the answer, and what the answer means."""

    def __init__(self, pbsb: int, data: str, answer: str = '', items: list[Item] | None = None, seen_on: str = '', shown: str | None = None):
        self.pbsb = pbsb
        self.data = re.compile(data)
        self.answer = bytes.fromhex(answer)
        self.items = items or []
        self.seen_on = seen_on
        self.shown = shown  # what ebusd should show for the whole answer, for a message with fields of single bits


# The error list a Sky300 sent: valid, no filter warning, no slaves, three times error 101, each with status 1.
ERROR_LIST = '030000' + '656565' + '00' * 7 + '1101000000'
ERROR_LIST_SHOWN = 'Yes;No;0;0;101;101;101;0;0;0;0;0;0;0;NotActive;NotActive;NotActive;None;None;None;None;None;None;None'


# Telegrams of the heat recovery units. Sources are in src/ebus_message.py next to each message.
HRU_COMMANDS = [
    Command(0x40ff, '466163746f72795265736574', seen_on='Service Tool: factory reset is the text FactoryReset'),
    Command(0x4091, '000001', '000100', seen_on='Sky300: error list reset, answered with "filter not requested, errors successful"'),
    Command(0x4091, '000000|000100|000101', '000000', seen_on='Service Tool: reset of the filter warning; the answer is made up'),
    Command(0x4090, '00', ERROR_LIST, shown=ERROR_LIST_SHOWN, seen_on='Sky300: three E101 that are over'),
    Command(0x40a1, '00000000|00010001|00020002|00030003', seen_on='Sky300: fan mode'),
    Command(0x40a3, '01(00|01|02|03)[0-9a-f]{4}', seen_on='Excellent 400, issue #5: fan mode demand, last two bytes ignored'),
    Command(0x40a3, '0200[0-9a-f]{4}', seen_on='Excellent 400, PR #7, and Sky300 in control type 3: flow demand in m3/h'),
    Command(0x40cb, '0101000[0-3]', seen_on='Sky300 and Air Control: fixed fan mode'),
    Command(0x40cb, '0100ffff', seen_on='Excellent 400, PR #7: release of the fixed fan mode'),
    Command(0x40a2, '00|02|03', seen_on='Excellent 400, issue #3 (00, 02) and Sky300 (00, 03): control type; 01 was never sent to a unit'),
    Command(0x40ca, '01', '020300553000', [Item(0, 1, 2), Item(1, 1, 3), Item(2, 2, 85), Item(4, 2, '3000')],
            seen_on='Excellent 400, issue #3: CO2 control, step 3, 85 m3/h'),
]

# Zone valve: one data byte selects the zone, the valve answers 00 SS 01 00 ZZ PP MM. Without the data byte it moves to both zones,
# so a telegram without data is not known here on purpose (issue #3).
VALVE_COMMANDS = [
    Command(0x40ff, '466163746f72795265736574', seen_on='Service Tool'),
    Command(0x4091, '000000|000001|000100|000101', '000000', seen_on='Service Tool; the answer is made up'),
    Command(0x4090, '00', ERROR_LIST, shown=ERROR_LIST_SHOWN, seen_on='Service Tool; the answer is the one of a Sky300'),
    Command(0x40a1, '00|01|02', '00040100010200', seen_on='ValveT01, issue #3'),
]

# Sensors of the multi room controller that the Service Tool reads in its views (src/ebus_message.py). The answers are made up:
# their length is the one the Service Tool expects, and every part has a different value. Nobody has read them from a real controller.
VIEW_SENSORS = [
    Command(0x4022, 'a1', '2500', shown='On;Off;On;Off;Off;On;Off', seen_on='Service Tool view: presence switches, a bit per zone'),
    Command(0x4022, 'a2', '4a00', shown='Off;On;Off;On;Off;Off;On', seen_on='Service Tool view: presence by CO2, a bit per zone'),
    Command(0x4022, 'a3', '02' '0078' '00f0', shown='Off;On;120;240', seen_on='Service Tool view: kitchen boost switches and run times'),
    Command(0x4022, 'a4', '01' '0005' '0014' '0006' '0019', shown='On;Off;5;20;6;25', seen_on='Service Tool view: bathroom switches, delays and run times'),
    Command(0x4022, 'a5', '21436507', shown='1;2;3;4;5;6;7', seen_on='Service Tool view: valve positions, four bits per zone'),
    Command(0x4022, 'a6', ''.join(f'{400 + 50 * zone:04x}' for zone in range(7)), [Item(2 * zone, 2, 400 + 50 * zone) for zone in range(7)],
            seen_on='Service Tool view: CO2 level per zone'),
]

# CO2 sensor: the level is the last two of six bytes; the limits are parameters 0x90 and 0x91 (src/co2_sensor.py, issue #3).
CO2_SENSOR_COMMANDS = [
    Command(0x40a1, '', '000000000258', [Item(4, 2, 600)], seen_on='CO2 sensor, issue #2'),
]
CO2_SENSOR_PARAMETERS = [
    {'name': 'CO2LowerLimit', 'id': '0x90', 'multiplier': '1.0', 'datatype': 'UInt16', 'values': None,
     'field_current': '800', 'field_min': '0', 'field_max': '2000', 'field_step': '10', 'field_default': '800'},
    {'name': 'CO2UpperLimit', 'id': '0x91', 'multiplier': '1.0', 'datatype': 'UInt16', 'values': None,
     'field_current': '1000', 'field_min': '0', 'field_max': '2000', 'field_step': '10', 'field_default': '1000'},
]

# Parameters that are read like the others but are not in the parameter tables of the Service Tool (src/ebus_message.py).
# Raw values as a unit sends them: thousands of m3, days, 5 hours, thousands of m3.
HRU_COUNTERS = [
    {'name': 'FilterNotificationFlow', 'id': '0x1c', 'multiplier': '1000', 'field_current': '150'},
    {'name': 'TotalFilterDays', 'id': '0x22', 'multiplier': '1', 'field_current': '42'},
    {'name': 'TotalFilterFlow', 'id': '0x23', 'multiplier': '1000', 'field_current': '97'},
    {'name': 'TotalOperatingHours', 'id': '0x24', 'multiplier': '5', 'field_current': '5800'},
    {'name': 'TotalFlow', 'id': '0x25', 'multiplier': '1000', 'field_current': '4321'},
]
for _counter in HRU_COUNTERS:
    _counter.update({'datatype': 'UInt16', 'values': None, 'field_min': '0', 'field_max': '65000', 'field_step': '1', 'field_default': '0'})

# Where the datatype in dump/ is not what a device sends. Sensor name -> corrected fields of the record.
SENSOR_CORRECTIONS: dict[str, dict] = {
    # Text on the Flair devices; the Vitovent 300-W H32S devices use the Flair's converter, but their records have no datatype.
    'HardwareVersionExtensionModule': {'datatype': 'String'},
    'HardwareVersionUIFModule': {'datatype': 'String'},
}

NOT_HRU = ('ValveT01', 'MultiRoomCtrlT01')


class BrinkUnit:
    def __init__(self, device: str, sensors: list[Sensor], parameters: list[Parameter], commands: list[Command]):
        self.device = device
        self.sensors = {sensor.id: sensor for sensor in sensors}
        self.parameters = {parameter.id: parameter for parameter in parameters}
        self.names: dict[tuple[type, int], set[str]] = {}  # the Service Tool has some IDs under two names
        for item in sensors + parameters:
            self.names.setdefault((type(item), item.id), set()).add(item.name)
        self.commands = commands

    def names_of(self, item) -> set[str]:
        return self.names.get((type(item), item.id), set())

    def find(self, pbsb: int, data: bytes):
        """What answers this telegram: a Sensor, a Parameter, a Command, or None."""
        if pbsb == 0x4022 and len(data) == 1 and data[0] in self.sensors:
            return self.sensors[data[0]]
        if pbsb == 0x4050 and len(data) == 1:
            return self.parameters.get(data[0])
        if pbsb == 0x4080 and len(data) == 3:
            return self.parameters.get(data[0])
        for command in self.commands:
            if command.pbsb == pbsb and command.data.fullmatch(data.hex()):
                return command
        return None

    def answer(self, telegram) -> bytes | None:
        pbsb = telegram.pb << 8 | telegram.sb
        found = self.find(pbsb, telegram.data)
        if found is None:
            return None
        if pbsb == 0x4080:
            raw = int.from_bytes(telegram.data[1:], 'big', signed=found.signed)
            if found.accepts(raw):  # a value out of the limits is acknowledged but not stored
                found.raw['current'] = raw
            return b''
        if isinstance(found, Command):
            return found.answer
        return found.answer()


_dump: dict[str, list[dict]] = {}


def dump(name: str) -> list[dict]:
    if name not in _dump:
        with open(os.path.join(REPO, 'dump', name + '.json'), encoding='utf-8') as file:
            _dump[name] = json.load(file)
    return _dump[name]


def versions_of(device: str) -> list[tuple[int, int]]:
    """The software version ranges the dump has parameters for."""
    return sorted({(int(r['first_version']), int(r['last_version'])) for r in dump('params') if r['device_name'] == device})


def unit_for(device: str, first_version: int | None = None, last_version: int | None = None) -> BrinkUnit:
    """The device as the Service Tool describes it for a range of software versions; without a range, the latest software."""
    co2_sensor = re.fullmatch(r'CO2Sensor[1-4]', device)
    if co2_sensor:
        return BrinkUnit(device, [], [Parameter(record) for record in CO2_SENSOR_PARAMETERS], CO2_SENSOR_COMMANDS)
    if first_version is None or last_version is None:
        first_version = last_version = LATEST

    def matching(records: list[dict]) -> list[dict]:
        return [r for r in records if r['device_name'] == device
                and int(r['first_version']) <= first_version and last_version <= int(r['last_version'])]

    sensors = []
    for record in matching(dump('sensors')):
        record = dict(record, **SENSOR_CORRECTIONS.get(record['name'], {}))
        sensors.append(Sensor(record))
    parameters = [Parameter(record) for record in matching(dump('params'))]
    if not sensors and not parameters:
        raise LookupError(f'dump/ has nothing for {device} {first_version}-{last_version}')
    if device not in NOT_HRU:
        own = {parameter.id for parameter in parameters}  # DecentralAir70 has a parameter of its own under the ID of a counter
        parameters += [counter for counter in map(Parameter, HRU_COUNTERS) if counter.id not in own]
    if device == 'MultiRoomCtrlT01':
        return BrinkUnit(device, sensors, parameters, HRU_COMMANDS + VIEW_SENSORS)
    return BrinkUnit(device, sensors, parameters, VALVE_COMMANDS if device == 'ValveT01' else HRU_COMMANDS)
