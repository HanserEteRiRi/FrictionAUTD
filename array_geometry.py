"""AUTD firmware 0.13 geometry for the 18-device UltraSleep array."""

from __future__ import annotations

import numpy as np
from autd3.geometry import Autd3, EulerAngles, Geometry
from autd3.units import rad


def build_devices() -> list[Autd3]:
    """Return devices in the physical cable order: right 0..8, left 9..17."""

    width, height, edge = Autd3.DEVICE_WIDTH, Autd3.DEVICE_HEIGHT, 5.08
    distance, distance_1, distance_2 = 33, 29.5, 37.5
    distance_01, distance_02 = 33, 36
    x0, x1, x2 = -3 * width / 2, -width / 2, width / 2
    y0 = -height / 2
    y1 = height / 2 + distance_1
    y2 = height / 2 + distance_1 + height / np.sqrt(2) - edge
    y00 = -height / 2 - distance - height
    y01 = y00 - distance_01 - (height - edge) / np.sqrt(2)
    y02 = y01 + edge
    z00 = 4.1
    z0 = 0
    z1 = distance_2 + height / np.sqrt(2)
    z01 = (height - edge) / np.sqrt(2)
    z02 = height / np.sqrt(2) + distance_02 + height
    theta0 = 0 * rad
    theta1, theta2 = np.pi / 4 * rad, np.pi / 2 * rad
    theta01, theta02 = -np.pi / 4 * rad, -np.pi / 2 * rad
    return [
        Autd3([x0, y0, z0]),
        Autd3([x1, y0, z0]),
        Autd3([x2, y0, z0]),
        Autd3([x0, y1, z00], EulerAngles.XYZ(theta1, theta0, theta0)),
        Autd3([x1, y1, z00], EulerAngles.XYZ(theta1, theta0, theta0)),
        Autd3([x2, y1, z00], EulerAngles.XYZ(theta1, theta0, theta0)),
        Autd3([x0, y2, z1], EulerAngles.XYZ(theta2, theta0, theta0)),
        Autd3([x1, y2, z1], EulerAngles.XYZ(theta2, theta0, theta0)),
        Autd3([x2, y2, z1], EulerAngles.XYZ(theta2, theta0, theta0)),
        Autd3([x0, y00, z0]),
        Autd3([x1, y00, z0]),
        Autd3([x2, y00, z0]),
        Autd3([x0, y01, z01], EulerAngles.XYZ(theta01, theta0, theta0)),
        Autd3([x1, y01, z01], EulerAngles.XYZ(theta01, theta0, theta0)),
        Autd3([x2, y01, z01], EulerAngles.XYZ(theta01, theta0, theta0)),
        Autd3([x0, y02, z02], EulerAngles.XYZ(theta02, theta0, theta0)),
        Autd3([x1, y02, z02], EulerAngles.XYZ(theta02, theta0, theta0)),
        Autd3([x2, y02, z02], EulerAngles.XYZ(theta02, theta0, theta0)),
    ]


def build_geometry() -> Geometry:
    return Geometry(build_devices())
