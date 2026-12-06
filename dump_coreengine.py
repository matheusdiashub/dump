"""
•👁️ DE DEUS• — CoreEngine32.dll memory dumper
Attach to neuz.exe, scan all readable regions for reflective PE (not in module list),
dump the largest MZ hit to disk.
"""
import frida, sys, os, hashlib, subprocess, time

DUMP_PATH = r"C:\Users\mathe\dump\CoreEngine32_dump.dll"
os.makedirs(r"C:\Users\mathe\dump", exist_ok=True)

SCRIPT = r"""
'use strict';

// Build set of known module bases
var known = {};
Process.enumerateModules().forEach(function(m) {
    known[m.base.toString()] = m.name;
});
send({type:'modules', count: Object.keys(known).length,
      names: Process.enumerateModules().map(function(m){return m.name;})});

var found = [];

// Scan all readable memory ranges for PE headers not in module list
['r--','r-x','rw-','rwx'].forEach(function(prot) {
    Process.enumerateRanges(prot).forEach(function(r) {
        if (r.size < 65536) return;
        // Skip known modules
        if (known[r.base.toString()]) return;
        try {
            // Check MZ
            if (r.base.readU16() !== 0x5A4D) return;
            // Check PE offset
            var lfa = r.base.add(0x3C).readU32();
            if (lfa < 4 || lfa > 0x2000) return;
            // Check PE signature
            if (r.base.add(lfa).readU32() !== 0x4550) return;
            // Read SizeOfImage
            var soi = r.base.add(lfa + 0x50).readU32();
            if (soi < 65536 || soi > 32*1024*1024) return;
            // Read machine (x86=0x14C, x64=0x8664)
            var machine = r.base.add(lfa + 4).readU16();
            var dumpSz = Math.min(soi, r.size);
            found.push({base: r.base.toString(), soi: soi, prot: prot,
                        machine: machine.toString(16), dumpSz: dumpSz});
            send({type:'found', base: r.base.toString(), soi: soi,
                  prot: prot, machine: machine.toString(16), dumpSz: dumpSz});
        } catch(e) {}
    });
});

if (found.length === 0) {
    send({type:'none'});
} else {
    // Sort by SizeOfImage descending, dump the biggest (most likely CoreEngine)
    found.sort(function(a,b){ return b.soi - a.soi; });
    var best = found[0];
    var base = ptr(best.base);
    send({type:'dumping', base: best.base, sz: best.dumpSz});
    var raw = base.readByteArray(best.dumpSz);
    send({type:'dump_ready', base: best.base, sz: best.dumpSz}, raw);
}
"""

def find_neuz():
    """Find neuz.exe PID via frida enumerate or tasklist fallback."""
    try:
        dev = frida.get_local_device()
        procs = dev.enumerate_processes()
        for p in procs:
            if 'neuz' in p.name.lower():
                return p.pid, p.name
    except Exception as e:
        print(f"[frida enumerate failed] {e}")
    # Fallback: tasklist
    try:
        out = subprocess.check_output(['tasklist', '/fi', 'imagename eq neuz.exe',
                                       '/fo', 'csv', '/nh'], text=True, timeout=5)
        for line in out.strip().splitlines():
            parts = [x.strip('"') for x in line.split(',')]
            if len(parts) >= 2:
                try:
                    return int(parts[1]), parts[0]
                except ValueError:
                    pass
    except Exception as e:
        print(f"[tasklist failed] {e}")
    return None, None

pid, name = find_neuz()
if pid is None:
    print("[ERRO] neuz.exe não encontrado. Abra o jogo e tente novamente.")
    sys.exit(1)

print(f"[OK] {name} PID={pid}")
print("[*] Attaching Frida...")

try:
    sess = frida.attach(pid)
except Exception as e:
    print(f"[FAIL] attach PID={pid}: {e}")
    sys.exit(1)

dump_data = [None]
done = [False]

def on_msg(msg, data):
    if msg['type'] == 'send':
        p = msg['payload']
        t = p.get('type','')
        if t == 'modules':
            print(f"[*] Módulos conhecidos: {p['count']}")
            core = [n for n in p.get('names',[]) if 'core' in n.lower() or 'engine' in n.lower()]
            if core:
                print(f"    CoreEngine já como módulo: {core}")
        elif t == 'found':
            print(f"[PE] base={p['base']} soi={p['soi']:#x} prot={p['prot']} "
                  f"machine={p['machine']} dumpSz={p['dumpSz']:#x}")
        elif t == 'none':
            print("[!] Nenhum PE não-listado encontrado. Módulo pode estar como módulo carregado.")
            done[0] = True
        elif t == 'dumping':
            print(f"[*] Dumpando base={p['base']} sz={p['sz']:#x}...")
        elif t == 'dump_ready':
            dump_data[0] = data
            done[0] = True
            print(f"[+] Dump recebido: {len(data)} bytes")
    elif msg['type'] == 'error':
        print(f"[ERR] {msg.get('description','')} | {msg.get('stack','')[:200]}")
        done[0] = True

sc = sess.create_script(SCRIPT)
sc.on('message', on_msg)
sc.load()

# Wait for completion
for _ in range(30):
    if done[0]:
        break
    time.sleep(0.5)

if dump_data[0]:
    raw = dump_data[0]
    with open(DUMP_PATH, 'wb') as f:
        f.write(raw)
    sha = hashlib.sha256(raw).hexdigest()
    is_mz = raw[:2] == b'MZ'
    print(f"\n[DUMP SALVO]")
    print(f"  Path   : {DUMP_PATH}")
    print(f"  Tamanho: {len(raw)} bytes ({len(raw)//1024} KB)")
    print(f"  MZ     : {'SIM' if is_mz else 'NAO — ' + raw[:8].hex()}")
    print(f"  SHA256 : {sha}")
else:
    # Fallback: scan modules list for CoreEngine32
    print("\n[*] Tentando via módulos carregados (CoreEngine32 pode estar listado)...")
    SCRIPT2 = r"""
'use strict';
var mods = Process.enumerateModules();
var ce = mods.filter(function(m){ return m.name.toLowerCase().indexOf('coreengine') !== -1; });
if (ce.length > 0) {
    var m = ce[0];
    send({type:'module_found', name:m.name, base:m.base.toString(), size:m.size});
    var raw = m.base.readByteArray(m.size);
    send({type:'dump_ready', name:m.name, size:m.size}, raw);
} else {
    // List all modules for diagnosis
    send({type:'all_modules', names: mods.map(function(m){return m.name+'@'+m.base;})});
}
"""
    dump_data2 = [None]
    done2 = [False]
    def on_msg2(msg, data):
        if msg['type'] == 'send':
            p = msg['payload']
            if p.get('type') == 'module_found':
                print(f"[*] Módulo encontrado: {p['name']} base={p['base']} size={p['size']:#x}")
            elif p.get('type') == 'dump_ready':
                dump_data2[0] = data
                done2[0] = True
            elif p.get('type') == 'all_modules':
                print("[*] Módulos em neuz.exe:")
                for n in p.get('names',[]):
                    print(f"    {n}")
                done2[0] = True
        elif msg['type'] == 'error':
            print(f"[ERR2] {msg.get('description','')}")
            done2[0] = True

    sc2 = sess.create_script(SCRIPT2)
    sc2.on('message', on_msg2)
    sc2.load()
    for _ in range(20):
        if done2[0]:
            break
        time.sleep(0.5)

    if dump_data2[0]:
        raw = dump_data2[0]
        with open(DUMP_PATH, 'wb') as f:
            f.write(raw)
        sha = hashlib.sha256(raw).hexdigest()
        print(f"\n[DUMP SALVO via módulo]")
        print(f"  Path   : {DUMP_PATH}")
        print(f"  Tamanho: {len(raw)} bytes ({len(raw)//1024} KB)")
        print(f"  SHA256 : {sha}")

try:
    sess.detach()
except:
    pass

print("\n[FIM]")
