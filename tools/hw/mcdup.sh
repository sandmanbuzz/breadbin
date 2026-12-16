#!/bin/bash
# Run mcdup.py on the stock KERNAL with a clean bus, restoring the Ultimate's configuration afterwards.
#   BREADBIN_ULTIMATE=host tools/with-lock -r ultimate -- tools/hw/mcdup.sh [--dst 8|10] [--image F]
# (take the lock around the whole script: it reconfigures the machine)
H=$BREADBIN_ULTIMATE; here=$(cd "$(dirname "$0")" && pwd)
put(){ curl -s -m10 -X PUT "http://$H/v1/configs/$1?value=$2" >/dev/null; }
K="C64%20and%20Cartridge%20Settings/Kernal%20ROM"
reboot(){ curl -s -m10 -X PUT "http://$H/v1/machine:reboot" >/dev/null; sleep 15; }
I="SoftIEC%20Drive%20Settings/IEC%20Drive"   # put back as found ("UCI Only" is not "Enabled")
was=$(curl -s -m10 "http://$H/v1/configs/$I" | sed -n 's/.*"current" *: *"\([^"]*\)".*/\1/p')
restore(){ put $K "JiffyDOS-C64.bin"; put "Drive%20B%20Settings/Drive" Disabled
           put $I "$(echo "${was:-UCI Only}" | sed 's/ /%20/g')"; reboot; echo "restored: JiffyDOS KERNAL, Drive B off, Software IEC ${was:-UCI Only}"; }
trap restore EXIT
put "SoftIEC%20Drive%20Settings/IEC%20Drive" Disabled; put $K ""; reboot
curl -s -m10 -X PUT "http://$H/v1/drives/a:on" >/dev/null   # mcdup.py needs Drive A; the restoring reboot puts it back as configured
SCRATCH=${SCRATCH:-/tmp} python3 "$here/mcdup.py" "$@"
