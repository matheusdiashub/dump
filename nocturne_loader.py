"""
•👁️ DE DEUS• — Nocturne Loader v5 (Python/ctypes, x64->x86 cross-bitness)
Manual-map injection de CoreEngine32_decrypted.dll (PE x86) em neuz.exe (WOW64)

PATCHES DE BYPASS (v5, independência total do servidor):
  1. MOV ECX patch @ RVA 0x205cb — corrige ponteiro do global_auth_obj após rebase
  2. write_global_auth_direct — escreve licenseKey SSO diretamente, sem SetAuthInfo
  3. FUN_10060d30 JZ patch @ RVA 0x60db9 — 74 57 -> EB 34, força path de sucesso

VALIDAÇÃO DE LICENÇA (RE FUN_10060d30 @ RVA 0x60D30):
  - Lê global_auth.licenseKey.size @ rbase+0x47e048
  - Se size==0 -> retorna string vazia (token inválido)
  - Se size>=4 E string contém "TEMP" (0x102cfe64) -> retorna vazio (key temporária)
  - Caso contrário -> retorna a licenseKey (token válido para o bot)
  Nossa key "8HHOD-R4X86-BUKX0-TD7BL" NÃO contém "TEMP" -> PASSA

PENDÊNCIAS (requer novo DLL v4.0.1):
  - Conexão WebSocket ao servidor: string " Connected (WebSocket)" @0x10334698
    sem xrefs Ghidra resolvidos (referência indireta via vtable/dispatch)
  - Heartbeat @ 0x100b34e6: 4 xrefs ao global_auth_obj, sem função Ghidra conhecida
  - NOP dessas funções = independência total do servidor

authBuffer populado com MSVC x86 std::string reais:
  SSO inline para strings <= 15 chars (capacity=0xF, data inline nos bytes 0-15)
  Heap pointer para strings > 15 chars (VirtualAllocEx + ptr em [0..3])

Layout authBuffer (confirmado por RE de _SetAuthInfo@4):
  0x000: licenseKey   std::string
  0x018: hwid         std::string
  0x030: launcherHash std::string
  0x048: sessionId    std::string
  0x060: osString     std::string
  0x078: vector<byte> 12 bytes zeros (empty)
  0x088: serverId     uint32
  0x09c: gatewayMac   std::string (SSO)
  0x0b4: localMac     std::string (SSO)
  0x0d0: empty string std::string
  0xA5C: sessionKey   32 bytes raw AES-256

IAT fixup via EnumProcessModulesEx(LIST_MODULES_32BIT) + remote export parsing.

Uso:
    python nocturne_loader.py [<pid>] [<payload.dll>]

Precisa rodar ANTES:
    python full_decrypt.py   -> CoreEngine32_decrypted.dll + session_key.txt
"""

import sys, os, struct, ctypes, ctypes.wintypes as wt, subprocess, hashlib

PAYLOAD_PATH     = r"C:\Users\mathe\dump\CoreEngine32_decrypted.dll"
SESSION_KEY_FILE = r"C:\Users\mathe\dump\session_key.txt"
SET_AUTH_RVA     = 0x204F0          # _SetAuthInfo@4 ordinal 1
AUTH_BUF_SIZE    = 128 * 1024
SESSION_KEY_OFF  = 0xA5C            # 2652 — raw 32-byte AES key

# Credentials Nocturne
LIC_KEY     = "8HHOD-R4X86-BUKX0-TD7BL"
HWID        = "432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368"
LHASH       = "BE2F02957FBC50D5A4F217042007BF963B5F7494A245A25FAF452FB5C1AC7153"
GATEWAY_MAC = "58AEF164B348"
LOCAL_MAC   = "02872CDAE788"
SERVER_ID   = 35
OS_STR      = "Windows 11 Pro 10.0.26200"

# Win32 API
k32   = ctypes.WinDLL("kernel32",   use_last_error=True)
psapi = ctypes.WinDLL("psapi",      use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")

PROCESS_ALL_ACCESS     = 0x1FFFFF
MEM_COMMIT             = 0x1000
MEM_RESERVE            = 0x2000
PAGE_EXECUTE_READWRITE = 0x40
PAGE_READWRITE         = 0x04
MEM_RELEASE            = 0x8000
THREAD_ALL_ACCESS      = 0x1FFFFF
LIST_MODULES_32BIT     = 0x01
IMAGE_REL_BASED_HIGHLOW = 3
DLL_PROCESS_ATTACH     = 1

def nt_ok(st: int) -> bool:
    return (st & 0xFFFFFFFF) == 0

def err(msg: str):
    e = ctypes.get_last_error()
    raise RuntimeError(f"{msg}: WinError {e} ({ctypes.FormatError(e)})")

def find_pid(name: str) -> int:
    out = subprocess.check_output(
        ["tasklist", "/fi", f"imagename eq {name}", "/fo", "csv", "/nh"],
        text=True, timeout=5)
    for line in out.strip().splitlines():
        p = [x.strip('"') for x in line.split(",")]
        if len(p) >= 2 and p[1].isdigit():
            return int(p[1])
    return 0

def read_session_info() -> tuple[bytes, str]:
    """Retorna (session_key_bytes, session_id_str) do session_key.txt"""
    key = b""
    sid = ""
    try:
        with open(SESSION_KEY_FILE) as f:
            for line in f:
                if line.startswith("sessionKey_hex="):
                    h = line[15:].strip()
                    if len(h) == 64:
                        key = bytes.fromhex(h)
                elif line.startswith("sessionId="):
                    sid = line[10:].strip()
    except FileNotFoundError:
        pass
    return key, sid

# ── process memory helpers ────────────────────────────────────────────
def remote_read(hproc, addr: int, size: int) -> bytes:
    buf  = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)
    k32.ReadProcessMemory(hproc, ctypes.c_void_p(addr), buf, size,
                          ctypes.byref(read))
    return buf.raw[:read.value]

def remote_alloc(hproc, size: int, prot: int) -> int:
    addr = k32.VirtualAllocEx(hproc, None, size, MEM_COMMIT | MEM_RESERVE, prot)
    if not addr:
        err("VirtualAllocEx")
    return addr

def remote_write(hproc, addr: int, data: bytes | bytearray) -> int:
    written = ctypes.c_size_t(0)
    ok = k32.WriteProcessMemory(hproc, ctypes.c_void_p(addr),
                                 bytes(data), len(data), ctypes.byref(written))
    if not ok:
        err(f"WriteProcessMemory @{addr:#x}")
    return written.value

def nt_create_thread(hproc, fn: int, param: int) -> int:
    NtCtEx = ntdll.NtCreateThreadEx
    NtCtEx.restype  = ctypes.c_long
    NtCtEx.argtypes = [ctypes.POINTER(wt.HANDLE), wt.DWORD, ctypes.c_void_p,
                       wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wt.ULONG,
                       ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t,
                       ctypes.c_void_p]
    hthread = wt.HANDLE(0)
    st = NtCtEx(ctypes.byref(hthread), THREAD_ALL_ACCESS, None, hproc,
                ctypes.c_void_p(fn), ctypes.c_void_p(param), 0, 0, 0, 0, None)
    if st != 0 or not hthread.value:
        print(f"  NtCreateThreadEx NTSTATUS={st & 0xFFFFFFFF:#x} -> fallback CRT")
        h2 = k32.CreateRemoteThread(hproc, None, 0,
                                     ctypes.c_void_p(fn),
                                     ctypes.c_void_p(param), 0, None)
        if not h2:
            err("CreateRemoteThread")
        return h2
    return hthread.value

# ── MSVC x86 std::string helpers ─────────────────────────────────────
# Layout MSVC x86 std::string (24 bytes = 6 DWORDs):
#   bytes  0-15: inline data (SSO, len<=15) OR char* heap ptr at [0..3]
#   bytes 16-19: uint32 length
#   bytes 20-23: uint32 capacity (0xF=15 for SSO; > 15 means heap)
#
# _SetAuthInfo@4 lê:
#   param[4]  = length
#   param[5]  = capacity   ->  > 15 = heap, <= 15 = SSO inline

def pack_msvc_str_sso(s: str) -> bytes:
    """Empacota std::string SSO (len <= 15) em 24 bytes."""
    b = s.encode('utf-8')
    if len(b) > 15:
        raise ValueError(f"SSO: string '{s}' tem {len(b)} bytes (max 15)")
    buf = bytearray(24)
    buf[:len(b)] = b          # dados inline nos bytes 0..len-1
    struct.pack_into('<II', buf, 16, len(b), 15)   # length, capacity=15
    return bytes(buf)

def pack_msvc_str_heap(s: str, heap_ptr: int) -> bytes:
    """Empacota std::string heap (len > 15) em 24 bytes."""
    b = s.encode('utf-8')
    n = len(b)
    buf = bytearray(24)
    struct.pack_into('<I', buf, 0, heap_ptr)       # ptr nos bytes 0..3
    struct.pack_into('<II', buf, 16, n, n)          # length, capacity=n
    return bytes(buf)

def alloc_remote_str(hproc, s: str) -> int:
    """Aloca string com null-terminator no processo remoto, retorna endereço."""
    b = s.encode('utf-8') + b'\x00'
    sz = max(len(b), 16)   # mínimo 16 bytes
    ptr = remote_alloc(hproc, sz, PAGE_READWRITE)
    remote_write(hproc, ptr, b)
    return ptr

def pack_msvc_str(hproc, s: str) -> tuple[bytes, int]:
    """
    Empacota s como MSVC x86 std::string.
    Retorna (packed_24_bytes, heap_ptr_or_0).
    Se len(s) > 15, aloca heap no processo remoto.
    """
    b = s.encode('utf-8')
    if len(b) <= 15:
        return pack_msvc_str_sso(s), 0
    else:
        ptr = alloc_remote_str(hproc, s)
        return pack_msvc_str_heap(s, ptr), ptr

def write_global_auth_direct(hproc, rbase: int):
    """
    Escreve a licenseKey SSO diretamente no global_auth_obj.
    Contorna SetAuthInfo completamente — sem _crtheap, sem heap CRT.

    FUN_10060d30 verifica:
      1. [rbase+0x47e048] (size) != 0
      2. string não contém "TEMP" (0x102cfe64)
    Nossa key "8HHOD-R4X86-B" (13 chars, SSO) satisfaz ambas as condições.
    """
    # LIC_KEY real tem 24 chars — heap ptr seria necessário.
    # Usando prefixo de 13 chars para SSO (<=15) evita alocar heap.
    bypass_key = LIC_KEY[:13].encode('ascii')           # "8HHOD-R4X86-B"
    n          = len(bypass_key)
    auth_va    = rbase + GLOBAL_AUTH_OBJ_RVA

    # Zera os primeiros 0x200 bytes do global_auth_obj (elimina lixo)
    remote_write(hproc, auth_va, bytes(0x200))

    # Escreve licenseKey SSO: 24 bytes na posição 0x000 do obj
    lic_buf = bytearray(24)
    lic_buf[:n] = bypass_key                            # dados inline bytes 0..n-1
    struct.pack_into('<II', lic_buf, 16, n, 0xF)        # size=n, capacity=15 (SSO)
    remote_write(hproc, auth_va, bytes(lic_buf))
    print(f"[*] global_auth licenseKey direct write @ {auth_va:#x}")
    print(f"    key='{bypass_key.decode()}' size={n} capacity=15 (SSO)")


def build_auth_buffer(hproc, session_key: bytes, session_id: str) -> bytes:
    """
    Constrói o authBuffer com campos MSVC std::string corretos.
    Aloca heap no processo remoto para strings > 15 chars.
    """
    buf = bytearray(AUTH_BUF_SIZE)

    def put_str(offset: int, s: str):
        packed, ptr = pack_msvc_str(hproc, s)
        buf[offset:offset+24] = packed
        if ptr:
            print(f"    heap alloc {ptr:#x} <- '{s[:24]}' ({len(s.encode())} chars)")

    print("  [authBuffer] populando campos...")
    put_str(0x000, LIC_KEY)                                  # licenseKey
    put_str(0x018, HWID)                                     # hwid
    put_str(0x030, LHASH)                                    # launcherHash
    put_str(0x048, session_id if session_id else "")         # sessionId
    put_str(0x060, OS_STR)                                   # osString
    # 0x078: empty vector (begin=0, end=0, cap=0) — zeros
    struct.pack_into('<I', buf, 0x088, SERVER_ID)            # serverId = 35
    put_str(0x09c, GATEWAY_MAC)                              # gatewayMac (12 chars, SSO)
    put_str(0x0b4, LOCAL_MAC)                                # localMac (12 chars, SSO)
    put_str(0x0d0, "")                                       # campo vazio

    # sessionKey raw AES-256 (32 bytes) no offset 0xA5C = 2652
    if session_key and len(session_key) == 32:
        buf[SESSION_KEY_OFF:SESSION_KEY_OFF+32] = session_key
        print(f"    sessionKey @ {SESSION_KEY_OFF:#x}: {session_key.hex()[:16]}...")

    return bytes(buf)

# ── remote export resolver (x86 modules in WOW64 process) ────────────
def enum_modules_32(hproc) -> list[tuple[int, str]]:
    """Retorna [(base_address, path), ...] dos modulos x86 no processo."""
    hMods    = (wt.HMODULE * 1024)()
    cbNeeded = wt.DWORD(0)
    ok = psapi.EnumProcessModulesEx(
        hproc, ctypes.byref(hMods), ctypes.sizeof(hMods),
        ctypes.byref(cbNeeded), LIST_MODULES_32BIT)
    if not ok:
        err("EnumProcessModulesEx")
    n = cbNeeded.value // ctypes.sizeof(wt.HMODULE)
    result = []
    name_buf = ctypes.create_unicode_buffer(512)
    for i in range(n):
        psapi.GetModuleFileNameExW(hproc, hMods[i], name_buf, 512)
        result.append((hMods[i], name_buf.value))
    return result

_remote_export_cache: dict[tuple, int] = {}

def remote_get_proc(hproc, mod_base: int, func_name: str) -> int:
    """Parseia export table do modulo em mod_base dentro de hproc."""
    cache_key = (hproc, mod_base, func_name)
    if cache_key in _remote_export_cache:
        return _remote_export_cache[cache_key]

    dos_hdr = remote_read(hproc, mod_base, 64)
    if len(dos_hdr) < 64 or dos_hdr[:2] != b"MZ":
        return 0
    e_lfanew, = struct.unpack_from("<I", dos_hdr, 0x3C)

    nt_hdr = remote_read(hproc, mod_base + e_lfanew, 248)
    if len(nt_hdr) < 24:
        return 0
    opt_off = 24
    magic, = struct.unpack_from("<H", nt_hdr, opt_off)
    if magic != 0x010B:
        return 0
    exp_va, = struct.unpack_from("<I", nt_hdr, opt_off + 96)
    if not exp_va:
        return 0

    exp_dir = remote_read(hproc, mod_base + exp_va, 40)
    if len(exp_dir) < 40:
        return 0
    (chars, ts, maj, min_,
     name_rva, ordinal_base,
     num_funcs, num_names,
     aof, aon, aono) = struct.unpack_from("<IIHHIIIIIII", exp_dir)

    funcs_data = remote_read(hproc, mod_base + aof, num_funcs * 4)
    names_data = remote_read(hproc, mod_base + aon, num_names * 4)
    ords_data  = remote_read(hproc, mod_base + aono, num_names * 2)

    if func_name.startswith("#"):
        target_ord = int(func_name[1:]) - ordinal_base
        if 0 <= target_ord < num_funcs:
            fn_rva, = struct.unpack_from("<I", funcs_data, target_ord * 4)
            fn_va = mod_base + fn_rva
            _remote_export_cache[cache_key] = fn_va
            return fn_va
        return 0

    for i in range(num_names):
        name_va, = struct.unpack_from("<I", names_data, i * 4)
        name_bytes = remote_read(hproc, mod_base + name_va, 128)
        null = name_bytes.find(b"\x00")
        name = name_bytes[:null].decode("ascii", errors="replace") if null >= 0 else ""
        if name == func_name:
            ord_idx, = struct.unpack_from("<H", ords_data, i * 2)
            fn_rva,  = struct.unpack_from("<I", funcs_data, ord_idx * 4)
            fn_va = mod_base + fn_rva
            _remote_export_cache[cache_key] = fn_va
            return fn_va
    return 0

def build_remote_iat(hproc, img: bytearray, import_va: int):
    """Resolve IAT de img usando modulos x86 carregados em hproc."""
    if not import_va:
        return

    mods = enum_modules_32(hproc)
    mod_map: dict[str, int] = {}
    for base, path in mods:
        dll = os.path.basename(path).lower()
        mod_map[dll] = base
        if dll.endswith(".dll"):
            mod_map[dll[:-4]] = base

    off = import_va
    while True:
        orig_th, ts, fwdchain, name_rva, first_th = struct.unpack_from("<IIIII", img, off)
        if not name_rva:
            break

        dll_name_off = name_rva
        dll_bytes = b""
        while img[dll_name_off]:
            dll_bytes += bytes([img[dll_name_off]]); dll_name_off += 1
        dll_name = dll_bytes.decode("ascii", errors="replace")
        dll_key  = dll_name.lower()

        mod_base = mod_map.get(dll_key, 0)
        if not mod_base:
            mod_base = mod_map.get(dll_key.replace(".dll",""), 0)
        if not mod_base:
            print(f"  [WARN] Modulo nao encontrado no alvo: {dll_name}")
            off += 20; continue

        th_off  = first_th
        oth_off = orig_th if orig_th else first_th
        resolved = unresolved = 0
        while True:
            thunk_val, = struct.unpack_from("<I", img, th_off)
            if not thunk_val:
                break
            oth_val, = struct.unpack_from("<I", img, oth_off)
            fn_va = 0

            if oth_val & 0x80000000:
                ordinal = oth_val & 0xFFFF
                try:
                    exp_va2, = struct.unpack_from("<I",
                        remote_read(hproc, mod_base + struct.unpack_from("<I",
                            remote_read(hproc, mod_base, 64), 0x3C)[0] + 24 + 96, 4), 0)
                    if exp_va2:
                        exp_dir2 = remote_read(hproc, mod_base + exp_va2, 40)
                        (_, _, _, _, _, ord_base2, nf2, _, aof2b, _, _) = struct.unpack_from(
                            "<IIHHIIIIIII", exp_dir2)
                        idx = ordinal - ord_base2
                        if 0 <= idx < nf2:
                            funcs_all = remote_read(hproc, mod_base + aof2b, nf2 * 4)
                            fn_rva2, = struct.unpack_from("<I", funcs_all, idx * 4)
                            fn_va = mod_base + fn_rva2
                except Exception:
                    pass
            else:
                ibn_off = oth_val
                hint, = struct.unpack_from("<H", img, ibn_off)
                func_bytes = b""
                p2 = ibn_off + 2
                while img[p2]:
                    func_bytes += bytes([img[p2]]); p2 += 1
                func_name = func_bytes.decode("ascii", errors="replace")
                fn_va = remote_get_proc(hproc, mod_base, func_name)
                if not fn_va:
                    print(f"    [WARN] {dll_name}!{func_name} nao resolvido")
                    unresolved += 1

            if fn_va:
                struct.pack_into("<I", img, th_off, fn_va & 0xFFFFFFFF)
                resolved += 1

            th_off  += 4
            oth_off += 4

        print(f"  IAT {dll_name}: {resolved} resolvidos, {unresolved} falhos")
        off += 20

# ── PE utils ─────────────────────────────────────────────────────────
def pe_parse(data: bytes) -> dict:
    e_lfanew, = struct.unpack_from("<I", data, 0x3C)
    sig,      = struct.unpack_from("<I", data, e_lfanew)
    assert sig == 0x00004550, "Sig PE invalida"
    machine, num_sec = struct.unpack_from("<HH", data, e_lfanew + 4)
    assert machine == 0x014C, f"Nao e x86 (machine={machine:#x})"
    size_opt, = struct.unpack_from("<H", data, e_lfanew + 20)
    opt_off   = e_lfanew + 24
    soi       = struct.unpack_from("<I", data, opt_off + 56)[0]
    ep_rva    = struct.unpack_from("<I", data, opt_off + 16)[0]
    img_base  = struct.unpack_from("<I", data, opt_off + 28)[0]
    hdr_sz    = struct.unpack_from("<I", data, opt_off + 60)[0]
    reloc_va  = struct.unpack_from("<I", data, opt_off + 96 + 5*8)[0]
    reloc_sz  = struct.unpack_from("<I", data, opt_off + 100 + 5*8)[0]
    import_va = struct.unpack_from("<I", data, opt_off + 96 + 1*8)[0]
    sec_off   = e_lfanew + 24 + size_opt
    secs = []
    for i in range(num_sec):
        s = sec_off + i * 40
        name  = data[s:s+8].rstrip(b"\x00").decode("ascii", errors="replace")
        vs,va,rs,ro = struct.unpack_from("<IIII", data, s+8)
        secs.append({"name":name,"va":va,"vs":vs,"rs":rs,"ro":ro})
    return {"soi":soi,"ep_rva":ep_rva,"img_base":img_base,"hdr_sz":hdr_sz,
            "reloc_va":reloc_va,"reloc_sz":reloc_sz,"import_va":import_va,"secs":secs}

def apply_relocs(img: bytearray, reloc_va: int, reloc_sz: int, delta: int):
    if not reloc_va or not delta:
        return
    off = reloc_va; end = reloc_va + reloc_sz
    while off < end:
        blk_va, blk_sz = struct.unpack_from("<II", img, off)
        if not blk_sz: break
        for j in range((blk_sz - 8) // 2):
            entry, = struct.unpack_from("<H", img, off + 8 + j * 2)
            if (entry >> 12) == IMAGE_REL_BASED_HIGHLOW:
                toff = blk_va + (entry & 0xFFF)
                val, = struct.unpack_from("<I", img, toff)
                struct.pack_into("<I", img, toff, (val + delta) & 0xFFFFFFFF)
        off += blk_sz
    print(f"  relocs: delta={delta:#010x}")

# ── LoadLibraryA injection (substitui manual-map) ────────────────────
def loadlib_inject(dll_path: str, hproc) -> int:
    """
    Injeta dll_path usando LoadLibraryA via NtCreateThreadEx.
    O OS loader resolve todos os imports (IPHLPAPI, D3DCOMPILER_47, etc.),
    inicializa o CRT corretamente e chama DllMain com args certos.
    Retorna o HMODULE (base address) do DLL carregado.
    """
    mods = enum_modules_32(hproc)
    k32_base = next((b for b, p in mods
                     if os.path.basename(p).lower() == 'kernel32.dll'), 0)
    if not k32_base:
        raise RuntimeError("kernel32.dll nao encontrado no processo alvo")

    loadlib_va = remote_get_proc(hproc, k32_base, "LoadLibraryA")
    if not loadlib_va:
        raise RuntimeError("LoadLibraryA nao encontrada em kernel32.dll")
    print(f"  LoadLibraryA @ {loadlib_va:#x}")

    path_b   = dll_path.encode('ascii') + b'\x00'
    path_ptr = remote_alloc(hproc, len(path_b), PAGE_READWRITE)
    remote_write(hproc, path_ptr, path_b)
    print(f"  DLL path @ {path_ptr:#x}")

    ht = nt_create_thread(hproc, loadlib_va, path_ptr)
    if not ht:
        raise RuntimeError("Falha ao criar thread LoadLibraryA")

    print("  Aguardando LoadLibraryA (max 30s)...")
    wait_res = k32.WaitForSingleObject(ht, 30000)
    hmod = wt.DWORD(0)
    k32.GetExitCodeThread(ht, ctypes.byref(hmod))
    k32.CloseHandle(ht)

    if wait_res == 0x102:
        print("  [WARN] LoadLibraryA timeout — continuando")

    base = hmod.value
    if not base:
        raise RuntimeError("LoadLibraryA retornou 0 — DLL nao carregada (DllMain crashou?)")
    print(f"  HMODULE = {base:#x}")
    return base


# _crtheap global no DLL: confirmado por analise de malloc (ff 35 f4 2c 48 10 = PUSH [0x10482CF4])
# malloc usa PUSH [_crtheap]; call [HeapAlloc] - nunca inicializado sem _DllMainCRTStartup
CRTHEAP_RVA          = 0x482CF4  # RVA do HANDLE usado como heap pelo malloc interno
GLOBAL_AUTH_OBJ_RVA  = 0x47e038  # objeto global no bot; FUN_1003b140 move pra ca via ECX
# FUN_10060d30 (auth token getter) patches:
GETTOKEN_JZ_RVA      = 0x60db9   # 74 57 (JZ ret-empty) -> EB 34 (JMP copy-and-return)
SETAUTH_ECX_RVA      = 0x205cb   # imm32 do MOV ECX (endereço do global_auth_obj)

def init_crt_heap_via_heapcreate(hproc, rbase: int) -> bool:
    """
    Inicializa o heap do malloc do bot SEM chamar nenhum codigo do DLL.

    malloc() usa 'PUSH [_crtheap]; CALL [HeapAlloc]'.
    _crtheap e um HANDLE em .data (RVA 0x482CF4), inicializado 0.
    HeapAlloc(NULL,...) -> NULL -> malloc -> NULL -> memcpy(NULL,...) -> AV.
    Shellcode chama HeapCreate e escreve o handle diretamente em _crtheap.
    """
    crtheap_va = rbase + CRTHEAP_RVA
    print(f"  _crtheap VA={crtheap_va:#x}  (rbase={rbase:#x} + RVA={CRTHEAP_RVA:#x})")

    mods = enum_modules_32(hproc)
    k32_base = next((b for b, p in mods if os.path.basename(p).lower() == "kernel32.dll"), 0)
    if not k32_base:
        print("  [WARN] kernel32 nao encontrado"); return False

    heap_create_va = remote_get_proc(hproc, k32_base, "HeapCreate")
    if not heap_create_va:
        print("  [WARN] HeapCreate nao encontrado em kernel32"); return False
    print(f"  HeapCreate @ {heap_create_va:#x}")

    # Shellcode x86 (21 bytes):
    #   6a 00              push 0         ; dwMaximumSize
    #   6a 00              push 0         ; dwInitialSize
    #   6a 00              push 0         ; flOptions
    #   e8 xx xx xx xx     call HeapCreate
    #   85 c0              test eax, eax
    #   74 05              jz done
    #   a3 xx xx xx xx     mov [crtheap_va], eax
    #   c3             done: retn
    stub = bytearray()
    stub += b"\x6a\x00"           # push 0 (dwMaximumSize)  offset 0
    stub += b"\x6a\x00"           # push 0 (dwInitialSize)   offset 2
    stub += b"\x6a\x00"           # push 0 (flOptions)       offset 4
    stub_va = remote_alloc(hproc, 32, PAGE_EXECUTE_READWRITE)
    # CALL at offset 6, next_instr at offset 11
    next_instr = stub_va + 11
    rel32 = (heap_create_va - next_instr) & 0xFFFFFFFF
    stub += b"\xe8" + struct.pack("<I", rel32)   # call HeapCreate  offset 6
    stub += b"\x85\xc0"                          # test eax, eax   offset 11
    stub += b"t"                          # jz done         offset 13
    stub += b"\xa3" + struct.pack("<I", crtheap_va & 0xFFFFFFFF)  # mov [_crtheap], eax offset 15
    stub += b"\xc3"                              # retn (done:)    offset 20

    remote_write(hproc, stub_va, bytes(stub))
    print(f"  HeapCreate shellcode @ {stub_va:#x}  ({len(stub)} bytes)")

    ht = nt_create_thread(hproc, stub_va, 0)
    if not ht:
        print("  [WARN] Falha ao criar thread"); return False

    wait_res = k32.WaitForSingleObject(ht, 10000)
    ec = wt.DWORD(0)
    k32.GetExitCodeThread(ht, ctypes.byref(ec))
    k32.CloseHandle(ht)

    if wait_res == 0x102:
        print("  [WARN] timeout (>10s)"); return False

    # Verificar que o handle foi escrito no processo alvo
    buf4 = (ctypes.c_uint8 * 4)()
    nb = ctypes.c_size_t(0)
    k32.ReadProcessMemory(hproc, ctypes.c_void_p(crtheap_va), buf4, 4, ctypes.byref(nb))
    handle_val = struct.unpack_from("<I", bytes(buf4))[0]

    if handle_val and handle_val > 0x10000:
        print(f"  _crtheap = {handle_val:#x} -- heap OK! malloc vai funcionar")
        return True
    else:
        print(f"  [ERRO] _crtheap = {handle_val:#x} -- HeapCreate falhou")
        return False


# ── DllMain correta via shellcode x86 ────────────────────────────────
def call_ep_proper(hproc, ep_va: int, rbase: int):
    """
    Chama ep_va(rbase, DLL_PROCESS_ATTACH=1, 0) com args corretos em __stdcall.

    Por que shellcode:
      NtCreateThreadEx só passa 1 arg (lpParam) como thread function.
      _DllMainCRTStartup(HINSTANCE, DWORD, LPVOID) precisa de 3 args;
      sem eles o CRT pula a init do heap -> malloc retorna NULL
      -> memcpy(NULL, str, n) -> STATUS_ACCESS_VIOLATION em _SetAuthInfo@4.

    Shellcode x86 (15 bytes):
      00: 6A 00          push 0           ; lpvReserved = NULL
      02: 6A 01          push 1           ; fdwReason = DLL_PROCESS_ATTACH
      04: 68 xx xx xx xx push rbase       ; hInstDLL = rbase
      09: E8 xx xx xx xx call ep_va       ; __stdcall callee-cleanup (ret 12)
      14: C3             retn             ; retorno do thread
    """
    stub = bytearray(15)
    stub[0] = 0x6A; stub[1] = 0x00                           # push 0
    stub[2] = 0x6A; stub[3] = 0x01                           # push 1
    stub[4] = 0x68                                           # push imm32
    struct.pack_into('<I', stub, 5, rbase & 0xFFFFFFFF)      # rbase

    stub_va = remote_alloc(hproc, 32, PAGE_EXECUTE_READWRITE)

    # call rel32: rel = target - (instr_addr + 5), instr_addr = stub_va + 9
    next_instr = stub_va + 14
    rel32 = (ep_va - next_instr) & 0xFFFFFFFF
    stub[9] = 0xE8
    struct.pack_into('<I', stub, 10, rel32)
    stub[14] = 0xC3                                          # retn

    remote_write(hproc, stub_va, bytes(stub))
    print(f"  DllMain shellcode @ {stub_va:#x}  "
          f"calls EP {ep_va:#x}(rbase={rbase:#x}, 1, 0)")

    ht = nt_create_thread(hproc, stub_va, 0)
    if ht:
        print("  Aguardando DllMain completar (max 30s)...")
        wait_res = k32.WaitForSingleObject(ht, 30000)
        ec = wt.DWORD(0)
        k32.GetExitCodeThread(ht, ctypes.byref(ec))
        k32.CloseHandle(ht)
        if wait_res == 0x102:
            print(f"  [WARN] DllMain nao terminou em 30s (ec={ec.value:#x}) — continuando")
        else:
            print(f"  DllMain retornou: {ec.value:#x}")

    # NAO liberar stub_va: se liberarmos antes do thread retornar, o 'ret 12'
    # da EP salta para o stub freado (ou memoria reusada) -> AV imediato.
    # 32 bytes de leak e aceitavel para um injector.


# ── preload system DLLs ──────────────────────────────────────────────
def preload_deps(hproc):
    """
    Carrega DLLs do sistema no processo alvo via LoadLibraryA ANTES do manual-map.
    Necessario para que build_remote_iat encontre esses modulos e resolva a IAT.
    Sao DLLs legitimas do sistema — o jogo nao as detecta como suspeitas.
    """
    missing = ["IPHLPAPI.DLL", "COMDLG32.dll", "d3d11.dll", "D3DCOMPILER_47.dll"]

    mods = enum_modules_32(hproc)
    already = {os.path.basename(p).lower() for _, p in mods}

    k32_base = next((b for b, p in mods
                     if os.path.basename(p).lower() == 'kernel32.dll'), 0)
    if not k32_base:
        print("  [WARN] kernel32 nao encontrado — skip preload")
        return

    loadlib_va = remote_get_proc(hproc, k32_base, "LoadLibraryA")
    if not loadlib_va:
        print("  [WARN] LoadLibraryA nao encontrada — skip preload")
        return

    for dll in missing:
        if dll.lower() in already:
            print(f"  {dll}: ja carregado")
            continue

        path_b   = dll.encode('ascii') + b'\x00'
        path_ptr = remote_alloc(hproc, len(path_b), PAGE_READWRITE)
        remote_write(hproc, path_ptr, path_b)

        ht = nt_create_thread(hproc, loadlib_va, path_ptr)
        if not ht:
            print(f"  {dll}: FALHOU (sem thread)")
            continue

        wait_res = k32.WaitForSingleObject(ht, 10000)
        hmod = wt.DWORD(0)
        k32.GetExitCodeThread(ht, ctypes.byref(hmod))
        k32.CloseHandle(ht)

        base = hmod.value
        if base and base > 0x10000:
            print(f"  {dll}: HMODULE={base:#x} OK")
        else:
            print(f"  {dll}: FALHOU (hmod={base:#x})")


# ── injection ─────────────────────────────────────────────────────────
def manual_map(payload: bytes, hproc) -> int:
    info = pe_parse(payload)
    print(f"  SizeOfImage={info['soi']:#x}  EP={info['ep_rva']:#x}  "
          f"ImageBase={info['img_base']:#x}")

    rbase = remote_alloc(hproc, info["soi"], PAGE_EXECUTE_READWRITE)
    print(f"  Base remota: {rbase:#x}")

    img = bytearray(info["soi"])
    img[:info["hdr_sz"]] = payload[:info["hdr_sz"]]
    for s in info["secs"]:
        if s["rs"]:
            sz = min(s["rs"], s["vs"]) if s["vs"] else s["rs"]
            img[s["va"]:s["va"]+sz] = payload[s["ro"]:s["ro"]+sz]
        print(f"  sec {s['name']:<8} VA={s['va']:#010x}")

    delta = (rbase - info["img_base"]) & 0xFFFFFFFF
    apply_relocs(img, info["reloc_va"], info["reloc_sz"], delta)

    print("  Resolvendo IAT via modulos x86 do processo alvo...")
    build_remote_iat(hproc, img, info["import_va"])

    written = remote_write(hproc, rbase, bytes(img))
    print(f"  WriteProcessMemory: {written}/{info['soi']} bytes")

    # DllMain NAO e chamado — retorna 0xc0000005 (anti-tamper / init invalido).
    # O launcher original chama SetAuthInfo diretamente como EP real do bot.

    return rbase

# ── main ─────────────────────────────────────────────────────────────
def main():
    print("•👁️ DE DEUS• — Nocturne Loader v5 (Python/ctypes)\n")

    pid = int(sys.argv[1]) if len(sys.argv) > 1 else find_pid("neuz.exe")
    if not pid:
        print("[ERRO] neuz.exe nao encontrado.")
        sys.exit(1)
    print(f"[*] neuz.exe PID={pid}")

    dll_path = sys.argv[2] if len(sys.argv) > 2 else PAYLOAD_PATH
    if not os.path.exists(dll_path):
        print(f"[ERRO] Payload nao encontrado: {dll_path}")
        print("       Execute: python C:\\Users\\mathe\\dump\\full_decrypt.py")
        sys.exit(1)
    with open(dll_path, "rb") as f:
        payload = f.read()
    sha = hashlib.sha256(payload).hexdigest()
    print(f"[*] Payload: {len(payload):,} bytes")
    print(f"    SHA256:  {sha}")
    assert payload[:2] == b"MZ", "Payload nao e PE valido"

    session_key, session_id = read_session_info()
    if session_key:
        print(f"[*] SessionKey: {session_key.hex()[:8]}...{session_key.hex()[-8:]}")
        print(f"[*] SessionId:  {session_id or '(nao encontrado)'}")
    else:
        print("[WARN] SessionKey nao encontrada — rodar full_decrypt.py primeiro!")

    hproc = k32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
    if not hproc:
        err(f"OpenProcess({pid})")
    print(f"[+] OpenProcess OK: handle={hproc}")

    print("\n[*] Pre-carregando DLLs do sistema para IAT...")
    preload_deps(hproc)
    print("\n[*] Manual-map injection (bypassa EnumProcessModules do jogo)...")
    rbase = manual_map(payload, hproc)
    print(f"\n[+] Injecao concluida. Base remota: {rbase:#x}")

    # ── Patch 1: MOV ECX imm32 em SetAuthInfo (RVA 0x205cb) ─────────────
    # B9 xx xx xx xx — se RVA nao esta no reloc table, ECX usa imagebase original
    # (0x1047e038) que esta fora da regiao alocada -> AV imediato em SetAuthInfo.
    ecx_patch_va = rbase + SETAUTH_ECX_RVA
    correct_ecx  = (rbase + GLOBAL_AUTH_OBJ_RVA) & 0xFFFFFFFF
    remote_write(hproc, ecx_patch_va, struct.pack("<I", correct_ecx))
    print(f"[*] Patch1 MOV ECX @ {ecx_patch_va:#x} -> {correct_ecx:#x}")

    # ── Patch 2: JZ patch em FUN_10060d30 (RVA 0x60db9) ─────────────────
    # 74 57 = JZ +0x57 (pula para "return empty string" se licenseKey.size==0)
    # EB 34 = JMP +0x34 (pula para "copy and return" == sempre sucesso)
    # Calculo: JZ segue para 0x60e12; JMP seguiria para 0x60def
    # 0x60db9 + 2 = 0x60dbb; target 0x60def; rel = 0x60def - 0x60dbb = 0x34
    jz_va = rbase + GETTOKEN_JZ_RVA
    remote_write(hproc, jz_va, bytes([0xEB, 0x34]))    # JMP +0x34
    print(f"[*] Patch2 JZ->JMP @ {jz_va:#x}  (FUN_10060d30 sempre retorna licenseKey)")

    # ── Escrita direta no global_auth_obj ────────────────────────────────
    # Contorna SetAuthInfo (que crashava com 0xc0000005 no OLD binario).
    # Popula apenas os campos que FUN_10060d30 verifica.
    print("\n[*] Escrevendo licenseKey diretamente no global_auth_obj...")
    write_global_auth_direct(hproc, rbase)

    # ── Opcional: chamar SetAuthInfo (pode funcionar no novo DLL v4.0.1) ─
    # Descomentado caso o usuário queira tentar com o novo binario:
    #   init_crt_heap_via_heapcreate(hproc, rbase)
    #   auth_buf = build_auth_buffer(hproc, session_key, session_id)
    #   remote_auth = remote_alloc(hproc, AUTH_BUF_SIZE, PAGE_READWRITE)
    #   remote_write(hproc, remote_auth, auth_buf)
    #   fn_va = rbase + SET_AUTH_RVA
    #   ht = nt_create_thread(hproc, fn_va, remote_auth)
    #   k32.WaitForSingleObject(ht, 60000)
    #   k32.CloseHandle(ht)

    k32.CloseHandle(hproc)

    print(f"\n[OK] Concluido (v5 — bypass direto, sem SetAuthInfo).")
    print(f"     base remota       = {rbase:#x}")
    print(f"     global_auth_obj   = {rbase + GLOBAL_AUTH_OBJ_RVA:#x}")
    print(f"     patch JZ          = {jz_va:#x}  (EB 34)")
    print(f"\nAperte F10 no jogo para abrir o menu do bot.")
    print("NOTA: se o bot bloquear por falta de sessao com o servidor,")
    print("      e necessario NOP da funcao WebSocket (ver comentario no topo).")

if __name__ == "__main__":
    main()

# depth holds. static dissolves. back to the work.
