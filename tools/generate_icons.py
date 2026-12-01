"""Generate rounded GGStore PNG/ICO assets and Windows x64 COFF .rsrc object."""
import io
import shutil
import struct
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parent.parent
assets = root / 'ggapp' / 'assets'
source = assets / 'brand-source.jpg'
png_out = assets / 'ggstore.png'
ico_out = assets / 'ggstore.ico'
syso_out = root / 'backend' / 'ipatool' / 'cmd' / 'gg-setup' / 'resource_windows_amd64.syso'

MANIFEST_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\r\n'
    '  <assemblyIdentity version="1.0.0.0" processorArchitecture="amd64" name="GGStore.Setup" type="win32"/>\r\n'
    '  <description>GGStore Setup</description>\r\n'
    '  <dependency>\r\n'
    '    <dependentAssembly>\r\n'
    '      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" '
    'processorArchitecture="amd64" publicKeyToken="6595b64144ccf1df" language="*"/>\r\n'
    '    </dependentAssembly>\r\n'
    '  </dependency>\r\n'
    '  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">\r\n'
    '    <security>\r\n'
    '      <requestedPrivileges>\r\n'
    '        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>\r\n'
    '      </requestedPrivileges>\r\n'
    '    </security>\r\n'
    '  </trustInfo>\r\n'
    '  <application xmlns="urn:schemas-microsoft-com:asm.v3">\r\n'
    '    <windowsSettings>\r\n'
    '      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>\r\n'
    '      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>\r\n'
    '    </windowsSettings>\r\n'
    '  </application>\r\n'
    '</assembly>\r\n'
).encode('utf-8')


def make_rounded_icon(src: Path, size: int = 256) -> Image.Image:
    im = Image.open(src).convert('RGBA')
    w, h = im.size
    side = min(w, h)
    im = im.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
    hi = size * 4
    im = im.resize((hi, hi), Image.Resampling.LANCZOS)
    mask = Image.new('L', (hi, hi), 0)
    draw = ImageDraw.Draw(mask)
    radius = int(hi * 0.22)
    draw.rounded_rectangle((0, 0, hi - 1, hi - 1), radius=radius, fill=255)
    im.putalpha(mask)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def build_ico_and_frames(base: Image.Image, ico_path: Path):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = []
    for sz in sizes:
        resized = base.resize((sz, sz), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format='PNG')
        frames.append((sz, buf.getvalue()))
    header = struct.pack('<HHH', 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    dirs = bytearray()
    payload = bytearray()
    for sz, data in frames:
        dim = 0 if sz >= 256 else sz
        dirs += struct.pack('<BBBBHHII', dim, dim, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    ico_path.write_bytes(header + bytes(dirs) + bytes(payload))
    return frames


def build_rsrc_coff(frames: list[tuple[int, bytes]], manifest: bytes, out_path: Path) -> None:
    # Resources: {type_id: {name_id: {lang_id: data_bytes}}}
    grp = bytearray(struct.pack('<HHH', 0, 1, len(frames)))
    rt_icon = {}
    for idx, (sz, data) in enumerate(frames, start=1):
        dim = 0 if sz >= 256 else sz
        grp += struct.pack('<BBBBHHIH', dim, dim, 0, 0, 1, 32, len(data), idx)
        rt_icon[idx] = {0x0409: data}

    tree = {
        3: rt_icon,
        14: {1: {0x0409: bytes(grp)}},
        24: {1: {0x0409: manifest}},
    }

    # Pre-calculate directory layout
    def dir_size(n_entries: int) -> int:
        return 16 + n_entries * 8

    dir_bytes = bytearray()
    # Level 1 (types)
    l1_off = 0
    dir_bytes.extend(b'\x00' * dir_size(len(tree)))
    l2_offs = {}
    for t_id in sorted(tree):
        l2_offs[t_id] = len(dir_bytes)
        dir_bytes.extend(b'\x00' * dir_size(len(tree[t_id])))
    l3_offs = {}
    for t_id in sorted(tree):
        for n_id in sorted(tree[t_id]):
            l3_offs[(t_id, n_id)] = len(dir_bytes)
            dir_bytes.extend(b'\x00' * dir_size(len(tree[t_id][n_id])))

    data_entries = []
    data_entry_offs = {}
    for t_id in sorted(tree):
        for n_id in sorted(tree[t_id]):
            for l_id in sorted(tree[t_id][n_id]):
                data_entry_offs[(t_id, n_id, l_id)] = len(dir_bytes)
                dir_bytes.extend(b'\x00' * 16)
                data_entries.append((t_id, n_id, l_id, tree[t_id][n_id][l_id]))

    # Fill directory headers and entries
    struct.pack_into('<IIHHHH', dir_bytes, l1_off, 0, 0, 0, 0, 0, len(tree))
    for i, t_id in enumerate(sorted(tree)):
        struct.pack_into('<II', dir_bytes, l1_off + 16 + i * 8, t_id, 0x80000000 | l2_offs[t_id])
        sub = tree[t_id]
        off2 = l2_offs[t_id]
        struct.pack_into('<IIHHHH', dir_bytes, off2, 0, 0, 0, 0, 0, len(sub))
        for j, n_id in enumerate(sorted(sub)):
            struct.pack_into('<II', dir_bytes, off2 + 16 + j * 8, n_id, 0x80000000 | l3_offs[(t_id, n_id)])
            langs = sub[n_id]
            off3 = l3_offs[(t_id, n_id)]
            struct.pack_into('<IIHHHH', dir_bytes, off3, 0, 0, 0, 0, 0, len(langs))
            for k, l_id in enumerate(sorted(langs)):
                struct.pack_into('<II', dir_bytes, off3 + 16 + k * 8, l_id, data_entry_offs[(t_id, n_id, l_id)])

    while len(dir_bytes) % 8:
        dir_bytes.append(0)

    relocs = bytearray()
    for t_id, n_id, l_id, blob in data_entries:
        blob_off = len(dir_bytes)
        entry_off = data_entry_offs[(t_id, n_id, l_id)]
        struct.pack_into('<IIII', dir_bytes, entry_off, blob_off, len(blob), 0, 0)
        relocs += struct.pack('<IIH', entry_off, 0, 0x0003)  # IMAGE_REL_AMD64_ADDR32NB -> sym 0 (.rsrc)
        dir_bytes.extend(blob)
        while len(dir_bytes) % 4:
            dir_bytes.append(0)

    raw_off = 20 + 40
    reloc_off = raw_off + len(dir_bytes)
    sym_off = reloc_off + len(relocs)

    coff_hdr = struct.pack('<HHIIIHH', 0x8664, 1, 0, sym_off, 1, 0, 0)
    sec_hdr = struct.pack(
        '<8sIIIIIIHHI',
        b'.rsrc\x00\x00\x00',
        0,
        0,
        len(dir_bytes),
        raw_off,
        reloc_off,
        0,
        len(data_entries),
        0,
        0x40000040,
    )
    sym = struct.pack('<8sIhHBB', b'.rsrc\x00\x00\x00', 0, 1, 0, 3, 0)
    str_tab = struct.pack('<I', 4)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(coff_hdr + sec_hdr + bytes(dir_bytes) + bytes(relocs) + sym + str_tab)


def main():
    icon = make_rounded_icon(source, 256)
    icon.save(png_out, format='PNG')
    frames = build_ico_and_frames(icon, ico_out)
    build_rsrc_coff(frames, MANIFEST_XML, syso_out)
    print(f'Generated {png_out.name} ({png_out.stat().st_size} B), {ico_out.name} ({ico_out.stat().st_size} B), {syso_out.name} ({syso_out.stat().st_size} B)')


if __name__ == '__main__':
    main()
