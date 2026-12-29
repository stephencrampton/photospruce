"""Rebuild the tiny 2× luminance CNN using only synthetic training pairs.

Run with python -m photospruce.ai.train_upscale. Each output is a correction
to bicubic interpolation at one of four subpixels. Training on local contrast
makes predictions insensitive to exposure. No user photos or pretrained weights.
"""

from pathlib import Path

import cv2
import numpy as np


def pairs(rng):
    # Overlapping objects, thin lines and multi-scale texture at random contrasts.
    high = np.zeros((128, 128), np.float32)
    for side in (5, 16, 48):
        noise = rng.normal(0, rng.uniform(2, 35), (side, side)).astype(np.float32)
        high += cv2.resize(noise, high.shape, interpolation=cv2.INTER_CUBIC)
    high += 128
    for _ in range(45):
        p, q = rng.integers(-10, 138, (2, 2))
        value = float(rng.uniform(0, 255))
        if rng.random() < 0.5:
            cv2.circle(high, p, int(rng.integers(3, 27)), value, -1)
        else:
            cv2.line(high, p, q, value, int(rng.integers(1, 9)))
    high = cv2.GaussianBlur(high.clip(0, 255), (0, 0), rng.uniform(0.4, 1.25))
    low = cv2.resize(high, (64, 64), interpolation=cv2.INTER_AREA)
    low += rng.normal(0, rng.uniform(0, 1.5), low.shape)
    low = low.clip(0, 255).round()
    patches = np.lib.stride_tricks.sliding_window_view(low, (5, 5)).reshape(-1, 25)
    residual = high - cv2.resize(low, high.shape, interpolation=cv2.INTER_CUBIC)
    labels = residual.reshape(64, 2, 64, 2).transpose(0, 2, 1, 3)[2:-2, 2:-2].reshape(-1, 4)
    return np.column_stack(((patches - patches[:, 12:13]) / 64, labels / 16))


def train():
    rng = np.random.default_rng(392)
    data = np.vstack([pairs(rng) for _ in range(320)])
    train, test = data[:-72000], data[-72000:]
    layers = []
    for inputs, outputs in [(25, 32), (32, 16), (16, 4)]:
        layers.extend([rng.normal(0, 0.12, (inputs, outputs)).astype("f"), np.zeros(outputs, "f")])
    m = [np.zeros_like(w) for w in layers]
    v = [np.zeros_like(w) for w in layers]

    def forward(x):
        a = np.maximum(x @ layers[0] + layers[1], 0)
        b = np.maximum(a @ layers[2] + layers[3], 0)
        return a, b, b @ layers[4] + layers[5]

    for step in range(1, 16001):
        batch = train[rng.integers(len(train), size=1024)]
        x = batch[:, :25]
        a, b, pred = forward(x)
        # Smooth L1 loss damps the effects of ambiguous, aliased edges.
        error = pred - batch[:, 25:]
        grad = error / np.sqrt(error**2 + 0.02)
        for i, features in [(4, b), (2, a), (0, x)]:
            gradients = [features.T @ grad, grad.sum(0)]
            if i:
                grad = (grad @ layers[i].T) * (features > 0)
            for j, g in enumerate(gradients, i):
                m[j] = 0.9 * m[j] + 0.1 * g
                v[j] = 0.999 * v[j] + 0.001 * g**2
                rate = 0.002 * min(1, (16200 - step) / 6000)
                layers[j] -= rate * m[j] / (np.sqrt(v[j]) + 1e-7)
        if step % 2000 == 0:
            residual = test[:, 25:]
            error = residual - forward(test[:, :25])[2]
            print(
                step,
                "held-out MSE relative to bicubic",
                np.mean(error**2) / np.mean(residual**2),
                flush=True,
            )
    np.savez(Path(__file__).parents[1] / "image/upscale.npz", *layers)


if __name__ == "__main__":
    train()
