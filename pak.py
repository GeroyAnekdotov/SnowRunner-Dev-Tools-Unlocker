"""Update the Release SSL bundle in a SnowRunner PAK while preserving the other files."""
import re
import zlib
from io import BytesIO
from struct import Struct
from zipfile import ZipFile, ZIP_DEFLATED

from ssl_format import require, unique
from unlock import transform

LOCAL = Struct("<4s5H3I2H")
CENTRAL = Struct("<4s6H3I5H2I")
END = Struct("<4s4H2IH")
ALIGNMENT = 4096


def matches(archive):
    """Find Release SSL bundles using either slash style found in ZIP paths."""
    return [i for i in archive.infolist()
            if re.fullmatch(r"(?:.*/)?[^/]*release\.sslbundle",
                            i.orig_filename.replace("\\", "/"), re.I)]


def prepare(raw):
    """Build and verify a patched PAK in memory, or return None if already installed."""
    with ZipFile(BytesIO(raw)) as archive:
        target = unique(matches(archive), "Release SSL bundle")
        require(len(set(archive.namelist())) == len(archive.infolist()), "Duplicate PAK entries")
        require(archive.testzip() is None, "Source PAK CRC failure")
        data = transform(archive.read(target))
        if data is None:
            return None
        require(target.compress_type == ZIP_DEFLATED and not target.flag_bits & 9,
                "Unsupported ZIP compression or flags")
        encoder = zlib.compressobj(9, zlib.DEFLATED, -15)
        compressed = encoder.compress(data) + encoder.flush()
        h = target.header_offset
        local = list(LOCAL.unpack_from(raw, h))
        require(local[0] == b"PK\x03\x04" and local[6:9] ==
                [target.CRC, target.compress_size, target.file_size], "Local header mismatch")
        start = h + LOCAL.size + sum(local[-2:])
        local[6:9] = [zlib.crc32(data), len(compressed), len(data)]
        out = bytearray(raw[:start])
        LOCAL.pack_into(out, h, *local)
        out.extend(compressed)
        out.extend(raw[start+target.compress_size:archive.start_dir])
        directory = len(out)
        pos = archive.start_dir
        for item in archive.infolist():
            row = list(CENTRAL.unpack_from(raw, pos))
            require(row[0] == b"PK\x01\x02" and row[-1] == item.header_offset and
                    row[7:10] == [item.CRC, item.compress_size, item.file_size],
                    "Unsupported central directory or ZIP64")
            if item is target:
                row[7:10] = local[6:9]
            elif item.header_offset > h:
                row[-1] += len(compressed) - target.compress_size
            out.extend(CENTRAL.pack(*row))
            pos += CENTRAL.size
            size = sum(row[10:13])
            out.extend(raw[pos:pos+size])
            pos += size
        end = list(END.unpack_from(raw, pos))
        require(end[:5] == [b"PK\x05\x06", 0, 0, len(archive.infolist()), len(archive.infolist())]
                and end[5:7] == [pos-archive.start_dir, archive.start_dir], "Unsupported ZIP footer")
        end[6] = directory
        out.extend(END.pack(*end))
        pos += END.size
        out.extend(raw[pos:pos+end[-1]])
        tail = raw[pos+end[-1]:]
        require(not any(tail) and len(tail) < ALIGNMENT, "Unknown PAK trailer")
        if tail or len(raw) % ALIGNMENT == 0:
            require(len(raw) % ALIGNMENT == 0, "Unknown PAK alignment")
            out.extend(bytes(-len(out) % ALIGNMENT))
        with ZipFile(BytesIO(out)) as result:
            require(result.namelist() == archive.namelist() and result.testzip() is None,
                    "Output PAK verification failed")
            require(result.read(matches(result)[0]) == data, "Bundle mismatch")
            for old, new in zip(archive.infolist(), result.infolist()):
                if old is not target:
                    require(archive.read(old) == result.read(new), old.filename)
    return bytes(out)
