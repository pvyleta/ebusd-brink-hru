from ebus_message import BrinkConfigEbusMessage, EbusMessage, Field, range_from_limits

# Brink eBUS CO2 sensors are separate slaves on the bus. The Service Tool only knows the values the HRU itself reports (CO2Sensor[1-4]Value),
# and those stay empty when the sensors are wired for demand ventilation (zone valve + Air Control).
#
# Decoded by users on Renovent Excellent 400: https://github.com/pvyleta/ebusd-brink-hru/issues/3
# 40A1 without data is answered with 0n 04 00 00 HH LL ..., where n is the sensor number and HHLL the CO2 level in ppm.
# The second byte was always 04, which might be the status (4=Running in CO2SensorStatus), but no other value was observed. Trailing bytes are not decoded.
#
# The sensors keep their own ppm limits (4050/4080 90 and 91). altaraneu read and wrote them on a real sensor; only Air Control seems to use them.
class CO2Sensor:
    def __init__(self, number: int, slave_address: int):
        self.device_name = f'CO2Sensor{number}'
        self.slave_address = slave_address


# 0a, 0b and 0d were reported from two installations, 0e from one
co2_sensors = [
    CO2Sensor(1, 0x0a),
    CO2Sensor(2, 0x0b),
    CO2Sensor(3, 0x0d),
    CO2Sensor(4, 0x0e),
]

# There is no Service Tool translation for this name, so get_name falls back to it in all languages
CO2_LEVEL_NAME = 'CO2Level'
co2_level_message = EbusMessage(CO2_LEVEL_NAME, CO2_LEVEL_NAME, 0x40a1, None, 'r', [Field('', 'IGN:4', 4, 1.0, '', ''), Field('', 'UIR', 2, 1.0, '', 'ppm')])

co2_limit_messages = [
    EbusMessage('CO2LowerLimit', 'CO2LowerLimit', 0x4080, 0x90, 'w', [Field('', 'UIR', 2, 1.0, '', 'ppm', '[min:0;max:2000;step:10;default:800]', range_from_limits(0, 2000, 10, 800, 1.0))]),
    BrinkConfigEbusMessage('CO2LowerLimit', 'CO2LowerLimit', 0x90, 'r', False, 1.0, '', 'ppm'),
    EbusMessage('CO2UpperLimit', 'CO2UpperLimit', 0x4080, 0x91, 'w', [Field('', 'UIR', 2, 1.0, '', 'ppm', '[min:0;max:2000;step:10;default:1000]', range_from_limits(0, 2000, 10, 1000, 1.0))]),
    BrinkConfigEbusMessage('CO2UpperLimit', 'CO2UpperLimit', 0x91, 'r', False, 1.0, '', 'ppm'),
]
