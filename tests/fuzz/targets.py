"""Exercise offline byte inputs and the conversions they feed."""

from pydiggs import (
    DocumentError,
    InstanceReadError,
    ags4,
    convert,
    diff,
    mapping,
    read_bytes,
    validate_bytes,
)

MAX_INPUT = 16_384


def exercise(data: bytes) -> None:
    """Use a selector byte so mutations can switch formats without using paths."""
    if not data or len(data) > MAX_INPUT:
        return
    payload = data[1:]
    match data[0] % 3:
        case 0:
            try:
                validate_bytes(payload, checks=["structure", "schema"], max_findings=64).to_json()
                model = read_bytes(payload)
            except (DocumentError, InstanceReadError):
                return
            diff.compare(model, model).to_json()
        case 1:
            try:
                table = ags4.read_bytes(payload)
            except (DocumentError, InstanceReadError):
                return
            ags4.dumps(table)
            result = convert.ags4_to_diggs(table, validate=False)
            # The converter's writer must produce a readable DIGGS document.
            read_bytes(result.xml)
        case 2:
            try:
                # load treats single-line strings as paths. Always supply TOML text.
                spec = mapping.load(payload.decode("utf-8") + "\n")
            except (UnicodeDecodeError, mapping.MappingError):
                return
            mapping.check(spec)
