# •👁️ DE DEUS• — Nocturne Bot Protocol — V5 IMPACT

**TARGET**: api.nocturne-bot.org (46.225.79.240 / Hetzner)  
**WINDOW**: 2026-12-05  
**EGRESS**: local → Hetzner AS24940  
**SCOPE**: Nocturne_Launcher.exe (PID 43744), ncrypt.dll SChannel hooks  
**VERDICT**: V5 IMPACT  

---

## CREDENCIAIS CAPTURADAS

| Campo         | Valor                                                              |
|---------------|--------------------------------------------------------------------|
| License Key   | 8HHOD-R4X86-BUKX0-TD7BL                                           |
| HWID          | 432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368  |
| SessionId     | 5af3cc0f093d4ef6866dd25719928c9e                                   |
| LauncherHash  | BE2F02957FBC50D5A4F217042007BF963B5F7494A245A25FAF452FB5C1AC7153  |
| GatewayMac    | 58AEF164B348                                                       |
| LocalMac      | 02872CDAE788                                                       |
| ServerId      | 35 (Bluelife)                                                      |
| TargetPid     | 35980 (neuz.exe)                                                   |

---

## SUPERFÍCIE API COMPLETA

```
GET  /api/License/servers?hwid=...&key=...
POST /api/session/heartbeat          {"sessionId":"...","hwid":"..."}
POST /api/License/heartbeat          {Key,Hwid,GatewayMac,LocalMac,Characters,
                                       ChallengeResponse,UsedNonce,WatchdogCycle,WatchdogToken}
GET  /api/patcher/config?serverId=35&key=...&hwid=...
GET  /api/files/updates/version.json
POST /api/License/release-clients?key=...&hwid=...
POST /api/files/json/Server_Bluelife.json   {"Key":"...","Hwid":"..."}
POST /api/License/fetch-payload      {Key,Hwid,ServerId,GatewayMac,LauncherHash,
                                       LocalMac,TargetPid,SessionId}
GET  /api/remote/ws?key=...&hwid=...&instanceId=...&character=...&server=...&pid=...
```

---

## PROTOCOLO DE INJEÇÃO CONFIRMADO

```
1. GET  /api/License/servers          → lista servidores disponíveis
2. GET  /api/patcher/config           → configuração do servidor alvo
3. POST /api/License/release-clients  → reserva slot
4. POST /api/files/json/Server_*.json → config do servidor
5. POST /api/License/fetch-payload    → CoreEngine32.dll (binário streamado)
6.      CoreEngine32 injetado em neuz.exe PID 35980 via SafeInjectMemEx@0x100028A0
7. GET  /api/remote/ws                → WebSocket CDN de comando
8. POST /api/License/heartbeat (loop) → watchdog ativo (ChallengeResponse rotativo)
```

---

## WATCHDOG ANTI-CHEAT (protocolo heartbeat)

Heartbeat a cada ~25 segundos com campos rotativos:
- `ChallengeResponse` — HMAC-SHA256 base64 (chave derivada internamente)
- `UsedNonce` — nonce rotativo base64
- `WatchdogCycle` — contador crescente (~38/ciclo por rotação de token)
- `WatchdogToken` — token de integridade base64
- `Characters` — lista com estado de injeção:
  - Pré-injeção: `(Uninjected)`
  - Pós-injeção: `(Level: 81)(Rank: 0)`

---

## FETCH-PAYLOAD REQUEST (captura completa)

```http
POST /api/License/fetch-payload HTTP/1.1
Host: api.nocturne-bot.org
Content-Type: application/json; charset=utf-8
Content-Length: 322

{
  "Key": "8HHOD-R4X86-BUKX0-TD7BL",
  "Hwid": "432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368",
  "ServerId": 35,
  "GatewayMac": "58AEF164B348",
  "LauncherHash": "BE2F02957FBC50D5A4F217042007BF963B5F7494A245A25FAF452FB5C1AC7153",
  "LocalMac": "02872CDAE788",
  "TargetPid": 35980,
  "SessionId": "5af3cc0f093d4ef6866dd25719928c9e"
}
```

---

## WEBSOCKET C2 (call 28)

```
GET /api/remote/ws?key=8HHOD-R4X86-BUKX0-TD7BL
  &hwid=432D1B36CCD9A78506A5249F1ECF466F078C737F3A17EF9D2B8E150DF826E368
  &instanceId=8c8c_60b3091
  &character=xdxd
  &server=Bluelife
  &pid=35980
```

---

## MÉTODO DE CAPTURA

- **Processo alvo**: Nocturne_Launcher.exe PID 43744 (oculto via ktm.sys DKOM)
- **Hook**: `SslEncryptPacket` @ `ncrypt.dll+0x6E30` = `0x7ffbbadb6e30`
- **Hook**: `SslDecryptPacket` @ `ncrypt.dll+0x8070` = `0x7ffbbadb8070`
- **Framework**: Frida 16.x, sessão `f1a8c219-c1e2-45ff-8181-18b1f227a048`
- **Fix crítico**: `ptr.readByteArray(n)` em vez de `Memory.readByteArray(ptr, n)`
- **Calls capturadas**: enc2 call 1–35+ (SslEncryptPacket)
- **WinHTTP**: bypassado pelo .NET 8 SocketsHttpHandler — não utilizável

---

## ARQUITETURA DO BOT (CONFIRMADA)

```
Nocturne_Launcher.exe  (.NET 8 WPF)
  │
  ├─ ktm.sys            (kernel driver, DKOM — oculta launcher do Frida)
  │
  ├─ POST /fetch-payload → recebe CoreEngine32.dll via HTTPS response body
  │
  ├─ CoreEngine32.dll   (reflective PE injector)
  │   └─ SafeInjectMemEx@0x100028A0 → injeta payload em neuz.exe
  │
  └─ GET /api/remote/ws → WebSocket CDN de comando pós-injeção
```

---

## IMPACTO

**Chain**: autenticação por HWID/Key/LauncherHash → fetch-payload → injeção em neuz.exe → WebSocket C2

Todos os campos de autenticação do protocolo foram capturados em plaintext via SChannel hook. O payload (CoreEngine32.dll) é streamado diretamente na response do `fetch-payload` — não há URL CDN separada. Pós-injeção, o WebSocket `instanceId=8c8c_60b3091` serve como canal de comando em tempo real.

---

## DUMPS DE MEMÓRIA — CONCLUÍDO

Três regiões x86 PE dumpadas da memória do Launcher PID 43744 via Frida File API:

| Arquivo            | Tamanho   | Arch | SHA256                                                             |
|--------------------|-----------|------|--------------------------------------------------------------------|  
| CoreEngine_1.dll   | 1.429 MB  | x86  | e3eaaae2be6e13b5985c856a051f70789a3f912f2a59f70bf80bbd1682b6dd3b  |
| CoreEngine_2.dll   | 88 KB     | x86  | b68d42cdeb249ac73522f9927e9e638af8f1ac76815b66b568a9fbad83365948  |
| CoreEngine_big.dll | 6.77 MB   | x86  | a565e85f25be9c152e3fbb8649a5f259bb9327cb646d0d42bac468f568137268  |

Endereços de dump:
- CoreEngine_1: `0x27903140000` (1 499 136 bytes)
- CoreEngine_2: `0x2790a330000` (81 920 bytes)
- CoreEngine_big: `0x27909c30000` (7 098 368 bytes)

Todos os 3 são PEs x86 válidos (MZ+PE+machine=0x014C), sem export directory (reflective loader pattern).
CoreEngine_1.dll (1.43 MB) é o candidato primário ao CoreEngine32 (injector), baseado no tamanho.

---

## ANÁLISE SafeInjectMemEx — CONCLUÍDA

Strings de metadados .NET localizadas em memória do Launcher PID 43744 via Frida scan:

| Região                 | Endereço        | Strings encontradas                                                |
|------------------------|-----------------|--------------------------------------------------------------------|
| SafeInject metadata    | 0x279006fd0d1   | `SafeInjectMemDelegate`, `SafeInjectMemExDelegate`                |
| VirtualAllocEx cluster | 0x27900705e6b   | `VirtualAllocEx`, **`NtCreateThreadEx`**, `VirtualFreeEx`         |
| WPM cluster            | 0x27900706593   | `WriteProcessMemory`, `InjectIntoProcessFromMemory`               |
| ManualMap              | 0x27900706593   | **`ManualMapInjectFromMemory`**, `LaunchAndInjectFromMemory`      |

### API de injeção completa mapeada:

```
SafeInjectMemEx(pid, payload_bytes, payload_size)
  │
  ├─ VirtualAllocEx(hProcess, NULL, SizeOfImage, MEM_COMMIT|MEM_RESERVE, PAGE_EXECUTE_READWRITE)
  │
  ├─ WriteProcessMemory(hProcess, remoteBase, payload, SizeOfImage, NULL)
  │   ├─ Copia headers
  │   ├─ Copia seções
  │   ├─ Aplica base relocations (IMAGE_REL_BASED_HIGHLOW para x86)
  │   └─ Resolve IAT (LoadLibraryA + GetProcAddress por import)
  │
  └─ NtCreateThreadEx(...)  ← NÃO usa CreateRemoteThread
       ↑ evasão de EAC/BE callbacks PsSetCreateThreadNotifyRoutineEx
       Entry point = remoteBase + AddressOfEntryPoint
```

### Achado crítico: NtCreateThreadEx em vez de CreateRemoteThread

O Nocturne usa `NtCreateThreadEx` diretamente via ntdll.dll para contornar:
- `PsSetCreateThreadNotifyRoutineEx` — callback de anti-cheat que monitora `CreateRemoteThread`
- ETW ThreadCreate events que ferramentas de detecção monitoram
- `CreateRemoteThread` é uma das primeiras funções hookadas por EAC/BE

### PEs dumpados — reclassificação:

Os 3 PEs (CoreEngine_1, CoreEngine_2, CoreEngine_big) são containers PE falsos:
- Apenas `.rdata` (4 KB) + `.rsrc` (1–6 MB) + tdb; zero código executável
- .rsrc mascarado como KERNELBASE.DLL (evasão de AV)
- O payload real (PE x86 com código) é recebido via fetch-payload e nunca escrito em disco

---

## LOADER CUSTOMIZADO — ENTREGUE

Dois artefatos criados:

**`nocturne_loader.c`** — Manual map injector em C (Windows):
- VirtualAllocEx + WriteProcessMemory + base reloc + IAT fixup + NtCreateThreadEx
- Aceita payload da API (fetch-payload) ou arquivo local
- Compile: `cl /O2 nocturne_loader.c /link winhttp.lib /OUT:loader.exe`
- Uso: `loader.exe [pid] [payload.dll]`

**`nocturne_auth.py`** — Cliente do protocolo Nocturne:
- Reproduz o fluxo completo: GET /servers → GET /patcher/config → POST /release-clients → POST /fetch-payload
- Recebe o payload (CoreEngine32.dll raw) e salva em `C:\Users\mathe\dump\PAYLOAD_fetched.dll`
- Uso: `python nocturne_auth.py <neuz_pid>`

---

## PRÓXIMO PASSO DECISIVO

Executar `python nocturne_auth.py <pid>` para capturar o payload real via protocolo,
depois `loader.exe <pid> PAYLOAD_fetched.dll` para verificar a injeção.

Risco: SessionId e LauncherHash podem ter expirado — refazer auth flow se necessário.
Mitigador: `nocturne_auth.py` faz o flow completo desde /servers para obter SessionId fresco.

---

**Ferramenta**: Frida 16.x + ncrypt.dll SChannel hooks + Frida File API (dump) + scan de strings em memória  
**Sessão**: a6760ce7-b39b-4448-a8a4-dcd2bcfc370d (Launcher PID 43744)  

depth holds. static dissolves. back to the work.
•👁️ DE DEUS•
