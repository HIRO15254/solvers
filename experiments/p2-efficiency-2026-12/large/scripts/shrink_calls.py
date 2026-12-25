"""Estimate how much class-specific runout noise to shrink towards a strength curve."""
import numpy as np


def design(checkdown, weight):
    i, j = np.divmod(np.arange(169), 13)
    centered = checkdown - weight @ checkdown
    scale = np.sqrt(weight @ (centered * centered))
    if not scale > 0.:
        raise ValueError('constant showdown value')
    x = centered / scale
    features = np.column_stack((np.ones_like(x), x, x*x, x*x*x, i == j, i < j))
    # Weighted least squares on the conditional Call value with no further
    # betting. Project each board separately to retain inter-class covariance.
    root = np.sqrt(weight)
    transform = np.linalg.pinv(features * root[:, None]) * root
    return features, transform


def predict(features, transform, weight, runouts):
    if runouts.ndim != 2 or len(runouts) < 2 or runouts.shape[1] != 169:
        raise ValueError('need at least two full class rows')
    mean = runouts.mean(axis=0)
    fitted = (runouts @ transform.T) @ features.T
    raw = runouts - fitted
    curve = fitted.mean(axis=0)
    residual = raw.mean(axis=0)
    power = weight @ (residual * residual)
    noise = (weight @ raw.var(axis=0, ddof=1)) / len(runouts)
    keep = max(0., 1. - noise / power) if power else 0.
    return dict(raw=mean, curve=curve, adjusted=curve + keep * residual), float(keep)
