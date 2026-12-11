# Wall stopping pilot

`wall_stop.py` uses MotoLoom to drive motors A and B until a forward-facing
distance sensor reaches a calibrated value. It supports a single LEGO Boost
hub with internal motors and a color/distance sensor, or a WeDo sensor hub
with a separate Circuit Cube. Only the selected sensor is used.
This is a hand-written baseline, not a learned policy.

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

## Single Boost hub

The Boost's internal motors are A and B; attach the color/distance sensor to
external port C or D. Use `--hub` with the Boost address and omit `--cube`.
First observe without moving the motors:

```sh
python wall_stop.py --hub BOOST_ADDRESS --sensor-port C observe
```

Calibrate the threshold and motor directions as described below, then drive:

```sh
python wall_stop.py --hub BOOST_ADDRESS --sensor-port C drive \
  --power-a 1 --power-b -1 --threshold 5 --near-is lower
```

These powers and threshold are examples, not a calibration. Use D instead of
C if that is where the sensor is connected. `--hub` and `--wedo` are aliases.
Passing the same Boost address to `--wedo` and `--cube` also uses one connection,
not two. Single-hub driving reserves A/B for motors and requires the sensor on
C/D. The sensor value is MotoLoom's coarse 0–10 distance scale, not centimetres.
All time limits and best-effort stop behavior below apply; keep the Boost's
power switch within reach.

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
  --power-a 1 --power-b -1 --threshold 3 --near-is lower
```

If discovery identifies the Cube as `possible_circuit_cube`, verify the device
is yours and add `--confirm-cube` after `drive`. `--near-is lower` stops at or
below the threshold; `higher` stops at or above it. Use `--help` and
`python wall_stop.py --wedo WEDO_ADDRESS drive --help` for options.

MotoLoom uses signed power levels from -10 to 10: **10 is full power**, not
10%. Even level 1 maps to 40% of its speed scale. Check the lowest level with
the wheels raised, then measure stopping distance away from obstacles.

By default, driving now uses MotoLoom's event-driven `wait_for_reading` API:
the threshold is evaluated when a distance notification is delivered, without
a periodic cache-check sleep. Motors A/B use MotoLoom's grouped start/stop
methods, with best-effort rollback after partial startup failure.

For comparison with the previous controller, set `--poll-interval` after
`drive` to opt into cached polling, in seconds. Use `--poll-interval 0.001`
for the previous 1 ms interval, or `0.01` for 10 ms. For example:

```sh
python wall_stop.py --hub BOOST_ADDRESS --sensor-port C drive \
  --power-a 1 --power-b -1 --threshold 5 --near-is lower --poll-interval 0.01
```

The interval must be greater than zero and at most 30 seconds. It applies while
driving, including waiting for the first reading after a blind start; it does
not change the initial event-driven sensor setup wait, sensor notification rate, or BLE
latency. Longer intervals delay threshold and telemetry-failure detection;
event-loop scheduling can add further delay. The maximum driving time still
applies independently. Event-driven mode does not eliminate sensor, BLE, or
physical stopping delays.

The script requires a fresh sensor reading before starting, stops on threshold,
and attempts to stop both motors on stale readings, disconnect, errors, Ctrl+C,
or the five-second default time limit. Change the latter with `--max-seconds`.
Only the selected sensor port is used for wall detection; other sensors provide no protection.
If unchanged sensor values are not repeatedly notified, the freshness timeout
may stop the run early; `--sensor-timeout` changes it, but a longer timeout
also delays detection of lost telemetry.

Some WeDo sensors report only changes. If confirmed on your hardware, opt in
to `--change-only` before `drive` to retain the last reading even when it is
old. An initial reading is still required:

```sh
python wall_stop.py --wedo WEDO_ADDRESS --sensor-port B --change-only drive \
  --cube CUBE_ADDRESS --power-a 1 --power-b -1 --threshold 3 --near-is lower
```

In this mode, **a stopped or missing stream of distance notifications cannot be
distinguished from an unchanged distance**. A reported detach, hub disconnect,
stream error, threshold, Ctrl+C, and the maximum driving time still trigger a
best-effort stop, but they do not detect all sensor failures. Use this mode only
under close supervision, with the power switch within reach. The powers and
threshold above are examples; calibrate them for the robot.

If the sensor is detected but sends no initial reading, `--assume-far` can be
used with `--change-only` and `drive`. After waiting 10 seconds, it allows the
robot to start without any distance reading. It monitors for readings and stops
at the threshold once one arrives. It does not assume a sensor is attached if
the hub has not reported one. For example:

```sh
python wall_stop.py --wedo WEDO_ADDRESS --sensor-port B --change-only --assume-far \
  drive --cube CUBE_ADDRESS --power-a 1 --power-b -1 --threshold 3 --near-is lower
```

**This is a blind start.** The wall may already be close, or the sensor may be
failing. The time limit is not collision protection. Use only in a clear test
area with close supervision and the Cube's power switch within reach.

**These are best-effort software safeguards, not collision protection.** The
motors start sequentially and may travel or coast before stopping. BLE commands
can be delayed or fail, and disconnection cannot guarantee a stop. Keep the
robot slow, supervise every run, and switch off the motor hub if it keeps moving.

## Tests

```sh
python -m unittest discover -s tests -v
```

These use simulated hubs and do not verify physical behavior.

# cc and wedo sensor
python3 wall_stop.py --sensor-port B --change-only --assume-far --wedo 68:C9:0B:0F:6D:05 drive   --cube 98:DA:10:08:3A:FE   --power-a 10 --power-b -10 --threshold 5 --near-is lower --max-seconds 30


# Boost hub
python3 wall_stop.py --sensor-port C --change-only --assume-far --wedo 00:16:53:A2:22:57  drive   --cube 00:16:53:A2:22:57    --power-a -8 --power-b -8 --threshold 9 --near-is lower --max-seconds 30
