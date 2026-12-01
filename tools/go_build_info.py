"""Read modern inline Go build metadata without executing the binary."""
from pathlib import Path


def read_build_info(path: Path):
    raw = path.read_bytes()
    offset = raw.find(b'\xff Go buildinf:')
    if offset < 0 or offset + 32 > len(raw) or not (raw[offset + 15] & 2):
        raise ValueError('Unsupported or missing Go inline build metadata')

    def read_string(pos):
        size = shift = 0
        while shift <= 63:
            value = raw[pos]
            pos += 1
            size |= (value & 127) << shift
            if value < 128:
                if size > 1024 * 1024 or pos + size > len(raw):
                    raise ValueError('Invalid Go metadata size')
                return raw[pos:pos + size], pos + size
            shift += 7
        raise ValueError('Invalid Go metadata varint')

    compiler, pos = read_string(offset + 32)
    data, _ = read_string(pos)
    # Go encloses module metadata in two 16-byte binary sentinels.
    modules = data[16:-16].decode('utf-8')
    dependencies = []
    build = {}
    for line in modules.splitlines():
        fields = line.split('\t')
        if fields[0] == 'dep' and len(fields) >= 3:
            dependencies.append({'name': fields[1], 'version': fields[2]})
        if fields[0] == 'build' and len(fields) >= 2 and '=' in fields[1]:
            name, value = fields[1].split('=', 1)
            build[name] = value
    return {'compiler': compiler.decode('utf-8'), 'dependencies': dependencies,
            'build': build, 'module_text': modules}
