> ⚓ This repo is mostly for archival. If anything here helps you figure things out, good.

# dta-rpi4b-hyperpixel35

## 3.5" Pimoroni HyperPixel (PIM297) on Raspberry Pi 4B

### Current Status ✅ WORKING
- **Display**: Working — fullscreen landscape, kiosk running (HTTP 200)
- **Touch**: Working — Python 3 daemon (`/usr/local/bin/hyperpixel-touch3.py`), service active
- **Backlight**: Working (GPIO 19)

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
