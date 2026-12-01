"""Local release signing. Private key stays DPAPI-encrypted in ignored toolchains/."""
import argparse
import base64
import hashlib
import json
import sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
import win32crypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption

root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root))
from ggapp import release

parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['init-key','sign'])
parser.add_argument('--archive',type=Path)
args=parser.parse_args()
directory=root/'toolchains/signing'
keyfile=directory/'update-key.dpapi'
if args.action=='init-key':
    if keyfile.exists() or release.UPDATE_PUBLIC_KEY:
        raise SystemExit('Signing key already configured; never silently rotate a trust root.')
    key=Ed25519PrivateKey.generate()
    private=key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption())
    encrypted=win32crypt.CryptProtectData(private,'GG IPA release signing key',None,None,None,1)
    directory.mkdir(parents=True,exist_ok=True)
    with keyfile.open('xb') as stream:
        stream.write(encrypted)
    public=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
    config=root/'ggapp/release.py'
    config.write_text(config.read_text('utf-8').replace("UPDATE_PUBLIC_KEY=''",f"UPDATE_PUBLIC_KEY='{public}'"),encoding='utf-8')
    print('Local encrypted signing key created. Public verification key pinned in release.py. No upload performed.')
else:
    archive=args.archive
    expected=f'GGStore-{release.VERSION}-windows-x64.zip'
    if not archive or archive.is_symlink() or archive.name!=expected or not 0<archive.stat().st_size<=1024**3:
        raise SystemExit('Expected bounded release ZIP with the current version in its name.')
    if keyfile.is_symlink():
        raise SystemExit('Invalid key file.')
    _,private=win32crypt.CryptUnprotectData(keyfile.read_bytes(),None,None,None,1)
    key=Ed25519PrivateKey.from_private_bytes(private)
    if key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()!=release.UPDATE_PUBLIC_KEY:
        raise SystemExit('Signing key does not match the pinned public key.')
    with archive.open('rb') as stream:
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
    now=datetime.now(timezone.utc)
    data={'schema':1,'app':'ggstore','repository':release.UPDATE_REPOSITORY,'platform':'windows-x64',
          'version':release.VERSION,'filename':archive.name,'size':archive.stat().st_size,'sha256':digest,
          'issued_at':now.isoformat(),'expires_at':(now+timedelta(days=30)).isoformat()}
    payload=json.dumps(data,sort_keys=True,separators=(',',':')).encode('utf-8')
    envelope={'payload':base64.b64encode(payload).decode('ascii'),
              'signature':base64.b64encode(key.sign(payload)).decode('ascii')}
    target=archive.parent/'ggstore-update.json'
    target.write_text(json.dumps(envelope,indent=2),encoding='utf-8')
    print('Signed update metadata created beside the ZIP. No upload performed.')
