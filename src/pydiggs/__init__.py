# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""A Python package for Data Interchange for Geotechnical and Geoenvironmental Specialists (DIGGS).

This package provides tools for validating DIGGS instance files against:
1. XML Schema (XSD)
2. DIGGS Dictionary
3. Schematron Rules

For more information about DIGGS, visit: http://www.diggsml.org/
"""

from __future__ import annotations

from ._capabilities import (
    CAPABILITIES_SCHEMA_URL,
    CAPABILITIES_SCHEMA_VERSION,
    Capabilities,
    Operation,
    OptionSpec,
    capabilities,
    capabilities_schema,
)
from ._reader import read, read_bytes
from ._versions import VersionInfo, version_info
from ._write import write, write_bytes
from .detect import detect_diggs_version
from .errors import (
    DocumentError,
    InstanceReadError,
    ModelWriteError,
    PydiggsError,
    ResourceError,
    TablesError,
)
from .findings.export import (
    FINDINGS_SCHEMA_URL,
    FINDINGS_SCHEMA_VERSION,
    findings_document,
    findings_json,
    findings_schema,
)
from .findings.guidance import Guidance
from .findings.model import Finding, Report, Severity, Step
from .findings.rules import RuleInfo, explain_rule, rule_catalogue
from .findings.run import validate, validate_bytes, warm_up
from .model import MODEL_SCHEMA_URL, MODEL_SCHEMA_VERSION, Model, model_schema
from .pydiggs import validator

__author__ = """Xin Peng"""
__email__ = "xin_peng@outlook.com"
__version__ = "1.23.0"

# The adapters (pydiggs.server, pydiggs.sidecar, pydiggs.mcp_server) are never imported
# here: ``import pydiggs`` stays free of their dependencies (and of rich).
__all__ = [
    "CAPABILITIES_SCHEMA_URL",
    "CAPABILITIES_SCHEMA_VERSION",
    "FINDINGS_SCHEMA_URL",
    "FINDINGS_SCHEMA_VERSION",
    "MODEL_SCHEMA_URL",
    "MODEL_SCHEMA_VERSION",
    "Capabilities",
    "DocumentError",
    "Finding",
    "Guidance",
    "InstanceReadError",
    "Model",
    "ModelWriteError",
    "Operation",
    "OptionSpec",
    "PydiggsError",
    "Report",
    "ResourceError",
    "RuleInfo",
    "Severity",
    "Step",
    "TablesError",
    "VersionInfo",
    "capabilities",
    "capabilities_schema",
    "detect_diggs_version",
    "explain_rule",
    "findings_document",
    "findings_json",
    "findings_schema",
    "model_schema",
    "read",
    "read_bytes",
    "rule_catalogue",
    "validate",
    "validate_bytes",
    "validator",
    "version_info",
    "warm_up",
    "write",
    "write_bytes",
]
