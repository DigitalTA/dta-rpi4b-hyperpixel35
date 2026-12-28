#!/usr/bin/env python3
# Modernized HyperPixel 3.5 touch daemon: i2c-gpio bus 3, addr 0x5c, reg 0x40.
# Polls the controller; emits a multi-touch uinput device. No interrupt GPIO needed.
import sys, time
import smbus
from evdev import uinput, UInput, AbsInfo, ecodes as e

BUS = 3
ADDR = 0x5c
W, H = 800, 480
FLIP = "--flip" in sys.argv

cap = {
    e.EV_ABS: (
        (e.ABS_X, AbsInfo(value=0, min=0, max=W, fuzz=0, flat=0, resolution=1)),
        (e.ABS_Y, AbsInfo(value=0, min=0, max=H, fuzz=0, flat=0, resolution=1)),
        (e.ABS_MT_SLOT, AbsInfo(value=0, min=0, max=1, fuzz=0, flat=0, resolution=0)),
        (e.ABS_MT_TRACKING_ID, AbsInfo(value=0, min=0, max=65535, fuzz=0, flat=0, resolution=0)),
        (e.ABS_MT_POSITION_X, AbsInfo(value=0, min=0, max=W, fuzz=0, flat=0, resolution=0)),
        (e.ABS_MT_POSITION_Y, AbsInfo(value=0, min=0, max=H, fuzz=0, flat=0, resolution=0)),
    ),
    e.EV_KEY: [e.BTN_TOUCH],
}

ui = UInput(cap, name="HyperpixelTouch", bustype=e.BUS_USB)
bus = smbus.SMBus(BUS)
bus.write_byte_data(ADDR, 0x6E, 0b00001110)

print("hyperpixel-touch3: listening on /dev/i2c-%d addr %#x flip=%s" % (BUS, ADDR, FLIP), flush=True)

down = [False, False]
tracking = [0, 1]

def report(slot, x, y, press):
    if press != down[slot]:
        print(f"TOUCH {'DOWN' if press else 'UP'} slot={slot} x={x} y={y} t={time.time():.3f}", flush=True)
    ui.write(e.EV_ABS, e.ABS_MT_SLOT, slot)
    if press:
        if not down[slot]:
            ui.write(e.EV_ABS, e.ABS_MT_TRACKING_ID, tracking[slot])
            down[slot] = True
        ui.write(e.EV_ABS, e.ABS_MT_POSITION_X, x)
        ui.write(e.EV_ABS, e.ABS_MT_POSITION_Y, y)
        ui.write(e.EV_KEY, e.BTN_TOUCH, 1)
        ui.write(e.EV_ABS, e.ABS_X, x)
        ui.write(e.EV_ABS, e.ABS_Y, y)
    else:
        if down[slot]:
            ui.write(e.EV_ABS, e.ABS_MT_TRACKING_ID, -1)
            ui.write(e.EV_KEY, e.BTN_TOUCH, 0)
            down[slot] = False
    ui.write(e.EV_SYN, e.SYN_REPORT, 0)
    ui.syn()

try:
    while True:
        data = bus.read_i2c_block_data(ADDR, 0x40, 8)
        x1 = data[0] | (data[4] << 8)
        y1 = data[1] | (data[5] << 8)
        x2 = data[2] | (data[6] << 8)
        y2 = data[3] | (data[7] << 8)
        if FLIP:
            x1, y1 = W - x1, H - y1
            x2, y2 = W - x2, H - y2
        report(0, x1, y1, bool(x1 and y1))
        report(1, x2, y2, bool(x2 and y2))
        time.sleep(0.020)
except KeyboardInterrupt:
    pass
finally:
    ui.close()