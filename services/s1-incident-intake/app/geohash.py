"""Pure-Python deterministic base32 geohash encoder.

Note: Intended to be lifted into a shared Python `libs/` package once one exists
in the ResQAnBeeX monorepo (currently `libs/schemas/src/python/models.py` is the
only Python file under `libs/`, with no shared package config).
"""

_BASE32_ALPHABET = "0123456789bcdefghjkmnpqrstuvwxyz"


def encode_geohash(latitude: float, longitude: float, precision: int = 7) -> str:
    """Encode WGS84 latitude/longitude into a deterministic base32 geohash string."""
    if not (-90.0 <= latitude <= 90.0):
        raise ValueError(f"latitude out of bounds [-90, 90]: {latitude}")
    if not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"longitude out of bounds [-180, 180]: {longitude}")
    if not (1 <= precision <= 12):
        raise ValueError(f"precision out of bounds [1, 12]: {precision}")

    lat_min, lat_max = -90.0, 90.0
    lon_min, lon_max = -180.0, 180.0
    geohash_chars: list[str] = []
    bits = 0
    char_index = 0
    even_bit = True

    while len(geohash_chars) < precision:
        if even_bit:
            mid = (lon_min + lon_max) / 2.0
            if longitude >= mid:
                char_index = (char_index << 1) | 1
                lon_min = mid
            else:
                char_index = char_index << 1
                lon_max = mid
        else:
            mid = (lat_min + lat_max) / 2.0
            if latitude >= mid:
                char_index = (char_index << 1) | 1
                lat_min = mid
            else:
                char_index = char_index << 1
                lat_max = mid

        even_bit = not even_bit
        bits += 1

        if bits == 5:
            geohash_chars.append(_BASE32_ALPHABET[char_index])
            bits = 0
            char_index = 0

    return "".join(geohash_chars)
