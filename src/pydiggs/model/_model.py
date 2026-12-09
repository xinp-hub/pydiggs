# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""The :class:`Model` root: navigation, integrity checks and the JSON codec.

JSON is the dataclasses' fields in declaration order, written with ``ensure_ascii=False``
and ``allow_nan=False``, so one model always serialises to the same bytes.
:meth:`Model.from_dict` decodes by the classes' own type hints: there is one codec, and
the reader builds every model through it.
"""

from __future__ import annotations

import json
import types
from collections.abc import Callable, Iterator, Mapping
from dataclasses import MISSING, dataclass, field, fields, is_dataclass
from functools import cache
from importlib import resources
from typing import IO, Any, Final, Literal, Union, get_args, get_origin, get_type_hints

from pydiggs.findings._json import finding_entry
from pydiggs.findings.model import Finding
from pydiggs.model._nodes import (
    Associate,
    Component,
    DocumentInfo,
    Feature,
    LithologyLayer,
    Measurement,
    Node,
    Observation,
    Other,
    Project,
    Sample,
    SamplingActivity,
)
from pydiggs.model._values import CrsRef, Link, SourceInfo

__all__ = ["MODEL_SCHEMA_URL", "MODEL_SCHEMA_VERSION", "Model", "model_schema"]

#: Version of the diggs-model schema this release writes.
MODEL_SCHEMA_VERSION: Final = "1.0"
#: ``$id`` of that schema, published on the documentation site.
MODEL_SCHEMA_URL: Final = "https://xinp-hub.github.io/pydiggs/schemas/diggs-model-1.0.schema.json"
_SCHEMA_RESOURCE: Final = "diggs-model-1.0.schema.json"

Direction = Literal["out", "in", "both"]

#: The node collections of a model, in JSON order.
_COLLECTIONS: Final = (
    "projects",
    "associates",
    "features",
    "sampling_activities",
    "samples",
    "observations",
    "measurements",
    "others",
)


def model_schema() -> dict[str, Any]:
    """The packaged diggs-model JSON Schema, as a fresh dict."""
    text = resources.files("pydiggs.model").joinpath(_SCHEMA_RESOURCE).read_text("utf-8")
    return dict(json.loads(text))


@dataclass(frozen=True, slots=True, kw_only=True)
class Model:
    """Everything one DIGGS file describes, as a graph of nodes and links.

    Read one with :func:`pydiggs.read`. Nodes are grouped by what they are
    (``features``, ``samples``, ``measurements``, …), each tuple in document order;
    ``links`` holds every reference between them and ``notes`` what reading had to work
    around (findings, not a validity verdict).
    """

    schema_version: str
    tool: Mapping[str, str]
    source: SourceInfo
    complete: bool
    limits_hit: tuple[str, ...] = ()
    document: DocumentInfo | None = None
    projects: tuple[Project, ...] = ()
    associates: tuple[Associate, ...] = ()
    features: tuple[Feature, ...] = ()
    sampling_activities: tuple[SamplingActivity, ...] = ()
    samples: tuple[Sample, ...] = ()
    observations: tuple[Observation, ...] = ()
    measurements: tuple[Measurement, ...] = ()
    others: tuple[Other, ...] = ()
    crs: Mapping[str, CrsRef] = field(default_factory=lambda: types.MappingProxyType({}))
    links: tuple[Link, ...] = ()
    notes: tuple[Finding, ...] = ()
    _index: Mapping[str, Node] = field(
        init=False, repr=False, compare=False, default_factory=lambda: types.MappingProxyType({})
    )
    _by_xpath: Mapping[str, Node] = field(
        init=False, repr=False, compare=False, default_factory=lambda: types.MappingProxyType({})
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "tool", types.MappingProxyType(dict(self.tool)))
        object.__setattr__(self, "crs", types.MappingProxyType(dict(self.crs)))
        index: dict[str, Node] = {}
        by_xpath: dict[str, Node] = {}
        for node in self.nodes():
            if node.key in index:
                raise ValueError(f"duplicate node key {node.key!r}")
            index[node.key] = node
            by_xpath.setdefault(node.provenance.xpath, node)
        for link in self.links:
            if link.source not in index:
                raise ValueError(f"link source {link.source!r} is not a node")
            if link.target is not None and link.target not in index:
                raise ValueError(f"link target {link.target!r} is not a node")
        object.__setattr__(self, "_index", types.MappingProxyType(index))
        object.__setattr__(self, "_by_xpath", types.MappingProxyType(by_xpath))

    # --- navigation ---------------------------------------------------------------

    def nodes(self) -> Iterator[Node]:
        """Every node, each once.

        The document, each collection in order, lithology layers, then every nested
        :class:`Component` (depth first, in document order).
        """
        if self.document is not None:
            yield self.document
        for name in _COLLECTIONS:
            yield from getattr(self, name)
        for observation in self.observations:
            yield from observation.layers
        for node in self._holders():
            for component in _components_of(node):
                yield from _walk(component)

    def _holders(self) -> Iterator[Node]:
        yield from self.features
        for observation in self.observations:
            yield from observation.layers
        yield from self.measurements

    def get(self, key: str) -> Node | None:
        """The node with this key, or None."""
        return self._index.get(key)

    def related(
        self,
        node: Node | str,
        *,
        relation: str | None = None,
        direction: Direction = "out",
    ) -> tuple[Node, ...]:
        """Nodes linked to ``node``, in link order, each once.

        ``direction`` picks those it refers to (``out``), those that refer to it
        (``in``), or both; ``relation`` keeps only links of that relation.
        """
        key = node if isinstance(node, str) else node.key
        found: list[Node] = []
        seen: set[str] = set()
        for link in self.links:
            if relation is not None and link.relation != relation:
                continue
            other = None
            if direction in ("out", "both") and link.source == key:
                other = link.target
            if other is None and direction in ("in", "both") and link.target == key:
                other = link.source
            if other is not None and other not in seen:
                seen.add(other)
                found.append(self._index[other])
        return tuple(found)

    def owner_of(self, finding: Finding) -> Node | None:
        """The deepest node that contains the element a finding points at, or None."""
        xpath = finding.xpath
        while xpath:
            node = self._by_xpath.get(xpath)
            if node is not None:
                return node
            xpath = xpath.rpartition("/")[0]
        return None

    # --- JSON ---------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """The model as a diggs-model document (plain dicts and lists)."""
        body = _encode(self)
        return {"$schema": MODEL_SCHEMA_URL, **body}

    def to_json(self, indent: int | None = None) -> str:
        """The model as diggs-model JSON; the same model always gives the same text."""
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False, allow_nan=False)

    def write_json(self, fp: IO[str], indent: int | None = None) -> None:
        """Write :meth:`to_json` to a text stream."""
        fp.write(self.to_json(indent=indent))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Model:
        """Build a model from a diggs-model document; unknown fields are ignored.

        Raises:
            ValueError: the document does not have the model's shape, a node key
                repeats, a link names a node that is not there, or its
                ``schema_version`` has another major version.
        """
        if not isinstance(data, Mapping):
            raise ValueError("a diggs-model document is a JSON object")
        version = data.get("schema_version")
        if not isinstance(version, str) or not version.startswith("1."):
            raise ValueError(f"unsupported diggs-model schema_version {version!r}")
        model = _decode(cls, data, "$")
        if not isinstance(model, Model):  # pragma: no cover - _decode returns cls
            raise TypeError("decoder returned the wrong type")
        return model

    @classmethod
    def from_json(cls, text: str | bytes) -> Model:
        """Build a model from diggs-model JSON (see :meth:`from_dict`)."""
        return cls.from_dict(json.loads(text))


def _components_of(node: Node) -> tuple[Component, ...]:
    if isinstance(node, Feature):
        return node.construction + node.water_strikes
    if isinstance(node, LithologyLayer):
        return node.components
    if isinstance(node, Measurement) and node.procedure is not None:
        return node.procedure.components
    return ()


def _walk(component: Component) -> Iterator[Component]:
    yield component
    for child in component.components:
        yield from _walk(child)


# --- codec --------------------------------------------------------------------------


#: Values written to JSON as they are; checked by exact type, the commonest case.
_SCALARS: Final = frozenset({str, int, float, bool, type(None)})
_FINDING: Final = "finding"
_OTHER: Final = "other"
#: Per class: the dataclass fields to write, or _FINDING, or _OTHER. A model has a few
#: dozen classes and hundreds of thousands of values, so looking each class up once
#: instead of calling ``is_dataclass`` and ``fields`` per value is most of the speed.
_PLANS: dict[type, tuple[str, ...] | str] = {}


def _plan(kind: type) -> tuple[str, ...] | str:
    plan = _PLANS.get(kind)
    if plan is None:
        if issubclass(kind, Finding):
            plan = _FINDING
        elif is_dataclass(kind):
            plan = tuple(f.name for f in fields(kind) if not f.name.startswith("_"))
        else:
            plan = _OTHER
        _PLANS[kind] = plan  # the same answer every time, so a race only repeats work
    return plan


def _encode(value: Any) -> Any:
    kind = type(value)
    if kind in _SCALARS:
        return value
    if kind is tuple or kind is list:
        return [_encode(v) for v in value]
    plan = _plan(kind)
    if plan is _FINDING:
        return finding_entry(value)
    if plan is not _OTHER:
        return {name: _encode(getattr(value, name)) for name in plan}
    return _encode_other(value)


def _encode_other(value: Any) -> Any:
    """The rare values: tuple and list subclasses, mappings, enums, anything else."""
    if isinstance(value, tuple | list):
        return [_encode(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _encode(v) for k, v in value.items()}
    return value


def _finding(data: Any, where: Where) -> Finding:
    if not isinstance(data, Mapping):
        raise ValueError(f"{where}: a finding is an object")
    missing = [k for k in ("step", "rule_id", "severity", "message") if k not in data]
    if missing:
        raise ValueError(f"{where}: a finding needs {', '.join(missing)}")
    location = data.get("location") or {}
    if not isinstance(location, Mapping):
        raise ValueError(f"{where}.location: expected an object")
    try:
        return Finding(
            layer=data.get("layer", "native"),
            step=data["step"],
            rule_id=data["rule_id"],
            severity=data["severity"],
            message=data["message"],
            line=location.get("line"),
            column=location.get("column"),
            xpath=location.get("xpath"),
            gml_id=location.get("gml_id"),
        )
    except (TypeError, KeyError) as exc:
        raise ValueError(f"{where}: {exc}") from exc


class _Path:
    """Where a value sits (``$.features.name``), spelled out only if an error needs it.

    A model has hundreds of thousands of fields; formatting each path up front cost more
    than decoding the values.
    """

    __slots__ = ("name", "parent")

    def __init__(self, parent: Where, name: str) -> None:
        self.parent = parent
        self.name = name

    def __str__(self) -> str:
        return f"{self.parent}.{self.name}"


Where = str | _Path
Decoder = Callable[[Any, Where], Any]
#: A ``Mapping[K, V]`` has two type arguments.
_KEY_AND_VALUE: Final = 2


def _decode(tp: Any, value: Any, where: Where) -> Any:
    """Decode ``value`` as type ``tp`` (``where`` names the place in error messages)."""
    return _compile(tp)(value, where)


def _check(ok: bool, where: Where, expected: str) -> None:
    if not ok:
        raise ValueError(f"{where}: expected {expected}")


def _primitive(tp: Any) -> Decoder | None:  # noqa: PLR0911 - one return per primitive
    if tp is Any or tp is object:
        return lambda value, _where: value
    if tp is bool:

        def boolean(value: Any, where: Where) -> Any:
            _check(isinstance(value, bool), where, "a boolean")
            return value

        return boolean
    if tp is int:

        def integer(value: Any, where: Where) -> Any:
            _check(type(value) is int, where, "an integer")
            return value

        return integer
    if tp is float:

        def number(value: Any, where: Where) -> Any:
            _check(type(value) is float or type(value) is int, where, "a number")
            return float(value)

        return number
    if tp is str:

        def string(value: Any, where: Where) -> Any:
            _check(isinstance(value, str), where, "a string")
            return value

        return string
    if tp is Finding:
        return _finding
    return None


#: Plain JSON types a union may be made of and still take the fast path.
_PLAIN: Final = frozenset({bool, int, float, str})
#: The types each plain-union decoder passes through as they are (``NoneType`` when it
#: is nullable): an array of only those is decoded as a whole (see :func:`_sequence`).
_PASSED: Final[dict[Decoder, frozenset[type]]] = {}


def _plain_union(options: list[Any], nullable: bool) -> Decoder:
    """A union of plain types (a table cell): one type check, no trial decoding."""
    accepted = frozenset(options)
    widen = float in accepted and int not in accepted

    def plain(value: Any, where: Where) -> Any:
        kind = type(value)
        if kind in accepted:
            return value
        if value is None and nullable:
            return None
        if widen and kind is int:
            return float(value)
        raise ValueError(f"{where}: {value!r} is not one of {sorted(t.__name__ for t in accepted)}")

    _PASSED[plain] = accepted | {type(None)} if nullable else accepted
    return plain


def _union(tp: Any) -> Decoder:
    options = [o for o in get_args(tp) if o is not type(None)]
    nullable = len(options) < len(get_args(tp))
    if len(options) > 1 and all(o in _PLAIN for o in options):
        return _plain_union(options, nullable)
    decoders = [_compile(o) for o in options]
    single = decoders[0] if len(decoders) == 1 else None

    def union(value: Any, where: Where) -> Any:
        if value is None:
            _check(nullable, where, "a value, not null")
            return None
        if single is not None:
            return single(value, where)
        for decoder in decoders:
            try:
                return decoder(value, where)
            except (TypeError, ValueError, KeyError):
                continue
        raise ValueError(f"{where}: {value!r} is not a {tp}")

    return union


def _sequence(tp: Any) -> Decoder:
    item = _compile(get_args(tp)[0])
    passed = _PASSED.get(item)

    def sequence(value: Any, where: Where) -> Any:
        _check(isinstance(value, list | tuple), where, "an array")
        if passed is not None and passed.issuperset(map(type, value)):
            return tuple(value)  # a table column: each cell as it is, checked in one pass
        return tuple([item(v, where) for v in value])

    return sequence


def _mapping(tp: Any) -> Decoder:
    args = get_args(tp)
    item = _compile(args[1] if len(args) == _KEY_AND_VALUE else Any)

    def mapping(value: Any, where: Where) -> Any:
        _check(isinstance(value, Mapping), where, "an object")
        return types.MappingProxyType({str(k): item(v, where) for k, v in value.items()})

    return mapping


def _record(tp: type) -> Decoder:
    """A dataclass decoder; field decoders are compiled on first use (types recurse)."""
    plans: list[tuple[tuple[str, Decoder, bool], ...]] = []

    def record(value: Any, where: Where) -> Any:
        if not plans:
            hints = get_type_hints(tp)
            # Built whole, then published in one step: another thread decoding at the
            # same moment sees no plan or all of it, never a part (building twice is fine).
            # _compile only builds decoders, it never runs one, so a type that contains
            # itself is fine here.
            plans.append(
                tuple(
                    (
                        f.name,
                        _compile(hints[f.name]),
                        f.default is MISSING and f.default_factory is MISSING,
                    )
                    for f in fields(tp)
                    if f.init
                )
            )
        if not isinstance(value, Mapping):
            raise ValueError(f"{where}: expected an object for {tp.__name__}")
        kwargs: dict[str, Any] = {}
        for name, decoder, required in plans[0]:
            if name in value:
                kwargs[name] = decoder(value[name], _Path(where, name))
            elif required:
                raise ValueError(f"{where}: missing {name!r}")
        return tp(**kwargs)

    return record


@cache
def _compile(tp: Any) -> Decoder:
    """One decoder per type, built once from the type's hints."""
    primitive = _primitive(tp)
    if primitive is not None:
        return primitive
    origin = get_origin(tp)
    if origin in (Union, types.UnionType):
        return _union(tp)
    if origin is tuple:
        return _sequence(tp)
    if origin is Mapping or tp is Mapping or origin is dict:
        return _mapping(tp)
    if isinstance(tp, type) and is_dataclass(tp):
        return _record(tp)
    raise TypeError(f"no decoder for {tp!r}")  # pragma: no cover - a model bug


#: Every node class, by collection, for the reader and the schema reflection test.
NODE_CLASSES: Final[Mapping[str, type[Node]]] = types.MappingProxyType(
    {
        "document": DocumentInfo,
        "projects": Project,
        "associates": Associate,
        "features": Feature,
        "sampling_activities": SamplingActivity,
        "samples": Sample,
        "observations": Observation,
        "measurements": Measurement,
        "others": Other,
        "layers": LithologyLayer,
        "components": Component,
    }
)
