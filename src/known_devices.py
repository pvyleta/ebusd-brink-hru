class KnownDevice:
    def __init__(self, device_name: str, slave_address: int):
        self.device_name = device_name
        self.slave_address = slave_address


known_devices = [
    KnownDevice("Excellent400", 0x7c),
    KnownDevice("Excellent300", 0x3c),
    KnownDevice("Sky300", 0x3c),
    KnownDevice("ValveT01", 0x09), # reported from two installations, https://github.com/pvyleta/ebusd-brink-hru/issues/3
]