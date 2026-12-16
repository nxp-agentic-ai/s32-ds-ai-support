# Copyright 2026 NXP
#
# NXP Proprietary. This software is owned or controlled by NXP and may
# only be used strictly in accordance with the applicable license terms.
# By expressly accepting such terms or by downloading, installing,
# activating and/or otherwise using the software, you are agreeing that
# you have read, and that you agree to comply with and are bound by,
# such license terms.  If you do not agree to be bound by the applicable
# license terms, then you may not retain, install, activate or otherwise
# use the software.

"""Add a new `McuClockReferencePoint_*` to the Mcu instance.

Counterpart of the "max-performance" workflow: tuning the clock tree
without giving drivers per-domain reference points means generated C
still computes baud rates against `McuClockReferencePoint_0` (typically
CORE_CLK). Add named points like `LPUART_CLK`, `LPSPI_CLK`, `CAN_PE_CLK`
so drivers can be repointed at the correct semantic clock.

The Mcu instance's `McuClockReferencePoint` array typically lives at:

  <instance type_id="Mcu">
    <config_set name="McuModuleConfiguration">
      <struct name="McuClockSettingConfig" type_id="..." mode="...">
        ... (probably "_0", the only one)
        <array name="McuClockReferencePoint">
          <struct name="0">
            <setting name="Name" value="McuClockReferencePoint_0"/>
            <setting name="McuClockFrequencySelect" value="CORE_CLK"/>
          </struct>
          <!-- new ones get appended here -->
        </array>
      </struct>
    </config_set>
  </instance>

Usage:
    python add_clock_point.py <mex> --name LPUART_CLK --select AIPS_SLOW_CLK --out new.mex
    python add_clock_point.py <mex> --name CAN_PE_CLK --select AIPS_PLAT_CLK \\
        --name LPSPI_CLK  --select AIPS_PLAT_CLK --out new.mex

Input validation (the script writes a project file, so everything that
ends up in the output is checked first; on any failure nothing is
written):

- --name / --select must be plain identifiers (letters, digits and
  underscore, not starting with a digit), so command-line values cannot
  inject XML markup into the project.
- The input must parse as XML with a .mex <configuration> root element.
- --out must be a .mex file.
- The edited document is re-parsed and compared with the input element
  by element. It must equal the input plus exactly the requested
  McuClockReferencePoint entries.

Exit codes:
    0 success
    2 usage, input, validation or verification error (nothing written)
"""
import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ARRAY_NAME = "McuClockReferencePoint"
MEX_SUFFIX = ".mex"
# Namespace fragment used by S32 Configuration Tools project files, e.g.
# http://mcuxpresso.nxp.com/XSD/mex_configuration_19
MEX_NAMESPACE_MARKER = "mex_configuration"
# Clock point names and clock-output ids are plain identifiers such as
# LPUART_CLK, AIPS_SLOW_CLK or McuClockReferencePoint_3.
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")


def validate_points(points: list[tuple[str, str]]) -> None:
    """Raise ValueError unless every (name, select) pair is a plain identifier.

    The values are written verbatim into XML attributes, so anything other
    than an identifier is rejected instead of escaped: an escaped value would
    still be an invalid clock id for the Clocks tool.
    """
    for name, select in points:
        for label, value in (("--name", name), ("--select", select)):
            if not IDENTIFIER_RE.fullmatch(value):
                raise ValueError(
                    f"{label} {value!r} is not a plain identifier "
                    f"(letters, digits and underscore; must not start with a digit)"
                )


def _add_points(
    txt: str, points: list[tuple[str, str]]
) -> tuple[str, list[tuple[str, str]], list[str]]:
    """Append `(name, select)` pairs to the McuClockReferencePoint array.

    Returns (new_text, added_pairs, skipped_names). A name that already
    exists in the array, or that is repeated in `points`, is skipped.
    """
    validate_points(points)
    skipped: list[str] = []

    # Locate the McuClockReferencePoint array
    open_tag = f'<array name="{ARRAY_NAME}">'
    op = txt.find(open_tag)
    if op < 0:
        raise RuntimeError(f"Could not find <array name=\"{ARRAY_NAME}\"> in this .mex")

    bs = op + len(open_tag)
    # Walk to matching </array> with depth accounting (handles nested arrays)
    depth = 1
    end = None
    token_re = re.compile(r"<array\b[^>]*?(/?)>|</array>")
    for m in token_re.finditer(txt, bs):
        tok = m.group(0)
        if tok == "</array>":
            depth -= 1
            if depth == 0:
                end = m.start()
                break
        elif tok.endswith("/>"):
            continue
        else:
            depth += 1
    if end is None:
        raise RuntimeError("Could not find matching </array>")

    body = txt[bs:end]
    # Find existing struct indices to avoid collisions
    existing_idx = [int(m.group(1)) for m in re.finditer(r'<struct name="(\d+)">', body)]
    existing_names = set(
        re.findall(r'<setting name="Name" value="(McuClockReferencePoint_\d+|[A-Z_]+_CLK)"/>', body)
    )
    # Also detect named clock points (the user may have already added some)
    existing_arbitrary = set(
        re.findall(r'<setting name="Name" value="([^"]+)"/>', body)
    )
    seen_names = existing_names | existing_arbitrary

    next_idx = (max(existing_idx) + 1) if existing_idx else 0
    indent = "                                          "  # matches sibling indent

    additions = []
    added: list[tuple[str, str]] = []
    for name, select in points:
        if name in seen_names:
            skipped.append(name)
            continue
        block = (
            f"\n{indent}<struct name=\"{next_idx}\">\n"
            f"{indent}   <setting name=\"Name\" value=\"{name}\"/>\n"
            f"{indent}   <setting name=\"McuClockFrequencySelect\" value=\"{select}\"/>\n"
            f"{indent}</struct>"
        )
        additions.append(block)
        added.append((name, select))
        seen_names.add(name)
        next_idx += 1

    if not additions:
        # Nothing to add: leave the document byte-for-byte unchanged.
        return txt, added, skipped

    new_body = body.rstrip("\n") + "\n" + "\n".join(additions) + "\n" + indent[:-3]
    new_txt = txt[:bs] + new_body + txt[end:]
    return new_txt, added, skipped


def add_points(txt: str, points: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Append `(name, select)` pairs to the McuClockReferencePoint array.

    Returns (new_text, list_of_skipped_due_to_duplicate_name).
    """
    new_txt, _added, skipped = _add_points(txt, points)
    return new_txt, skipped


def _local(tag: str) -> str:
    """Return the tag name without its '{namespace}' prefix."""
    return tag.rsplit("}", 1)[-1]


def parse_mex(text: str, label: str) -> ET.Element:
    """Parse text and check that it is an S32 Configuration Tools .mex."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"{label} is not well-formed XML: {exc}") from exc
    namespace = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    if _local(root.tag) != "configuration" or (
        namespace and MEX_NAMESPACE_MARKER not in namespace
    ):
        raise ValueError(
            f"{label} is not an S32 Configuration Tools .mex "
            f"(root element is {root.tag!r})"
        )
    return root


def _find_point_array(root: ET.Element) -> ET.Element | None:
    """Return the first McuClockReferencePoint array in document order."""
    for el in root.iter():
        if _local(el.tag) == "array" and el.get("name") == ARRAY_NAME:
            return el
    return None


def _point_structs(array: ET.Element) -> list[ET.Element]:
    return [child for child in array if _local(child.tag) == "struct"]


def _point_entries(array: ET.Element) -> list[tuple[str | None, str | None]]:
    """Return (Name, McuClockFrequencySelect) for every struct in the array."""
    entries = []
    for struct in _point_structs(array):
        settings = {
            s.get("name"): s.get("value") for s in struct if _local(s.tag) == "setting"
        }
        entries.append((settings.get("Name"), settings.get("McuClockFrequencySelect")))
    return entries


def _signature(root: ET.Element, skip: list[ET.Element]) -> list[tuple]:
    """Document-order list of (tag, attributes, text, tail), minus `skip` subtrees.

    Whitespace-only differences are ignored; any other change to an element,
    attribute or text node shows up as a difference.
    """
    skip_ids = {id(node) for el in skip for node in el.iter()}
    return [
        (el.tag, tuple(sorted(el.attrib.items())), (el.text or "").strip(), (el.tail or "").strip())
        for el in root.iter()
        if id(el) not in skip_ids
    ]


def verify_edit(
    src_root: ET.Element, out_root: ET.Element, added: list[tuple[str, str]]
) -> None:
    """Raise ValueError unless out_root == src_root plus exactly `added`."""
    src_array = _find_point_array(src_root)
    out_array = _find_point_array(out_root)
    if src_array is None or out_array is None:
        raise ValueError(f"could not locate the {ARRAY_NAME} array for verification")

    before = _point_entries(src_array)
    after = _point_entries(out_array)
    if after != before + added:
        raise ValueError(
            f"verification failed: the edited {ARRAY_NAME} array is not the "
            f"original plus the requested entries"
        )

    new_structs = _point_structs(out_array)[len(before):]
    if any(len(struct) != 2 for struct in new_structs):
        raise ValueError("verification failed: an added clock point has unexpected content")
    if _signature(out_root, skip=new_structs) != _signature(src_root, skip=[]):
        raise ValueError(
            f"verification failed: the edit changed content outside the "
            f"{ARRAY_NAME} additions"
        )


def _die(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(2)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mex", help="Input .mex project file (read only, unless --out points at it)")
    p.add_argument(
        "--name",
        action="append",
        required=True,
        help="Clock point name, plain identifier such as LPUART_CLK (repeatable)",
    )
    p.add_argument(
        "--select",
        action="append",
        required=True,
        help="Frequency-select clock-output id such as AIPS_SLOW_CLK (paired with --name)",
    )
    p.add_argument("--out", required=True, help="Output .mex path")
    p.add_argument("--overwrite", action="store_true")
    args = p.parse_args()

    if len(args.name) != len(args.select):
        _die("each --name needs a paired --select (same count)")
    pairs = list(zip(args.name, args.select))
    try:
        validate_points(pairs)
    except ValueError as exc:
        _die(f"invalid clock point: {exc}")

    src = Path(args.mex)
    if not src.is_file():
        _die(f"file not found: {src}")
    out = Path(args.out)
    if out.suffix.lower() != MEX_SUFFIX or out.is_dir():
        _die(f"--out must be a {MEX_SUFFIX} file: {out}")
    if out.exists() and not args.overwrite and out != src:
        _die(f"output exists (pass --overwrite): {out}")

    txt = src.read_text(encoding="utf-8")
    try:
        src_root = parse_mex(txt, f"input {src}")
        new_txt, added, skipped = _add_points(txt, pairs)
        # Verify the complete edited document before anything is written.
        out_root = parse_mex(new_txt, "edited document")
        verify_edit(src_root, out_root, added)
    except (RuntimeError, ValueError) as exc:
        _die(f"error: {exc}")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(new_txt, encoding="utf-8", newline="\n")
    print(f"Wrote {out}  ({len(new_txt)} bytes, +{len(new_txt) - len(txt)} added)")
    print(f"Added {len(added)} clock point(s).")
    if skipped:
        print(f"Skipped {len(skipped)} (already present): {skipped}")
    print("Verified: output equals the input plus the added clock point(s).")
    print("Now re-point driver *ClockRef settings at the new entries, then re-validate.")


if __name__ == "__main__":
    main()
