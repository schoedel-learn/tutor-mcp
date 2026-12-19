#!/usr/bin/env python3
"""Reproduce the BKT numbers in docs/design-notes/premature-advancement.md.

Reference parameters from models/collective_weights.go (BKTReferenceParams):
learn 0.15, forget 0.05, slip 0.10, guess 0.20. Threshold 0.85
(algorithms/thresholds.go, MasteryThreshold). Standard two-state BKT:
BKTObserve (posterior) then BKTTransition (learning opportunity), as applied by
updateBKTWithFixedParameters for a learning-opportunity activity type.

Run: python3 docs/design-notes/premature-advancement-sim.py
"""
import random

LEARN, FORGET, SLIP, GUESS = 0.15, 0.05, 0.10, 0.20
THRESHOLD = 0.85


def observe(p, correct, slip=SLIP, guess=GUESS):
    if correct:
        num = (1 - slip) * p
        return num / (num + guess * (1 - p))
    num = slip * p
    return num / (num + (1 - guess) * (1 - p))


def transition(p, learn=LEARN, forget=FORGET):
    return p * (1 - forget) + (1 - p) * learn


def trace(start, n=10, correct=True):
    p = start
    out = []
    for _ in range(n):
        p = transition(observe(p, correct))
        out.append(round(p, 3))
    return out


def ceiling(n=120):
    p = 0.10
    for _ in range(n):
        p = transition(observe(p, True))
    return round(p, 4)


def first_cross_prob(true_p_correct, n_items=40, trials=5000, seed=42):
    """P(cross >= 0.85 at least once within n_items) for a simulated learner."""
    rng = random.Random(seed)
    crossed = 0
    for _ in range(trials):
        p = 0.10
        for _ in range(n_items):
            p = transition(observe(p, rng.random() < true_p_correct))
            if p >= THRESHOLD:
                crossed += 1
                break
    return crossed / trials


if __name__ == "__main__":
    print("from 0.10 (bootstrap):", trace(0.10)[:3])
    print("from 0.50 (placement prior):", trace(0.50)[:2])
    print("from 0.82 (placement success):", trace(0.82)[:1])
    print("failure from 0.94:", round(transition(observe(0.94, False)), 3))
    print("repeated-correct ceiling:", ceiling())
    print("true master p(correct)=0.90, P(cross within 40):",
          round(first_cross_prob(0.90), 3))
    print("pure guesser p(correct)=0.25, P(cross within 40):",
          round(first_cross_prob(0.25), 3))
