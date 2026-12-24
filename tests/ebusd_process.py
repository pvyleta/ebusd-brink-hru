"""Running ebusd: once to check and dump a configuration file, or as a daemon on a simulated bus."""

import json
import os
import re
import socket
import subprocess
import tempfile
import time

PLACEHOLDER = '[fill_your_slave_address_here]'
TEST_ADDRESS = '3c'  # stands in for the placeholder of the files without a known address


def version(ebusd: str) -> tuple[int, int]:
    output = subprocess.run([ebusd, '--version'], capture_output=True, text=True, check=True).stdout
    match = re.search(r'ebusd (\d+)\.(\d+)', output)
    if not match:
        raise RuntimeError(f'cannot read the version of {ebusd}: {output!r}')
    return int(match.group(1)), int(match.group(2))


def write_config(path: str, directory: str) -> str:
    """Copies a configuration file to a directory of its own, as a user would after filling in the address."""
    with open(path, encoding='utf-8') as file:
        text = file.read()
    target = os.path.join(directory, os.path.basename(path))
    with open(target, 'w', encoding='utf-8') as file:
        file.write(text.replace(PLACEHOLDER, TEST_ADDRESS))
    return target


class Loaded:
    def __init__(self, errors: list[tuple[int | None, str]], found: int | None, messages: list[dict] | None):
        self.errors = errors  # (line of the file, what ebusd said)
        self.found = found  # the number of messages ebusd says it found
        self.messages = messages  # the messages as ebusd understood them


def errors_in(log: str) -> dict[str, int | None]:
    """The errors of a log, each once: 'ERR: ...' -> line of the configuration file."""
    result: dict[str, int | None] = {}
    for line in log.splitlines():
        if 'ERR:' not in line or 'unable to open /dev/null' in line:
            continue
        # "... error reading config files from DIR: ERR: x, last error: FILE:LINE: ERR: x, detail" repeats the line before it
        line = line.split('last error: ')[-1]
        match = re.search(r':(\d+): (ERR: .*)$', line)
        if match:
            result[match.group(2)] = int(match.group(1))
        else:
            result.setdefault(line[line.index('ERR:'):], None)
    return result


def load(ebusd: str, path: str) -> Loaded:
    """Lets ebusd read one file twice, because the two ways do not find the same errors:
    with --checkconfig, which also dumps what ebusd made of the file, and the way a running ebusd reads it,
    which for example stops at a message name that is used twice.
    The exit code is of no use: 26.1 exits with 1 for a clean file when a message has an ID longer than 7 bytes."""
    with tempfile.TemporaryDirectory() as directory:
        write_config(path, directory)
        output = subprocess.run([ebusd, '--checkconfig', '--dumpconfig=json', f'--configpath={directory}'],
                                capture_output=True, text=True, encoding='utf-8', errors='replace').stdout
        # a running ebusd without a bus: it reads the files, takes the one injected telegram (an identification) and stops
        running = subprocess.run([ebusd, '--foreground', '--device=/dev/null', '--nodevicecheck', f'--configpath={directory}',
                                  f'--port={free_port()}', '--localhost', '--updatecheck=off', '--inject=stop', 'ff08070400/0ab5454850303003277201'],
                                 capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60).stdout
    log, _, dump = output.partition('configuration dump:\n')
    checked = errors_in(log)
    errors = [(line, text) for text, line in checked.items()]
    for text, line in errors_in(running).items():
        if text not in checked:
            errors.append((line, f'{text} (a running ebusd stops reading the file here; --checkconfig does not report it)'))
    found = re.search(r'found messages: (\d+)', log)
    messages = None
    try:
        messages = json.JSONDecoder().raw_decode(dump)[0]['messages']
    except (ValueError, KeyError, TypeError):
        if not errors:
            errors.append((None, 'ebusd printed no configuration dump: ' + output[-300:]))
    return Loaded(errors, int(found.group(1)) if found else None, messages)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def wait_for_port(port: int, process: subprocess.Popen, what: str, timeout: float = 10) -> socket.socket:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'{what} stopped right after its start')
        try:
            return socket.create_connection(('127.0.0.1', port), timeout=5)
        except OSError:
            time.sleep(0.02)
    raise RuntimeError(f'{what} did not open port {port}')


class Daemon:
    """ebusd on a simulated bus, driven through its command port like ebusctl does."""

    def __init__(self, ebusd: str, config_directory: str, bus_port: int, mqtt_port: int | None = None, mqtt_config: str | None = None):
        self.port = free_port()
        self.log_path = os.path.join(config_directory, 'ebusd.log')
        arguments = [ebusd, '--foreground', f'--device=127.0.0.1:{bus_port}', f'--configpath={config_directory}',
                     f'--port={self.port}', '--localhost', '--pollinterval=0', '--updatecheck=off',
                     # generous, because the simulated device can be slow on a busy machine
                     '--receivetimeout=100', '--acquiretimeout=100', '--acquireretries=10', '--sendretries=3']
        if mqtt_port:
            arguments += ['--mqtthost=127.0.0.1', f'--mqttport={mqtt_port}', f'--mqttint={mqtt_config}', '--mqttjson']
        self.log_file = open(self.log_path, 'w', encoding='utf-8')
        self.process = subprocess.Popen(arguments, stdout=self.log_file, stderr=subprocess.STDOUT)
        try:
            self.connection = wait_for_port(self.port, self.process, 'ebusd')
            deadline = time.monotonic() + 10
            while 'signal acquired' not in self.command_once('state'):
                if time.monotonic() > deadline:
                    raise RuntimeError('ebusd found no signal on the simulated bus')
                time.sleep(0.02)
        except Exception as error:
            self.stop()
            raise RuntimeError(f'{error}\n{self.log()[-2000:]}') from None

    TRANSIENT = ('ERR: no signal', 'ERR: SYN received', 'ERR: arbitration lost', 'ERR: wrong symbol received', 'ERR: bus acquire')

    def command(self, text: str) -> str:
        """Sends a command; repeats it when the bus had a hiccup, which happens when the machine is busy."""
        for _ in range(5):
            answer = self.command_once(text)
            if not answer.startswith(self.TRANSIENT):
                break
            deadline = time.monotonic() + 10
            while 'signal acquired' not in self.command_once('state') and time.monotonic() < deadline:
                time.sleep(0.1)
        return answer

    def command_once(self, text: str) -> str:
        self.connection.sendall(text.encode('utf-8') + b'\n')
        answer = b''
        while not answer.endswith(b'\n\n'):
            chunk = self.connection.recv(65536)
            if not chunk:
                raise RuntimeError(f'ebusd closed the connection during "{text}"\n{self.log()[-2000:]}')
            answer += chunk
        return answer.decode('utf-8', errors='replace').strip()

    def log(self) -> str:
        if not self.log_file.closed:
            self.log_file.flush()
        with open(self.log_path, encoding='utf-8', errors='replace') as file:
            return file.read()

    def stop(self) -> None:
        if getattr(self, 'connection', None):
            self.connection.close()
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log_file.close()
