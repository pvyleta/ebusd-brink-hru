from collections import Counter

from parse_xaml import get_message_name

MSG_TYPE_WRITE = 'w'
MSG_TYPE_READ = 'r'


# ebusd stops reading a file at a second message of the same type with a name it already has (it compares names without regard to case),
# and the Service Tool shows some sensors of one device under the same name, e.g. Temperature of the inlet and of the exhaust fan sensor.
# Such sensors are named by their Service Tool name instead, in every language. A sensor that the Service Tool itself calls by the
# shared English name (SoftwareVersion next to SoftwareVersionBaseModule) keeps its translated name.
def unique_message_names(translated: list[str], english: list[str], service_tool: list[str]) -> list[str]:
    count = Counter(name.lower() for name in translated)
    return [service_tool[index] if count[name.lower()] > 1 and service_tool[index] != english[index] else name
            for index, name in enumerate(translated)]


# Fails when ebusd would not read all of a file: two messages of the same type with the same name or with the same telegram.
def assert_unique_messages(file_str: str, file_name: str):
    names: set[tuple[str, str]] = set()
    telegrams: set[tuple[str, str]] = set()
    for line in file_str.split('\n'):
        columns = line.split(',')
        if columns[0] not in [MSG_TYPE_READ, MSG_TYPE_WRITE]:
            continue
        name = (columns[0], columns[2].lower())
        telegram = (columns[0], columns[6] + columns[7])
        assert name not in names, f'{file_name}: second {columns[0]} message named {columns[2]}'
        assert telegram not in telegrams, f'{file_name}: second {columns[0]} message with telegram {columns[6]} {columns[7]}'
        names.add(name)
        telegrams.add(telegram)


def multiplier_to_divider(multiplier: float) -> str:
    if multiplier < 1.0:
        return str(int(1 / multiplier))
    elif multiplier > 1.0:
        return str(-int(multiplier))
    else:
        return ""
    
def format_number(value: float) -> str:
    return f'{value:.4f}'.rstrip('0').rstrip('.')


# Limits of a written value for the 'range' column (from-to:step), which ebusd 25.1 and newer use to refuse a value out of the limits
# and to give min/max/step to Home Assistant. ebusd takes it in the unit of the value, so the raw Service Tool limits are multiplied here.
# The step is left out when max or default cannot be reached with it from min (such steps were seen, e.g. min 0, max 3, step 2, default 1).
def range_from_limits(min: int, max: int, step: int, default: int, multiplier: float) -> str:
    divider = multiplier_to_divider(multiplier)
    scale = 1.0 if divider == '' else (1 / int(divider) if int(divider) > 0 else -int(divider))
    result = f'{format_number(min * scale)}-{format_number(max * scale)}'
    if step > 0 and (max - min) % step == 0 and (default - min) % step == 0:
        result += f':{format_number(step * scale)}'
    return result


# Columns of one field: name,part,type,divisor/values,unit,comment,range
# The range of the last field is left out when empty, so that lines without any range stay as short as they were.
def csv_fields(fields: list[list[str]]) -> str:
    result = ''
    for index, columns in enumerate(fields):
        assert len(columns) == 7
        if index == len(fields) - 1 and columns[6] == '':
            columns = columns[:6]
        result += ',' + ','.join(columns)
    return result


def pad_hex_string_from_number(number: int):
    hex_string = f'{number:x}'
    # Add a leading zero if the length is odd
    if len(hex_string) % 2 != 0:
        hex_string = '0' + hex_string
    return hex_string

class Field:
    def __init__(self, name: str, datatype: str, length: int, multiplier: float, values: str, unit: str, comment: str = '', range: str = ''):
        self.name: str = name
        self.datatype: str = datatype
        self.length: int = length
        self.multiplier: float = multiplier
        self.values: str = values
        self.unit: str = unit
        self.comment: str = comment
        self.range: str = range

    def __str__(self):
        return str([vars(self)[key] for key in sorted(vars(self).keys())])

    def __eq__(self, other):
        return str(self) == str(other)
    
    def __lt__(self, other):
        return self.device_name + self.name + str(self.first_version) + str(self.last_version) < other.device_name + other.name + str(other.first_version) + str(other.last_version) 

    def __hash__(self):
        return hash(str(self))

    def __repr__(self):
        return str(self)

class EbusMessage:
    # id: the bytes after PBSB as a number, or as hex text where they start with 00 (a number cannot say that)
    def __init__(self, name: str, parameter_name: str, pbsb: int, id: int|str|None, type: str, fields: list[Field], suffix: str = ''):
        self.name: str = name
        self.pbsb: int = pbsb
        self.id: int|str|None = id
        self.type: str = type
        self.fields: list[Field] = fields
        self.parameter_name = parameter_name # This one is necessary for correct translation
        self.suffix = suffix

    def __str__(self):
        return str([vars(self)[key] for key in sorted(vars(self).keys())])

    def __eq__(self, other):
        return str(self) == str(other)
    
    def __lt__(self, other):
        return self.device_name + self.name + str(self.first_version) + str(self.last_version) < other.device_name + other.name + str(other.first_version) + str(other.last_version) 

    def __hash__(self):
        return hash(str(self))

    def __repr__(self):
        return str(self)
    
    def message_name(self, language: str) -> str:
        return get_message_name(self.parameter_name, language) + self.suffix

    def dump(self, language: str, circuit: str = '', slave_address: str = '') -> str:
        # type (r[1-9];w;u),circuit,name,[comment],[QQ],ZZ,PBSB,[ID],field1,part (m/s),datatypes/templates,divider/values,unit,comment,range
        id_str = self.id if isinstance(self.id, str) else pad_hex_string_from_number(self.id) if self.id else ''
        result = f'{self.type},{circuit},{self.message_name(language)},{self.name},,{slave_address},{self.pbsb:04x},{id_str}'
        fields: list[list[str]] = []
        for field in self.fields:
            values_str = multiplier_to_divider(field.multiplier) if field.values == '' else field.values 
            fields.append([field.name, '', field.datatype, values_str, field.unit, field.comment, field.range])
        return result + csv_fields(fields) + '\n'


class BrinkConfigEbusMessage(EbusMessage):
    def __init__(self, name: str, parameter_name: str, id: int, type: str, is_signed: bool, multiplier: float, values: str, unit: str, suffix: str = ''):
        field_names = ['', 'min', 'max', 'step', 'default']
        self.name = name
        self.id = id
        self.type = type
        self.parameter_name = parameter_name # This one is necessary for correct translation
        self.suffix = suffix
        
        if is_signed:
            datatype = 'SIR'
        else:
            datatype = 'UIR'

        self.fields = []
        if type == MSG_TYPE_WRITE:
            self.pbsb = 0x4080
            self.fields.append(Field('', datatype, 2, multiplier, values, unit))
        elif type == MSG_TYPE_READ:
            self.pbsb = 0x4050
            if values == '':
                for field_name in field_names:
                    self.fields.append(Field(field_name, datatype, 2, multiplier, values, unit))
            else:
                self.fields.append(Field('', datatype, 2, multiplier, values, unit))
                self.fields.append(Field('', 'IGN:6', 6, 1.0, '', ''))
                self.fields.append(Field('default', datatype, 2, multiplier, values, unit))
        else:
            raise RuntimeError()


ERROR_STATUS = '0=None;1=NotActive;2=Active;3=ActiveBlocking'

brink_wtw_commands_list: list[EbusMessage] = [
    # Factory reset is a write to address 40FF with no ID and a string "FactoryReset" in ascii -> "40FF0C466163746F72795265736574"
    # EbusMessage('FactoryReset', 0x40ff, None, 'w', [Field('', 'STR:12', 12, 1.0, '0x466163746F72795265736574=FactoryReset', '')]),
    EbusMessage('FactoryReset', 'diagnosticsViewbtnFactoryReset', 0x40ff, 0x466163746F72795265736574, 'w', []),

    # Reset of the filter warning and of the error list, as the Service Tool sends it. Three data bytes: the device (00 = this device,
    # 01-09 = slave device of a cascade, ff = this device and its slaves), the filter warning (01 = reset) and the error list (01 = reset).
    # The device answers with three bytes: the result for the filter warning, the result for the error list, and a byte the Service Tool ignores.
    # Results: 0 = not requested, 1 = successful, 2 = sent to the slave, 3 = no errors found / filter warning was not set, 4 = failed,
    # 5 = unsolved errors found. ebusd does not show the answer of a written message with one field, so read the error list afterwards.
    # Verified on Sky300 Basic (S1.08.18, 2026-12-25): 00 00 01 was answered with 00 01 00 and emptied the error list; the filter warning stayed.
    # Until then this message had two data bytes. Errors was 01 00, which the Sky300 took for "slave 1, nothing to reset" and answered with 02 02 01.
    EbusMessage('ResetNotifications', 'ResetNotificationDialogTitle', 0x4091, None, 'w', [Field('', 'U3R', 3, 1.0, '0x000001=Errors;0x000100=Filter;0x000101=ErrorsAndFilter;0x000000=NoResetRequested', '', 'Resets the error list or the filter warning of this device. NoResetRequested does nothing and can be the idle state of a select in Home Assistant. ErrorsAndFilter was not tried on a device.')]),

    # The error list, as the Service Tool reads it. The data byte is the device: 00 = this device, 01-09 = slave device of a cascade.
    # Byte 0 of the answer: bit 0 = the list is valid, bit 2 = filter warning (bit 1 is set on a Sky300, meaning unknown). Byte 1: number of slaves.
    # Byte 2: the device the list is of. Bytes 3-12: the last ten error codes, 0 = none. Bytes 13-17: one status of four bits per code, the low
    # four bits first: 2 = active, 3 = active and blocking. The Service Tool shows any other status as not active.
    # Sky300 Basic (S1.08.18, 2026-12-25): 03 00 00 65 65 65 00.. 11 01 00 00 00 with three E101 that the unit no longer acted on, and
    # 03 00 00 00.. after the reset. So 1 is an error that is over, and 0 an empty place.
    EbusMessage('RequestErrorList', 'errorHistoryViewTableTitle', 0x4090, '00', 'r',
                [Field('valid', 'BI0', 0, 1.0, '0=No;1=Yes', ''), Field('filterwarning', 'BI2', 0, 1.0, '0=No;1=Yes', ''),
                 Field('slaves', 'UCH', 1, 1.0, '', ''), Field('device', 'UCH', 1, 1.0, '', '', '0 = this device; 1-9 = slave device')]
                + [Field(f'error{number}', 'UCH', 1, 1.0, '', '') for number in range(1, 11)]
                + [Field(f'status{number}', 'BI0:4' if number % 2 else 'BI4:4', 0, 1.0, ERROR_STATUS, '') for number in range(1, 11)]),

    # This one is only temporary and resets after one or two minutes 
    EbusMessage('FanMode', 'parameterDescriptionFanMode', 0x40a1, None, 'w', [Field('', 'ULR', 4, 1.0, '0x0=Holiday;0x00010001=Reduced;0x00020002=Normal;0x00030003=High', '', 'Temporary settings which resets after few minutes')]),

    # Sub-ID 0x01 of WTWControlDemandStatus (40A3); Air Control sends it on manual changes. The two trailing bytes vary in its frames, but the unit ignores them.
    # Verified on Renovent Excellent 400 without Air Control, where neither FanMode nor FanModeAlternative had any effect: https://github.com/pvyleta/ebusd-brink-hru/issues/5
    # Did not work on Sky300 (again on 2026-12-24: Sky300 Basic, S1.08.18, control type Standard - acknowledged, mode unchanged).
    # Air Control in CO2 mode overrides it with its own periodic 40A3 02 demand.
    # The Sky300 answers 11 bytes: 15 20 00 00 00 MM 00 00 04 00 00. MM followed the fan mode (03 in High, 01 right after Air Control set Reduced), the rest is not understood.
    EbusMessage('FanModeDemand', 'parameterDescriptionFanMode', 0x40a3, 0x01, 'w', [Field('', 'UCH', 1, 1.0, '0=Holiday;1=Reduced;2=Normal;3=High', '', 'Worked on an Excellent 400 where the other two fan mode messages had no effect; did not work on Sky300'), Field('', 'IGN:2', 2, 1.0, '', '')], 'Demand'),
    
    # This one does not reset after one minute, at least in my Sky300 with latest SW; this is the message sent by Brink AirControl wall panel
    # (recorded on Sky300 Basic S1.08.18 on 2026-12-25: every 31 s with the mode of its timer programme, each time followed by a read of ControlStatus)
    EbusMessage('FanModeAlternative', 'parameterDescriptionFanMode', 0x40cb, 0x0101, 'w', [Field('', 'UIR', 1, 1.0, '0=Holiday;1=Reduced;2=Normal;3=High', '', 'Does not reset after one minute with Sky300 with latest SW; this message is sent by Brink AirControl wall panel')], 'Alternative'),

    # Releases the fixed mode set by FanModeAlternative (first byte after the ID 0x01 is an 'enable' flag: 01 = fixed mode, 00 = release with mode 0xffff).
    # Sniffed from Brink Air Control 510498 and verified on Renovent Excellent 400 (Air Control disconnected): after the release the unit follows its own control again.
    # The mode 0xffff is part of the ID, because ebusd reserves 0xffff as the 'no value' replacement of UIR and refuses to load a file that lists it as a value.
    # Sky300 Basic (S1.08.18, 2026-12-24): acknowledged, but nothing visible when sent in High - mode and flow settings stayed for 2 minutes.
    EbusMessage('FanModeAlternativeRelease', 'parameterDescriptionFanMode', 0x40cb, 0x0100ffff, 'w', [], 'AlternativeRelease'),

    # WTWControlDemandStatus with sub-ID 0x02: requested air flow in m3/h. This is what Air Control 510498 sends every ~30 s in CO2 control mode.
    # Verified on Renovent Excellent 400: the unit runs at the requested flow (minimum 50 m3/h, lower values are raised to 50); the demand times out
    # when it is not repeated, so it must be re-sent periodically (we use 30 s). The byte after 0x02 varies in the frames from Air Control (meaning unknown);
    # 00 is accepted, so it is part of the ID here. Air Control frames with another value there are not decoded by this message.
    # 0 m3/h is not possible this way - use FanModeAlternative=Holiday to stop the unit and FanModeAlternativeRelease afterwards.
    # Sky300 Basic (S1.08.18, 2026-12-25): no effect in control type Standard, followed in control type 3 (see ControlType). 120, 60 and 100 m3/h were
    # reached within 45 s; the exhaust runs at the demand and the supply follows with the imbalance setting. A demand that is not repeated is dropped
    # after a little more than 3 minutes (held after 191 s, gone after 201 s; another run: held after 159 s, gone after 217 s): the unit then runs
    # fan mode Reduced, whatever fan mode was written before, and stays in control type 3. FanModeAlternative written while a demand is held
    # replaces it within 10 s, and the next demand replaces that fan mode again. Limits: 50, 40 and 0 are all taken as 50 (the fans do not stop;
    # with an imbalance of -10 the settings were then 50 in / 60 out), 150 to 300 as sent, 350 as 300. The bytes hi lo of the answer carry the
    # value the unit took. The demands above 120 were held for 12 s each, so the flow it really reaches at 300 was not measured.
    # The byte after 0x02 made no difference (00 and ff, which the Service Tool sends).
    # The unit answers with 11 bytes: 15 20 00 00 TT xx hi lo yy 00 00. TT = control type, hi lo = the demand it holds (0 in Standard);
    # xx yy were 03 04 for a demand ignored in Standard and 01 00 for one that was taken.
    EbusMessage('FlowDemand', 'FlowDemand', 0x40a3, 0x0200, 'w', [Field('', 'UIR', 2, 1.0, '', 'm³/h', 'Requested air flow (min 50) - repeat about every 30 s. A Sky300 follows it only in ControlType Demand')]),

    # Sets how the whole unit is controlled, not just the fan speed. Verified by altaraneu on Renovent Excellent 400 with Air Control disconnected (#3), read back
    # with ControlStatus: 02 -> CO2, step 3, 85 m3/h; 00 -> standard, step 1, 50 m3/h; 02 -> back to CO2. Not known: whether it survives a power cut, and other units.
    # Air Control also uses 01 (time program), but nobody has tried sending it, so it is not offered here.
    # 03 is what the Service Tool sets before it sends flow demands (multi room calibration). Sky300 Basic (S1.08.18, 2026-12-25): the unit answers
    # 00 TT, keeps its flow until the first FlowDemand, then follows it; FanMode reads Auto and ControlStatus shows type 3 with the demand as flow.
    # Back to 00 left the unit in fan mode Reduced both times, not in the mode it had before, so the fan mode has to be set again.
    # Not tried: frost protection in control type 3 (11 degrees outside on the day of the test).
    EbusMessage('ControlType', 'ControlType', 0x40a2, None, 'w', [Field('', 'UCH', 1, 1.0, '0=Standard;2=CO2;3=Demand', '', 'CAUTION: changes how the whole unit is controlled and the air flow can change at once. Read ControlStatus first and note the type to be able to go back. In Demand the unit follows FlowDemand. Tested on Excellent 400 (Standard and CO2) and Sky300 (Standard and Demand)')]),

    # Read-only. Air Control asks the unit this; the answer was seen on Excellent 300 (#4) and Excellent 400 (#3): TT SS FF FF xx xx
    # TT = control type as set with 40A2, SS = step (fan mode 1 = Reduced matched on Excellent 300), FFFF = air flow. The last two bytes are not understood
    # (30 00, 20 00 and 21 00 were seen), so they are given raw to help with decoding them.
    # Sky300 Basic (S1.08.18, 2026-12-24): 00 03 5a 00 20 00 in High with flow settings 80 in / 90 out, so the flow is the exhaust one; reading it changed nothing.
    # In control type 3 with a demand of 120 m3/h: 03 03 00 78 20 00 (the step stays the one it had).
    EbusMessage('ControlStatus', 'ControlStatus', 0x40ca, 0x01, 'r', [Field('type', 'UCH', 1, 1.0, '0=Standard;1=TimeProgram;2=CO2;3=Demand', ''), Field('step', 'UCH', 1, 1.0, '', ''), Field('flow', 'UIR', 2, 1.0, '', 'm³/h'), Field('unknown', 'HEX:2', 2, 1.0, '', '', 'Not decoded yet')]),
    
    # This is readable on Sky300, but it is virtual dpswitch on flair units, and seems to have no use elsewhere - definitely unable to figure out what it could mean...
    # BrinkConfigEbusMessage('DeviceType', 'parameterDescriptionDeviceType', 0x00, 'r', False, 1.0, '', ''),

    # ## Control Commands - No further knowledge of meaning, or list of compatible units
    # w,,ApplianceCascade,ApplianceCascade,,,40A0,,,,HEX:4,,,
    #    -> a Sky300 sends it itself every 5 s to the slaves 56..5E in turn (linked units): supply and extract flow setting, two bytes each (0050005a = 80 / 90 m3/h)
    # w,,ApplianceStatus,ApplianceStatus,,,40A1,,,,HEX:6,,,

    # # WTWCommandControlMode_HandleResponse sends 0x03 - can we figure out the meaning?
    # w,,WTWControlMode,WTWControlMode,,,40A2,,,,UCH,,,   -> decoded as ControlType above
    # w,,WTWControlDemandStatus,WTWControlDemandStatus,,,40A3,,,,HEX:4,,,   -> sub-ID 0x02 decoded as FlowDemand above
    
    BrinkConfigEbusMessage('FilterNotificationFlow', 'parameterSetDescriptionFilterMaximumFlow',0x1c, 'r', False, 1000, '', 'm³'),
    BrinkConfigEbusMessage('TotalFilterDays', 'parameterDescriptionFiltersUsedInDays', 0x22, 'r', False, 1.0, '', 'Days'),
    
    # Note: there is also parameterDescriptionFiltersUsedIn1000M3, but that is unnecessary, since we already factored in the 1000 multiplier
    BrinkConfigEbusMessage('TotalFilterFlow', 'parameterDescriptionFiltersUsedInM3', 0x23, 'r', False, 1000,'',  'm³'),

    # Based on https://github.com/dstrigl/ebusd-config-brink-renovent-excellent-300 and my obervation, the multiplier mathches; Contrary to what WTWCommands.cs says, the ID is mixed up between OperatingHours and TotalFlow
    BrinkConfigEbusMessage('TotalOperatingHours', 'parameterDescriptionOperatingTime', 0x24, 'r', False, 5,'',  'Hours'),

    # Based on https://github.com/dstrigl/ebusd-config-brink-renovent-excellent-300 and my obervation, the multiplier mathches; Contrary to what WTWCommands.cs says, the ID is mixed up between OperatingHours and TotalFlow
    # Note: there is also parameterDescriptionTotalFlowIn1000M3, but that is unnecessary, since we already factored in the 1000 multiplier
    BrinkConfigEbusMessage('TotalFlow', 'parameterDescriptionTotalFlowInM3', 0x25, 'r', False, 1000, '', 'm³'), 

    # Note: Following messages were tested, but are not present on SKY300:
    # - ActualEBusAddressing = "40220150";
    # - ActualSerialNumber = "40220151";
    # - ActualDeviceID = "40220180";
    # - ActualOperatingTime = "40220183";
    # - ParameterEBusGroupNumber = "405001D0";
    # - ParameterEBusSlaveNumber = "405001D1";
    # - ParameterHeartBeatTimeout = "405001D2";
]

# Sensors (4022) whose answer holds more than one value, by their Service Tool name. The fields are what the views of the Service Tool
# take from the answer (ActualState view models); none of them was read from a real device.
ON_OFF = '0=Off;1=On'
MRC_DEVICE_STATUS = '0=NotInConfig;1=NotFound;2=Error;3=OK'
MRC_ZONES = ['kitchen'] + [f'unit{number}' for number in range(1, 7)]

sensor_fields: dict[str, list[Field]] = {
    # Four bytes: the address pool group and the slave number of the device (the parameters EBusGroupNumber and EBusSlaveNumber),
    # then its master and its slave address on the bus
    'EBusAddressing': [Field('poolgroup', 'UCH', 1, 1.0, '', ''), Field('slavenumber', 'UCH', 1, 1.0, '', ''),
                       Field('master', 'HEX', 1, 1.0, '', ''), Field('slave', 'HEX', 1, 1.0, '', '')],
    # Nine bytes. One byte per zone (kitchen, unit 1-6): the low four bits are the state of its valve, the high four bits the one of
    # its CO2 sensor. The Service Tool does not use the last two bytes.
    'MRCConfigurationStatus': [field for zone in MRC_ZONES for field in (Field(f'{zone}valve', 'BI0:4', 0, 1.0, MRC_DEVICE_STATUS, ''),
                                                                         Field(f'{zone}co2', 'BI4:4', 0, 1.0, MRC_DEVICE_STATUS, ''))]
                              + [Field('', 'IGN:2', 2, 1.0, '', '')],
}

# Sensors of the multi room controller that the Service Tool reads in its views but does not have in its table of sensors, each with the
# first software version whose view reads it. Names and fields follow the views; the units of the times are not known.
# None of them was read from a real controller.
brink_multi_room_sensors_list: list[tuple[int, EbusMessage]] = [
    # Two bytes each; bits 0-6 of the first are kitchen and unit 1-6, the second is not used. PresenceSwitches are the presence switches of
    # the zones, CO2Switches the presence as the CO2 sensors see it (the Service Tool calls both a switch).
    (10102, EbusMessage('PresenceSwitches', 'PresenceSwitches', 0x4022, 0xa1, 'r',
                        [Field(zone, f'BI{bit}', 0, 1.0, ON_OFF, '') for bit, zone in enumerate(MRC_ZONES)] + [Field('', 'IGN:1', 1, 1.0, '', '')])),
    (10102, EbusMessage('CO2Switches', 'CO2Switches', 0x4022, 0xa2, 'r',
                        [Field(zone, f'BI{bit}', 0, 1.0, ON_OFF, '') for bit, zone in enumerate(MRC_ZONES)] + [Field('', 'IGN:1', 1, 1.0, '', '')])),
    (10102, EbusMessage('KitchenBoostSwitches', 'KitchenBoostSwitches', 0x4022, 0xa3, 'r',
                        [Field('switch1', 'BI0', 0, 1.0, ON_OFF, ''), Field('switch2', 'BI1', 0, 1.0, ON_OFF, ''),
                         Field('runtime1', 'UIR', 2, 1.0, '', ''), Field('runtime2', 'UIR', 2, 1.0, '', '')])),
    (10102, EbusMessage('BathroomSwitches', 'BathroomSwitches', 0x4022, 0xa4, 'r',
                        [Field('switch1', 'BI0', 0, 1.0, ON_OFF, ''), Field('switch2', 'BI1', 0, 1.0, ON_OFF, ''),
                         Field('startdelay1', 'UIR', 2, 1.0, '', ''), Field('runtime1', 'UIR', 2, 1.0, '', ''),
                         Field('startdelay2', 'UIR', 2, 1.0, '', ''), Field('runtime2', 'UIR', 2, 1.0, '', '')])),
    # Four bytes with four bits per zone, the low four bits first; the last four bits are not used
    (10102, EbusMessage('ValvePositions', 'ValvePositions', 0x4022, 0xa5, 'r',
                        [Field(zone, 'BI4:4' if index % 2 else 'BI0:4', 0, 1.0, '', '') for index, zone in enumerate(MRC_ZONES)])),
    (10103, EbusMessage('CO2SensorValues', 'CO2SensorValues', 0x4022, 0xa6, 'r', [Field(zone, 'UIR', 2, 1.0, '', 'ppm') for zone in MRC_ZONES])),
]

# Zone valve (ValveT01, slave 0x09 on the bus with Excellent 400). Sniffed from Brink Air Control 510498, verified with Air Control disconnected
# (commands sent from master address 0x31). One data byte selects the zone; the valve answers with 7 bytes 00 SS 01 00 ZZ PP MM, where
# SS = 03 moving / 04 stopped, ZZ = zone (the one it is leaving while it moves), PP = position as in ValvePosition, MM = 01 while moving.
# Travel takes about 35 s (both - zone 1), 55 s (zone 1 - zone 2) or 85 s (both - zone 2). Sending the same command again does not move a standing valve.
# Without any message for HeartBeatTimeout (5 minutes on the tested valve) the valve goes back to SafePosition, so ZoneValve has to be repeated.
brink_valve_commands_list: list[EbusMessage] = [
    EbusMessage('ZoneValve', 'ZoneValve', 0x40a1, None, 'w', [Field('', 'UCH', 1, 1.0, '0=Both;1=Zone1;2=Zone2', '', 'Zone1 = living zone; Zone2 = sleeping (quiet) zone; repeat every 1-2 min or the valve returns to SafePosition after HeartBeatTimeout')]),
    # Do not add a read without data: the valve treats it as 0 (both zones) and moves there (tested on a real valve, issue #3).
    # ValveStatus and ValvePosition (4022) read the state without moving it.
]
