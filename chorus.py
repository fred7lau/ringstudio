"""
Chorus / "best part" detection for ringtones.

Approach (no heavy ML deps, just numpy):
  1. Decode audio to mono 22.05 kHz PCM with ffmpeg.
  2. Compute a 12-bin chroma (pitch-class) vector + RMS loudness for every
     0.5 s window.
  3. Build a self-similarity matrix of the chroma vectors. A chorus is the
     part of a song that *repeats* most, so for each candidate start time we
     measure how strongly the next N seconds re-appear somewhere else
     (averaging along the diagonals of the matrix).
  4. Combine repetition with loudness (choruses are usually the loudest,
     fullest sections) and a mild preference for the first strong chorus.
  5. Snap the start to a nearby onset so the ringtone starts on a hit,
     not mid-note.

Returns several ranked suggestions so the user can flip between them.
"""
from __future__ import annotations

import subprocess
import numpy as np

SR = 22050
WIN_SEC = 0.5          # analysis resolution
N_FFT = 4096
HOP = 1024


def decode_mono(path: str, sr: int = SR) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr),
           "-f", "f32le", "-"]
    raw = subprocess.run(cmd, check=True, capture_output=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _features(y: np.ndarray):
    """Return (chroma[n_win,12], rms[n_win], onset[n_win])."""
    if len(y) < N_FFT:
        y = np.pad(y, (0, N_FFT - len(y)))
    n_frames = 1 + (len(y) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n_frames)[:, None]
    window = np.hanning(N_FFT).astype(np.float32)

    chroma_frames = np.zeros((n_frames, 12), dtype=np.float32)
    rms_frames = np.zeros(n_frames, dtype=np.float32)

    freqs = np.fft.rfftfreq(N_FFT, 1.0 / SR)
    valid = (freqs >= 55) & (freqs <= 4200)
    pitch_class = np.zeros_like(freqs, dtype=int)
    pitch_class[valid] = (np.round(12 * np.log2(freqs[valid] / 440.0)) + 9).astype(int) % 12
    # one-hot mapping matrix bins -> pitch classes
    M = np.zeros((len(freqs), 12), dtype=np.float32)
    M[np.where(valid)[0], pitch_class[valid]] = 1.0

    # process in chunks to keep memory low
    chunk = 512
    for s in range(0, n_frames, chunk):
        e = min(n_frames, s + chunk)
        frames = y[idx[s:e]] * window
        mag = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
        chroma_frames[s:e] = (mag ** 2) @ M
        rms_frames[s:e] = np.sqrt(np.mean(frames ** 2, axis=1))

    # pool frames into WIN_SEC windows
    fpw = max(1, int(round(WIN_SEC * SR / HOP)))
    n_win = n_frames // fpw
    if n_win == 0:
        n_win, fpw = 1, n_frames
    chroma = chroma_frames[: n_win * fpw].reshape(n_win, fpw, 12).mean(axis=1)
    rms = rms_frames[: n_win * fpw].reshape(n_win, fpw).mean(axis=1)

    chroma = np.log1p(chroma)
    chroma /= (np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9)

    onset = np.zeros_like(rms)
    onset[1:] = np.maximum(0, np.diff(rms))
    return chroma, rms, onset, fpw * HOP / SR


def _moving_mean(x: np.ndarray, L: int) -> np.ndarray:
    if len(x) < L:
        return np.array([], dtype=np.float32)
    c = np.cumsum(np.concatenate([[0.0], x]))
    return (c[L:] - c[:-L]) / L


def find_best_segments(path: str, length_sec: float, top_k: int = 3) -> dict:
    y = decode_mono(path)
    duration = len(y) / SR
    length_sec = float(min(length_sec, duration))

    chroma, rms, onset, win = _features(y)
    n = len(chroma)
    L = max(1, int(round(length_sec / win)))

    if n <= L + 2:  # very short clip: just use the whole thing
        return {"duration": duration,
                "suggestions": [{"start": 0.0, "end": round(duration, 2),
                                 "score": 1.0, "label": "Whole clip"}]}

    n_starts = n - L + 1
    S = chroma @ chroma.T  # cosine similarity (rows are unit length)

    # Repetition score: for each start t, best mean diagonal similarity over
    # lags (both directions) that keep the copy from overlapping too much.
    rep = np.zeros(n_starts, dtype=np.float32)
    min_lag = max(4, L // 2)
    for lag in range(min_lag, n - L + 1):
        d = np.diagonal(S, offset=lag)          # S[i, i+lag]
        m = _moving_mean(d, L)                  # segment starting at i vs i+lag
        if len(m) == 0:
            continue
        # segment at t repeats later (t + lag)
        k = min(len(m), n_starts)
        rep[:k] = np.maximum(rep[:k], m[:k])
        # segment at t repeats earlier (t - lag)
        tgt = np.arange(len(m)) + lag
        ok = tgt < n_starts
        rep[tgt[ok]] = np.maximum(rep[tgt[ok]], m[ok])

    loud = _moving_mean(rms, L)[:n_starts]

    # The ringtone must *start* strong: also score just the first ~10 s.
    H = max(1, min(L, int(round(10 / win))))
    rep_h = np.zeros(n - H + 1, dtype=np.float32)
    for lag in range(max(4, H // 2), n - H + 1):
        m = _moving_mean(np.diagonal(S, offset=lag), H)
        rep_h[:len(m)] = np.maximum(rep_h[:len(m)], m)
        rep_h[lag:lag + len(m)] = np.maximum(rep_h[lag:lag + len(m)], m)
    rep_h = rep_h[:n_starts]
    loud_h = _moving_mean(rms, H)[:n_starts]

    def norm(v):
        lo, hi = np.percentile(v, 5), np.percentile(v, 99)
        return np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)

    pos = np.arange(n_starts) / max(1, n_starts - 1)
    # Section-boundary (Foote novelty): high where the music before t differs
    # from the music after t – i.e. the start of a new section.
    K = max(2, int(round(4 / win)))
    nov = np.zeros(n, dtype=np.float32)
    for t in range(K, n - K):
        a, b = S[t - K:t, t - K:t], S[t:t + K, t:t + K]
        x = S[t - K:t, t:t + K]
        nov[t] = (a.mean() + b.mean()) / 2 - x.mean()
    nov = nov[:n_starts]
    # strongest boundary within ±1 s, so small offsets still count
    w1 = max(1, int(round(1 / win)))
    nov = np.array([nov[max(0, i - w1):i + w1 + 1].max() for i in range(n_starts)])

    score = (0.25 * norm(rep) + 0.15 * norm(loud) + 0.25 * norm(rep_h)
             + 0.15 * norm(loud_h) + 0.20 * norm(nov))
    score -= 0.08 * pos                                   # prefer first strong chorus
    score[pos < 0.06] -= 0.25                             # avoid the intro
    score[(np.arange(n_starts) + L) > 0.97 * n] -= 0.25   # avoid the fade-out

    # pick top_k non-overlapping peaks
    picks = []
    order = np.argsort(-score)
    for t in order:
        if all(abs(t - p) >= L * 0.75 for p in picks):
            picks.append(int(t))
        if len(picks) >= top_k:
            break

    suggestions = []
    labels = ["Chorus (best match)", "Alternative 2", "Alternative 3"]
    snap = int(round(1.5 / win))
    for i, t in enumerate(picks):
        # snap to strongest onset within ±1.5 s
        lo, hi = max(0, t - snap), min(n_starts - 1, t + snap)
        t2 = lo + int(np.argmax(norm(onset[lo:hi + 1]) + 1.5 * norm(nov[lo:hi + 1])))
        start = round(t2 * win, 2)
        end = round(min(duration, start + length_sec), 2)
        suggestions.append({"start": start, "end": end,
                            "score": round(float(score[t]), 3),
                            "label": labels[i] if i < len(labels) else f"Alternative {i+1}"})
    return {"duration": round(duration, 2), "suggestions": suggestions}


def waveform_peaks(path: str, points: int = 800) -> list[float]:
    y = np.abs(decode_mono(path, sr=8000))
    if len(y) == 0:
        return [0.0] * points
    size = max(1, len(y) // points)
    y = y[: size * points] if len(y) >= size * points else np.pad(y, (0, size * points - len(y)))
    peaks = y.reshape(points, size).max(axis=1)
    peaks = peaks / (peaks.max() + 1e-9)
    return [round(float(p), 3) for p in peaks]
