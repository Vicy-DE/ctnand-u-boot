echo "ctnand tiny.scr: FEL script reached, all four LEDs on"
gpio set PH21
gpio set PH20
gpio set PH11
gpio set PH7
setenv autoload no
setenv netretry no
setenv beacon_ip 192.0.2.1
echo "ctnand tiny.scr: dhcp, then ping ${beacon_ip}"
dhcp
ping ${beacon_ip}
echo "ctnand tiny.scr: fastboot on the USB OTG port (1f3a:1010)"
setenv tiny_fastboot fastboot usb 0
run tiny_fastboot
echo "ctnand tiny.scr: fastboot ended; idle, no NAND access"
while true; do sleep 1; done
