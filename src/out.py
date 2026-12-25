import os
import shutil
import csv

from collections import namedtuple

import jsonpickle # type: ignore

from model import Sensor, INT16, UINT16, DeviceModel, VersionRange, VersionBase
from parameter import Parameter
from known_devices import known_devices
from co2_sensor import CO2Sensor, co2_sensors, co2_level_message, co2_limit_messages
from sw_version import sw_version_to_friendly_str
from ebus_message import multiplier_to_divider, range_from_limits, csv_fields, brink_wtw_commands_list, brink_valve_commands_list, brink_multi_room_sensors_list, sensor_fields, unique_message_names, assert_unique_messages, MSG_TYPE_READ
from parse_xaml import get_name, get_message_name
from comments_translations import translations

DEPRECATED_DIR = "ebusd-configuration-deprecated"
DUMP_DIR = "dump"
DEVICES_UNKNOWN_DIR = "ebusd-configuration-unknown-slave-address"
DEVICES_KNOWN_DIR = "ebusd-configuration-known-slave-address"
LATEST_VERSION = 99999  # the files for a known slave address are for the latest software
# The first line of a file names the columns for ebusd; a line starting with # would not count. The columns from *name on repeat for every field.
# ebusd older than 25.1 does not know the range column and ignores it.
CSV_HEADER = 'type,circuit,name,comment,qq,zz,pbsb,id,*name,part,type,divisor/values,unit,comment,range\n'


SensorDump = namedtuple('SensorDump', ['device_name', 'first_version', 'last_version', 'name', 'display_name_en', 'display_name_de', 'display_name_es', 'display_name_fr', 'display_name_it', 'display_name_nl', 'display_name_pl', 'id', 'unit', 'datatype', 'multiplier', 'values', 'length'])
ParameterDump = namedtuple('ParameterDump', ['device_name', 'first_version', 'last_version', 'name', 'display_name_en', 'display_name_de', 'display_name_es', 'display_name_fr', 'display_name_it', 'display_name_nl', 'display_name_pl', 'id', 'unit', 'datatype', 'multiplier', 'values', 'length', 'field_current', 'field_min', 'field_max', 'field_step', 'field_default'])


def recreate_dir(directory: str, language: str = ''):
    if len(language) > 0:
        joined_directory = os.path.join(directory, language)

        # Just for the first time we need to create the root language dirs
        if not os.path.exists(directory):
            os.mkdir(directory)
    else:
        joined_directory = directory

    if os.path.exists(joined_directory):
        shutil.rmtree(joined_directory)
    os.mkdir(joined_directory)


def dump_sensor(sensor: Sensor, device_name: str, version_range: VersionRange) -> SensorDump:
    dump_sensor_dict: dict[str, str] = {}
    dump_sensor_dict['device_name'] = device_name
    dump_sensor_dict['first_version'] = str(version_range.first_version)
    dump_sensor_dict['last_version'] = str(version_range.last_version)
    dump_sensor_dict['name'] = sensor.name_current.removeprefix('Current')
    dump_sensor_dict['display_name_en'] = get_name('parameterDescription' + sensor.name_description, 'en')
    dump_sensor_dict['display_name_de'] = get_name('parameterDescription' + sensor.name_description, 'de')
    dump_sensor_dict['display_name_es'] = get_name('parameterDescription' + sensor.name_description, 'es')
    dump_sensor_dict['display_name_fr'] = get_name('parameterDescription' + sensor.name_description, 'fr')
    dump_sensor_dict['display_name_it'] = get_name('parameterDescription' + sensor.name_description, 'it')
    dump_sensor_dict['display_name_nl'] = get_name('parameterDescription' + sensor.name_description, 'nl')
    dump_sensor_dict['display_name_pl'] = get_name('parameterDescription' + sensor.name_description, 'pl')
    dump_sensor_dict['id'] = f'0x{sensor.id:02x}'
    dump_sensor_dict['unit'] = sensor.unit
    dump_sensor_dict['datatype'] = sensor.datatype
    dump_sensor_dict['multiplier'] = str(sensor.converter.multiplier) if sensor.converter else "null"
    dump_sensor_dict['values'] = sensor.converter.values if sensor.converter else "null"
    dump_sensor_dict['length'] = str(sensor.converter.length) if sensor.converter else "null"
    return SensorDump(**dump_sensor_dict)


def dump_param(param: Parameter, device_name: str, version_range: VersionRange) -> ParameterDump:
    dump_param_dict: dict[str, str] = {}
    dump_param_dict['device_name'] = device_name
    dump_param_dict['first_version'] = str(version_range.first_version)
    dump_param_dict['last_version'] = str(version_range.last_version)
    dump_param_dict['name'] = param.name
    dump_param_dict['display_name_en'] = get_name('parameterSetDescription' + param.name, 'en')
    dump_param_dict['display_name_de'] = get_name('parameterSetDescription' + param.name, 'de')
    dump_param_dict['display_name_es'] = get_name('parameterSetDescription' + param.name, 'es')
    dump_param_dict['display_name_fr'] = get_name('parameterSetDescription' + param.name, 'fr')
    dump_param_dict['display_name_it'] = get_name('parameterSetDescription' + param.name, 'it')
    dump_param_dict['display_name_nl'] = get_name('parameterSetDescription' + param.name, 'nl')
    dump_param_dict['display_name_pl'] = get_name('parameterSetDescription' + param.name, 'pl')
    dump_param_dict['id'] = f'0x{param.id:02x}'
    dump_param_dict['unit'] = param.unit
    dump_param_dict['datatype'] = param.datatype
    dump_param_dict['multiplier'] = str(param.multiplier)
    dump_param_dict['values'] = param.values 
    dump_param_dict['length'] = '2'
    dump_param_dict['field_current'] = str(param.field_current)
    dump_param_dict['field_min'] = str(param.field_min)
    dump_param_dict['field_max'] = str(param.field_max)
    dump_param_dict['field_step'] = str(param.field_step)
    dump_param_dict['field_default'] = str(param.field_default)
    return ParameterDump(**dump_param_dict)


def sensor_name(sensor: Sensor) -> str:
    return sensor.name_current.removeprefix('Current')


# Message names of the sensors, in the same order
def sensor_message_names(sensors: list[Sensor], language: str) -> list[str]:
    return unique_message_names(
        [get_message_name('parameterDescription' + sensor.name_description, language) for sensor in sensors],
        [get_name('parameterDescription' + sensor.name_description, 'en') for sensor in sensors],
        [sensor_name(sensor) for sensor in sensors])


def csv_line_sensor(sensor: Sensor, message_name: str, device_name: str, slave_address: str) -> str:
    # type (r[1-9];w;u),circuit,name,[comment],[QQ],ZZ,PBSB,[ID],field1,part (m/s),datatypes/templates,divider/values,unit,comment
    assert sensor.converter
    if fields := sensor_fields.get(sensor_name(sensor)):
        columns = [[field.name, '', field.datatype, field.values, field.unit, field.comment, field.range] for field in fields]
        return f'r,{device_name},{message_name},{sensor_name(sensor)},,{slave_address},4022,{sensor.id:02x}{csv_fields(columns)}\n'

    values = sensor.converter.values
    type = sensor.converter.type
    
    if not (values := sensor.converter.values):
        values = multiplier_to_divider(sensor.converter.multiplier)

    return f'r,{device_name},{message_name},{sensor_name(sensor)},,{slave_address},4022,{sensor.id:02x},,,{type},{values},{sensor.unit},\n'


def csv_line_parameters_read(param: Parameter, language: str, device_name: str, slave_address: str) -> str:
    # type (r[1-9];w;u),circuit,name,[comment],[QQ],ZZ,PBSB,[ID],field1,part (m/s),datatypes/templates,divider/values,unit,comment,range
    datatype = convert_to_ebus_datatype(param.datatype)
    if values := param.values:
        comment = f'[default:{param.field_default}] - min/max/step fields of enum message omitted'
        fields = [
            ['', '', datatype, values, param.unit, '', ''],
            ['', '', 'IGN:6', '', '', '', ''],
            ['default', '', datatype, values, param.unit, comment, ''],
        ]
    else:
        values = multiplier_to_divider(param.multiplier)
        fields = [
            ['', '', datatype, values, param.unit, '', ''],
            ['min', '', datatype, values, param.unit, f'[min:{param.field_min}]', ''],
            ['max', '', datatype, values, param.unit, f'[max:{param.field_max}]', ''],
            ['step', '', datatype, values, param.unit, f'[step:{param.field_step}]', ''],
            ['default', '', datatype, values, param.unit, f'[default:{param.field_default}]', ''],
        ]
    return f'r,{device_name},{get_message_name('parameterSetDescription' + param.name, language)},{param.name},,{slave_address},4050,{param.id:02x}{csv_fields(fields)}\n'


def csv_line_parameters_write(param: Parameter, language: str, device_name: str, slave_address: str) -> str:
    # type (r[1-9];w;u),circuit,name,[comment],[QQ],ZZ,PBSB,[ID],field1,part (m/s),datatypes/templates,divider/values,unit,comment,range
    datatype = convert_to_ebus_datatype(param.datatype)
    range = ''
    if not (values := param.values):
        values = multiplier_to_divider(param.multiplier)
        range = range_from_limits(param.field_min, param.field_max, param.field_step, param.field_default, param.multiplier)
    comment = f'[min:{param.field_min};max:{param.field_max};step:{param.field_step};default:{param.field_default}]'
    return f'w,{device_name},{get_message_name('parameterSetDescription' + param.name, language)},{param.name},,{slave_address},4080,{param.id:02x}{csv_fields([['', '', datatype, values, param.unit, comment, range]])}\n'


def convert_to_ebus_datatype(datatype: str) -> str:
    if datatype == INT16:
        return "SIR"
    elif datatype == UINT16:
        return "UIR"
    else:
        raise RuntimeError(f'unexpected datatype {datatype}')


def csv_from_sensors(sensors: list[Sensor], language: str, device_name: str = '', slave_address = ''):
    file_str = ""
    for sensor, message_name in zip(sensors, sensor_message_names(sensors, language)):
        file_str += csv_line_sensor(sensor, message_name, device_name, slave_address, )
    return file_str


# Sensors that are not in the table of sensors of the Service Tool, for a device with this software version or newer
def csv_from_extra_sensors(device_name: str, first_version: int, language: str) -> str:
    file_str = ""
    if device_name == 'MultiRoomCtrlT01':
        for since_version, msg in brink_multi_room_sensors_list:
            if first_version >= since_version:
                file_str += msg.dump(language)
    return file_str


def csv_from_parameters(parameters: list[Parameter], language: str, is_plus: bool, device_name: str = '', slave_address: str = ''):
    file_str = ""
    for param in parameters:
        if is_plus or not param.is_plus_only: # Output if device is plus or param does not require plus 
            if not param.is_read_only:
                file_str += csv_line_parameters_write(param, language, device_name, slave_address)
            file_str += csv_line_parameters_read(param, language, device_name, slave_address)
    return file_str


def device_name_comment(device_name: str, versions: VersionBase) -> str:
    if versions.first_version == versions.last_version:
        return f'\n## This file is for {device_name} SW version {sw_version_to_friendly_str(versions.first_version)} ##\n'
    else:
        return f'\n## This file is for {device_name} SW version from {sw_version_to_friendly_str(versions.first_version)} to {sw_version_to_friendly_str(versions.last_version)} ##\n'
        

def str_slave_and_circuit_mask(type: str, circuit: str = '', slave_address: str = '') -> str:
    return f'*{type},{circuit},,,,{slave_address},\n'


def slave_and_circuit_comment(circuit: str, language: str) -> str:
    comment = translations[language]['COMMENT_SLAVE_AND_CIRCUIT']
    comment += str_slave_and_circuit_mask('r', circuit, '[fill_your_slave_address_here]')
    comment += str_slave_and_circuit_mask('w', circuit, '[fill_your_slave_address_here]')
    return comment


# sensor_names: lowercase message names of the sensors of the file
def csv_common_commands(device_name: str, language: str, sensor_names: set[str]) -> str:
    file_str = ''
    for msg in brink_wtw_commands_list:
        if device_name == 'DecentralAir70' and msg.name == 'FilterNotificationFlow':
            # This unit already defines this parameter later
            continue
        elif msg.type == MSG_TYPE_READ and msg.message_name(language).lower() in sensor_names:
            # The Service Tool lists this value as a sensor of the device (e.g. the operating time of Flair as 4022 83). The sensor is what
            # is known about this device, and it has the same name, at which ebusd would stop reading the file. So the common message is left out.
            continue
        elif device_name in ['ValveT01', 'MultiRoomCtrlT01'] and msg.name not in ['FactoryReset', 'ResetNotifications', 'RequestErrorList']:
            # Other than these messages are not meaningful for a valve
            continue
        file_str += msg.dump(language)
    if device_name == 'ValveT01':
        for msg in brink_valve_commands_list:
            file_str += msg.dump(language)
    return file_str


def csv_known_device(sensors: list[Sensor], parameters: list[Parameter], device_name: str, language: str, is_plus: bool, slave_address: str = '') -> str:
    file_str = translations[language]['COMMENT_HEADER'] + '\n'+ str_slave_and_circuit_mask('r', device_name, slave_address) + str_slave_and_circuit_mask('w', device_name, slave_address)
    file_str += translations[language]['COMMENT_COMMON_COMMANDS']
    file_str += csv_common_commands(device_name, language, {name.lower() for name in sensor_message_names(sensors, language)})
    file_str += translations[language]['COMMENT_CURRENT_STATE']
    file_str += csv_from_sensors(sensors, language)
    file_str += csv_from_extra_sensors(device_name, LATEST_VERSION, language)
    file_str += translations[language]['COMMENT_PARAMETERS']
    file_str += csv_from_parameters(parameters, language, True)
    return file_str
 

def csv_co2_sensor(sensor: CO2Sensor, language: str) -> str:
    slave_address = f'{sensor.slave_address:02x}'
    file_str = translations[language]['COMMENT_HEADER'] + '\n' + str_slave_and_circuit_mask('r', sensor.device_name, slave_address) + str_slave_and_circuit_mask('w', sensor.device_name, slave_address)
    file_str += translations[language]['COMMENT_CURRENT_STATE']
    file_str += co2_level_message.dump(language)
    file_str += translations[language]['COMMENT_PARAMETERS']
    for msg in co2_limit_messages:
        file_str += msg.dump(language)
    return file_str


def write_known_devices(device_models: dict[str, DeviceModel], language: str):
    recreate_dir(DEVICES_KNOWN_DIR, language)
    for known_device in known_devices:
        with open(os.path.join(DEVICES_KNOWN_DIR, language, f'{known_device.slave_address:02x}.{known_device.device_name}.csv'), "w", encoding="utf-8", newline='\n') as text_file:
            device_model = device_models[known_device.device_name]
            latest_sensor_version_range = sorted(list(device_model.sensors.keys()))[-1]
            latest_parameter_version_range = sorted(list(device_model.parameters.keys()))[-1]
            file_str = csv_known_device(device_model.sensors[latest_sensor_version_range], device_model.parameters[latest_parameter_version_range], known_device.device_name, language, True, f'{known_device.slave_address:02x}')
            assert_unique_messages(file_str, text_file.name)
            text_file.write(CSV_HEADER)
            text_file.write(file_str)
    for sensor in co2_sensors:
        with open(os.path.join(DEVICES_KNOWN_DIR, language, f'{sensor.slave_address:02x}.{sensor.device_name}.csv'), "w", encoding="utf-8", newline='\n') as text_file:
            text_file.write(CSV_HEADER)
            text_file.write(csv_co2_sensor(sensor, language))


# For many devices we know exactly what parameters are present in what version, 
# but unfortunately we do not know their default slave address. 
# In that case we just provide a 'sample' file where slave address must be filled
# in manually in the header, and after that it can be used by ebusd without any issues.
# Please, report back any slave address you find, so that our database of known
# adresses can be extended (and devices published directly back to ebusd-configuration repo)
def write_unknown_address_devices(device_models: dict[str, DeviceModel], language: str):
    recreate_dir(DEVICES_UNKNOWN_DIR, language)

    for device_name, device_model in device_models.items():
        # For devices with plus variant, we need to make the files twice:
        plus_versions: list[bool] = [False, True] if device_model.has_plus_variant else [False]
        for plus_version in plus_versions:
            for subversion in device_model.version_sub_ranges:
                with open(os.path.join(DEVICES_UNKNOWN_DIR, language, f'{device_name}.{subversion.first_version}.{subversion.last_version}{'.plus' if plus_version else ''}.csv'), "w", encoding="utf-8", newline='\n') as text_file:
                    file_str = CSV_HEADER
                    file_str += translations[language]['COMMENT_HEADER']
                    file_str += device_name_comment(device_name, subversion)
                    file_str += slave_and_circuit_comment(device_name, language)
                    file_str += translations[language]['COMMENT_COMMON_COMMANDS']
                    sensor_names: set[str] = set()
                    for version_range, sensors in device_model.sensors.items():
                        if version_range.contains(subversion):
                            sensor_names.update(name.lower() for name in sensor_message_names(sensors, language))
                    file_str += csv_common_commands(device_name, language, sensor_names)
                    for version_range, sensors in device_model.sensors.items():
                        if version_range.contains(subversion):
                            file_str += translations[language]['COMMENT_CURRENT_STATE']
                            file_str += csv_from_sensors(sensors, language)
                            file_str += csv_from_extra_sensors(device_name, subversion.first_version, language)
                    for version_range, parameters in device_model.parameters.items():
                        if version_range.contains(subversion):
                            file_str += translations[language]['COMMENT_PARAMETERS']
                            file_str += csv_from_parameters(parameters, language, plus_version)
                    assert_unique_messages(file_str, text_file.name)
                    text_file.write(file_str)

def write_dump(device_models: dict[str, DeviceModel]):
    recreate_dir(DUMP_DIR)

    sensors_all: list[SensorDump] = []
    params_all: list[ParameterDump] = []

    for device_name, device_model in device_models.items():
        for version_range, sensors in device_model.sensors.items():
            sensors_all.extend([dump_sensor(sensor, device_name, version_range) for sensor in sensors])

        for version_range, parameters in device_model.parameters.items():
            params_all.extend([dump_param(param, device_name, version_range) for param in parameters])

    # Write out JSON and CVS of all params and sensors for an further processing in different tools
    jsonpickle.set_encoder_options('json', sort_keys=True, indent=4)
    sensors_all.sort()
    params_all.sort()

    with open(os.path.join(DUMP_DIR, 'sensors.json'), "w", encoding="utf-8", newline='\n') as text_file:
        text_file.write(jsonpickle.dumps([sensor._asdict() for sensor in sensors_all]))
  
    with open(os.path.join(DUMP_DIR, 'params.json'), "w", encoding="utf-8", newline='\n') as text_file:
        text_file.write(jsonpickle.dumps([param._asdict() for param in params_all]))
  
    with open(os.path.join(DUMP_DIR, 'sensors.csv'), "w", encoding="utf-8", newline='\n') as text_file:
        csv_writer = csv.writer(text_file)
        keys_sensors = sensors_all[0]._fields
        print(f'CSV Dump Sensor keys: {keys_sensors}')
        csv_writer.writerow(keys_sensors)
        for sensor in sensors_all:
            csv_writer.writerow(sensor)

    with open(os.path.join(DUMP_DIR, 'params.csv'), "w", encoding="utf-8", newline='\n') as text_file:
        csv_writer = csv.writer(text_file)
        keys_params = params_all[0]._fields
        print(f'CSV Dump Params keys: {keys_params}')
        csv_writer.writerow(keys_params)
        for param in params_all:
            csv_writer.writerow(param)
