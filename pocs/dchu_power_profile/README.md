# `dchu_profile_poc` - Power Profile `_DSM` & ACPI Getter PoC

Out-of-tree Linux kernel module validating `\_SB.DCHU._DSM` (`0x79/0x19`) across all 4 power profiles and reading `\_SB.PC00.LPCB.EC.CPCM`, `ECMD 0xD8`, `\_SB.IETM.ODVP[0]`, and `0x0D[0x0E]`, then restoring the initial profile.

```bash
make
sudo insmod dchu_profile_poc.ko
sudo dmesg | grep dchu_profile_poc
sudo rmmod dchu_profile_poc
```
