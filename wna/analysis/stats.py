"""Small statistics helpers for the analysis. Standard library only.

Every function ignores None (None = no data, never 0) and returns None when there is nothing to work with.
"""
import math


def clean(xs):
    """The values that are real numbers (None dropped)."""
    return [x for x in xs if x is not None]


def median(xs):
    v = sorted(clean(xs))
    n = len(v)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return v[mid]
    return (v[mid - 1] + v[mid]) / 2


def mean(xs):
    v = clean(xs)
    if not v:
        return None
    return sum(v) / len(v)


def mad(xs, center=None):
    """Median absolute deviation: the median distance from the median (the 'typical spread')."""
    v = clean(xs)
    if not v:
        return None
    c = median(v) if center is None else center
    return median([abs(x - c) for x in v])


def mean_abs_dev(xs, center=None):
    v = clean(xs)
    if not v:
        return None
    c = median(v) if center is None else center
    return sum(abs(x - c) for x in v) / len(v)


def robust_spread(xs):
    """A spread comparable to a standard deviation: 1.4826 x MAD. When more than half the values are equal
    (MAD = 0) it falls back to 1.2533 x the mean distance from the median. None without data."""
    m = mad(xs)
    if m is None:
        return None
    if m > 0:
        return 1.4826 * m
    return 1.2533 * mean_abs_dev(xs)


def modified_z(x, xs):
    """Modified z-score of x against the values xs (Iglewicz and Hoaglin): 0.6745 * (x - median) / MAD.
    More than 3.5 means 'far outside the usual'. With MAD = 0 the mean distance from the median is used
    ((x - median) / (1.2533 * meanAD)); if every value equals the median the score is 0 for the same value and
    infinite otherwise. None when xs is empty or x is None."""
    if x is None:
        return None
    med = median(xs)
    if med is None:
        return None
    m = mad(xs)
    if m:
        return 0.6745 * (x - med) / m
    mean_ad = mean_abs_dev(xs)
    if mean_ad:
        return (x - med) / (1.2533 * mean_ad)
    if x == med:
        return 0.0
    return math.inf if x > med else -math.inf


def percentile(xs, p):
    """p-th percentile (0-100) with straight-line interpolation between the sorted values."""
    v = sorted(clean(xs))
    if not v:
        return None
    if len(v) == 1:
        return v[0]
    pos = (len(v) - 1) * (p / 100.0)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def shrink(n, m, overall, k=2):
    """Pull a group's value m (from n examples) toward the overall value: (n*m + k*overall) / (n + k).
    One lucky example moves the result only a third of the way with k = 2."""
    if m is None:
        return None
    if overall is None:
        return m
    return (n * m + k * overall) / (n + k)


def pct_change(value, base):
    """(value / base - 1) * 100, or None when either is missing or the base is 0."""
    if value is None or base is None or base == 0:
        return None
    return (value / base - 1.0) * 100.0


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def linear_fit(ys):
    """Least-squares line through (0, ys[0]), (1, ys[1]), ... Returns (intercept, slope, residuals)."""
    n = len(ys)
    if n == 0:
        return None
    if n == 1:
        return ys[0], 0.0, [0.0]
    mx = (n - 1) / 2
    my = sum(ys) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    sxy = sum((i - mx) * (y - my) for i, y in enumerate(ys))
    b = sxy / sxx
    a = my - b * mx
    return a, b, [y - (a + b * i) for i, y in enumerate(ys)]
