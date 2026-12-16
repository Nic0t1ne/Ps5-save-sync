"""Adapter for the pinned upstream GarlicTransfer Python download backend."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import ipaddress
from pathlib import Path

def lan(value):
    addr=ipaddress.IPv4Address(value)
    if not any(addr in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
        raise ValueError("Use a private LAN IPv4 address.")
    return str(addr)

class DownloadSession:
    def __init__(self, retail, oracle, account, output):
        if not re.fullmatch(r"[0-9]{1,20}", account) or not 0 < int(account) < 2**64:
            raise ValueError("Enter your decimal PSN account ID (not your password).")
        self.output=Path(output)
        self.output.mkdir(parents=True,exist_ok=False)
        self.lock=threading.RLock()
        self.state="connecting"
        self.message="Connecting to regular PS5."
        self.entries=[]
        self.users=[]
        self.progress={}
        self.downloaded=[]
        self.error=""
        self.process=subprocess.Popen(
            [sys.executable,"-u","-m","poc.dt_backend","download","-"],
            cwd=os.environ.get("GARLIC_ROOT","/opt/GarlicTransfer"),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
            text=True,bufsize=1)
        options={"clientHost":lan(retail),"oracleHost":lan(oracle),"oraclePort":9022,
                 "accountId":account,"output":str(self.output.resolve()),"interface":"",
                 "preferIpv6":"auto","waitForSelection":True}
        self.send(options)
        threading.Thread(target=self.read,daemon=True).start()
    def send(self,data):
        self.process.stdin.write(json.dumps(data)+"\n")
        self.process.stdin.flush()
    def read(self):
        for line in self.process.stdout:
            try:
                event=json.loads(line)
            except ValueError:
                continue
            if not isinstance(event,dict):
                continue
            with self.lock:
                kind=event.get("type")
                if kind in ("status","powerRequired","ready","downloaded","done","error"):
                    self.message=str(event.get("message",self.message))
                if kind=="powerRequired":
                    self.state="authorization"
                elif kind=="entries":
                    self.entries=[x for x in event.get("entries",[]) if x.get("kind")=="save"]
                    self.users=event.get("users",[])
                elif kind=="ready":
                    self.state="ready"
                elif kind=="file-progress":
                    self.progress=event
                elif kind=="downloaded":
                    self.downloaded.extend(event.get("entryIds",[]))
                    self.state="downloading"
                elif kind=="done":
                    self.state="finished"
                elif kind=="error":
                    self.error=self.message
                    self.state="error"
        code=self.process.wait()
        with self.lock:
            if self.state!="finished":
                self.state="error"
                if not self.error:
                    self.error=f"GarlicTransfer exited ({code}). Check the local worker and console."
    def select(self, ids):
        with self.lock:
            if self.state!="ready":
                raise ValueError("Wait for the console save list.")
            allowed={int(x["id"]) for x in self.entries}
            if not ids or not set(ids)<=allowed:
                raise ValueError("Choose available save entries.")
            self.state="downloading"
            self.progress={}
            self.message="Downloading selected saves to the Beelink."
            self.send({"entryIds":ids})
    def finish(self):
        with self.lock:
            if self.state!="ready":
                raise ValueError("Wait until the current download has finished.")
            self.state="finishing"
            self.send({"action":"finish"})
    def snapshot(self):
        with self.lock:
            return {"state":self.state,"message":self.message,"error":self.error,
                    "entries":self.entries,"users":self.users,"progress":self.progress,
                    "downloaded":list(self.downloaded),"output":self.output.name}
