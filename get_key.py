"""
•👁️ DE DEUS• — Obter sessionKey + descriptografar payload
Rodar como: python get_key.py
"""
import requests, json, base64, sys
from Crypto.Cipher import AES

BASE = "https://api.nocturne-bot.org"
KEY  = "8HHOD-R4X86-BUKX0-TD7BL"
HWID = "432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368"
LHASH= "BE2F02957FBC50D5A4F217042007BF963B5F7494A245A25FAF452FB5C1AC7153"
PAYLOAD = r"C:\Users\mathe\dump\PAYLOAD_fetched.dll.decoded"
OUT     = r"C:\Users\mathe\dump\CoreEngine32_decrypted.dll"

print("[1] Chamando api/session/open ...")
try:
    r = requests.post(f"{BASE}/api/session/open",
        json={"licenseKey": KEY, "hwid": HWID,
              "launcherHash": LHASH, "os": "Windows 11 Pro 10.0.26200"},
        headers={"User-Agent": "NocturneBot/1.0",
                 "Content-Type": "application/json"},
        timeout=15)
    print(f"  HTTP {r.status_code}")
    resp = r.json()
    session_key_b64 = resp.get("sessionKey", "")
    session_id      = resp.get("sessionId", "")
    print(f"  sessionId:  {session_id}")
    print(f"  sessionKey: {session_key_b64}")
except Exception as e:
    print(f"  ERRO: {e}")
    session_key_b64 = input("Cole o sessionKey (Base64) manualmente: ").strip()

if not session_key_b64:
    print("[ERRO] sem sessionKey"); sys.exit(1)

aes_key = base64.b64decode(session_key_b64)
print(f"[2] AES key ({len(aes_key)} bytes): {aes_key.hex()}")

# Salvar chave para referência
with open(r"C:\Users\mathe\dump\session_key.txt", "w") as f:
    f.write(f"sessionKey_b64={session_key_b64}\n")
    f.write(f"sessionKey_hex={aes_key.hex()}\n")
    f.write(f"sessionId={session_id}\n")

print("[3] Carregando payload encriptado ...")
with open(PAYLOAD, "rb") as f:
    ct = f.read()
print(f"  tamanho: {len(ct)} bytes")
print(f"  primeiros 32 hex: {ct[:32].hex()}")

# Formato AES-GCM: nonce(12) + ciphertext(N) + tag(16)
nonce      = ct[:12]
tag        = ct[-16:]
ciphertext = ct[12:-16]
print(f"  nonce:  {nonce.hex()}")
print(f"  tag:    {tag.hex()}")
print(f"  cipher: {len(ciphertext)} bytes")

print("[4] Descriptografando AES-256-GCM ...")
try:
    cipher = AES.new(aes_key, AES.MODE_GCM, nonce=nonce)
    plaintext = cipher.decrypt_and_verify(ciphertext, tag)
    print(f"  OK! {len(plaintext)} bytes")
    print(f"  MZ: {plaintext[:2] == b'MZ'}")
    print(f"  primeiros 16: {plaintext[:16].hex()}")
except Exception as e:
    print(f"  GCM falhou: {e}")
    # Tentar formato alternativo: tag antes do ciphertext
    print("  Tentando nonce(12)+tag(16)+cipher ...")
    try:
        tag2  = ct[12:28]
        ct2   = ct[28:]
        cipher = AES.new(aes_key, AES.MODE_GCM, nonce=nonce)
        plaintext = cipher.decrypt_and_verify(ct2, tag2)
        print(f"  OK (alt)! {len(plaintext)} bytes, MZ={plaintext[:2]==b'MZ'}")
    except Exception as e2:
        print(f"  alt falhou: {e2}")
        sys.exit(1)

if plaintext[:2] != b'MZ':
    print("[AVISO] resultado nao e PE (MZ)")
    sys.exit(1)

import struct
e_lfanew = struct.unpack_from('<I', plaintext, 0x3C)[0]
sig = struct.unpack_from('<I', plaintext, e_lfanew)[0]
machine = struct.unpack_from('<H', plaintext, e_lfanew+4)[0]
soi = struct.unpack_from('<I', plaintext, e_lfanew+0x50)[0]
ep  = struct.unpack_from('<I', plaintext, e_lfanew+0x28)[0]
arch = {0x014C:'x86', 0x8664:'x64'}.get(machine, hex(machine))
print(f"[5] PE valido: arch={arch} SizeOfImage={soi:#x} EP={ep:#x}")

with open(OUT, "wb") as f:
    f.write(plaintext)
print(f"[6] Salvo em: {OUT}")

import hashlib
sha = hashlib.sha256(plaintext).hexdigest()
print(f"    SHA256: {sha}")
print("DONE")
