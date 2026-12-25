"""Deterministic unit ID synthesis and parsing (4-digit zero-padded 1-based index)."""


def synthesize_unit_id(base_id: str, unit_type: str, unit_subtype: str, index: int) -> str:
    """Format a unit ID as `{base_id}:{unit_type}:{unit_subtype}:{index:04d}`."""
    if index < 1 or index > 9999:
        raise ValueError(f"unit_index must be in 1..9999, got {index}")
    return f"{base_id}:{unit_type}:{unit_subtype}:{index:04d}"


def parse_unit_id(unit_id: str) -> tuple[str, str, str, int]:
    """Inverse of synthesize_unit_id()."""
    parts = unit_id.split(":")
    if len(parts) != 4:
        raise ValueError(f"Invalid unit_id format: {unit_id!r}")
    base_id, unit_type, unit_subtype, idx_raw = parts
    return base_id, unit_type, unit_subtype, int(idx_raw)
