"""Mana CPU inference, duration-based boundaries and pitch-synchronous question contour."""
import json
import numpy as np
import onnxruntime as ort
from .mana_phonemes import check, prepare, past_question
SR = 22050
PAUSE_MS = 115


class InvalidWaveform(ValueError):
    """The graph ran but did not produce safe audio for this reading."""

def encode(ph, table):
    missing = sorted(set(ph) - set(table))
    check(not missing, 'unmapped phonemes')
    ids = table['^'][:]
    for ch in ph:
        ids.extend(table[ch])
        ids.extend(table['_'])
    return np.array([ids + table['$']], dtype=np.int64)

def voiced_rms(x):
    w = round(0.02 * SR)
    power = np.mean(x[:len(x) // w * w].reshape(-1, w) ** 2, axis=1)
    return float(np.mean(power[power > np.max(power) * 0.001]) ** 0.5)

def aligned_session(model):
    """Expose the frozen model's Ceil duration output in RAM. Weights stay unchanged."""
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    spec = descriptor_pb2.FileDescriptorProto(name='duration.proto', package='pilot')
    F = descriptor_pb2.FieldDescriptorProto

    def msg(name, fields):
        desc = spec.message_type.add(name=name)
        for key, number, typ, repeated in fields:
            f = desc.field.add(name=key, number=number, label=F.LABEL_REPEATED if repeated else F.LABEL_OPTIONAL)
            if isinstance(typ, str):
                f.type = F.TYPE_MESSAGE
                f.type_name = '.pilot.' + typ
            else:
                f.type = typ
    msg('Model', [('graph', 7, 'Graph', False)])
    msg('Graph', [('output', 12, 'Value', True)])
    msg('Value', [('name', 1, F.TYPE_STRING, False), ('type', 2, 'ValueType', False)])
    msg('ValueType', [('tensor', 1, 'Tensor', False)])
    msg('Tensor', [('elem', 1, F.TYPE_INT32, False), ('shape', 2, 'Shape', False)])
    msg('Shape', [('dim', 1, 'Dimension', True)])
    msg('Dimension', [('symbol', 2, F.TYPE_STRING, False)])
    pool = descriptor_pool.DescriptorPool()
    pool.Add(spec)
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName('pilot.Model'))
    proto = cls.FromString(model.read_bytes())
    tensor = proto.graph.output.add(name='/Ceil_output_0').type.tensor
    tensor.elem = 1
    for axis in ('batch', 'channels', 'phonemes'):
        tensor.shape.dim.add(symbol=axis)
    return ort.InferenceSession(proto.SerializeToString(), sess_options=options, providers=['CPUExecutionProvider'])

def insert_pause(audio, onset):
    """Allow for a natural stop, then top it up with a short tapered break."""
    x = np.frombuffer(audio, dtype='<i2').astype(float)
    def ms(duration):
        return round(SR * duration / 1000)
    center = onset - ms(28)
    if center < ms(155) or center + ms(140) >= len(x):
        raise ValueError('unreliable boundary')
    hop = ms(5)
    offsets = np.arange(-26, 26)
    rms = np.array([np.sqrt(np.mean(x[center + i * hop:center + (i + 1) * hop] ** 2)) for i in offsets])
    quiet = np.where(rms < 32768 * 10 ** (-38 / 20))[0]
    groups = [g for g in np.split(quiet, np.where(np.diff(quiet) > 1)[0] + 1) if len(g) and np.min(abs(offsets[g])) <= 5]
    already = 0
    if groups:
        gap = max(groups, key=len)
        center += round((offsets[gap].mean() + 0.5) * hop)
        already = len(gap) * hop
    n = max(0, ms(PAUSE_MS) - already)
    if n < hop:
        return (audio, center, 0)
    left, right = (ms(18), ms(5))
    x[center - left:center] *= np.cos(np.linspace(0, np.pi / 2, left)) ** 2
    x[center:center + right] *= np.sin(np.linspace(0, np.pi / 2, right)) ** 2
    b = np.rint(x).astype('<i2').tobytes()
    return (b[:2 * center] + bytes(2 * n) + b[2 * center:], center, n)

def pitch_track(samples):
    """Autocorrelation estimates for the final voiced stretch only."""
    win = round(0.018 * SR)
    step = round(0.008 * SR)
    first = max(win, len(samples) - round(0.86 * SR))
    track = []
    for i in range(first, len(samples) - win, step):
        s = samples[i - win:i + win]
        x = s - s.mean()
        if np.mean(x * x) < (32768 * 10 ** (-34 / 20)) ** 2:
            continue
        ac = np.correlate(x, x, 'full')[len(x) - 1:]
        lo, hi = (round(SR / 360), round(SR / 135))
        lag = lo + int(ac[lo:hi].argmax())
        if lag in (lo, hi - 1) or ac[lag] < 0.57 * ac[0]:
            continue
        track.append((i, lag))
    if not track:
        return np.empty((0, 2))
    arr = np.array(track)
    gaps = np.flatnonzero(np.diff(arr[:, 0]) > round(0.032 * SR))
    return arr[gaps[-1] + 1:] if len(gaps) else arr

def rising_tail(pcm, rise=6.0):
    """Pitch-synchronous overlap-add on a continuous voiced question ending."""
    x = np.frombuffer(pcm, '<i2').astype(float)
    tr = pitch_track(x)
    if len(tr) < 15 or tr[-1, 0] - tr[0, 0] < 0.135 * SR or len(x) - tr[-1, 0] > 0.32 * SR:
        return (pcm, {})
    end = int(tr[-1, 0])
    start = max(int(tr[0, 0]), end - round(0.244 * SR))
    base = tr[(tr[:, 0] >= start) & (tr[:, 0] < start + 0.4 * (end - start)), 1]
    if not len(base):
        return (pcm, {})
    target = min(305, SR / np.median(base) * 2 ** (rise / 12))
    gain = target * np.median(tr[-5:, 1]) / SR
    if not 1.05 < gain < 1.6:
        return (pcm, {})

    def period(pos):
        return np.interp(pos, tr[:, 0], tr[:, 1])
    pos = start - round(3 * period(start))
    size = round(period(pos))
    pos += int(np.argmax(np.abs(x[pos:pos + size])))
    marks = [pos]
    limit = min(len(x) - round(0.012 * SR), end + round(0.03 * SR))
    while marks[-1] < limit:
        pos = marks[-1]
        step = round(period(pos))
        pred = pos + step
        flank = round(0.35 * step)
        a = x[pos - flank:pos + flank]
        options = np.arange(pred - round(0.14 * step), pred + round(0.14 * step) + 1)
        b = x[options[:, None] + np.arange(-flank, flank)]
        sim = b @ a / np.maximum(1, np.linalg.norm(b, axis=1))
        marks.append(int(options[np.argmax(sim)]))
    marks = np.array(marks)
    y = np.zeros_like(x)
    weights = np.zeros_like(x)
    pos = float(marks[0])
    while pos < limit:
        center = round(pos)
        near = int(np.argmin(abs(marks - center)))
        mark = marks[near]
        radius = round(period(mark))
        w = np.hanning(2 * radius + 1)
        sl = slice(center - radius, center + radius + 1)
        y[sl] += w * x[mark - radius:mark + radius + 1]
        weights[sl] += w
        u = np.clip((pos - start) / (end - start), 0.0, 1.0)
        contour = (1 - np.cos(np.pi * u)) / 2
        step = marks[min(len(marks) - 1, near + 1)] - mark
        pos += (step if step else radius) / gain ** contour
    y /= np.maximum(weights, 1e-08)
    t = np.arange(len(x))
    fade_in = np.clip((t - start) / (0.023 * SR), 0, 1)
    fade_out = np.clip((limit - round(0.005 * SR) - t) / (0.014 * SR), 0, 1)
    mix = fade_in * fade_out
    amp = 1 + 0.22 * np.clip((t - start) / (end - start), 0, 1)
    result = x * (1 - mix) + y * mix * amp
    if not np.isfinite(result).all() or abs(result).max() >= 32767:
        return (pcm, {})
    out = np.rint(result).astype('<i2').tobytes()
    after = pitch_track(result)
    if len(after) < 5:
        return (pcm, {})
    old = round(SR / np.median(tr[-5:, 1]))
    new = round(SR / np.median(after[-5:, 1]))
    if new < old * 1.08 or new > 325:
        return (pcm, {})
    return (out, dict(start=start, end=limit, original_hz=old, adjusted_hz=new))

def aligned(session, table, ph):
    ids = encode(ph, table)
    y, d = session.run(None, {'input': ids, 'input_lengths': np.array([ids.shape[1]], np.int64), 'scales': np.array([0.0, 1.0, 0.0], np.float32)})
    counts = d.reshape(-1)
    check(counts.size == ids.size and np.isfinite(counts).all() and (counts >= 0).all() and (counts.sum() * 256 == y.size == len(y.reshape(-1))), 'duration alignment')
    if not (np.isfinite(y).all() and 0.5 * SR < y.size < 18 * SR and np.max(np.abs(y)) > 0.005):
        raise InvalidWaveform('invalid waveform')
    offsets = np.r_[0, np.cumsum(counts.astype(np.int64)) * 256]
    indices = [len(table['^'])]
    for ch in ph:
        indices.append(indices[-1] + len(table[ch]) + len(table['_']))
    return (y.reshape(-1).astype(float), offsets[indices])

def isolated_word(session, table, guide):
    """Give the first word right context, then keep only audio before the aligned quiet gap."""
    word = guide[2:].rstrip('.')
    check(guide.startswith(', ') and 1 <= len(word.split()) <= 2 and not any(c in word for c in ',?.'), 'expected a short phrase')
    prefix = ', ' + word
    for boundary in (', ', '. ', ' . ', ' , '):
        try:
            x, edges = aligned(session, table, prefix + boundary + word + '.')
        except InvalidWaveform:
            continue
        left = int(edges[len(prefix)])
        right = int(edges[len(prefix) + len(boundary)])
        result = trim_at_silence(x, left, right)
        if result is not None:
            return result
    raise ValueError('no quiet word boundary')


def trim_at_silence(x, left, right):
    # Require a full 30 ms low-energy window after the final phone and before the next onset.
    radius = round(0.015 * SR)
    centers = np.arange(left + radius, right - radius, max(1, round(0.002 * SR)))
    if left < 0.25 * SR or right > len(x) or not centers.size:
        return None
    energy = np.array([np.mean(x[i-radius:i+radius] ** 2) for i in centers])
    cut = int(centers[energy.argmin()])
    if energy.min() >= np.mean(x[:left] ** 2) * 0.01:
        return None
    out = x[:cut].copy()
    out[-radius:] *= np.linspace(1, 0, radius)
    return np.pad(out, (0, max(round(0.055 * SR), round(0.54 * SR) - cut)))


def initial(x, boundary):
    offsets = np.arange(boundary - round(0.038 * SR), boundary + round(0.004 * SR), round(0.002 * SR))
    check(offsets[0] > 100 and offsets[-1] + 90 < len(x), 'unsafe preroll')
    valley = offsets[np.argmin([np.mean(x[i - 90:i + 90] ** 2) for i in offsets])]
    cut = int(np.clip(valley - 210, boundary - round(0.033 * SR), boundary - round(0.009 * SR)))
    out = x[cut:].copy()
    out[:200] *= np.linspace(0, 1, 200) ** 1.5
    return (np.r_[np.zeros(round(0.065 * SR)), out], round(0.065 * SR) - cut)

def silence(x, center):
    hop = round(0.005 * SR)
    rms = np.sqrt(np.mean((x[:len(x) // hop * hop] / 32768.0).reshape(-1, hop) ** 2, axis=1))
    edges = np.diff(np.r_[0, (rms < 0.01).astype(int), 0])
    spans = zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
    samples = max(((end-start)*hop for start, end in spans if start*hop <= center < end*hop), default=0)
    return round(float(samples)*1000/SR, 1)

def pause(pcm, left, right, ms):
    x = np.frombuffer(pcm, '<i2').astype(float)
    step = round(0.005 * SR)
    locs = np.arange(left - round(0.095 * SR), right, step)
    check(locs[0] > step and locs[-1] + step < len(x), 'unsafe boundary')
    frames = np.stack([x[t:t + step] for t in locs])
    freq = np.abs(np.fft.rfft(frames * np.hanning(step), axis=1)) ** 2
    high = freq[:, 20:].sum(axis=1) / np.maximum(freq.sum(axis=1), 1)
    db = 10 * np.log10(1e-12 + np.mean((frames / 32768) ** 2, axis=1))
    fric = (high > 0.65) & (db > -40)
    onset = next((i for i in range(5, len(db) - 3) if fric[i:i + 4].all()), len(db))
    candidates = np.arange(onset)
    score = db[candidates] + 0.16 * abs(locs[candidates] - left) * 1000 / SR
    anchor = int(locs[candidates[np.argmin(score)]])
    before = silence(x, anchor)
    if before >= ms - 10:
        return (pcm, before)
    data, center, count = insert_pause(pcm, anchor + round(0.028 * SR))
    extra = max(0, round((ms - 115) * SR / 1000))
    data = data[:2 * center] + bytes(2 * extra) + data[2 * center:]
    final = np.frombuffer(data, '<i2').astype(float)
    actual = silence(final, center + (count + extra) // 2)
    return (data, actual)

class Reader:

    def __init__(self, model, config):
        self.table = json.loads(config.read_text(encoding='utf-8'))['phoneme_id_map']
        self.session = aligned_session(model)
        check({i.name for i in self.session.get_inputs()} == {'input', 'input_lengths', 'scales'}, 'model contract')

    def render(self, guide, changes):
        ph = guide
        if 'onset' in changes:
            ph = ', ˈɑ ' + guide[2:]
        if not changes and ph.startswith(', ') and '?' not in ph and len(ph[2:].split()) == 1:
            x = isolated_word(self.session, self.table, ph)
        else:
            try:
                x, edges = aligned(self.session, self.table, ph)
            except InvalidWaveform:
                if changes or '?' in ph or len(ph[2:].split()) != 2:
                    raise
                x = isolated_word(self.session, self.table, ph)
        if 'onset' in changes:
            x, shift = initial(x, int(edges[ph.index('q1')]))
            edges += shift
        pcm = np.rint(x * min(10 ** (-19 / 20) / voiced_rms(x), 0.9 / max(abs(x))) * 32767).astype('<i2').tobytes()
        if 'rise' in changes:
            pcm, _ = rising_tail(pcm, rise=4.0)
        if 'pause' in changes:
            for j in reversed([i for i, ch in enumerate(ph) if ch == ',' and i > 1]):
                pcm, _ = pause(pcm, int(edges[j]), int(edges[j + 2]), 155 if 'gratitude' in changes else 125)
        y = np.frombuffer(pcm, '<i2').astype(float)
        check(1000 < np.max(abs(y)) < 32767 and voiced_rms(y) > 1000, 'waveform levels')
        return pcm

def contour(pcm):
    modified, meta = rising_tail(pcm, rise=4.0)
    if meta:
        return (modified, meta)
    x = np.frombuffer(pcm, '<i2').astype(float)
    tr = pitch_track(x)
    if not 9 <= len(tr) <= 17 or len(x) - tr[-1, 0] > 0.25 * SR or np.max(np.diff(tr[:, 0])) > 0.017 * SR:
        return (pcm, {})
    period = round(float(np.median(tr[:, 1])))
    mid = int(tr[len(tr) // 2, 0])
    width = period * 2
    left = mid - period * 3
    a = x[left:left + width]
    choices = range(left + 4 * period - round(0.45 * period), left + 4 * period + round(0.45 * period))

    def err(j):
        return float(np.mean((a - x[j:j + width]) ** 2) / max(1, np.mean(a * a)))

    r = min(choices, key=err)
    if err(r) > 0.26:
        return (pcm, {})
    fade = (1 - np.cos(np.linspace(0, np.pi, width))) / 2
    block = np.r_[x[r:r + width] * (1 - fade) + a * fade, x[left + width:r]]
    count = int(np.ceil((0.142 * SR - (tr[-1, 0] - tr[0, 0])) / len(block)))
    if count < 1 or count * len(block) > 0.095 * SR:
        return (pcm, {})
    stretched = np.r_[x[:r], np.tile(block, count), x[r:]]
    out, meta = rising_tail(np.rint(stretched).astype('<i2').tobytes(), rise=4.0)
    if not meta:
        return (pcm, {})
    return (out, dict(meta, extended_ms=round(1000 * (len(stretched) - len(x)) / SR, 1)))

def synth(reader, spoken, g, phones):
    _, ph, actions = prepare(spoken, g, phones)
    pcm = reader.render(ph, actions)
    if past_question(spoken) and 'rise' not in actions and ('pause' not in actions):
        pcm, _ = contour(pcm)
    return pcm
