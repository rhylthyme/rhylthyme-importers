"""
Zwift Importer - Convert Zwift workout (``.zwo``) files to Rhylthyme programs.

A ``.zwo`` workout is an XML file the community documented: a
``<workout_file>`` with a ``<name>``, an optional ``<description>``, and a
``<workout>`` whose children each carry a duration in seconds. There is no API
key, no network and no schema owner to drift from, so everything here works
from the file alone.
"""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

from .base import BaseImporter, ImportResult, ImporterRegistry


# Step-name prefix per workout element, in the words a rider reads on the
# trainer, and whether the element carries a power target (a fraction of FTP).
_ELEMENTS: Dict[str, str] = {
    "Warmup": "Warm up",
    "Cooldown": "Cool down",
    "SteadyState": "Steady state",
    "Ramp": "Ramp",
    "IntervalsT": "Intervals",
    "FreeRide": "Free ride",
    "MaxEffort": "Max effort",
}

# The one machine a workout takes. One person rides one trainer; steps in one
# track never overlap anyway, and the constraint keeps a generated program from
# claiming two of them.
_TASK = "trainer"


class ZwiftFormatError(ValueError):
    """The file is not a Zwift workout."""


def _seconds(value: Optional[str], attribute: str) -> float:
    """A duration attribute in seconds: Zwift writes them as integers."""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise ZwiftFormatError(f"{attribute} is not a number of seconds: {value!r}")
    if seconds < 0:
        raise ZwiftFormatError(f"{attribute} is negative: {value!r}")
    return seconds


def _power(value: Optional[str]) -> Optional[float]:
    """A power target as a fraction of FTP (``0.85`` is 85%)."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _percent(power: Optional[float]) -> str:
    if power is None:
        return ""
    return f"{round(power * 100):g}% FTP"


def _minutes(seconds: float) -> str:
    """``600`` -> ``10 min``; ``90`` -> ``1:30``."""
    if seconds < 120:
        whole = int(seconds)
        return f"{whole} s" if seconds == whole else f"{seconds:g} s"
    total = int(round(seconds))
    minutes, remainder = divmod(total, 60)
    if remainder:
        return f"{minutes}:{remainder:02d}"
    return f"{minutes} min"


def _step_name(element: str, attributes: Dict[str, str]) -> str:
    """The step's name: what the element is and the effort it asks for."""
    prefix = _ELEMENTS[element]
    if element == "IntervalsT":
        repeat = int(float(attributes.get("Repeat", "1") or 1))
        on = _seconds(attributes.get("OnDuration"), "OnDuration")
        off = _seconds(attributes.get("OffDuration"), "OffDuration")
        name = f"{repeat} × {_minutes(on)}"
        if off:
            name += f" on / {_minutes(off)} off"
        return name
    detail = ""
    if element in ("Warmup", "Cooldown", "Ramp"):
        low = _power(attributes.get("PowerLow"))
        high = _power(attributes.get("PowerHigh"))
        if low is not None and high is not None:
            detail = f" ({_percent(low)}–{_percent(high)})"
        elif low is not None or high is not None:
            detail = f" ({_percent(low if low is not None else high)})"
    else:
        power = _power(attributes.get("Power"))
        if power is None:
            power = _power(attributes.get("FlatRoad"))
        if power is not None and element != "FreeRide":
            detail = f" ({_percent(power)})"
    return f"{prefix}{detail}"


def _step_description(element: str, attributes: Dict[str, str], seconds: float) -> str:
    """The element in a sentence, with every attribute that shaped the effort."""
    parts = [f"{_ELEMENTS[element]}, {_minutes(seconds)}."]
    if element == "IntervalsT":
        repeat = int(float(attributes.get("Repeat", "1") or 1))
        on = _seconds(attributes.get("OnDuration"), "OnDuration")
        off = _seconds(attributes.get("OffDuration"), "OffDuration")
        on_power = _percent(_power(attributes.get("OnPower")))
        off_power = _percent(_power(attributes.get("OffPower")))
        pattern = f"{repeat} × {_minutes(on)} on"
        if on_power:
            pattern += f" at {on_power}"
        if off:
            pattern += f", {_minutes(off)} off"
            if off_power:
                pattern += f" at {off_power}"
        parts.append(pattern + ".")
    elif element in ("Warmup", "Cooldown", "Ramp"):
        low = _power(attributes.get("PowerLow"))
        high = _power(attributes.get("PowerHigh"))
        if low is not None and high is not None:
            parts.append(f"Power ramps from {_percent(low)} to {_percent(high)}.")
    else:
        power = _percent(_power(attributes.get("Power")))
        if power:
            parts.append(f"Hold {power}.")
        if element == "FreeRide":
            parts.append("Ride at your own pace.")
    return " ".join(parts)


def _metadata(element: str, attributes: Dict[str, str], seconds: float) -> Dict[str, Any]:
    """What the element asked for, so nothing the import flattened is lost."""
    detail: Dict[str, Any] = {"element": element, "seconds": seconds}
    if element == "IntervalsT":
        repeat = attributes.get("Repeat")
        detail["repeat"] = int(float(repeat)) if repeat else 1
        for attribute in ("OnDuration", "OffDuration"):
            if attributes.get(attribute) is not None:
                detail[attribute[0].lower() + attribute[1:]] = _seconds(
                    attributes.get(attribute), attribute
                )
        for attribute in ("OnPower", "OffPower"):
            if _power(attributes.get(attribute)) is not None:
                detail[attribute[0].lower() + attribute[1:]] = _power(
                    attributes.get(attribute)
                )
    else:
        for attribute in ("Power", "PowerLow", "PowerHigh", "FlatRoad"):
            if _power(attributes.get(attribute)) is not None:
                detail[attribute[0].lower() + attribute[1:]] = _power(
                    attributes.get(attribute)
                )
    return detail


class ZwiftImporter(BaseImporter):
    """Import a Zwift ``.zwo`` workout as a fitness program."""

    name = "zwift"
    description = "Import a Zwift workout (.zwo) as a fitness program"
    supported_domains: List[str] = []  # files and pasted XML

    def __init__(self, allow_local_files: bool = False):
        # import_from_url() reads a LOCAL path: for the command line and for a
        # file this process wrote itself. Anything reachable from user input
        # passes the content to import_from_source() instead.
        self.allow_local_files = allow_local_files

    def can_import(self, url_or_query: str) -> bool:
        source = (url_or_query or "").strip()
        if source.lower().endswith(".zwo"):
            return True
        return source.startswith("<workout_file")

    def search(self, query: str) -> List[Dict[str, Any]]:
        return []

    def import_from_url(self, url: str, **_kwargs: Any) -> ImportResult:
        if not self.allow_local_files:
            return ImportResult(
                success=False,
                source_type="zwift",
                error="local files are not accepted here; pass the workout as text",
            )
        path = Path(url)
        if not path.exists():
            return ImportResult(
                success=False, source_type="zwift", error=f"no such file: {url}"
            )
        return self.import_from_source(path.read_text(encoding="utf-8-sig"), source_url=str(path))

    def import_from_source(
        self,
        source: str,
        *,
        source_url: str = "",
        title: str = "",
        **_kwargs: Any,
    ) -> ImportResult:
        """A ``.zwo`` workout as text: one fixed step per workout element."""
        text = (source or "").lstrip("\ufeff").strip()
        if not text:
            return ImportResult(
                success=False, source_type="zwift", error="Nothing to import."
            )
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            return ImportResult(
                success=False, source_type="zwift", error=f"Not valid XML: {exc}"
            )
        if root.tag != "workout_file":
            return ImportResult(
                success=False,
                source_type="zwift",
                error=f"Not a Zwift workout: the root element is <{root.tag}>, not <workout_file>.",
            )
        workout = root.find("workout")
        if workout is None:
            return ImportResult(
                success=False,
                source_type="zwift",
                error="The workout has no <workout> element.",
            )

        messages = self._messages(workout)
        steps: List[Dict[str, Any]] = []
        offset = 0.0
        try:
            for child in workout:
                if child.tag not in _ELEMENTS:
                    continue  # <textevent> and anything a newer Zwift adds
                seconds = self._duration(child)
                if seconds <= 0:
                    continue  # a zero-length element has no step to give
                step = {
                    "stepId": self._step_id(child.tag, len(steps) + 1),
                    "name": _step_name(child.tag, child.attrib),
                    "description": _step_description(child.tag, child.attrib, seconds),
                    "task": _TASK,
                    "duration": {"type": "fixed", "seconds": seconds},
                    "startTrigger": (
                        {"type": "programStart"}
                        if not steps
                        else {"type": "afterStep", "stepId": steps[-1]["stepId"]}
                    ),
                    "metadata": {"zwift": _metadata(child.tag, child.attrib, seconds)},
                }
                step["metadata"]["zwift"]["startSeconds"] = offset
                spoken = [
                    message for at, message in messages if offset <= at < offset + seconds
                ]
                if spoken:
                    step["description"] += " " + " ".join(spoken)
                offset += seconds
                steps.append(step)
        except ZwiftFormatError as exc:
            return ImportResult(success=False, source_type="zwift", error=str(exc))
        if not steps:
            return ImportResult(
                success=False,
                source_type="zwift",
                error="The workout has no timed elements to import.",
            )

        name = (root.findtext("name") or "").strip() or title.strip() or "Zwift workout"
        total = sum(step["duration"]["seconds"] for step in steps)
        description = (root.findtext("description") or "").strip()
        summary = f"Zwift workout: {len(steps)} steps, {_minutes(total)}."
        program = self.create_base_program(
            name=name,
            description=f"{description} {summary}".strip() if description else summary,
            environment_type="fitness",
            source_url=source_url,
            source_type="zwift",
        )
        program["schemaVersion"] = "0.3.0-alpha"
        program["tracks"] = [
            {"trackId": "workout", "name": "Workout", "steps": steps}
        ]
        program["resourceConstraints"] = [
            {"task": _TASK, "maxConcurrent": 1, "description": "Smart trainer"}
        ]
        meta: Dict[str, Any] = {"totalSeconds": total}
        for tag in ("author", "sportType", "category", "tags"):
            value = (root.findtext(tag) or "").strip()
            if value:
                meta[tag] = value
        program["metadata"]["zwift"] = meta
        return ImportResult(
            success=True, program=program, source_url=source_url, source_type="zwift"
        )

    @staticmethod
    def _duration(element: ET.Element) -> float:
        if element.tag == "IntervalsT":
            repeat = int(float(element.get("Repeat", "1") or 1))
            on = _seconds(element.get("OnDuration"), "OnDuration")
            off = _seconds(element.get("OffDuration"), "OffDuration")
            return repeat * (on + off)
        return _seconds(element.get("Duration"), "Duration")

    @staticmethod
    def _step_id(tag: str, index: int) -> str:
        """``SteadyState`` -> ``steady-state-3``: readable and unique."""
        words: List[str] = []
        current = ""
        for character in tag:
            if character.isupper() and current:
                words.append(current)
                current = character
            else:
                current += character
        if current:
            words.append(current)
        return f"{'-'.join(word.lower() for word in words)}-{index}"

    @staticmethod
    def _messages(workout: ET.Element) -> List[tuple]:
        """``(second, text)`` for each on-screen message, in workout time.

        The format puts ``<textevent>`` beside the workout elements; some
        writers nest it inside the element it belongs to, so any depth counts.
        """
        messages = []
        for event in workout.iter("textevent"):
            text = (event.get("message") or "").strip()
            if not text:
                continue
            try:
                at = float(event.get("timeoffset", "0") or 0)
            except ValueError:
                continue
            messages.append((at, text))
        return sorted(messages)


ImporterRegistry.register(ZwiftImporter())
