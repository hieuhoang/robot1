# Wall stopping pilot

`wall_stop.py` uses MotoLoom to drive Circuit Cube motors A and B until a
forward-facing WeDo distance sensor on port A reaches a calibrated value. The
second sensor is not used. This is a hand-written baseline, not a learned policy.

## Setup

On Linux, set up Bluetooth as described in the
[MotoLoom README](../motoloom/README.md), then install the local library:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ../motoloom
python ../motoloom/examples/discover.py
```

Note the Bluetooth addresses of the WeDo hub and Circuit Cube. Disconnect them
from other apps. Place the robot in an open, enclosed test area with a broad,
flat wall and keep a hand near the Cube's power switch.

## Calibrate before driving

With the robot stationary, place the wall or another flat object at the desired
stopping distance and note the value. Then move it farther away and observe
whether the value becomes higher or lower:

```sh
python wall_stop.py --wedo WEDO_ADDRESS observe
```

The reading is a coarse **0–10 scale, not centimetres**. It may depend on the
surface and its orientation; choose a threshold with margin for stopping
distance. Press Ctrl+C to exit. If no reading arrives, check the sensor and its
connection before proceeding.

Determine the signed power for each motor separately with the wheels raised,
using the [MotoLoom motor example](../motoloom/examples/motor.py) and selecting
port A, then B. That example moves each motor in both directions. Check which
sign moves each wheel forward; do not assume both signs are the same.

## Drive

Substitute the addresses, the tested signs, the measured threshold, and the
measured direction of change. This is an example, not a calibration:

```sh
python wall_stop.py --wedo WEDO_ADDRESS drive --cube CUBE_ADDRESS \
  --power-a 20 --power-b -20 --threshold 3 --near-is lower
```

If discovery identifies the Cube as `possible_circuit_cube`, verify the device
is yours and add `--confirm-cube` after `drive`. `--near-is lower` stops at or
below the threshold; `higher` stops at or above it. Use `--help` and
`python wall_stop.py --wedo WEDO_ADDRESS drive --help` for options.

The script requires a fresh sensor reading before starting, stops on threshold,
and attempts to stop both motors on stale readings, disconnect, errors, Ctrl+C,
or the five-second default time limit. Change the latter with `--max-seconds`.
Only A is used for wall detection; the other sensor provides no protection.
If unchanged sensor values are not repeatedly notified, the freshness timeout
may stop the run early; `--sensor-timeout` changes it, but a longer timeout
also delays detection of lost telemetry.

**These are best-effort software safeguards, not collision protection.** The
motors start sequentially and may travel or coast before stopping. BLE commands
can be delayed or fail, and disconnection cannot guarantee a stop. Keep the
robot slow, supervise every run, and switch off the Cube if it keeps moving.

## Tests

```sh
python -m unittest discover -s tests -v
```

These use simulated hubs and do not verify physical behavior.
