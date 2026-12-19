"""Read GGUF metadata without loading tensor weights."""
from pathlib import Path
import struct
import hashlib

# GGUF metadata value types
SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i",
           6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


class GGUFError(ValueError):
    pass


def inspect_gguf(path, *, tokenizer=False):
    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as f:
        def read(n):
            if n < 0 or n > size - f.tell():
                raise GGUFError("Truncated GGUF")
            data = f.read(n)
            if len(data) != n:
                raise GGUFError("Truncated GGUF")
            return data

        def number(fmt):
            return struct.unpack("<" + fmt, read(struct.calcsize("<" + fmt)))[0]

        def skip(n):
            if n < 0 or n > size - f.tell():
                raise GGUFError("Truncated GGUF")
            f.seek(n, 1)

        def string(keep=True):
            n = number("Q")
            if not keep:
                skip(n)
                return None
            if n > 16 * 1024 * 1024:
                raise GGUFError("Metadata string too large")
            return read(n).decode("utf-8", errors="replace")

        def value(kind, keep=False):
            if kind in SCALARS:
                return number(SCALARS[kind])
            if kind == 8:
                return string(keep)
            if kind == 9:
                element, count = number("I"), number("Q")
                if element in SCALARS:
                    skip(count * struct.calcsize("<" + SCALARS[element]))
                elif element == 8:
                    if count > (size - f.tell()) // 8:
                        raise GGUFError("Invalid string array length")
                    for _ in range(count):
                        string(False)
                else:
                    raise GGUFError(f"Unsupported array type {element}")
                return {"array_type": element, "count": count} if keep else None
            raise GGUFError(f"Unknown metadata type {kind}")

        if read(4) != b"GGUF":
            raise GGUFError("Not a GGUF file")
        version = number("I")
        if version not in (2, 3):
            raise GGUFError(f"Unsupported GGUF version {version}")
        tensors, count = number("Q"), number("Q")
        if count > (size - f.tell()) // 12:
            raise GGUFError("Invalid metadata count")
        meta = {}
        signatures = {}
        for _ in range(count):
            key = string()
            kind = number("I")
            keep = key.startswith("general.") or not key.startswith("tokenizer.")
            start = f.tell()
            result = value(kind, keep)
            if tokenizer and key.startswith("tokenizer.ggml."):
                end = f.tell()
                f.seek(start)
                digest = hashlib.sha256(struct.pack("<I", kind))
                while f.tell() < end:
                    digest.update(read(min(end - f.tell(), 1024 * 1024)))
                signatures[key] = digest.hexdigest()
            if keep:
                meta[key] = result
        return {"path": str(path.resolve()), "version": version, "size_bytes": size,
                "tensor_count": tensors, "architecture": meta.get("general.architecture"),
                "metadata": meta, **({"tokenizer": signatures} if tokenizer else {})}


def check_draft(target, draft):
    if Path(target).samefile(draft):
        raise GGUFError("Choose a separate draft model")
    a, b = [inspect_gguf(p, tokenizer=True)["tokenizer"] for p in (target, draft)]
    # Single-slot decoding never pads batches. Allow differing pad IDs only.
    for fields in (a, b):
        fields.pop("tokenizer.ggml.padding_token_id", None)
    if not {"tokenizer.ggml.tokens", "tokenizer.ggml.model"} <= a.keys() or a != b:
        raise GGUFError("Draft tokenizer differs or is incomplete. Omit --draft to use lookup only.")

