const SKIP_LOGGING_0X0C = false; // Set to false when analyzing fan/sensor telemetry
const GET_BUFFER_DUMP_LEN = 256; // CC40 allocates 256-byte buffers for GetDCHU_Data_Buffer
const SET_EX_IN_DUMP_LEN = 16;   // Max input bytes to dump for SetDCHU_DataEx
const SET_EX_OUT_DUMP_LEN = 256; // Heuristic dump cap; actual length comes from ACPI_METHOD_ARGUMENT.DataLength

send("[*] Loading InsydeDCHU.dll hook script...");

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

    send(`[+] Found ${dllName} at: ${module.base} (${module.path})`);

    const exports = module.enumerateExports();
    send(`[+] Total exports: ${exports.length}`);

    let hookedCount = 0;
    for (let i = 0; i < exports.length; i++) {
        const exp = exports[i];

        // Hook DCHU hardware commands and AppSettings persistence functions
        if (exp.type === "function" && (exp.name.indexOf("DCHU") !== -1 || exp.name.indexOf("App") !== -1)) {
            Interceptor.attach(exp.address, {
                onEnter: function (args) {
                    this.funcName = exp.name;
                    this.arg0 = args[0].toInt32();
                    this.outPtr = null;
                    this.inLen = 0;

                    // Skip logging periodic telemetry polling
                    if (SKIP_LOGGING_0X0C && this.funcName === "GetDCHU_Data_Buffer" && this.arg0 === 0x0c) {
                        this.skip = true;
                        return;
                    }
                    this.skip = false;

                    let lines = [`[>] ${this.funcName}(0x${this.arg0.toString(16)})`];

                    try {
                        if (this.funcName === "SetDCHU_Data") {
                            const bufPtr = args[1];
                            const inLen = args[2].toInt32();
                            lines.push(`    inLen=${inLen}`);
                            if (inLen > 0 && inLen <= 256) {
                                lines.push("    IN bytes:\n" + hexdump(bufPtr, { length: inLen, header: false, ansi: false }));
                            }
                        } else if (this.funcName === "SetDCHU_DataEx") {
                            // Signature: int SetDCHU_DataEx(int cmd, byte* inBuf, int inLen, byte* outBuf)
                            const inPtr = args[1];
                            const inLen = args[2].toInt32();
                            this.outPtr = args[3];
                            this.inLen = inLen;
                            lines.push(`    inLen=${inLen}`);
                            if (!inPtr.isNull() && inLen > 0) {
                                const inDumpLen = Math.min(inLen, SET_EX_IN_DUMP_LEN);
                                lines.push(`    IN bytes (${inDumpLen}/${inLen}b):\n` + hexdump(inPtr, { length: inDumpLen, header: false, ansi: false }));
                            }
                        } else if (this.funcName === "WriteAppSettings" || this.funcName === "ReadAppSettings") {
                            const offset = args[1].toInt32();
                            const len = args[2].toInt32();
                            this.outPtr = args[3];
                            this.inLen = len;
                            lines.push(`    page=${this.arg0}, offset=${offset}, len=${len}`);
                            if (this.funcName === "WriteAppSettings" && len > 0 && len <= 256) {
                                lines.push("    WRITE bytes:\n" + hexdump(this.outPtr, { length: len, header: false, ansi: false }));
                            }
                        } else if (this.funcName === "GetDCHU_Data_Integer" || this.funcName === "GetDCHU_Data_Buffer") {
                            this.outPtr = args[1];
                        }
                    } catch (e) {
                        lines.push("    [!] Failed to parse arguments: " + e.message);
                    }

                    send(lines.join("\n"));
                },
                onLeave: function (retval) {
                    if (this.skip) return;

                    let lines = [];
                    try {
                        if (this.funcName === "GetDCHU_Data_Integer" && this.outPtr && !this.outPtr.isNull()) {
                            lines.push(`    OUT int: 0x${this.outPtr.readU32().toString(16)}`);
                        } else if (this.funcName === "ReadAppSettings" && this.outPtr && !this.outPtr.isNull() && this.inLen > 0) {
                            lines.push("    READ bytes:\n" + hexdump(this.outPtr, { length: this.inLen, header: false, ansi: false }));
                        } else if (this.funcName === "GetDCHU_Data_Buffer" && this.outPtr && !this.outPtr.isNull()) {
                            lines.push(`    OUT buf (${GET_BUFFER_DUMP_LEN}b):\n` + hexdump(this.outPtr, { length: GET_BUFFER_DUMP_LEN, header: false, ansi: false }));
                        } else if (this.funcName === "SetDCHU_DataEx" && this.outPtr && !this.outPtr.isNull()) {
                            // Actual response length comes from ACPI_METHOD_ARGUMENT.DataLength, not inLen.
                            lines.push(`    OUT bytes (first ${SET_EX_OUT_DUMP_LEN}b):\n` + hexdump(this.outPtr, { length: SET_EX_OUT_DUMP_LEN, header: false, ansi: false }));
                        }
                        lines.push(`[<] ${this.funcName} -> ${retval.toInt32()}`);
                    } catch (e) {
                        lines.push("    [!] Failed to read return data: " + e.message);
                    }

                    send(lines.join("\n"));
                }
            });
            hookedCount++;
        }
    }

    send(`[+] Successfully hooked functions: ${hookedCount}`);
    return true;
}

// Poll until InsydeDCHU.dll is loaded into the target process
const interval = setInterval(function () {
    if (hookDll()) {
        clearInterval(interval);
    }
}, 1000);