"""Owner-only Windows storage for room turns and short-lived pairing codes."""
from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import hashlib
import hmac
import json
import math
import secrets
import sqlite3
import time
from pathlib import Path

import os
try:
    import pywintypes, win32api, win32con, win32file, win32security
    _HAS_WIN32 = True
except ImportError:
    _HAS_WIN32 = False
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROJECT = PATHS.room_private_dir.parent
DATA = PATHS.room_private_dir

def private_directory(root):
    root = Path(root)
    if not _HAS_WIN32:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        return
    token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    try:
        sid=win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token,win32security.TokenUser)[0])
    finally:
        token.Close()
    descriptor=win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;OICI;FA;;;{sid})(A;OICI;FA;;;SY)",win32security.SDDL_REVISION_1)
    attributes=pywintypes.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR=descriptor
    try:
        win32file.CreateDirectory(str(root),attributes)
    except pywintypes.error as error:
        if error.winerror!=183 or root.is_symlink() or root.is_junction() or not root.is_dir():
            raise
        existing=win32security.GetNamedSecurityInfo(str(root),win32security.SE_FILE_OBJECT,win32security.DACL_SECURITY_INFORMATION)
        acl=existing.GetSecurityDescriptorDacl()
        if (not existing.GetSecurityDescriptorControl()[0]&0x1000 or acl is None or acl.GetAceCount()!=2
                or {win32security.ConvertSidToStringSid(acl.GetAce(i)[2]) for i in range(2)}!={sid,"S-1-5-18"}):
            raise PermissionError("房间私有目录的访问权限与当前账户不匹配。")

def read_cipher(root):
    return AESGCM((root/"room.key").read_bytes())

def decrypt(cipher,data):
    return cipher.decrypt(data[:12],data[12:],b"jingjing-room-v1")

def seal(cipher,raw):
    nonce=secrets.token_bytes(12)
    return nonce+cipher.encrypt(nonce,raw,b"jingjing-room-v1")

def pairing_code(key, slot):
    return hmac.new(key, str(slot).encode("ascii"), hashlib.sha256).hexdigest()[:12].upper()

class Store:
    def __init__(self, root=DATA):
        private_directory(root)
        keyfile=root/"room.key"
        if not keyfile.exists() and not (root/"room.sqlite").exists():
            with keyfile.open("xb") as writer:
                writer.write(AESGCM.generate_key(bit_length=256))
        self.cipher=read_cipher(root)
        self.db = sqlite3.connect(root / "room.sqlite", timeout=3)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS config(k TEXT PRIMARY KEY, v BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(digest BLOB PRIMARY KEY, until INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS turns(seq INTEGER PRIMARY KEY, cid TEXT NOT NULL, rid TEXT NOT NULL UNIQUE,
                after_qq INTEGER NOT NULL, payload BLOB NOT NULL);
        """)
        with self.db:
            if not self.db.execute("SELECT 1 FROM config WHERE k='key'").fetchone():
                self.db.execute("INSERT INTO config VALUES('key',?)",(seal(self.cipher,secrets.token_bytes(32)),))
            self.db.execute("INSERT OR IGNORE INTO config VALUES('room',?)",
                            (json.dumps({"spot":"home","point":None,"lamp":True,"revision":0}),))
        self.key=decrypt(self.cipher,self.db.execute("SELECT v FROM config WHERE k='key'").fetchone()[0])

    def close(self):
        self.db.close()

    def pair(self, code):
        slot=int(time.time()//300)
        if not isinstance(code,str) or not code.isascii() or not any(
                hmac.compare_digest(pairing_code(self.key,s),code.upper()) for s in (slot,slot-1)):
            return None
        cookie=secrets.token_urlsafe(32)
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE until<=?",(time.time(),))
            self.db.execute("INSERT INTO sessions VALUES(?,?)",(self.digest(cookie),int(time.time())+30*86400))
        return cookie

    @staticmethod
    def digest(cookie):
        return hashlib.sha256(cookie.encode()).digest()

    def authorized(self,cookie):
        return bool(cookie and self.db.execute("SELECT 1 FROM sessions WHERE digest=? AND until>?",
                    (self.digest(cookie),time.time())).fetchone())

    def revoke(self,cookie):
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE digest=?",(self.digest(cookie),))

    def room(self):
        return json.loads(self.db.execute("SELECT v FROM config WHERE k='room'").fetchone()[0])

    def change(self, rev, name, point=None, on=None):
        with self.db:
            room=self.room()
            if type(rev) is not int or room["revision"]!=rev:
                raise RuntimeError("房间状态刚有变化，请再看一眼。")
            if name=="lamp" and type(on) is bool:
                room["lamp"]=on
            elif name in ("floor","home","desk","bed","sofa","sea"):
                if name=="floor":
                    if not (isinstance(point,list) and len(point)==2 and all(type(v) in (int,float) and math.isfinite(v) for v in point)
                            and -5.7<=point[0]<=5.7 and -3.85<=point[1]<=3.65):
                        raise ValueError("请选择屋内的地面。")
                room.update(spot=name,point=point if name=="floor" else None)
            else:
                raise ValueError("没有这项家具操作。")
            room["revision"]+=1
            self.db.execute("UPDATE config SET v=? WHERE k='room'",(json.dumps(room),))
            return room

    def unpack(self,row):
        return dict(json.loads(decrypt(self.cipher,row[2]).decode()),id=row[0],after=row[1])

    def turns(self,cid):
        rows=self.db.execute("SELECT rid,after_qq,payload FROM turns WHERE cid=? ORDER BY seq DESC LIMIT 12",(cid,)).fetchall()
        return [self.unpack(row) for row in reversed(rows)]

    def find(self,cid,rid):
        row=self.db.execute("SELECT rid,after_qq,payload FROM turns WHERE cid=? AND rid=?",(cid,rid)).fetchone()
        return self.unpack(row) if row else None

    def save(self,cid,rid,after,user,assistant,record=None):
        raw=json.dumps({"user":user,"assistant":assistant},ensure_ascii=False).encode()
        with self.db:
            self.db.execute("INSERT INTO turns(cid,rid,after_qq,payload) VALUES(?,?,?,?)",(cid,rid,after,seal(self.cipher,raw)))
            if record:record()
            self.db.execute("DELETE FROM turns WHERE seq NOT IN (SELECT seq FROM turns ORDER BY seq DESC LIMIT 80)")

