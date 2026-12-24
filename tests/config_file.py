"""One configuration file of the repository and what its place and name say about it."""

import glob
import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWN_DIR = 'ebusd-configuration-known-slave-address'
UNKNOWN_DIR = 'ebusd-configuration-unknown-slave-address'
REFERENCE_LANGUAGE = 'en'  # the simulated device is run against this language; the others are compared with it


class ConfigFile:
    def __init__(self, path: str, stands_for: str | None = None):
        """stands_for: for a changed copy outside of the repository, the path in the repository it is a copy of."""
        self.path = os.path.abspath(path)
        self.relative = os.path.relpath(os.path.abspath(stands_for or path), REPO).replace(os.sep, '/')
        parts = self.relative.split('/')
        if len(parts) != 3 or parts[0] not in (KNOWN_DIR, UNKNOWN_DIR):
            raise ValueError(f'{self.relative} is not a configuration file of this repository')
        self.known = parts[0] == KNOWN_DIR
        self.language = parts[1]
        self.name = parts[2]
        self.first_version: int | None = None
        self.last_version: int | None = None
        if self.known:
            match = re.fullmatch(r'[0-9a-f]{2}\.(\w+)\.csv', self.name)
        else:
            match = re.fullmatch(r'(\w+)\.(\d+)\.(\d+)(\.plus)?\.csv', self.name)
        if not match:
            raise ValueError(f'{self.relative}: the file name does not follow the naming of its directory')
        self.device: str = match.group(1)
        if not self.known:
            self.first_version = int(match.group(2))
            self.last_version = int(match.group(3))
        with open(self.path, encoding='utf-8') as file:
            self.lines = file.read().split('\n')

    def message_lines(self) -> dict[int, list[str]]:
        """Line number -> columns, for the lines that define a message."""
        result = {}
        for number, line in enumerate(self.lines, start=1):
            if not line.strip() or line.startswith('#') or line.startswith('*') or (number == 1 and line.startswith('type,')):
                continue
            result[number] = line.split(',')
        return result

    def line_of(self, write: bool, name: str, telegram_id: list[int] | None = None) -> int | None:
        """The line of a message, to point at it in a report."""
        wanted = ''.join(f'{byte:02x}' for byte in telegram_id) if telegram_id else None
        fallback = None
        for number, columns in self.message_lines().items():
            if len(columns) < 8 or columns[0].startswith('w') != write or columns[2] != name:
                continue
            if wanted is None or (columns[6] + columns[7]).lower() == wanted:
                return number
            fallback = fallback or number
        return fallback

    def twin(self, language: str) -> str:
        """The path of the same file in another language."""
        return os.path.join(REPO, self.relative.split('/')[0], language, self.name)


def all_files() -> list[ConfigFile]:
    paths = []
    for directory in (KNOWN_DIR, UNKNOWN_DIR):
        paths += glob.glob(os.path.join(REPO, directory, '*', '*.csv'))
    return [ConfigFile(path) for path in sorted(paths)]
