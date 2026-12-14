"""Compare the patcher's output with a known working archive without writing to disk."""
from argparse import ArgumentParser
from pathlib import Path
from pak import prepare
from ssl_format import require
from unlocker import digest


def main():
    """Patch the original PAK in memory and check for a byte-for-byte match with the reference."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    output = prepare(args.original.read_bytes())
    require(output is not None, "First file is already patched")
    require(output == args.reference.read_bytes(), "Reference archive mismatch")
    print("Exact archive match:", digest(output))


if __name__ == "__main__":
    main()
