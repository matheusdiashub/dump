"""
•👁️ DE DEUS• — Re-fetch payload com sessao nova + AES-GCM decrypt
sessionKey da sessao nova e passado como argumento ou hardcoded abaixo.
Uso: python full_decrypt.py [neuz_pid]
"""
import requests, json, base64, sys, subprocess, struct, hashlib
from Crypto.Cipher import AES

BASE       = "https://api.nocturne-bot.org"
LIC_KEY    = "8HHOD-R4X86-BUKX0-TD7BL"
HWID       = "432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368"
LHASH      = "BE2F02957FBC50D5A4F217042007BF963B5F7494A245A25FAF452FB5C1AC7153"
GATEWAY_MAC= "58AEF164B348"
LOCAL_MAC  = "02872CDAE788"
SERVER_ID  = 35
OUT        = r"C:\Users\mathe\dump\CoreEngine32_decrypted.dll"
CT_OUT     = r"C:\Users\mathe\dump\PAYLOAD_new.decoded"

H = {"User-Agent": "NocturneBot/1.0", "Content-Type": "application/json"}
sess = requests.Session()
sess.headers.update(H)

# ---- 1. Abrir nova sessao ----
print("[1] api/session/open ...")
r = sess.post(f"{BASE}/api/session/open", json={
    "licenseKey": LIC_KEY, "hwid": HWID,
    "launcherHash": LHASH, "os": "Windows 11 Pro 10.0.26200"
}, timeout=15)
print(f"  HTTP {r.status_code}")
resp = r.json()
session_id      = resp["sessionId"]
session_key_b64 = resp["sessionKey"]
aes_key         = base64.b64decode(session_key_b64)
print(f"  sessionId:  {session_id}")
print(f"  sessionKey: {session_key_b64}")
print(f"  aes_key:    {aes_key.hex()}")

# Salvar
with open(r"C:\Users\mathe\dump\session_key.txt", "w") as f:
    f.write(f"sessionKey_b64={session_key_b64}\n")
    f.write(f"sessionKey_hex={aes_key.hex()}\n")
    f.write(f"sessionId={session_id}\n")

# ---- 2. Obter PID do neuz.exe ----
target_pid = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if not target_pid:
    try:
        out = subprocess.check_output(
            ["tasklist", "/fi", "imagename eq neuz.exe", "/fo", "csv", "/nh"],
            text=True, timeout=5)
        for line in out.strip().splitlines():
            parts = [x.strip('"') for x in line.split(",")]
            if len(parts) >= 2 and parts[1].isdigit():
                target_pid = int(parts[1])
                print(f"[2] neuz.exe PID={target_pid}")
                break
    except Exception as e:
        print(f"[2] tasklist erro: {e}")

if not target_pid:
    target_pid = int(input("[2] Digite o PID do neuz.exe: ").strip())

# ---- 3. Fetch-payload com nova sessao ----
print(f"[3] api/License/fetch-payload (sessionId={session_id}) ...")
r = sess.post(f"{BASE}/api/License/fetch-payload", json={
    "Key": LIC_KEY, "Hwid": HWID, "ServerId": SERVER_ID,
    "GatewayMac": GATEWAY_MAC, "LauncherHash": LHASH,
    "LocalMac": LOCAL_MAC, "TargetPid": target_pid,
    "SessionId": session_id
}, timeout=60)
print(f"  HTTP {r.status_code}")
if not r.ok:
    print(f"  ERRO: {r.text[:300]}"); sys.exit(1)

raw_resp = r.content
print(f"  recebido: {len(raw_resp)} bytes")
print(f"  inicio:   {raw_resp[:16].hex()}")

# Decodificar JSON wrapper se necessario
ct = raw_resp
if raw_resp[:1] in (b'{', b'['):
    try:
        rj = json.loads(raw_resp)
        for field in ("payload", "data", "content", "ciphertext"):
            if field in rj:
                ct = base64.b64decode(rj[field])
                print(f"  base64 decoded via field '{field}': {len(ct)} bytes")
                break
    except Exception as ex:
        print(f"  JSON parse falhou: {ex}")

with open(CT_OUT, "wb") as f:
    f.write(ct)
print(f"  ciphertext salvo: {CT_OUT}")
print(f"  inicio ct:  {ct[:16].hex()}")

# ---- 4. AES-256-GCM decrypt ----
print("[4] AES-256-GCM decrypt ...")
plaintext = None

# Formato 1: nonce(12) | ciphertext | tag(16)
try:
    nonce = ct[:12]; tag = ct[-16:]; body = ct[12:-16]
    cipher = AES.new(aes_key, AES.MODE_GCM, nonce=nonce)
    plaintext = cipher.decrypt_and_verify(body, tag)
    print(f"  OK (formato nonce|ct|tag): {len(plaintext)} bytes")
except Exception as e:
    print(f"  formato 1 falhou: {e}")

# Formato 2: nonce(12) | tag(16) | ciphertext
if plaintext is None:
    try:
        nonce = ct[:12]; tag = ct[12:28]; body = ct[28:]
        cipher = AES.new(aes_key, AES.MODE_GCM, nonce=nonce)
        plaintext = cipher.decrypt_and_verify(body, tag)
        print(f"  OK (formato nonce|tag|ct): {len(plaintext)} bytes")
    except Exception as e:
        print(f"  formato 2 falhou: {e}")

# Formato 3: iv(16) | ciphertext (AES-CBC, tagSize=0 — talvez so CBC)
if plaintext is None:
    try:
        from Crypto.Cipher import AES as _AES
        from Crypto.Util.Padding import unpad
        iv = ct[:16]; body = ct[16:]
        cipher = _AES.new(aes_key, _AES.MODE_CBC, iv=iv)
        pt = unpad(cipher.decrypt(body), 16)
        if pt[:2] == b'MZ':
            plaintext = pt
            print(f"  OK (AES-CBC): {len(plaintext)} bytes")
    except Exception as e:
        print(f"  formato CBC falhou: {e}")

if plaintext is None:
    print("[ERRO] Nenhum formato funcionou")
    sys.exit(1)

# ---- 5. Validar PE ----
if plaintext[:2] != b'MZ':
    print(f"[AVISO] nao e MZ: {plaintext[:8].hex()}")
    sys.exit(1)

e_lfanew = struct.unpack_from('<I', plaintext, 0x3C)[0]
sig      = struct.unpack_from('<I', plaintext, e_lfanew)[0]
machine  = struct.unpack_from('<H', plaintext, e_lfanew + 4)[0]
soi      = struct.unpack_from('<I', plaintext, e_lfanew + 0x50)[0]
ep       = struct.unpack_from('<I', plaintext, e_lfanew + 0x28)[0]
arch     = {0x014C: 'x86', 0x8664: 'x64'}.get(machine, hex(machine))
print(f"[5] PE valido: arch={arch}  SizeOfImage={soi:#x}  EP={ep:#x}")

with open(OUT, "wb") as f:
    f.write(plaintext)
sha = hashlib.sha256(plaintext).hexdigest()
print(f"[6] Salvo: {OUT}")
print(f"    SHA256: {sha}")
print("DONE")
