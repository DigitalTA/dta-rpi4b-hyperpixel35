# dta-rpi4b-hyperpixel35

## 3.5" Pimoroni HyperPixel (PIM297) on Raspberry Pi 4B

### Current Status
- **Display**: Working — fullscreen landscape, kiosk running (HTTP 200)
- **Touch**: Not working — hyperpixel-touch service fails (Python 2 syntax, needs Python 3 conversion)
- **Backlight**: Working (GPIO 19)

### Working Config (vc4-kms-dpi-generic with 3B timing values)
```
dtoverlay=vc4-kms-dpi-generic,rgb666-padhi,backlight-gpio=19,hactive=800,hfp=50,hsync=20,hbp=50,vactive=480,vfp=3,vsync=2,vbp=3,clock-frequency=32000000,rotate=2
dtoverlay=i2c-gpio,i2c_gpio_sda=10,i2c_gpio_scl=11,i2c_gpio_delay_us=4,bus=3
```

### Known Issues
1. **Firmware bug**: `vc4-kms-dpi-generic` ignores vertical timing params (vfp=3, vbp=7, vsync=10 instead of 1,2,3) and clock-frequency (29.5MHz vs 32MHz). Horizontal params apply correctly.
2. **Touch**: `hyperpixel-touch` binary is Python 2 — fails on Debian 13 (Python 3). i2c bus 3 detects controller 0x5c (ADS7846).
3. **Legacy DPI mode**: `enable_dpi_lcd=1`, `dpi_mode=87` doesn't create connector on kernel 6.18.

### What Works
- 3B's config (swapped timing values + rotate=2) works on 4B
- KMS overlay creates DPI-1 connector (800x480)
- Touch controller detected on i2c bus 3 (0x5c)

### What Doesn't Work
- Pimoroni `hyperpixel-touch` binary (Python 2 syntax)
- Legacy DPI mode on kernel 6.18
- `vc4-kms-dpi-hyperpixel4` overlay (wrong panel type)
