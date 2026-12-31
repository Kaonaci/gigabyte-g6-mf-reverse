const CLEVO_RPM_CONST = 2156220;
const BUF_LEN = 256;

// Fixed zero offsets to watch for unexpected activity
const RESERVED_OFFSETS = [0x00, 0x01];

// Fan 3/4 slots (unpopulated on Gigabyte G6 MF, but parsed by CC40.exe)
const EXTRA_FAN_OFFSETS = [0x06, 0x07, 0x16, 0x18, 0x24, 0x25, 0x26, 0x28];

// Remaining unconfirmed EC bytes (not read by CC40.exe)
const UNKNOWN_FIELDS = [
    { id: 1, off: 0x0a, guess: "dynamic EC byte (not temperature)" },
    { id: 2, off: 0x0b, guess: "constant EC byte (0x01)" },
    { id: 3, off: 0x0c, guess: "constant EC byte (0x01)" },
];

let prevBuf = null;
let tickCount = 0;

function hex2(val) {
    return "0x" + val.toString(16).padStart(2, "0");
}

function hex4(val) {
    return "0x" + (val & 0xffff).toString(16).padStart(4, "0");
}

function readU16Be(buf, off) {
    return (buf[off] << 8) | buf[off + 1];
}

function readU16Le(buf, off) {
    return buf[off] | (buf[off + 1] << 8);
}

function readI16Le(buf, off) {
    const u16 = readU16Le(buf, off);
    return (u16 & 0x8000) ? (u16 - 0x10000) : u16;
}

function rawToRpm(raw) {
    if (raw === 0) {
        return 0;
    }
    return Math.round(CLEVO_RPM_CONST / raw);
}

function dutyToPct(duty) {
    return Math.round((duty * 100) / 255);
}

function diffTagU8(off, cur) {
    if (!prevBuf || prevBuf[off] === cur) {
        return "";
    }
    return `  <-- CHANGED: ${hex2(prevBuf[off])} (${prevBuf[off]}) -> ${hex2(cur)} (${cur})`;
}

function diffTagU16Be(off, cur) {
    if (!prevBuf) {
        return "";
    }
    const prev = readU16Be(prevBuf, off);
    if (prev === cur) {
        return "";
    }
    return `  <-- CHANGED: ${hex4(prev)} -> ${hex4(cur)}`;
}

function diffTagU16Le(off, cur) {
    if (!prevBuf) {
        return "";
    }
    const prev = readU16Le(prevBuf, off);
    if (prev === cur) {
        return "";
    }
    return `  <-- CHANGED: ${prev} -> ${cur}`;
}

function diffTagI16Le(off, cur) {
    if (!prevBuf) {
        return "";
    }
    const prev = readI16Le(prevBuf, off);
    if (prev === cur) {
        return "";
    }
    return `  <-- CHANGED: ${prev} mA -> ${cur} mA`;
}

function formatTelemetry(buf, retval) {
    tickCount++;
    const cpuRaw = readU16Be(buf, 0x02);
    const gpuRaw = readU16Be(buf, 0x04);
    const fan3Raw = readU16Be(buf, 0x06);
    const fan4Raw = readU16Be(buf, 0x24);

    const battMv = readU16Le(buf, 0x08);
    const battMa = readI16Le(buf, 0x0e);
    const battW = (battMv * battMa) / 1000000;

    const cpuTempAlt = buf[0x0d];
    const cpuDuty = buf[0x10];
    const cpuLocal = buf[0x11];
    const cpuTempUi = buf[0x12];

    const gpuDuty = buf[0x13];
    const gpuLocal = buf[0x14];
    const gpuTempUi = buf[0x15];

    const fan3Duty = buf[0x16];
    const chassisTemp = buf[0x17];
    const fan3Remote = buf[0x18];

    const fan4Duty = buf[0x26];
    const fan4Remote = buf[0x28];

    const dgpuActive = buf[0x19];

    let lines = [
        `================ Telemetry 0x0C [tick #${tickCount}, ret=${retval}] ================`,
        "[FANS & THERMAL]",
        `  0x02..0x03  CPU Fan RPM     : ${rawToRpm(cpuRaw).toString().padStart(4, " ")} RPM  (raw=${hex4(cpuRaw)} / ${cpuRaw})${diffTagU16Be(0x02, cpuRaw)}`,
        `  0x04..0x05  GPU Fan RPM     : ${rawToRpm(gpuRaw).toString().padStart(4, " ")} RPM  (raw=${hex4(gpuRaw)} / ${gpuRaw})${diffTagU16Be(0x04, gpuRaw)}`,
        `  0x12        CPU Temp (UI)   : ${cpuTempUi.toString().padStart(3, " ")} C    (raw=${hex2(cpuTempUi)})${diffTagU8(0x12, cpuTempUi)}`,
        `  0x15        GPU Temp (UI)   : ${gpuTempUi.toString().padStart(3, " ")} C    (raw=${hex2(gpuTempUi)})${diffTagU8(0x15, gpuTempUi)}`,
        `  0x10        CPU Fan PWM     : ${dutyToPct(cpuDuty).toString().padStart(3, " ")}%     (raw=${hex2(cpuDuty)} / ${cpuDuty})${diffTagU8(0x10, cpuDuty)}`,
        `  0x11        CPU Local Temp  : ${cpuLocal.toString().padStart(3, " ")} C    (raw=${hex2(cpuLocal)})${diffTagU8(0x11, cpuLocal)}`,
        `  0x13        GPU Fan PWM     : ${dutyToPct(gpuDuty).toString().padStart(3, " ")}%     (raw=${hex2(gpuDuty)} / ${gpuDuty})${diffTagU8(0x13, gpuDuty)}`,
        `  0x14        GPU Local Temp  : ${gpuLocal.toString().padStart(3, " ")} C    (raw=${hex2(gpuLocal)})${diffTagU8(0x14, gpuLocal)}`,
        `  0x17        Chassis Temp    : ${chassisTemp.toString().padStart(3, " ")} C    (raw=${hex2(chassisTemp)})${diffTagU8(0x17, chassisTemp)}`,
        `  0x0d        CPU Temp (alt)  : ${cpuTempAlt.toString().padStart(3, " ")} C    (raw=${hex2(cpuTempAlt)})${diffTagU8(0x0d, cpuTempAlt)}`,
        "[POWER & STATUS]",
        `  0x08..0x09  Battery Voltage : ${battMv} mV (${(battMv / 1000).toFixed(3)} V, raw=${hex4(battMv)})${diffTagU16Le(0x08, battMv)}`,
        `  0x0e..0x0f  Battery Current : ${battMa} mA (${battW.toFixed(2)} W, raw=${hex4(battMa)})${diffTagI16Le(0x0e, battMa)}`,
        `  0x19        dGPU Status     : ${dgpuActive ? "ON " : "OFF"}    (raw=${hex2(dgpuActive)})${diffTagU8(0x19, dgpuActive)}`,
        "[EXTRA FAN SLOTS (3 & 4)]",
        `  0x06..0x07  Fan 3 raw       : ${hex4(fan3Raw)} (duty=${hex2(fan3Duty)}, rem=${hex2(fan3Remote)})${diffTagU16Be(0x06, fan3Raw)}`,
        `  0x24..0x25  Fan 4 raw       : ${hex4(fan4Raw)} (duty=${hex2(fan4Duty)}, rem=${hex2(fan4Remote)})${diffTagU16Be(0x24, fan4Raw)}`,
        "[UNKNOWN / UNUSED BY CC40]",
    ];

    for (let i = 0; i < UNKNOWN_FIELDS.length; i++) {
        const f = UNKNOWN_FIELDS[i];
        const val = buf[f.off];
        const idStr = ("#" + f.id).padEnd(3, " ");
        const decStr = val.toString().padStart(3, " ");
        lines.push(`  ${idStr} ${hex2(f.off)} : ${hex2(val)} (${decStr})  (${f.guess})${diffTagU8(f.off, val)}`);
    }

    // Check if any reserved or tail bytes became non-zero
    let unexpected = [];
    for (let i = 0; i < RESERVED_OFFSETS.length; i++) {
        const off = RESERVED_OFFSETS[i];
        if (buf[off] !== 0) {
            unexpected.push(`${hex2(off)}=${hex2(buf[off])}`);
        }
    }
    const extraSet = new Set(EXTRA_FAN_OFFSETS);
    for (let off = 0x1a; off < BUF_LEN; off++) {
        if (!extraSet.has(off) && buf[off] !== 0) {
            unexpected.push(`${hex2(off)}=${hex2(buf[off])}`);
        }
    }
    if (unexpected.length > 0) {
        lines.push(`[!] NON-ZERO IN RESERVED/TAIL: ${unexpected.join(", ")}`);
    }

    return lines.join("\n");
}

send("[*] Loading GetDCHU_Data_Buffer(0x0C) telemetry monitor...");

function hookDll() {
    const dllName = "InsydeDCHU.dll";
    let module = null;

    try {
        module = Process.findModuleByName(dllName);
    } catch (e) {
        // Module not loaded yet
    }

    if (!module) {
        return false;
    }

    const exp = module.findExportByName("GetDCHU_Data_Buffer");
    if (!exp) {
        send("[!] GetDCHU_Data_Buffer export not found in " + dllName);
        return true;
    }

    send(`[+] Hooked GetDCHU_Data_Buffer at ${exp} (${module.path})`);

    Interceptor.attach(exp, {
        onEnter: function (args) {
            this.cmd = args[0].toInt32();
            if (this.cmd !== 0x0c) {
                this.skip = true;
                return;
            }
            this.skip = false;
            this.outPtr = args[1];
        },
        onLeave: function (retval) {
            if (this.skip || !this.outPtr || this.outPtr.isNull()) {
                return;
            }

            try {
                const rawBytes = this.outPtr.readByteArray(BUF_LEN);
                const buf = new Uint8Array(rawBytes);
                send(formatTelemetry(buf, retval.toInt32()));
                prevBuf = buf;
            } catch (e) {
                send("[!] Failed to parse 0x0C buffer: " + e.message);
            }
        }
    });

    return true;
}

const interval = setInterval(function () {
    if (hookDll()) {
        clearInterval(interval);
    }
}, 1000);