#!/usr/bin/env python3
"""Run the C pipeline (tools/dsp_wav) on the synthetic signals and measure it.
Usage: python3 make_signals.py && python3 evaluate.py      (needs numpy, scipy)
"""
import csv, json, os, subprocess, sys, wave
import numpy as np
from scipy.signal import butter, lfilter

HERE = os.path.dirname(os.path.abspath(__file__))
SIG = os.path.join(HERE, "signals")
OUTD = os.path.join(HERE, "results")
TOOL = os.path.join(HERE, "..", "tools", "dsp_wav")
FS, FRAME = 16000, 256


def rd(name, d=SIG):
    with wave.open(os.path.join(d, name)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768


def run(args):
    r = subprocess.run([TOOL] + args, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stderr.strip()


def load_csv(p):
    with open(p) as f:
        return list(csv.DictReader(f))


def db(p):
    return 10 * np.log10(p + 1e-20)


def frames_power(x):
    nf = len(x) // FRAME
    return (x[:nf * FRAME].reshape(nf, FRAME) ** 2).mean(1)


def ls_snr(clean, out):
    """out ~ a*clean + residual (least squares). SNR = |a clean|^2 / |residual|^2."""
    a = np.dot(out, clean) / (np.dot(clean, clean) + 1e-20)
    res = out - a * clean
    return db(np.sum((a * clean) ** 2) / (np.sum(res ** 2) + 1e-20)), a


def tone_amp(x, f):
    t = np.arange(len(x)) / FS
    return 2 * abs(np.mean(x * np.exp(-2j * np.pi * f * t)))


def vad_scores(vad, truth, pre=2, post=15):
    n = min(len(vad), len(truth)); vad, truth = vad[:n], truth[:n]
    tol = truth.copy()                     # allow onset 2 frames early, hangover 15 late
    for i in np.where(truth)[0]:
        tol[max(0, i - pre):i + post + 1] = True
    hit = np.mean(vad[truth]) * 100
    fa = np.mean(vad[~tol]) * 100 if np.any(~tol) else 0.0
    acc = np.mean(vad == truth) * 100
    return hit, fa, acc


def main():
    os.makedirs(OUTD, exist_ok=True)
    O = lambda n: os.path.join(OUTD, n)
    S = lambda n: os.path.join(SIG, n)
    rep = {}

    # ---------- 1. HPF + NS + VAD on noisy speech ----------
    run([S("noise_mic.wav"), O("noise_out_ns.wav"), "--no-agc", "--csv", O("noise.csv"),
         "--shadow", S("noise_clean.wav"), S("noise_noise.wav")])
    run([S("noise_mic.wav"), O("noise_out_hpf_only.wav"), "--no-ns", "--no-agc"])
    run([S("noise_mic.wav"), O("noise_out_full.wav")])
    mic, clean, noise = rd("noise_mic.wav"), rd("noise_clean.wav"), rd("noise_noise.wav")
    out = rd("noise_out_ns.wav", OUTD)[FRAME:]              # NS latency = 1 frame
    n = min(len(out), len(clean)); out, mic_a, clean_a = out[:n], mic[:n], clean[:n]
    truth = np.load(S("noise_truth.npy"))
    nf = min(len(truth), n // FRAME); tr = truth[:nf]
    pin, pout = frames_power(mic_a)[:nf], frames_power(out)[:nf]
    sil = ~tr
    for i in np.where(tr)[0]: sil[max(0, i - 3):i + 4] = False      # pure noise frames only
    hp = rd("noise_out_hpf_only.wav", OUTD)
    rep["hpf"] = {
        "dc_in": float(np.mean(mic)), "dc_out": float(np.mean(hp[FS:])),
        "hum50_in_db": float(db(tone_amp(mic, 50) ** 2 / 2)), "hum50_out_db": float(db(tone_amp(hp[FS:], 50) ** 2 / 2)),
    }
    # shadow outputs: clean speech and noise passed through the SAME time-varying gains
    cs = rd("noise_out_ns.wav.clean_out.wav", OUTD)[FRAME:][:n]
    ns_ = rd("noise_out_ns.wav.noise_out.wav", OUTD)[FRAME:][:n]
    hp_c = rd("noise_out_hpf_only.wav", OUTD)        # (HPF-only path for reference)
    spm = np.zeros(n, bool)
    for i in np.where(tr)[0]: spm[i * FRAME:(i + 1) * FRAME] = True
    snr_in = db(np.mean(clean_a[spm] ** 2)) - db(np.mean(noise[:n][spm] ** 2))
    snr_out = db(np.mean(cs[spm] ** 2)) - db(np.mean(ns_[spm] ** 2))
    rep["ns"] = {
        "snr_in_db (speech frames)": float(snr_in), "snr_out_db (speech frames)": float(snr_out),
        "snr_improvement_db": float(snr_out - snr_in),
        "noise_reduction_in_pauses_db": float(db(pin[sil].mean()) - db(pout[sil].mean())),
        "speech_attenuation_db": float(db(np.mean(clean_a[spm] ** 2)) - db(np.mean(cs[spm] ** 2))),
    }
    rows = load_csv(O("noise.csv"))
    vad = np.array([int(r["vad"]) for r in rows], bool)
    hit, fa, acc = vad_scores(vad, truth)
    rep["vad_noisy"] = {"speech_detected_pct": hit, "false_alarm_pct": fa, "raw_frame_accuracy_pct": acc}

    # ---------- 2. AEC ----------
    reg = json.load(open(S("echo_regions.json")))
    msg = run([S("echo_mic.wav"), O("echo_out_aec.wav"), S("echo_ref.wav"), "--auto-delay",
               "--no-ns", "--no-agc", "--csv", O("echo.csv")])
    est = int(msg.split("estimated echo delay: ")[1].split()[0])
    run([S("echo_mic.wav"), O("echo_out_full.wav"), S("echo_ref.wav"), "--auto-delay", "--no-agc"])
    run([S("echo_mic.wav"), O("echo_out_noaec.wav"), "--no-ns", "--no-agc"])
    em, near = rd("echo_mic.wav"), rd("echo_near.wav")
    eo = rd("echo_out_aec.wav", OUTD)[FRAME:]              # STFT stage always adds 1 frame
    b, a = butter(2, 100 / (FS / 2), "highpass")          # same 100 Hz HPF the pipeline applies
    near = lfilter(b, a, near)
    ef = rd("echo_out_full.wav", OUTD)[FRAME:]
    seg = lambda x, a, b: x[int(a * FS):int(b * FS)]
    fo = (2.0, reg["far_only"][1])                           # after 1.5 s of convergence
    erle = db(np.mean(seg(em, *fo) ** 2)) - db(np.mean(seg(eo, *fo) ** 2))
    erle_full = db(np.mean(seg(em, *fo) ** 2)) - db(np.mean(seg(ef, *fo) ** 2))
    dt = reg["double_talk"]
    snr_dt_in, _ = ls_snr(seg(near, *dt), seg(em, *dt))
    snr_dt_out, g_dt = ls_snr(seg(near, *dt), seg(eo, *dt))
    rows = load_csv(O("echo.csv"))
    conv = next((float(r["t"]) for r in rows if float(r["erle_db"]) > 20), None)
    nt = np.load(S("echo_near_truth.npy"))
    run([S("echo_mic.wav"), O("echo_vad_full.wav"), S("echo_ref.wav"), "--auto-delay", "--csv", O("echo_full.csv")])
    run([S("echo_mic.wav"), O("echo_vad_noaec.wav"), "--no-aec", "--csv", O("echo_noaec.csv")])
    v_aec = np.array([int(r["vad"]) for r in load_csv(O("echo_full.csv"))], bool)
    v_no = np.array([int(r["vad"]) for r in load_csv(O("echo_noaec.csv"))], bool)
    far_frames = slice(int(0.5 * FS / FRAME), int(6.0 * FS / FRAME))
    rep["aec"] = {
        "true_delay_samples": reg["true_delay_samples"], "estimated_delay_samples": est,
        "erle_aec_only_db": float(erle), "erle_aec_plus_residual_echo_suppression_db": float(erle_full),
        "time_to_20db_s": conv,
        "near_snr_double_talk_in_db": float(snr_dt_in), "near_snr_double_talk_out_db": float(snr_dt_out),
        "near_gain_double_talk_db": float(20 * np.log10(abs(g_dt))),
        "vad_false_alarm_far_only_without_aec_pct": float(np.mean(v_no[far_frames]) * 100),
        "vad_false_alarm_far_only_with_aec_pct": float(np.mean(v_aec[far_frames]) * 100),
    }

    # ---------- 3. AGC ----------
    run([S("level_mic.wav"), O("level_out.wav"), "--csv", O("level.csv")])
    lt = np.load(S("level_truth.npy"))
    li, lo = rd("level_mic.wav"), rd("level_out.wav", OUTD)[FRAME:]
    pi_, po = frames_power(li), frames_power(lo)
    k = min(len(lt), len(pi_), len(po))
    half = int(6 * FS / FRAME)
    q = np.zeros(k, bool); q[int(2.5 * FS / FRAME):half] = True      # quiet part, after settling
    l = np.zeros(k, bool); l[half + int(1.5 * FS / FRAME):] = True    # loud part, after settling
    q &= lt[:k]; l &= lt[:k]
    rep["agc"] = {
        "quiet_in_dbfs": float(db(pi_[:k][q].mean())), "quiet_out_dbfs": float(db(po[:k][q].mean())),
        "loud_in_dbfs": float(db(pi_[:k][l].mean())), "loud_out_dbfs": float(db(po[:k][l].mean())),
        "peak_out": float(np.max(np.abs(lo))),
    }
    rep["agc"]["input_spread_db"] = rep["agc"]["loud_in_dbfs"] - rep["agc"]["quiet_in_dbfs"]
    rep["agc"]["output_spread_db"] = rep["agc"]["loud_out_dbfs"] - rep["agc"]["quiet_out_dbfs"]

    # ---------- 4. speed ----------
    rep["bench"] = {
        "full_512_taps": run([S("echo_mic.wav"), O("b.wav"), S("echo_ref.wav"), "--delay", "600", "--bench"]),
        "no_aec": run([S("noise_mic.wav"), O("b.wav"), "--bench"]),
    }
    os.remove(O("b.wav"))
    json.dump(rep, open(O("report.json" if os.environ.get("KESTREL_UPDATE_DOCS") else "report.local.json"), "w"), indent=2)
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
