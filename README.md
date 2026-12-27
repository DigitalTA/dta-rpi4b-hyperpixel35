# dta-rpi4b-hyperpixel35

⚠️ **NOT WORKING YET** — Pi 4B display output is blank. Hardware/software investigation in progress.

3.5" Pimoroni HyperPixel (PIM297) on Raspberry Pi 4B.

## Hardware
- Pi 4B (BCM2711, kernel 6.18.65+rpt-rpi-v8)
- 3.5" HyperPixel PIM297 — 800x480, RGB666, DPI mode 6
- Backlight: GPIO 19
- Touch: i2c-gpio (SDA=10, SCL=11), controller 0x5c, bus 3
- Direct GPIO connection (no ribbon cable)

## Status
- **Backlight**: working (GPIO 19)
- **Touch**: working (i2c bus 3, controller 0x5c)
- **Display**: blank — no output on screen
- **Kiosk**: running (Chromium, console-touch.html, HTTP 200)

## Known Issues
1. **Firmware bug confirmed**: `vc4-kms-dpi-generic` applies horizontal timing values from config.txt (hfp=0, hsync=50, hbp=20) but **ignores vertical values** (vfp=3 instead of 1, vbp=7 instead of 2, vsync=10 instead of 3) and clock-frequency (29.5MHz instead of 32MHz)
2. `vc4-kms-dpi-hyperpixel4` overlay: wrong type (designed for SPI panel, not DPI) — showed distorted output
3. Same config worked on Pi 3B with this exact panel — suggests 4B DPI hardware issue

## Target Config
```
dtoverlay=vc4-kms-dpi-generic,rgb666-padhi,backlight-gpio=19,hactive=800,hfp=0,hsync=50,hbp=20,vactive=480,vfp=1,vsync=3,vbp=2,clock-frequency=32000000
dtoverlay=i2c-gpio,i2c_gpio_sda=10,i2c_gpio_scl=11,i2c_gpio_delay_us=4,bus=3
```

## Pimoroni Official Timings
```
hdmi_timings=800 0 50 20 50 480 1 3 2 3 0 0 0 60 0 32000000 6
```

## History
- Same config worked on Pi 3B with this exact panel
- 4B shows blank screen (firmware bug + possible hardware issue)
- Emails sent to rool: firmware bug report, hardware help request
