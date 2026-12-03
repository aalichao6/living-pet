from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import IncompleteRead
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen
from zipfile import ZipFile
import os

root=Path(__file__).resolve().parent
name='electron-v45.4.1-win32-x64.zip'
url='https://github.com/electron/electron/releases/download/v45.4.1/'+name+'?room=ranged-runtime'
chunk_size=4*1024*1024
with urlopen(Request(url,headers={'Range':'bytes=0-0'}),timeout=25) as response:
    total=int(response.headers['Content-Range'].split('/')[-1])
    origin=response.url
parts=root/'parts'
parts.mkdir(exist_ok=True)
def get_part(start):
    end=min(start+chunk_size,total)-1
    target=parts/f'{start:09d}.part'
    if target.is_file() and target.stat().st_size==end-start+1:
        return target
    for attempt in range(5):
        try:
            with urlopen(Request(origin,headers={'Range':f'bytes={start}-{end}'}),timeout=27) as response:
                assert response.headers['Content-Range']==f'bytes {start}-{end}/{total}'
                data=response.read()
            if len(data)!=end-start+1:raise OSError('Incomplete range')
            target.write_bytes(data)
            return target
        except (OSError,IncompleteRead,ValueError,AssertionError):
            if attempt==4:raise
            sleep(1+attempt)
with ThreadPoolExecutor(max_workers=10) as pool:
    archive=root/'verified-runtime.zip'
    digest=sha256()
    with archive.open('wb') as output:
        for index,part in enumerate(pool.map(get_part,range(0,total,chunk_size)),1):
            data=part.read_bytes()
            digest.update(data)
            output.write(data)
            if index%5==0:print('Verified ranges received:',index,flush=True)
expected=next(line.split()[0] for line in (root/'SHASUMS256.txt').read_text().splitlines() if line.endswith(' *'+name))
assert digest.hexdigest()==expected,'Download checksum mismatch'
with ZipFile(archive) as bundle:
    bundle.extractall(root/'runtime-verified')
archive.unlink()
for part in parts.glob('*.part'):
    part.unlink()
parts.rmdir()
print('Verified Electron archive:',digest.hexdigest(),flush=True)
