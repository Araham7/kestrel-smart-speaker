#!/usr/bin/env python3
# APLL preset calculator for ESP32 I2S (see esp32_apll.h). Usage: python3 apll_calc.py
# Search APLL settings: f_out = 40e6*(4+sdm2+sdm1/256+sdm0/65536)/(2*(odiv+2))
# constraint 350e6 < 40e6*(4+sdm2+...) < 500e6 ; I2S: N=2 (b=0,a=1), M=8, 32-bit stereo -> f_out = fs*64*8*2
X=40e6
for fs in (16000, 22050, 32000, 44100, 48000):
    target = fs*64*8*2
    best=None
    for odiv in range(32):
        num = target*2*(odiv+2)
        if not (350e6 < num < 500e6): continue
        k = num/X - 4
        sdm2=int(k); fr=k-sdm2
        tot=round(fr*65536); sdm1=tot>>8; sdm0=tot&255
        if sdm2>63: continue
        f = X*(4+sdm2+sdm1/256+sdm0/65536)/(2*(odiv+2))
        err=f-target
        if best is None or abs(err)<abs(best[-1]): best=(odiv,sdm2,sdm1,sdm0,num,f,err)
    odiv,sdm2,sdm1,sdm0,num,f,err=best
    print(f"{fs:6d}: f_apll={target/1e6:.6f} MHz odiv={odiv} sdm2={sdm2} sdm1={sdm1} sdm0={sdm0} num={num/1e6:.3f} MHz actual_fs={f/1024:.4f} err_ppm={err/target*1e6:.3f}")
