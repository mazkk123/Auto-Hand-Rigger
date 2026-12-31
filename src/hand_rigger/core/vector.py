"""Small vector and polyline helpers. Points are plain (x, y, z) tuples."""

import math

EPSILON = 1e-8


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def length(a):
    return math.sqrt(dot(a, a))


def distance(a, b):
    return length(sub(a, b))


def normalize(a, fallback=(0.0, 1.0, 0.0)):
    size = length(a)
    return fallback if size < EPSILON else scale(a, 1.0 / size)


def lerp(a, b, t):
    return add(a, scale(sub(b, a), t))


def reject(a, axis):
    """The part of ``a`` perpendicular to the unit vector ``axis``."""
    return sub(a, scale(axis, dot(a, axis)))


def average(points):
    points = list(points)
    if not points:
        raise ValueError("Cannot average an empty list of points")
    return tuple(sum(p[i] for p in points) / float(len(points)) for i in range(3))


def polyline_length(points):
    return sum(distance(a, b) for a, b in zip(points, points[1:]))


def sample_polyline(points, fractions):
    """Points at the given 0-1 fractions of a polyline's arc length."""
    total = polyline_length(points)
    if len(points) < 2 or total < EPSILON:
        raise ValueError("A polyline needs two distinct points")
    result = []
    for fraction in fractions:
        remaining = min(max(fraction, 0.0), 1.0) * total
        position = points[-1]
        for a, b in zip(points, points[1:]):
            step = distance(a, b)
            if step > EPSILON and remaining <= step + EPSILON:
                position = lerp(a, b, min(remaining / step, 1.0))
                break
            remaining -= step
        result.append(position)
    return result


def smooth_polyline(points, passes=6):
    """Remove hand jitter from a stroke. The two ends stay where they are."""
    points = list(points)
    for _ in range(passes):
        points = (
            points[:1]
            + [average(points[i - 1 : i + 2]) for i in range(1, len(points) - 1)]
            + points[-1:]
        )
    return points


def basis(aim, up):
    """Right-handed axes with X on ``aim`` and Y as close to ``up`` as possible."""
    x = normalize(aim, (1.0, 0.0, 0.0))
    y = reject(up, x)
    if length(y) < 1e-4:
        spare = (0.0, 0.0, 1.0) if abs(x[2]) < 0.9 else (1.0, 0.0, 0.0)
        y = reject(spare, x)
    y = normalize(y)
    return x, y, cross(x, y)


def matrix(axes, position):
    """A flat, row-major 4x4 matrix, the layout ``cmds.xform`` expects."""
    x, y, z = axes
    return tuple(x) + (0.0,) + tuple(y) + (0.0,) + tuple(z) + (0.0,) + tuple(position) + (1.0,)
