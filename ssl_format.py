"""Read and rebuild SnowRunner's S3DB script bundles and the SSLB modules inside them."""
from collections import defaultdict
from io import BytesIO
from struct import Struct


class Unsupported(ValueError):
    pass


def require(ok, why):
    """Stop before writing if the game data fails a compatibility check."""
    if not ok:
        raise Unsupported(why)


def unique(items, label):
    """Require exactly one match so the patcher never has to guess which item to edit."""
    matches = list(items)
    require(len(matches) == 1, f"Expected one {label}, found {len(matches)}")
    return matches[0]


def varint(value):
    """Encode an unsigned integer in the variable-length format used by SSL messages."""
    require(0 <= value < 2**64, "Invalid integer")
    result = bytearray()
    while value >= 128:
        result.append(128 | (value & 127))
        value >>= 7
    return bytes(result) + bytes([value])


def read_int(stream):
    """Read one variable-length integer from the stream."""
    value = 0
    for shift in range(0, 70, 7):
        byte = take(stream, 1)[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
    raise Unsupported("Bad varint")


def take(stream, size):
    """Read exactly the requested number of bytes and reject truncated input."""
    data = stream.read(size)
    require(len(data) == size, "Truncated SSL data")
    return data


def pb(raw):
    """Group protobuf values by field number, keeping repeated values in their original order."""
    stream = BytesIO(raw)
    fields = defaultdict(list)
    while stream.tell() < len(raw):
        tag, wire = divmod(read_int(stream), 8)
        require(tag and wire in (0, 1, 2, 5), "Unsupported SSL wire type")
        if wire == 0:
            value = read_int(stream)
        else:
            size = read_int(stream) if wire == 2 else {1: 8, 5: 4}[wire]
            value = take(stream, size)
        fields[tag].append(value)
    return fields


def one(fields, tag):
    """Return the single value expected for a protobuf field."""
    return unique(fields[tag], f"wire field {tag}")


def block(tag, data):
    """Encode a length-prefixed field such as a string or nested message."""
    return varint(tag * 8 + 2) + varint(len(data)) + data


def integer(tag, value):
    """Encode a protobuf field containing an unsigned integer."""
    return varint(tag * 8) + varint(value)


def rewrite(raw, tag, old, replacement):
    """Replace one matching field while leaving nested messages and unrelated bytes intact."""
    stream = BytesIO(raw)
    hits = []
    while stream.tell() < len(raw):
        start = stream.tell()
        number, wire = divmod(read_int(stream), 8)
        if wire == 0:
            read_int(stream)
        elif wire == 2:
            value = take(stream, read_int(stream))
            if number == tag and value == old:
                hits.append((start, stream.tell()))
        else:
            take(stream, {1: 8, 5: 4}[wire])
    a, b = unique(hits, f"editable wire field {tag}")
    return raw[:a] + replacement + raw[b:]


U32 = Struct("<I")
HEADER = Struct("<4sHHII")
S3DB = Struct("<4sHHHBIIB")


class Bundle:
    def __init__(self, blob):
        """Read the module directory and check each SSLB header against its recorded size."""
        stream = BytesIO(blob)
        self.header = take(stream, S3DB.size)
        magic, major, minor, variant, marker, count, kind, table = S3DB.unpack(self.header)
        require((magic, major, minor, variant, marker, kind, table) ==
                (b"S3DB", 1, 2, 1, 1, 2, 1), "Unsupported S3DB schema")
        require(0 < count <= len(blob) // HEADER.size, "Invalid module count")
        names = [take(stream, U32.unpack(take(stream, U32.size))[0]) for _ in range(count)]
        require(len(set(names)) == count, "Duplicate module names")
        require(take(stream, 1) == b"\x01", "Unknown length table")
        sizes = [U32.unpack(take(stream, U32.size))[0] for _ in names]
        self.modules = {}
        for name, length in zip(names, sizes):
            raw = take(stream, length)
            magic, a, b, _, size = HEADER.unpack_from(raw)
            require((magic, a, b) == (b"SSLB", 2, 2) and size == length - HEADER.size,
                    "Unknown SSLB header or length")
            self.modules[name] = raw
        require(not stream.read(1), "Unexpected bundle trailer")
        self.cache = {}

    def owner(self, cls):
        """Find and cache the module and definition for a named SSL class."""
        if cls not in self.cache:
            token = block(6, cls.encode())
            found = []
            for name, raw in self.modules.items():
                if token not in raw:
                    continue
                data = pb(raw[HEADER.size:])
                for definition in data[7]:
                    if data[6][one(pb(definition), 1)] == cls.encode():
                        found.append(Class(self, name, data, definition))
            self.cache[cls] = unique(found, cls)
        return self.cache[cls]

    def render(self):
        """Rebuild the size table and read the bundle back to verify every module."""
        parts = [self.header]
        parts.extend(U32.pack(len(name)) + name for name in self.modules)
        parts.append(b"\x01")
        parts.extend(U32.pack(len(data)) for data in self.modules.values())
        parts.extend(self.modules.values())
        result = b"".join(parts)
        require(Bundle(result).modules == self.modules, "SSLB round trip failed")
        return result


class Class:
    def __init__(self, bundle, name, data, definition):
        """Link a class definition to its module's strings and member metadata."""
        self.bundle, self.name = bundle, name
        self.data, self.definition = data, definition
        self.strings = data[6]
        self.members = [pb(x) for x in pb(definition)[3]]

    def member(self, name):
        """Find a field or method by its name in the module's string table."""
        return unique((m for m in self.members if self.strings[one(m, 1)] == name.encode()), name)

    def slot(self, name, kinds=(1, 2)):
        """Resolve a member's runtime slot and check that it belongs to the expected member."""
        member = self.member(name)
        kind = one(member, 3)
        require(kind in kinds, f"Changed member type: {name}")
        if kind in (1, 2):
            entry = pb(self.data[8][one(member, 4)])
            signature = pb(one(entry, 2))
            require(self.strings[one(signature, 1)] == name.encode(), f"Wrong binding: {name}")
        slot = one(member, 2)
        require(sum(one(m, 2) == slot for m in self.members) == 1, f"Ambiguous slot: {name}")
        return slot

    def checked_call(self, name, nargs=0):
        """Resolve a method slot only if the argument count still matches the patch."""
        slot = self.slot(name)
        entry = pb(self.data[8][one(self.member(name), 4)])
        require(len(pb(one(entry, 2))[2]) == nargs, f"Changed argument count: {name}")
        return slot

    def field(self, name):
        """Look up the slot used to read or write a class field."""
        return self.slot(name, (4, 5))

    def global_id(self, name):
        """Find the call ID of a global function imported by this module."""
        imports = pb(one(self.data, 4))
        return unique((one(r, 3) for r in map(pb, imports[2])
                       if self.strings[one(r, 1)] == name.encode()), name)

    def method(self, name):
        """Load a method's bytecode through its entry in the class definition."""
        self.slot(name)
        raw = self.data[8][one(self.member(name), 4)]
        return Method(self, name, raw)

    def replace(self, tag, old, replacement):
        """Edit one module field and update the payload size in the SSLB header."""
        raw = self.bundle.modules[self.name]
        payload = rewrite(raw[HEADER.size:], tag, old, replacement)
        # Preserve the module metadata word. Only the serialized size changes.
        self.bundle.modules[self.name] = HEADER.pack(*HEADER.unpack_from(raw)[:-1], len(payload)) + payload


JUMPS = {22, 23, 24, 25, 26}


class Method:
    def __init__(self, cls, name, raw):
        """Decode a method's arguments, constants and bytecode into editable instructions."""
        self.cls, self.name, self.raw = cls, name, raw
        fields = pb(raw)
        signature = pb(one(fields, 2))
        require(cls.strings[one(signature, 1)] == name.encode(), f"Wrong method: {name}")
        self.args = [cls.strings[one(pb(arg), 1)] for arg in signature[2]]
        self.constants = fields[4]
        self.code = one(fields, 5)
        ins = pb(self.code)
        require(set(ins) == {1}, f"Unknown instruction data: {name}")
        self.ops = [(w & 255, (w >> 8) - (1 << 23)) for w in ins[1]]
        self.check(self.ops)

    def check(self, ops):
        """Check the return instruction, operand ranges and jump destinations."""
        require(bool(ops) and ops[-1][0] in (18, 19), f"Invalid return: {self.name}")
        for op, arg in ops:
            require(0 < op <= 71 and -(1 << 23) <= arg < (1 << 23), self.name)
            if op in JUMPS:
                require(0 <= arg <= len(ops), f"Invalid jump: {self.name}")

    def literal(self, value):
        """Find a string's index in this method's constant table."""
        return unique((i for i, c in enumerate(map(pb, self.constants))
                       if c[1] == [4] and self.cls.strings[one(c, 5)] == value.encode()), value)

    def save(self, ops, extra=()):
        """Encode the edited instructions and any new constants back into the module."""
        self.check(ops)
        data = b"".join(integer(1, ((arg + (1 << 23)) << 8) | op) for op, arg in ops)
        fields = b"".join(block(4, c) for c in extra) + block(5, data)
        updated = rewrite(self.raw, 5, self.code, fields)
        self.cls.replace(8, self.raw, block(8, updated))
        return updated


def locate(ops, pattern, label):
    """Find one instruction sequence, treating None as a wildcard for an operand."""
    return unique((i for i in range(len(ops) - len(pattern) + 1)
                   if all(x == op and (y is None or y == arg)
                          for (x, y), (op, arg) in zip(pattern, ops[i:]))), label)


def insert(ops, pos, addition):
    """Insert instructions and redirect existing jumps so they still reach the original code."""
    moved = [(op, arg + len(addition) if op in JUMPS and arg >= pos else arg)
             for op, arg in ops]
    return moved[:pos] + addition + moved[pos:]
