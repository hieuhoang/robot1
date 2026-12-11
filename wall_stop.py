#!/usr/bin/env python3
"""Observe a LEGO distance sensor or drive motors A/B towards a wall."""

import argparse
import asyncio
import contextlib
import sys
import time
from collections.abc import Collection, Iterable

from motoloom import (
    DiscoveredHub, Hub, HubError, HubKind, SensorReading, StaleReadingError, discover,
)

_DISTANCE_SENSOR_TYPES = ("distance", "color_distance")


def positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not 0 < seconds <= 30:
        raise argparse.ArgumentTypeError("must be greater than 0 and at most 30 seconds")
    return seconds


def motor_power(value: str) -> int:
    try:
        power = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if not 1 <= abs(power) <= 10:
        raise argparse.ArgumentTypeError("must be between -10 and 10, excluding zero")
    return power


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--hub", "--wedo", dest="wedo", required=True,
                        help="LEGO sensor hub address (WeDo or Boost)")
    result.add_argument("--sensor-port", type=str.upper, choices=("A", "B", "C", "D"),
                        default="A", help="Sensor port (Boost: C or D; default: A)")
    result.add_argument("--sensor-timeout", type=positive_seconds, default=2.0,
                        help="Maximum age of a distance notification in seconds (default: 2)")
    result.add_argument(
        "--change-only", action="store_true",
        help="Accept unchanged readings without a freshness timeout; supervise the robot",
    )
    result.add_argument(
        "--assume-far", action="store_true",
        help="With --change-only, allow driving without an initial sensor reading",
    )
    modes = result.add_subparsers(dest="mode", required=True)
    modes.add_parser("observe", help="Print sensor readings without moving the motors")
    drive = modes.add_parser("drive", help="Drive until the calibrated threshold is reached")
    drive.add_argument("--cube",
                       help="Separate Circuit Cube address; omit to use the LEGO hub's motors A/B")
    drive.add_argument("--confirm-cube", action="store_true",
                       help="Confirm an unidentified UART device is a Circuit Cube")
    drive.add_argument("--power-a", type=motor_power, required=True,
                       help="Signed motor A power (-10..-1 or 1..10; 10 is full power)")
    drive.add_argument("--power-b", type=motor_power, required=True,
                       help="Signed motor B power (-10..-1 or 1..10; 10 is full power)")
    drive.add_argument("--threshold", type=int, choices=range(11), required=True,
                       help="Calibrated stopping value on the 0–10 sensor scale")
    drive.add_argument("--near-is", choices=("lower", "higher"), required=True,
                       help="Whether readings decrease or increase when approaching the wall")
    drive.add_argument("--max-seconds", type=positive_seconds, default=5.0,
                       help="Maximum driving time (default: 5 seconds; maximum: 30)")
    drive.add_argument("--poll-interval", type=positive_seconds,
                       help="Opt into cached polling at this interval in seconds "
                            "(default: event-driven; maximum: 30)")
    return result


def select_device(
    devices: Iterable[DiscoveredHub], address: str, kinds: Collection[HubKind]
) -> DiscoveredHub:
    device = next((item for item in devices if item.address.lower() == address.lower()), None)
    if device is None:
        raise RuntimeError(f"No supported hub found at {address}; check its address and power")
    if device.kind not in kinds:
        raise RuntimeError(f"Unexpected hub type at {address}: {device.kind.value}")
    return device


async def consume_readings(hub: Hub, *, display: bool = False) -> None:
    async for reading in hub.readings():
        if display and reading.kind == "distance":
            print(f"port {reading.port}: distance={reading.value} "
                  f"(timestamp {reading.timestamp:.2f})", flush=True)


def check_reader(task: asyncio.Task[None]) -> None:
    if task.done():
        task.result()
        raise RuntimeError("Sensor stream ended unexpectedly")


def distance_reading(hub: Hub, port: str, max_age: float | None) -> int:
    if not hub.connected:
        raise RuntimeError("Sensor hub disconnected")
    if hub.peripherals.get(port) not in _DISTANCE_SENSOR_TYPES:
        raise RuntimeError(f"No distance sensor attached to sensor hub port {port}")
    reading = hub.reading(port, "distance")
    if max_age is not None and not 0 <= time.monotonic() - reading.timestamp <= max_age:
        raise StaleReadingError(f"Distance reading on {port} is stale")
    return distance_value(reading)


def distance_value(reading: SensorReading) -> int:
    if (isinstance(reading.value, bool) or not isinstance(reading.value, int)
            or not 0 <= reading.value <= 10):
        raise RuntimeError(f"Invalid distance reading on {reading.port}: {reading.value!r}")
    return reading.value


async def wait_for_sensor(
    hub: Hub, port: str, max_age: float | None, reader: asyncio.Task[None],
    *, allow_missing: bool = False,
) -> int | None:
    async def fresh_reading() -> SensorReading:
        try:
            return await hub.wait_for_reading(port, "distance", max_age=max_age)
        except StaleReadingError:
            return await hub.wait_for_reading(port, "distance", max_age=max_age,
                                              include_cached=False)

    check_reader(reader)
    try:
        reading = await asyncio.wait_for(fresh_reading(), timeout=10)
    except (TimeoutError, asyncio.TimeoutError) as error:
        check_reader(reader)
        if not hub.connected:
            raise RuntimeError("Sensor hub disconnected while waiting for sensor") from error
        if hub.peripherals.get(port) not in _DISTANCE_SENSOR_TYPES:
            raise RuntimeError(f"No distance sensor attached to sensor hub port {port}") from error
        if allow_missing:
            try:
                hub.reading(port, "distance")
            except HubError:
                print("WARNING: No distance reading received; starting blind as requested.",
                      flush=True)
                return None
        raise RuntimeError(
            f"No fresh distance reading on sensor hub port {port} within 10 seconds"
        ) from error
    if hub.peripherals.get(port) not in _DISTANCE_SENSOR_TYPES:
        raise RuntimeError(f"No distance sensor attached to sensor hub port {port}")
    return distance_value(reading)


def reached(value: int, threshold: int, near_is: str) -> bool:
    return value <= threshold if near_is == "lower" else value >= threshold


async def monitor(
    wedo: Hub, cube: Hub, port: str, threshold: int, near_is: str,
    max_age: float | None, reader: asyncio.Task[None], *, poll_interval: float | None,
    allow_missing: bool = False,
) -> int:
    last_value = None
    if poll_interval is None:
        def at_threshold(reading: SensorReading) -> bool:
            nonlocal last_value
            value = distance_value(reading)
            if reached(value, threshold, near_is):
                return True
            if value != last_value:
                print(f"Distance: {value}", flush=True)
                last_value = value
            return False

        reading = await wedo.wait_for_reading(port, "distance", predicate=at_threshold,
                                              max_age=max_age)
        return distance_value(reading)
    while True:
        check_reader(reader)
        if not cube.connected:
            raise RuntimeError("Motor hub disconnected; motors may still be running")
        try:
            value = distance_reading(wedo, port, max_age)
        except StaleReadingError:
            raise
        except HubError:
            if not allow_missing:
                raise
            await asyncio.sleep(poll_interval)
            continue
        allow_missing = False
        if reached(value, threshold, near_is):
            return value
        if value != last_value:
            print(f"Distance: {value}", flush=True)
            last_value = value
        await asyncio.sleep(poll_interval)


async def drive_to_wall(
    wedo: Hub, cube: Hub, args: argparse.Namespace, reader: asyncio.Task[None]
) -> None:
    max_age = None if args.change_only else args.sensor_timeout
    value = await wait_for_sensor(wedo, args.sensor_port, max_age, reader,
                                  allow_missing=args.assume_far)
    if value is not None and reached(value, args.threshold, args.near_is):
        print(f"Already at stopping threshold (distance {value}); motors not started.")
        return

    start_time = time.monotonic()
    watcher = asyncio.create_task(monitor(wedo, cube, args.sensor_port, args.threshold,
                                          args.near_is, max_age, reader,
                                          poll_interval=args.poll_interval,
                                          allow_missing=value is None))
    starter = asyncio.create_task(cube.start_motors({"A": args.power_a, "B": args.power_b}))
    disconnected = asyncio.create_task(cube.wait_disconnected())
    stopping_value: int | None = None
    try:
        pending = {watcher, starter, disconnected}
        while True:
            remaining = max(0, args.max_seconds - (time.monotonic() - start_time))
            done, pending = await asyncio.wait(pending, timeout=remaining,
                                                return_when=asyncio.FIRST_COMPLETED)
            if not done:
                stage = "before the wall" if starter.done() else "while starting motors"
                raise RuntimeError(f"Maximum driving time reached {stage}")
            if starter in done:
                starter.result()
            if disconnected in done:
                disconnected.result()
                raise RuntimeError("Motor hub disconnected; motors may still be running")
            if watcher in done:
                stopping_value = watcher.result()
                break
    finally:
        for task in (starter, watcher, disconnected):
            if not task.done():
                task.cancel()
        await asyncio.gather(starter, watcher, disconnected, return_exceptions=True)
        await cube.stop_motors(("A", "B"), timeout=2)
        if stopping_value is not None:
            print(f"Stopped at distance reading {stopping_value}.")


async def run(args: argparse.Namespace) -> None:
    if args.assume_far and (not args.change_only or args.mode != "drive"):
        raise ValueError("--assume-far requires --change-only and drive mode")
    single_hub = args.mode == "drive" and (
        args.cube is None or args.wedo.lower() == args.cube.lower()
    )
    if single_hub:
        if args.confirm_cube:
            raise ValueError("--confirm-cube requires a separate Circuit Cube address")
        if args.sensor_port in ("A", "B"):
            raise ValueError("Single-hub driving uses motors A/B; attach the sensor to C or D "
                             "and select it with --sensor-port")
    devices = await discover()
    print("devices", devices)

    wedo_device = select_device(devices, args.wedo, (HubKind.LEGO,))
    print("wedo_device", wedo_device)

    cube_device = None
    if args.mode == "drive" and not single_hub:
        cube_device = select_device(devices, args.cube,
                                    (HubKind.CIRCUIT_CUBE, HubKind.POSSIBLE_CIRCUIT_CUBE))
        print("cube_device", cube_device)

        if cube_device.kind == HubKind.POSSIBLE_CIRCUIT_CUBE and not args.confirm_cube:
            raise ValueError("Unidentified UART device: verify it is a Circuit Cube and use --confirm-cube")
        if cube_device.kind == HubKind.CIRCUIT_CUBE and args.confirm_cube:
            raise ValueError("--confirm-cube is only for an unidentified UART device")

        # exit(1)

    async with Hub(wedo_device) as wedo:
        reader = asyncio.create_task(consume_readings(wedo, display=args.mode == "observe"))
        print("reader", reader)
        try:
            if args.change_only and args.mode == "drive":
                print("WARNING: Change-only mode cannot detect missing sensor notifications. "
                      "Supervise the robot and be ready to switch off the motor hub.", flush=True)
            if args.mode == "observe":
                max_age = None if args.change_only else args.sensor_timeout
                await wait_for_sensor(wedo, args.sensor_port, max_age, reader)
                print("Move an object towards and away from the sensor; Ctrl+C to exit.", flush=True)
                await reader
            elif single_hub:
                await drive_to_wall(wedo, wedo, args, reader)
            else:
                assert cube_device is not None
                async with Hub(cube_device, confirm_circuit_cube=args.confirm_cube) as cube:
                    await drive_to_wall(wedo, cube, args, reader)
        finally:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader


def main() -> int:
    args = parser().parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nInterrupted; switch off the motor hub if motors are still running.", file=sys.stderr)
    except (HubError, RuntimeError, ValueError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
