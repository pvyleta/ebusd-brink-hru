"""Checks what ebusd announces to Home Assistant over MQTT, with the code of Home Assistant itself:
its schema for each discovered entity, its rules for device classes, and its template engine for the values.

Needs the `homeassistant` package (tests/requirements.txt). Without it only the checks that need no Home Assistant run.
"""

import asyncio
import importlib
import json
import re
import tempfile

DISCOVERY_TOPIC = re.compile(r'homeassistant/(\w+)/([^/]+)/config')


class Entity:
    def __init__(self, component: str, object_id: str, payload: dict):
        self.component = component
        self.object_id = object_id
        self.payload = payload

    @property
    def message(self) -> str | None:
        """The ebusd message behind the entity, from its topic PREFIX/CIRCUIT/NAME; None for the entities of ebusd itself."""
        parts = str(self.payload.get('state_topic', '')).split('/')
        return parts[2] if len(parts) == 3 and parts[1] != 'global' else None


def discovered(published: list[tuple[str, str]]) -> tuple[list[Entity], list[str]]:
    """The entities ebusd announced, and the announcements that are not JSON."""
    latest: dict[str, str] = {}
    for topic, payload in published:
        if DISCOVERY_TOPIC.fullmatch(topic):
            latest[topic] = payload
    entities, broken = [], []
    for topic, payload in latest.items():
        match = DISCOVERY_TOPIC.fullmatch(topic)
        try:
            entities.append(Entity(match.group(1), match.group(2), json.loads(payload)))
        except ValueError as error:
            broken.append(f'{topic}: not JSON ({error})')
    return entities, broken


def state_value(entity: Entity, states: dict[str, str]):
    """The value of an entity read straight from the JSON ebusd published, for templates of the form value_json["FIELD"].value."""
    match = re.fullmatch(r'\{\{\s*value_json\["(.*?)"\]\.value\s*\}\}', entity.payload.get('value_template', ''))
    payload = states.get(entity.payload.get('state_topic'))
    if not match or payload is None:
        return None
    try:
        return json.loads(payload)[match.group(1)]['value']
    except (ValueError, KeyError, TypeError):
        return None


class HomeAssistantRules:
    """Home Assistant's own code, without a running Home Assistant."""

    def __init__(self):
        from homeassistant.const import __version__
        from homeassistant.core import HomeAssistant
        self.version: str = __version__
        self.loop = asyncio.new_event_loop()
        self.directory = tempfile.TemporaryDirectory()

        async def create():
            return HomeAssistant(self.directory.name)
        self.hass = self.loop.run_until_complete(create())

    def schema_error(self, entity: Entity) -> str | None:
        try:
            module = importlib.import_module(f'homeassistant.components.mqtt.{entity.component}')
        except ImportError:
            return f'Home Assistant has no MQTT platform "{entity.component}"'

        async def validate():
            module.DISCOVERY_SCHEMA(dict(entity.payload))
        try:
            self.loop.run_until_complete(validate())
        except Exception as error:  # voluptuous.Invalid and whatever a validator raises
            return str(error)
        return None

    def class_errors(self, entity: Entity) -> list[str]:
        """Combinations the schema lets through but Home Assistant complains about once the entity exists."""
        errors = []
        device_class = entity.payload.get('device_class')
        unit = entity.payload.get('unit_of_measurement')
        state_class = entity.payload.get('state_class')
        if entity.component == 'sensor' and device_class and state_class:
            from homeassistant.components.sensor.const import DEVICE_CLASS_STATE_CLASSES
            allowed = {str(item.value) for item in DEVICE_CLASS_STATE_CLASSES.get(device_class, ())}
            if device_class in DEVICE_CLASS_STATE_CLASSES and state_class not in allowed:
                errors.append(f'state class "{state_class}" is not valid for device class "{device_class}" (valid: {", ".join(sorted(allowed)) or "none"})')
        if entity.component == 'number' and device_class:
            from homeassistant.components.number.const import DEVICE_CLASS_UNITS
            allowed_units = DEVICE_CLASS_UNITS.get(device_class)
            if allowed_units is not None and unit not in {str(item) if item is not None else None for item in allowed_units}:
                errors.append(f'unit "{unit}" is not valid for device class "{device_class}"')
        return errors

    def render(self, template: str, payload: str) -> str:
        from homeassistant.helpers.template import Template

        async def render():
            return Template(template, self.hass).async_render_with_possible_json_value(payload, error_value='')
        return str(self.loop.run_until_complete(render()))


_rules: HomeAssistantRules | None = None


def rules() -> HomeAssistantRules | None:
    """One per process; None when the homeassistant package is not installed."""
    global _rules
    if _rules is None:
        try:
            _rules = HomeAssistantRules()
        except ImportError:
            return None
    return _rules


def is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def check(published: list[tuple[str, str]]) -> tuple[list[tuple[str | None, str]], list[Entity]]:
    """Returns the problems as (message name, text) and the entities."""
    entities, broken = discovered(published)
    problems: list[tuple[str | None, str]] = [(None, text) for text in broken]
    states = dict(published)  # the last payload of each topic
    home_assistant = rules()

    unique_ids: dict[str, Entity] = {}
    names: dict[tuple, Entity] = {}
    for entity in entities:
        label = f'{entity.component} {entity.object_id}'
        payload = entity.payload
        unique_id = payload.get('unique_id')
        if unique_id in unique_ids:
            problems.append((entity.message, f'{label}: unique_id "{unique_id}" is also used by {unique_ids[unique_id].object_id}'))
        unique_ids[unique_id] = entity
        device = json.dumps(payload.get('device', {}).get('identifiers'))
        key = (device, entity.component, str(payload.get('name', '')).strip())
        if key in names:
            problems.append((entity.message, f'{label}: the name "{key[2]}" is also used by {names[key].object_id} of the same device'))
        names[key] = entity

        if home_assistant:
            error = home_assistant.schema_error(entity)
            if error:
                problems.append((entity.message, f'{label}: Home Assistant rejects the entity: {error}'))
                continue
            for error in home_assistant.class_errors(entity):
                problems.append((entity.message, f'{label}: {error}'))

        if entity.message is None:
            continue  # ebusd's own entities (version, uptime, ...) have no message to read
        state = states.get(payload.get('state_topic'))
        shown = ' '.join(state.split()) if state else state
        if state is None:
            problems.append((entity.message, f'{label}: nothing was published on {payload.get("state_topic")}'))
            continue
        if home_assistant and 'value_template' in payload:
            value = home_assistant.render(payload['value_template'], state)
        else:
            value = state_value(entity, states)
            value = '' if value is None else str(value)
        if value in ('', 'None', 'unknown'):
            problems.append((entity.message, f'{label}: the value template gives no value for {shown}'))
        elif entity.component in ('number', 'sensor') and (entity.component == 'number' or payload.get('state_class')
                                                           or payload.get('unit_of_measurement')) and not is_number(value):
            problems.append((entity.message, f'{label}: Home Assistant expects a number, the value is "{value}"'))
        elif entity.component == 'number' and not (float(payload.get('min', 1)) <= float(value) <= float(payload.get('max', 100))):
            # 1 and 100 are the limits Home Assistant uses when the entity gives none
            problems.append((entity.message, f'{label}: the value {value} is outside of the limits {payload.get("min", 1)}..{payload.get("max", 100)} '
                                             f'Home Assistant has for it'))
        elif 'options' in payload and value not in payload['options']:
            problems.append((entity.message, f'{label}: the value "{value}" is not one of the options'))
        elif entity.component in ('switch', 'binary_sensor') and value not in (payload.get('payload_on', 'ON'), payload.get('payload_off', 'OFF')):
            problems.append((entity.message, f'{label}: the value "{value}" is neither {payload.get("payload_on")} nor {payload.get("payload_off")}'))
    return problems, entities
