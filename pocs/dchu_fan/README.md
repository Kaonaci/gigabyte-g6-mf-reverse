# `dchu_fan_poc` - Fan Mode, `GFOF` & Custom Curve PoC

Out-of-tree Linux kernel module validating `\_SB.DCHU._DSM` (`0x79/0x01`, `0x79/0x0E`, `0x0E`) and reading `0x0D` (`0x0E`, `0x12..0x15`, `0x1A..0x1D`), `\_SB.PC00.LPCB.EC.GFOF`, and `ec_read(0xE7)`, then restoring defaults.

```bash
make
sudo insmod dchu_fan_poc.ko
sudo dmesg | grep dchu_fan_poc
sudo rmmod dchu_fan_poc
```
