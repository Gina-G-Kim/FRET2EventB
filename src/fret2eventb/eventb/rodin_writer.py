"""Serialisation of an Event-B model into a Rodin workspace project.

Rodin stores unchecked Event-B sources as XML documents whose element and
attribute names are the Rodin element-type identifiers declared by the
``org.eventb.core`` plug-in (``org.eventb.core.machineFile``,
``org.eventb.core.invariant`` and so on). Machines live in ``.bum`` files and
contexts in ``.buc`` files; the statically checked results (``.bcm``/``.bcc``),
the proof obligations (``.bpo``) and the proof status (``.bps``) are produced by
Rodin's own builder and are never written here.

Every element needs a ``name`` attribute that is unique among its siblings.
Rodin generates terse names from a private counter; this writer emits readable,
deterministic names instead so that a regenerated project produces a stable
diff.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .model import Context, Machine, Project

#: Rodin's default proof-obligation generation configuration.
CONFIGURATION = "org.eventb.core.fwd"

#: File format versions understood by current Rodin releases.
MACHINE_FILE_VERSION = "5"
CONTEXT_FILE_VERSION = "3"

_CORE = "org.eventb.core"

_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'

#: Eclipse project nature and builder that mark a directory as a Rodin project.
_RODIN_NATURE = "org.rodinp.core.rodinnature"
_RODIN_BUILDER = "org.rodinp.core.rodinbuilder"


class _NameAllocator:
    """Hands out unique Rodin element names within a single file."""

    def __init__(self) -> None:
        self._next = 0

    def take(self, prefix: str) -> str:
        self._next += 1
        return f"{prefix}{self._next}"


def _child(parent: ET.Element, element_type: str, names: _NameAllocator, prefix: str) -> ET.Element:
    return ET.SubElement(parent, f"{_CORE}.{element_type}", {"name": names.take(prefix)})


def _set_comment(element: ET.Element, comment: str) -> None:
    if comment:
        element.set(f"{_CORE}.comment", comment)


def _serialise(root: ET.Element) -> str:
    ET.indent(root, space="  ")
    return _XML_DECLARATION + ET.tostring(root, encoding="unicode") + "\n"


def render_context(context: Context) -> str:
    """Render a context as the XML content of a ``.buc`` file."""
    names = _NameAllocator()
    root = ET.Element(
        f"{_CORE}.contextFile",
        {f"{_CORE}.configuration": CONFIGURATION, "version": CONTEXT_FILE_VERSION},
    )
    _set_comment(root, context.comment)

    for target in context.extends:
        element = _child(root, "extendsContext", names, "ext")
        element.set(f"{_CORE}.target", target)

    for carrier_set in context.carrier_sets:
        element = _child(root, "carrierSet", names, "set")
        element.set(f"{_CORE}.identifier", carrier_set.identifier)
        _set_comment(element, carrier_set.comment)

    for constant in context.constants:
        element = _child(root, "constant", names, "cst")
        element.set(f"{_CORE}.identifier", constant.identifier)
        _set_comment(element, constant.comment)

    for axiom in context.axioms:
        element = _child(root, "axiom", names, "axm")
        element.set(f"{_CORE}.label", axiom.label)
        element.set(f"{_CORE}.predicate", axiom.predicate)
        if axiom.theorem:
            element.set(f"{_CORE}.theorem", "true")
        _set_comment(element, axiom.comment)

    return _serialise(root)


def render_machine(machine: Machine) -> str:
    """Render a machine as the XML content of a ``.bum`` file."""
    names = _NameAllocator()
    root = ET.Element(
        f"{_CORE}.machineFile",
        {f"{_CORE}.configuration": CONFIGURATION, "version": MACHINE_FILE_VERSION},
    )
    _set_comment(root, machine.comment)

    for target in machine.refines:
        element = _child(root, "refinesMachine", names, "ref")
        element.set(f"{_CORE}.target", target)

    for target in machine.sees:
        element = _child(root, "seesContext", names, "see")
        element.set(f"{_CORE}.target", target)

    for variable in machine.variables:
        element = _child(root, "variable", names, "var")
        element.set(f"{_CORE}.identifier", variable.identifier)
        _set_comment(element, variable.comment)

    for invariant in machine.invariants:
        element = _child(root, "invariant", names, "inv")
        element.set(f"{_CORE}.label", invariant.label)
        element.set(f"{_CORE}.predicate", invariant.predicate)
        if invariant.theorem:
            element.set(f"{_CORE}.theorem", "true")
        _set_comment(element, invariant.comment)

    if machine.variant is not None:
        element = _child(root, "variant", names, "vrt")
        element.set(f"{_CORE}.expression", machine.variant)

    for event in machine.events:
        event_element = _child(root, "event", names, "evt")
        event_element.set(f"{_CORE}.label", event.label)
        event_element.set(f"{_CORE}.convergence", str(event.convergence))
        event_element.set(f"{_CORE}.extended", "true" if event.extended else "false")
        _set_comment(event_element, event.comment)

        # Children of an event get their own name space; Rodin only requires
        # uniqueness among siblings.
        event_names = _NameAllocator()
        for parameter in event.parameters:
            element = _child(event_element, "parameter", event_names, "prm")
            element.set(f"{_CORE}.identifier", parameter.identifier)
            _set_comment(element, parameter.comment)

        for guard in event.guards:
            element = _child(event_element, "guard", event_names, "grd")
            element.set(f"{_CORE}.label", guard.label)
            element.set(f"{_CORE}.predicate", guard.predicate)
            if guard.theorem:
                element.set(f"{_CORE}.theorem", "true")
            _set_comment(element, guard.comment)

        for action in event.actions:
            element = _child(event_element, "action", event_names, "act")
            element.set(f"{_CORE}.label", action.label)
            element.set(f"{_CORE}.assignment", action.assignment)
            _set_comment(element, action.comment)

    return _serialise(root)


def render_project_descriptor(project_name: str) -> str:
    """Render the Eclipse ``.project`` descriptor for a Rodin project."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<projectDescription>\n"
        f"  <name>{project_name}</name>\n"
        "  <comment></comment>\n"
        "  <projects></projects>\n"
        "  <buildSpec>\n"
        "    <buildCommand>\n"
        f"      <name>{_RODIN_BUILDER}</name>\n"
        "      <arguments></arguments>\n"
        "    </buildCommand>\n"
        "  </buildSpec>\n"
        "  <natures>\n"
        f"    <nature>{_RODIN_NATURE}</nature>\n"
        "  </natures>\n"
        "</projectDescription>\n"
    )


def write_project(project: Project, destination: Path) -> Path:
    """Write ``project`` as a Rodin project directory under ``destination``.

    Returns the project directory, i.e. ``destination / project.name``.
    """
    project_dir = destination / project.name
    project_dir.mkdir(parents=True, exist_ok=True)

    (project_dir / ".project").write_text(
        render_project_descriptor(project.name), encoding="utf-8"
    )
    for context in project.contexts:
        (project_dir / f"{context.name}.buc").write_text(
            render_context(context), encoding="utf-8"
        )
    for machine in project.machines:
        (project_dir / f"{machine.name}.bum").write_text(
            render_machine(machine), encoding="utf-8"
        )
    return project_dir


def zip_project(project_dir: Path, archive_path: Path) -> Path:
    """Package a Rodin project directory into the ``.zip`` rodin-headless reads.

    The archive holds exactly one project root, with the project directory as
    the single top-level entry, which is the layout the headless toolchain
    expects.
    """
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    if archive_path.exists():
        archive_path.unlink()

    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(project_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(project_dir.parent).as_posix())
    return archive_path
