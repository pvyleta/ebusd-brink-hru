#!/usr/bin/env python3
"""Checks the configuration files of this repository with a real ebusd.

  python3 tests/check.py --ebusd /path/to/ebusd [FILE ...]

1. Every file is read by ebusd, with --checkconfig and the way a running ebusd reads it. No error, and no message lost.
2. Every file in another language holds the same messages as its English twin.
3. Every English file is run against a simulated Brink device (tests/brink_unit.py): each message is read and written
   through a simulated bus, and the result is compared with what the Brink Service Tool says about the device.
4. What ebusd then announces to Home Assistant with ebusd-mqtt/mqtt-hassio.cfg is checked with Home Assistant's own code.

Findings listed in tests/known_issues.txt are reported but do not fail the run. See tests/README.md.
"""

import argparse
import concurrent.futures
import fnmatch
import multiprocessing
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ebusd_process  # noqa: E402
import ha_check  # noqa: E402
import unit_check  # noqa: E402
from config_file import REFERENCE_LANGUAGE, REPO, ConfigFile, all_files  # noqa: E402
from unit_check import MQTT_CONFIG, UnitCheck  # noqa: E402

KNOWN_ISSUES = os.path.join(REPO, 'tests', 'known_issues.txt')


class Finding:
    def __init__(self, file: str, line: int | None, text: str):
        self.file = file
        self.line = line
        self.text = text
        self.known = False

    def __str__(self) -> str:
        return f'{self.file}{f":{self.line}" if self.line else ""}: {self.text}'


def shape(messages: list[dict]) -> dict[tuple, tuple]:
    """What must be the same in every language: everything but names and comments. The order differs, so by telegram."""
    result = {}
    for message in messages:
        fields = tuple((field['slave'], field['type'], field['length'], field.get('divisor'), tuple(sorted(field.get('values', {}))),
                        field.get('unit'), field.get('range'), field.get('min'), field.get('max'), field.get('step'))
                       for field in message['fielddefs'])
        result[(message['write'], message['passive'], message['zz'], tuple(message['id']))] = (fields, message)
    return result


def load_file(arguments) -> tuple[ConfigFile, list[tuple[int | None, str]], list[dict] | None]:
    """Step 1 for one file: (file, problems as (line, text), messages)."""
    ebusd, config = arguments
    loaded = ebusd_process.load(ebusd, config.path)
    problems = list(loaded.errors)
    expected = len(config.message_lines())
    if loaded.found is not None and loaded.found != expected:
        problems.append((None, f'the file defines {expected} messages, ebusd found {loaded.found}'))
    return config, problems, loaded.messages


def language_problems(config: ConfigFile, own_messages: list[dict], reference_messages: list[dict]) -> list[tuple[int | None, str]]:
    """Step 2 for one file."""
    problems: list[tuple[int | None, str]] = []
    own, reference = shape(own_messages), shape(reference_messages)
    for key in sorted(set(own) | set(reference)):
        telegram = bytes(key[3]).hex()
        if key not in own:
            problems.append((None, f'telegram {telegram} of the {REFERENCE_LANGUAGE} file ({reference[key][1]["name"]}) is missing'))
            continue
        message = own[key][1]
        if key not in reference:
            text = f'telegram {telegram} is not in the {REFERENCE_LANGUAGE} file'
        elif own[key][0] != reference[key][0]:
            text = f'differs from the {REFERENCE_LANGUAGE} file ({reference[key][1]["name"]}) in more than names and comments'
        else:
            continue
        line = config.line_of(message['write'], message['name'], message['id'])
        problems.append((line, f'{"w" if message["write"] else "r"} {message["name"]}: {text}'))
    return problems


def simulate(arguments) -> tuple[ConfigFile, list[tuple[int | None, str]], dict, int]:
    """Steps 3 and 4 for one file: (file, problems, counts, Home Assistant entities)."""
    ebusd, version, config, messages, with_mqtt, mqtt_config = arguments
    check = UnitCheck(ebusd, version, config, messages, with_mqtt, mqtt_config)
    check.run()
    problems = [(problem.line, problem.text) for problem in check.problems]
    entities = 0
    if with_mqtt and check.published:
        home_assistant, found = ha_check.check(check.published)
        entities = sum(1 for entity in found if entity.message)
        for message, text in home_assistant:
            line = (config.line_of(False, message) or config.line_of(True, message)) if message else None
            problems.append((line, f'Home Assistant: {text}'))
        if entities == 0:
            problems.append((None, 'Home Assistant: ebusd announced no entity for this file'))
    return config, problems, check.counts, entities


def share_bus_time(busy) -> None:
    """Runs in each worker process."""
    unit_check.BUSY = busy


class KnownIssue:
    """A line of the known issues file: FILE-PATTERN :: TEXT, or FILE-PATTERN :: TEXT :: ebusd VERSION for one version only.
    A finding is known when its file matches the pattern and it contains the text."""

    def __init__(self, line: str, number: int, source: str):
        parts = [part.strip() for part in line.split(' :: ')]
        if len(parts) not in (2, 3) or (len(parts) == 3 and not re.fullmatch(r'ebusd \d+\.\d+', parts[2])):
            raise SystemExit(f'{source}:{number}: expected "FILE-PATTERN :: TEXT" or "FILE-PATTERN :: TEXT :: ebusd VERSION"')
        self.pattern, self.text = parts[0], parts[1]
        self.only = parts[2] if len(parts) == 3 else None
        self.number = number
        self.used = False

    def covers(self, finding: Finding, ebusd_name: str) -> bool:
        return self.only in (None, ebusd_name) and fnmatch.fnmatch(finding.file, self.pattern) and self.text in finding.text


def read_known_issues(path: str) -> list[KnownIssue]:
    known = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as file:
            for number, line in enumerate(file, start=1):
                if line.strip() and not line.startswith('#'):
                    known.append(KnownIssue(line.strip(), number, path))
    return known


def generalized(text: str) -> str:
    """A finding without what differs from file to file, to group the same finding of many files."""
    text = re.sub(r'^([rw]) \S+: ', r'\1 <message>: ', text)
    text = re.sub(r'\bebusd_\w+', '<entity>', text)
    text = re.sub(r'"[^"]*"', '"..."', text)
    return re.sub(r'(?<![\w.])-?\d+(\.\d+)?(?![\w])', 'N', text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ebusd', required=True, help='the ebusd binary to check with (tests/build_ebusd.sh builds one)')
    parser.add_argument('--jobs', type=int, default=3 * (os.cpu_count() or 2),
                        help='simulated devices running at once; most of their time is waiting for ebusd [3 per CPU]')
    parser.add_argument('--no-unit', action='store_true', help='only load the files, no simulated device')
    parser.add_argument('--no-mqtt', action='store_true', help='no MQTT broker and no Home Assistant checks')
    parser.add_argument('--require-ha', action='store_true', help='fail when the homeassistant package is missing instead of skipping its checks')
    parser.add_argument('--known-issues', default=KNOWN_ISSUES, help='findings that do not fail the run [tests/known_issues.txt]')
    parser.add_argument('files', nargs='*', help='check only these files [all]')
    options = parser.parse_args()

    ebusd = os.path.abspath(options.ebusd)
    version = ebusd_process.version(ebusd)
    name = f'ebusd {version[0]}.{version[1]}'
    with_mqtt = not options.no_mqtt and not options.no_unit
    if with_mqtt and not (shutil.which('mosquitto') and shutil.which('mosquitto_sub') and shutil.which('mosquitto_pub')):
        raise SystemExit('mosquitto, mosquitto_sub and mosquitto_pub are needed (packages mosquitto and mosquitto-clients), or use --no-mqtt')
    home_assistant = ha_check.rules() if with_mqtt else None
    if with_mqtt and home_assistant is None:
        if options.require_ha:
            raise SystemExit('the homeassistant package is missing: pip install -r tests/requirements.txt')
        print('NOTE: the homeassistant package is not installed, so entities are not checked against its schema '
              '(pip install -r tests/requirements.txt)')

    files = [ConfigFile(path) for path in options.files] if options.files else all_files()
    findings: list[Finding] = []

    # 1. load
    messages: dict[str, list[dict] | None] = {}
    unloadable: set[str] = set()
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        for config, problems, loaded in pool.map(load_file, [(ebusd, config) for config in files]):
            messages[config.path] = loaded
            if problems or loaded is None:
                unloadable.add(config.path)
            findings += [Finding(config.relative, line, text) for line, text in problems]
    print(f'{name}: read {len(files)} files, {len(unloadable)} with errors', flush=True)

    # 2. languages
    compared = 0
    for config in files:
        if config.language == REFERENCE_LANGUAGE or config.path in unloadable:
            continue
        twin = config.twin(REFERENCE_LANGUAGE)
        if not os.path.exists(twin):
            findings.append(Finding(config.relative, None, f'there is no {REFERENCE_LANGUAGE} file of this name to compare it with'))
            continue
        if twin not in messages:
            _, problems, messages[twin] = load_file((ebusd, ConfigFile(twin)))
            if problems:
                unloadable.add(twin)
        if twin in unloadable:
            continue
        compared += 1
        findings += [Finding(config.relative, line, text) for line, text in language_problems(config, messages[config.path], messages[twin])]
    print(f'{name}: compared {compared} files with their {REFERENCE_LANGUAGE} twin', flush=True)

    # 3. and 4. simulated device and Home Assistant
    totals = {'files': 0, 'reads': 0, 'writes': 0, 'refused': 0, 'mqtt writes': 0, 'entities': 0}
    if not options.no_unit:
        tasks = [(ebusd, version, config, messages[config.path], with_mqtt, MQTT_CONFIG) for config in files
                 if config.language == REFERENCE_LANGUAGE and config.path not in unloadable]
        busy = multiprocessing.BoundedSemaphore(os.cpu_count() or 2)
        with concurrent.futures.ProcessPoolExecutor(max(1, min(options.jobs, len(tasks) or 1)), initializer=share_bus_time,
                                                    initargs=(busy,)) as pool:
            for config, problems, counts, entities in pool.map(simulate, tasks):
                findings += [Finding(config.relative, line, text) for line, text in problems]
                totals['files'] += 1
                totals['entities'] += entities
                for key, value in counts.items():
                    totals[key] += value
        print(f'{name}: simulated a device for {totals["files"]} files: {totals["reads"]} reads, {totals["writes"]} writes, '
              f'{totals["refused"]} writes out of the limits' + (f', {totals["entities"]} Home Assistant entities, '
              f'{totals["mqtt writes"]} of them set over MQTT' if with_mqtt else ''), flush=True)

    # report
    known = read_known_issues(options.known_issues)
    for finding in findings:
        for issue in known:
            if issue.covers(finding, name):
                finding.known = issue.used = True
                break
    new = [finding for finding in findings if not finding.known]
    in_github = os.environ.get('GITHUB_ACTIONS') == 'true'
    for finding in sorted(new, key=lambda finding: (finding.file, finding.line or 0)):
        print(f'FAIL {finding}')
    if in_github:
        for finding in sorted(new, key=lambda finding: (finding.file, finding.line or 0))[:30]:
            text = finding.text.replace('%', '%25').replace('\r', '').replace('\n', '%0A')
            print(f'::error file={finding.file}{f",line={finding.line}" if finding.line else ""},title={name}::{text}')

    summary = [f'### {name}', '']
    summary.append(f'{len(files)} files read, {compared} compared with their {REFERENCE_LANGUAGE} twin' + (
        '' if options.no_unit else f', {totals["files"]} run against a simulated device ({totals["reads"]} reads, {totals["writes"]} writes, '
        f'{totals["refused"]} writes out of the limits' + (f', {totals["entities"]} Home Assistant entities' if with_mqtt else '') + ')') + '.')
    if with_mqtt:
        summary.append(f'Home Assistant rules: {"version " + home_assistant.version if home_assistant else "not installed, schema not checked"}.')
    for title, group in (('New findings', new), ('Known findings (tests/known_issues.txt)', [finding for finding in findings if finding.known])):
        grouped: dict[str, list[Finding]] = {}
        for finding in group:
            grouped.setdefault(generalized(finding.text), []).append(finding)
        summary += ['', f'**{title}: {len(group)}**', '']
        for text, same in sorted(grouped.items(), key=lambda item: -len(item[1])):
            files_of = sorted({finding.file for finding in same})
            summary.append(f'- {len(same)} in {len(files_of)} files, e.g. `{same[0]}`')
    unused = [issue for issue in known if not issue.used and issue.only in (None, name)]
    if unused and not options.files and not options.no_unit and with_mqtt:
        summary += ['', 'Lines of tests/known_issues.txt that matched nothing with this ebusd (remove them once that holds for every version):', '']
        summary += [f'- line {issue.number}: `{issue.pattern} :: {issue.text}`' for issue in unused]
    print('\n' + '\n'.join(summary))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as file:
            file.write('\n'.join(summary) + '\n\n')
    print(f'\n{name}: {"FAILED, " + str(len(new)) + " new findings" if new else "passed"}')
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
