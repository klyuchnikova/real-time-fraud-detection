import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


DEST = Path(__file__).resolve().parents[1] / "web" / "sound"
RATE = 24000
LENGTH = 24
T = np.arange(RATE * LENGTH) / RATE
TAU = 2 * np.pi


def tone(hz, t=T):
    return np.sin(TAU * hz * t)


def swell(cycles):
    return (1 - tone(cycles / LENGTH)) / 2


def air(rng, low, high, t=T):
    hz = np.fft.rfftfreq(len(t), 1 / RATE)
    band = 1 / (1 + (low / np.maximum(hz, .1)) ** 4) / (1 + (hz / high) ** 4)
    spectrum = np.fft.rfft(rng.normal(size=len(t))) * band
    spectrum[0] = 0
    sound = np.fft.irfft(spectrum, n=len(t))
    return sound / sound.std()


def place(bed, sound, seconds):
    start = round(seconds * RATE) % len(bed)
    first = min(len(sound), len(bed) - start)
    bed[start:start + first] += sound[:first]
    bed[:len(sound) - first] += sound[first:]


def tap(rng, pitch, decay):
    t = np.arange(round(RATE * decay * 7)) / RATE
    body = tone(pitch, t) + .4 * tone(1.56 * pitch, t)
    return (1 - np.exp(-t * 1200)) * (
        np.exp(-t / decay) * body + .45 * np.exp(-t * 230) * air(rng, 450, 4300, t)
    )


def telephone():
    t = np.arange(round(RATE * 1.1)) / RATE
    hammer = np.exp(-65 * (t % (1 / 18)))
    bell = tone(1080, t) + .6 * tone(1662, t) + .32 * tone(2280, t)
    return bell * hammer * np.minimum(t * 45, 1) * np.exp(-35 * np.maximum(t - .92, 0))


def ambience(room, rng):
    hush = air(rng, 100, 650) * (.46 + .21 * swell(3))
    if room in ("lobby", "lobby_quiet", "exchange", "exchange_quiet"):
        near = room.startswith("exchange")
        bed = hush * .38 + tone(100) * .45 + tone(200) * (.10 + .08 * swell(7))
        if not room.endswith("quiet"):
            bell = telephone()
            if not near:
                bell = np.convolve(bell, np.ones(14) / 14, mode="same")
            for at in (2.3, 8.2, 14.3, 20.4):
                place(bed, bell * (2.2 if near else .55), at)
        return bed * (.88 if near else 1.0) + air(rng, 850, 1610) * (.075 if near else .025)
    if room == "gallery":
        bed = air(rng, 140, 370) * .34 + tone(150) * (.09 + .12 * swell(4))
        for at in (5.4, 5.52, 17.6):
            place(bed, .5 * tap(rng, 1480, .022), at)
        return bed
    if room == "cloakroom":
        return hush * .27 + air(rng, 680, 2900) * (.025 + .28 * swell(3) ** 8 * swell(5))
    if room.startswith("laundry"):
        bed = hush * .44 + .10 * tone(100)
        if room == "laundry":
            drum = .5 + .5 * tone(19 / LENGTH)
            bed += (.38 + .38 * drum) * tone(82) + drum * air(rng, 180, 550) * .27
            click = tap(rng, 1230, .018)
            for at in np.arange(19) * LENGTH / 19:
                place(bed, .6 * click, at)
        return bed
    if room in ("pool", "clinic", "lost_property"):
        pool = room == "pool"
        bed = hush * (.26 if pool else .13) + tone(96) * .055
        if pool:
            bed += air(rng, 660, 2800) * (.22 + .07 * swell(5))
        for at in rng.uniform(0, LENGTH, 22 if pool else 5):
            drop = tap(rng, rng.uniform(610, 1240), .037) * (.68 if pool else .33)
            for delay, gain in ((0, 1), (.087, .29), (.182, .15)):
                place(bed, drop * gain, at + delay)
        if room == "lost_property":
            bed += air(rng, 200, 420) * .23 + tone(122) * .12
        return bed
    if room == "vestibule":
        passing = swell(2) ** 4
        return hush * .3 + passing * (air(rng, 90, 850) * .75 + tone(74) * .25)
    if room in ("cinema", "backstage"):
        close = room == "cinema"
        shutter = (.5 + .5 * tone(24)) ** 6
        return hush * .48 + tone(72) * .22 + shutter * (
            air(rng, 350, 2300 if close else 800) * (.9 if close else .48) + tone(312) * .24
        )
    sea = air(rng, 100, 1250) * (.18 + .64 * swell(4) ** 2)
    if room == "hall":
        return hush * .32 + .14 * sea + tone(110) * .13
    if room == "snag":
        return sea * .52 + air(rng, 730, 1900) * (.08 + .27 * swell(3) ** 5)
    wind = air(rng, 340, 2100) * swell(3) * (.65 if room == "tower" else .26)
    horn = (tone(114) + .48 * tone(171) + .28 * tone(228)) * swell(1) ** 30
    return sea + wind + horn * (.62 if room == "tower" else .33)


def write_wav(path, sound):
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes((sound.clip(-1, 1) * 32767).astype("<i2").tobytes())


def main():
    rooms = ("lobby", "lobby_quiet", "gallery", "exchange", "exchange_quiet", "cloakroom",
             "laundry", "laundry_quiet", "pool", "vestibule", "clinic", "cinema", "backstage",
             "lost_property", "gate", "snag", "hall", "tower")
    DEST.mkdir(exist_ok=True)
    rng = np.random.default_rng(410)
    with TemporaryDirectory() as temp:
        source = Path(temp) / "loop.wav"
        for room in rooms:
            sound = ambience(room, rng) * .085
            write_wav(source, sound)
            subprocess.run(["gst-launch-1.0", "-q", "filesrc", f"location={source}", "!", "wavparse",
                            "!", "audioconvert", "!", "vorbisenc", "quality=0.32", "!", "oggmux",
                            "!", "filesink", f"location={DEST / (room + '.ogg')}"], check=True)
    key = tap(rng, 780, .008) + .43 * tap(rng, 175, .008)
    place(key, .25 * tap(rng, 1480, .004), .026)
    write_wav(DEST / "key.wav", .16 * key)
    t = np.arange(round(.62 * RATE)) / RATE
    fall = np.sin(TAU * (66 * t + 64 * .105 * (1 - np.exp(-t / .105))))
    hit = (fall + .21 * tone(156, t) + .30 * air(rng, 160, 1500, t) * np.exp(-t * 21))
    write_wav(DEST / "injury.wav", .39 * hit * (1 - np.exp(-t * 140)) * np.exp(-t * 9))


if __name__ == "__main__":
    main()
