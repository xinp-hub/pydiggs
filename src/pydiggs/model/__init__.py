# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""diggs-model: the normalised, version-agnostic model of one DIGGS file.

:func:`pydiggs.read` returns a :class:`Model`. This module holds its node and value
classes. It is pure: no I/O and no XML. diggs-model 1.0 is stable from pyDIGGS 1.7.0
and changes only as https://xinp-hub.github.io/pydiggs/model/#versioning describes.
"""

from pydiggs.model._model import MODEL_SCHEMA_URL, MODEL_SCHEMA_VERSION, Model, model_schema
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
    Procedure,
    Project,
    Sample,
    SamplingActivity,
)
from pydiggs.model._values import (
    Code,
    Column,
    CrsComponent,
    CrsRef,
    Domain,
    ExtraNode,
    FieldLocation,
    Geographic,
    Interval,
    Link,
    Param,
    Position,
    Provenance,
    Quantity,
    ResultTable,
    SiValue,
    SourceInfo,
    TimeSpan,
)

__all__ = [
    "MODEL_SCHEMA_URL",
    "MODEL_SCHEMA_VERSION",
    "Associate",
    "Code",
    "Column",
    "Component",
    "CrsComponent",
    "CrsRef",
    "DocumentInfo",
    "Domain",
    "ExtraNode",
    "Feature",
    "FieldLocation",
    "Geographic",
    "Interval",
    "Link",
    "LithologyLayer",
    "Measurement",
    "Model",
    "Node",
    "Observation",
    "Other",
    "Param",
    "Position",
    "Procedure",
    "Project",
    "Provenance",
    "Quantity",
    "ResultTable",
    "Sample",
    "SamplingActivity",
    "SiValue",
    "SourceInfo",
    "TimeSpan",
    "model_schema",
]
