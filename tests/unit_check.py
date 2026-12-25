"""Runs ebusd with one configuration file against a simulated Brink device and compares what ebusd reads and writes
with what the device holds."""

import contextlib
import json
import os
import subprocess
import tempfile
import threading
import time

import ha_check
from brink_unit import ANYTHING, Command, Parameter, unit_for
from config_file import REPO, ConfigFile
from ebus_sim import BusSimulator
from ebusd_process import Daemon, free_port, wait_for_port, write_config

MQTT_CONFIG = os.path.join(REPO, 'ebusd-mqtt', 'mqtt-hassio.cfg')
# Set by check.py to a semaphore: as many devices talk on their bus at once as there are CPUs. More run at the same time,
# but those wait for ebusd's announcement to Home Assistant. A starved bus loses its signal.
BUSY = None
RANGE_SINCE = (25, 1)  # the first ebusd that refuses a write outside of the range column


class Problem:
    def __init__(self, text: str, line: int | None = None):
        self.text = text
        self.line = line


class Broker:
    """A mosquitto of its own for one file, and everything published on it."""

    def __init__(self):
        self.port = free_port()
        self.process = subprocess.Popen(['mosquitto', '-p', str(self.port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for_port(self.port, self.process, 'mosquitto').close()
        self.messages: list[tuple[str, str]] = []  # topic, payload
        self.lock = threading.Lock()
        self.listener = subprocess.Popen(['mosquitto_sub', '-p', str(self.port), '-t', '#', '-F', '%j'],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self.listener.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                self.messages.append((message['topic'], message.get('payload') or ''))

    def count(self) -> int:
        with self.lock:
            return len(self.messages)

    def snapshot(self) -> list[tuple[str, str]]:
        with self.lock:
            return list(self.messages)

    def publish(self, topic: str, payload: str) -> None:
        subprocess.run(['mosquitto_pub', '-p', str(self.port), '-t', topic, '-m', payload], check=True, timeout=10)

    def settle(self, quiet: float = 0.5, timeout: float = 15) -> None:
        """Waits until nothing new was published for a while."""
        deadline = time.monotonic() + timeout
        seen, since = self.count(), time.monotonic()
        while time.monotonic() < deadline and time.monotonic() - since < quiet:
            time.sleep(0.05)
            if self.count() != seen:
                seen, since = self.count(), time.monotonic()

    def wait_for_entities(self, timeout: float = 40) -> None:
        """ebusd announces the messages it has seen to Home Assistant only every 15 seconds, all at once."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(topic.startswith('homeassistant/') and '_global_' not in topic for topic, _ in self.snapshot()):
                break
            time.sleep(0.2)
        self.settle(quiet=1.5)

    def stop(self) -> None:
        for process in (self.listener, self.process):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


def format_number(value: float) -> str:
    return f'{value:.4f}'.rstrip('0').rstrip('.')


def quoted(text: str) -> str:
    """A value for the command line of ebusd."""
    return f'"{text}"' if ' ' in text else text


def accepted(answer: str, telegrams: list) -> bool:
    """Whether a write went through: ebusd answers "done", or "empty" (26.1, for a message without a single field), and the
    device answered the telegram."""
    return answer in ('done', 'empty') and bool(telegrams) and telegrams[-1][1] is not None


def same(shown: str, expected) -> bool:
    if expected is ANYTHING:
        return True
    if expected is None:
        return shown == '-'
    if isinstance(expected, str):
        return shown.replace(' ', '').lower() == expected.replace(' ', '').lower()
    try:
        return abs(float(shown) - expected) <= 1e-4 * max(1.0, abs(expected))
    except ValueError:
        return False


class UnitCheck:
    def __init__(self, ebusd: str, ebusd_version: tuple[int, int], config: ConfigFile, messages: list[dict], with_mqtt: bool,
                 mqtt_config: str = MQTT_CONFIG):
        self.mqtt_config = mqtt_config
        self.ebusd = ebusd
        self.ebusd_version = ebusd_version
        self.config = config
        self.messages = messages
        self.with_mqtt = with_mqtt
        self.problems: list[Problem] = []
        self.published: list[tuple[str, str]] = []
        self.counts = {'reads': 0, 'writes': 0, 'refused': 0, 'mqtt writes': 0}

    def problem(self, message: dict, text: str) -> None:
        line = self.config.line_of(message['write'], message['name'], message['id'])
        self.problems.append(Problem(f'{"w" if message["write"] else "r"} {message["name"]}: {text}', line))

    def run(self) -> None:
        try:
            self.unit = unit_for(self.config.device, self.config.first_version, self.config.last_version)
        except LookupError as error:
            self.problems.append(Problem(str(error)))
            return
        self.bus = BusSimulator(self.unit)
        self.bus.start()
        self.broker = None
        self.daemon = None
        try:
            if self.with_mqtt:
                self.broker = Broker()
            with tempfile.TemporaryDirectory() as directory:
                write_config(self.config.path, directory)
                self.daemon = Daemon(self.ebusd, directory, self.bus.port, self.broker.port if self.broker else None, self.mqtt_config)
                try:
                    with BUSY or contextlib.nullcontext():
                        for message in self.messages:
                            if not message['write'] and not message['passive']:
                                self.check_read(message)
                        for message in self.messages:
                            if message['write'] and not message['passive']:
                                self.check_write(message)
                    if self.broker:
                        self.broker.wait_for_entities()
                        with BUSY or contextlib.nullcontext():
                            self.check_mqtt_writes()
                        self.broker.settle()
                        self.published = self.broker.snapshot()
                    if self.problems and any('ERR: no signal' in problem.text for problem in self.problems):
                        self.problems.append(Problem('the log of ebusd ends with: ' + ' | '.join(self.daemon.log().splitlines()[-8:])))
                finally:
                    self.daemon.stop()
            if self.bus.error:
                self.problems.append(Problem(f'the bus simulator stopped: {self.bus.error}'))
        except RuntimeError as error:
            self.problems.append(Problem(str(error)))
        finally:
            self.bus.stop()
            if self.broker:
                self.broker.stop()

    def exchange(self, command: str):
        """Sends a command to ebusd; returns its answer and the telegrams that reached the device meanwhile."""
        self.bus.take_log()
        answer = self.daemon.command(command)
        return answer, self.bus.take_log()

    def check_read(self, message: dict) -> None:
        pbsb = message['id'][0] << 8 | message['id'][1]
        data = bytes(message['id'][2:])
        found = self.unit.find(pbsb, data)
        if found is None:
            self.problem(message, f'the simulated device does not know {pbsb:04x} {data.hex()}')
            return
        if not self.same_name(message, found):
            return
        answer = found.answer if isinstance(found, Command) else found.answer()
        fields = [field for field in message['fielddefs'] if field['slave']]
        if any(field['isbits'] for field in fields):
            # fields of bits share bytes, so they are not compared one by one, but as the whole line ebusd shows
            if found.shown is not None:
                shown, _ = self.exchange(f'read -f -c {message["circuit"]} {message["name"]}')
                self.counts['reads'] += 1
                if shown != found.shown:
                    self.problem(message, f'ebusd shows "{shown}" for the answer {answer.hex()}, expected "{found.shown}"')
            return
        expected_length = sum(field['length'] for field in fields)
        if expected_length != len(answer):
            self.problem(message, f'the fields take {expected_length} bytes, the device answers with {len(answer)} ({answer.hex()})')
            return
        shown, _ = self.exchange(f'read -f -n -c {message["circuit"]} {message["name"]}')
        self.counts['reads'] += 1
        if shown.startswith('ERR'):
            self.problem(message, f'ebusd could not read it: {shown}')
            return
        items = {(item.offset, item.length): item.expected for item in (found.items if isinstance(found, Command) else found.items())}
        values = shown.split(';')
        visible = [field for field in fields if not field['isignored']]
        if len(values) != len(visible):
            self.problem(message, f'ebusd shows {len(values)} values for {len(visible)} fields: {shown}')
            return
        offset = 0
        for field in fields:
            if not field['isignored']:
                value = values.pop(0)
                key = (offset, field['length'])
                if key not in items:
                    self.problem(message, f'field "{field["name"]}" covers bytes {offset}-{offset + field["length"] - 1}, '
                                          f'where the device has no single value')
                elif not same(value, items[key]):
                    self.problem(message, f'field "{field["name"]}" reads {value}, the device holds {items[key]} (answer {answer.hex()})')
            offset += field['length']

    def same_name(self, message: dict, found) -> bool:
        """The comment column of a sensor or parameter holds its name in the Service Tool, which ties the telegram to the name."""
        if isinstance(found, Command) or message['comment'] in self.unit.names_of(found):
            return True
        telegram = bytes(message['id']).hex()
        self.problem(message, f'telegram {telegram} is "{found.name}" in the Service Tool, the comment column says "{message["comment"]}"')
        return False

    def check_write(self, message: dict) -> None:
        fields = [field for field in message['fielddefs'] if not field['slave'] and not field['isignored']]
        if len(fields) > 1 or any(field['isbits'] for field in fields):
            self.problem(message, 'a written message with more than one field is not covered by the checks yet')
            return
        pbsb = message['id'][0] << 8 | message['id'][1]
        field = fields[0] if fields else None
        if pbsb == 0x4080:
            parameter = self.unit.parameters.get(message['id'][2]) if len(message['id']) == 3 else None
            if parameter is None or field is None:
                self.problem(message, f'the simulated device has no parameter for 4080 {bytes(message["id"][2:]).hex()}')
            elif self.same_name(message, parameter):
                self.check_parameter_write(message, field, parameter)
            return
        if field is None:
            texts = ['']
        elif 'values' in field:
            texts = list(field['values'].values())
        else:
            texts = ['100']
        for text in texts:
            answer, telegrams = self.exchange(f'write -c {message["circuit"]} {message["name"]} {quoted(text)}'.rstrip())
            self.counts['writes'] += 1
            if not accepted(answer, telegrams):
                sent = ', '.join(str(telegram) for telegram, _ in telegrams) or 'nothing'
                self.problem(message, f'writing "{text}" failed with "{answer}" (sent: {sent}). If a real device accepts this telegram, '
                                      f'add it to COMMANDS in tests/brink_unit.py')

    def check_parameter_write(self, message: dict, field: dict, parameter: Parameter) -> None:
        low, high, step = parameter.raw['min'], parameter.raw['max'], max(parameter.raw['step'], 1)
        original = parameter.raw['current']
        command = f'write -c {message["circuit"]} {message["name"]} '
        if 'values' in field:
            candidates = {int(number): name for number, name in field['values'].items()}
            for raw in sorted(candidates):
                if not parameter.accepts(raw):
                    self.problem(message, f'offers {raw}={candidates[raw]}, outside of the limits {low}..{high} of the Service Tool')
        else:
            middle = low + ((high - low) // 2 // step) * step
            candidates = {raw: format_number(raw * parameter.multiplier) for raw in (low, high, middle, parameter.raw['default'])}
        for raw, text in sorted(candidates.items()):
            if not parameter.accepts(raw):
                continue
            answer, telegrams = self.exchange(command + quoted(text))
            self.counts['writes'] += 1
            if not accepted(answer, telegrams):
                self.problem(message, f'writing {text} failed with "{answer}", though the Service Tool allows {low}..{high} (raw)')
            elif parameter.raw['current'] != raw:
                sent = ', '.join(str(telegram) for telegram, _ in telegrams) or 'nothing'
                self.problem(message, f'writing {text} should store {raw} in the device, which holds {parameter.raw["current"]} (sent: {sent})')
        if 'values' not in field and low <= high and self.ebusd_version >= RANGE_SINCE:
            type_low, type_high = (-0x7FFF, 0x7FFF) if parameter.signed else (0, 0xFFFE)
            for raw in (low - step, high + step):
                if type_low <= raw <= type_high:
                    text = format_number(raw * parameter.multiplier)
                    answer, telegrams = self.exchange(command + text)
                    self.counts['refused'] += 1
                    if telegrams or not answer.startswith('ERR'):
                        self.problem(message, f'ebusd sends {text} to the device; the Service Tool allows {format_number(low * parameter.multiplier)}'
                                              f' to {format_number(high * parameter.multiplier)}')
        if parameter.accepts(original):
            parameter.raw['current'] = original
            self.exchange(f'read -f -c {message["circuit"]} {message["name"]}')  # so that MQTT holds the value of the device again

    def check_mqtt_writes(self) -> None:
        """Sends the value of each writable Home Assistant entity back on its command topic, as Home Assistant does when the
        user sets it, and expects the telegram of the written message at the device."""
        published = self.broker.snapshot()
        entities, _ = ha_check.discovered(published)
        states = dict(published)
        writes = {message['name']: message for message in self.messages if message['write']}
        expected = []
        self.bus.take_log()
        for entity in entities:
            topic = entity.payload.get('command_topic')
            message = writes.get(entity.message)
            value = ha_check.state_value(entity, states)
            if not topic or message is None or value is None:
                continue
            self.broker.publish(topic, str(value))
            expected.append((message, topic, str(value)))
        self.counts['mqtt writes'] = len(expected)
        deadline = time.monotonic() + 5 + 0.1 * len(expected)
        # Waits for each message, not for a number of telegrams: ebusd repeats a telegram whose answer came too late.
        missing = expected
        while missing and time.monotonic() < deadline:
            time.sleep(0.05)
            heads = [bytes([telegram.pb, telegram.sb]) + telegram.data for telegram, answer in self.bus.take_log() if answer is not None]
            missing = [write for write in missing if not any(sent.startswith(bytes(write[0]['id'])) for sent in heads)]
        for message, topic, value in missing:
            self.problem(message, f'"{value}" published on {topic} did not reach the device')
