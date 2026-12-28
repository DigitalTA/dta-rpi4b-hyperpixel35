> ⚓ This repo is mostly for archival. If anything here helps you figure things out, good.

# dta-rpi4b-hyperpixel35

## 3.5" Pimoroni HyperPixel (PIM297) on Raspberry Pi 4B

### Current Status ❌ BROKEN (since ~01:00 EET Dec 28)
- **Display**: BROKEN — garbled bottom strip (~1/6–1/5 of panel), sometimes fully blank. Backlight sysfs brightness=1 (on), but panel output is garbled.
- **Touch**: Still enumerated (ADS7846, i2c bus 3, addr 0x5c), but kiosk not running (crashed during break).
- **DPI-1 connector**: Exists and connected/enabled (800x480@64Hz, transform 90), but image is garbled.
- **Root cause**: `wlr-randr --output DPI-1 --off` killed connector at kernel level. After reboot, vc4-kms-dpi-generic creates DPI-1 but with wrong vertical timing (firmware bug), producing garbled strip. Custom overlay (vc4-kms-dpi-35.dtbo) does NOT create DPI-1 on kernel 6.18.
- **No file changes** in /boot/firmware/ after Dec 24 — break happened between ~23:00–01:00 Dec 27/28.

### Working Config
```
dtoverlay=vc4-kms-dpi-generic,rgb666-padhi,backlight-gpio=19,hactive=800,hfp=50,hsync=20,hbp=50,vactive=480,vfp=3,vsync=2,vbp=3,clock-frequency=32000000,rotate=2
dtoverlay=i2c-gpio,i2c_gpio_sda=10,i2c_gpio_scl=11,i2c_gpio_delay_us=4,bus=3
```

### Touch Setup
- Python 3 daemon: `/usr/local/bin/hyperpixel-touch3.py`
- Service: `/usr/lib/systemd/system/hyperpixel-touch.service` (ExecStart=/usr/local/bin/hyperpixel-touch3.py)
- Touch controller: ADS7846 at 0x5c on i2c bus 3
- Input device: `HyperpixelTouch` (event5, mouse1)

### Known Issues
1. **Firmware bug**: `vc4-kms-dpi-generic` ignores vertical timing params (vfp=3, vbp=7, vsync=10 instead of 1,2,3) and clock-frequency (29.5MHz vs 32MHz). Horizontal params apply correctly. Display works despite this.
2. **Legacy DPI mode**: `enable_dpi_lcd=1`, `dpi_mode=87` doesn't create connector on kernel 6.18.

### What Works
- 3B's config (swapped timing values + rotate=2) works on 4B
- KMS overlay creates DPI-1 connector (800x480)
- Touch controller detected and working on i2c bus 3 (0x5c)
- Python 3 touch daemon running

### What Doesn't Work
- Pimoroni `hyperpixel-touch` binary (Python 2 syntax) — replaced with Python 3 version
- Legacy DPI mode on kernel 6.18
- `vc4-kms-dpi-hyperpixel4` overlay (wrong panel type)
