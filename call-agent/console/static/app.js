/* Live Call Console — browser side.
 *
 * Talks to the four endpoints in docs/superpowers/specs/2026-08-02-live-call-console-design.md
 * and nothing else. No CDN, no framework, no build step: the console has to work with the
 * network cable pulled out, because that is the promise the rest of this project makes.
 *
 * The three things worth knowing before reading on:
 *
 *  1. WE ENCODE THE WAV OURSELVES. MediaRecorder gives you webm/opus in Chrome, and the
 *     server decodes WAV. So raw PCM is pulled off the audio graph and packed into a real
 *     16-bit PCM RIFF file here. Nothing is transcoded server-side.
 *
 *  2. THE MIC IS GATED WHILE THE AGENT SPEAKS. Otherwise Whisper transcribes the agent's
 *     own question and the extractor reads the operator's words as facts about the
 *     incident — the exact failure question_planner.transcript_for_extraction guards
 *     against on the server. Energy is still measured while gated, but only to detect
 *     barge-in.
 *
 *  3. NOTHING IS INVENTED. Every number on screen came out of a TurnResult. When a field
 *     is absent the UI says so in words; it never falls back to a zero or a dash that
 *     could be read as a measurement.
 */
'use strict';

(function () {

/* ────────────────────────────── tuning ────────────────────────────── */

const CFG = {
  targetRate:      16000,   // Whisper's native rate; we ask the AudioContext for it directly
  calibrateMs:     300,     // noise-floor sample at mic open, per the spec
  endSilenceMs:    1000,    // ~1.0s under the floor closes an utterance
  minSpeechMs:     350,     // shorter than this is a cough, a click, a door
  maxUtteranceMs:  20000,   // hard stop so one long ramble can't grow unbounded
  prerollMs:       320,     // replayed at the head of a clip so the first word survives
  onsetFrames:     2,       // consecutive loud frames before we call it speech
  floorMult:       3.0,     // speech threshold = noise floor x this
  floorMin:        0.010,   // ...clamped, so a silent room doesn't trigger on nothing
  floorMax:        0.150,
  bargeMult:       2.2,     // barge-in wants more than ordinary speech: the speakers leak
  bargeSustainMs:  240,
  bargeArmMs:      450,     // grace period after the agent starts talking
  floorAdaptRate:  0.004,   // gentle EMA so a fan spinning up doesn't deafen us
  defaultAsrMs:    2200,    // first-turn guess for how long "Transcribing" lasts
};

/* ────────────────────────────── dom ────────────────────────────── */

const $ = (id) => document.getElementById(id);

const el = {
  banners:      $('banners'),
  statusPill:   $('statusPill'),
  statusText:   $('statusText'),
  statusElapsed:$('statusElapsed'),
  btnStart:     $('btnStart'),
  btnEnd:       $('btnEnd'),
  stream:       $('stream'),
  streamEmpty:  $('streamEmpty'),
  turnMeta:     $('turnMeta'),
  meter:        $('meter'),
  micIcon:      $('micIcon'),
  micLabel:     $('micLabel'),
  micLevelText: $('micLevelText'),
  canvas:       $('levelCanvas'),
  textForm:     $('textForm'),
  textInput:    $('textInput'),
  btnSend:      $('btnSend'),
  factList:     $('factList'),
  slotMeta:     $('slotMeta'),
  stages:       $('stages'),
  stageMeta:    $('stageMeta'),
  dispatchPanel:$('dispatchPanel'),
  dispatchMeta: $('dispatchMeta'),
  dispatchBody: $('dispatchBody'),
};

/* ────────────────────────────── state ────────────────────────────── */

const S = {
  sessionId:  null,
  live:       false,     // a call is open
  busy:       false,     // a turn is in flight
  ended:      false,
  micOk:      false,
  turns:      0,
  lastAsrMs:  CFG.defaultAsrMs,
  pendingBubble: null,
  statusStart: 0,
  statusTimer: null,
  thinkTimer:  null,
};

/* ────────────────────────────── small helpers ────────────────────────────── */

const clamp = (v, lo, hi) => v < lo ? lo : (v > hi ? hi : v);
const isNum = (v) => typeof v === 'number' && isFinite(v);

function txt(v) {
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.filter(x => x !== null && x !== undefined && String(x).trim() !== '')
                                .map(x => String(x).trim()).join(', ');
  return String(v).trim();
}

function isBlank(v) {
  const t = txt(v);
  return t === '' || /^(unknown|none|null|n\/a|not specified|not stated)$/i.test(t);
}

function titleCase(s) {
  return String(s).replace(/[_-]+/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

// Naive `+ 's'` rendered the dispatch card as "2 Polices" — beside a real ambulance ID and
// a real ETA, which is where a demo loses its audience. Police is already plural; the rest
// take a normal 's'. Only the service names dispatch_policy actually emits are handled,
// and anything unrecognised falls back to the old behaviour rather than guessing.
const UNIT_LABELS = {
  police: ['Police unit', 'Police units'],
  ambulance: ['Ambulance', 'Ambulances'],
  fire: ['Fire engine', 'Fire engines'],
  fire_truck: ['Fire engine', 'Fire engines'],
};

function unitLabel(kind, n) {
  const pair = UNIT_LABELS[String(kind).toLowerCase()];
  if (pair) return n === 1 ? pair[0] : pair[1];
  return titleCase(kind) + (n === 1 ? '' : 's');
}

function icon(id, cls) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', cls || 'ic');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#' + id);
  svg.appendChild(use);
  return svg;
}

function elem(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

/* ────────────────────────────── banners ────────────────────────────── */

const shownBanners = new Set();

function banner(key, kind, title, bodyNode) {
  if (shownBanners.has(key)) return;
  shownBanners.add(key);

  const b = elem('div', 'banner banner-' + kind);
  b.dataset.key = key;
  b.appendChild(icon('i-alert'));

  const body = elem('div', 'banner-body');
  body.appendChild(elem('strong', null, title));
  if (bodyNode) body.appendChild(bodyNode);
  b.appendChild(body);

  const x = elem('button', 'banner-x', '×');
  x.type = 'button';
  x.setAttribute('aria-label', 'Dismiss');
  x.addEventListener('click', () => b.remove());
  b.appendChild(x);

  el.banners.appendChild(b);
}

/* ────────────────────────────── status pill ────────────────────────────── */

const STATUS_LABEL = {
  idle:         'Idle',
  connecting:   'Connecting',
  listening:    'Listening',
  transcribing: 'Transcribing',
  thinking:     'Thinking',
  speaking:     'Speaking',
  typed:        'Waiting for typed input',
  done:         'Call complete',
  error:        'Problem',
  ended:        'Call ended',
};

function setStatus(state, note) {
  el.statusPill.dataset.state = state;
  el.statusText.textContent = note || STATUS_LABEL[state] || state;

  const ticking = ['listening', 'transcribing', 'thinking', 'speaking'].indexOf(state) >= 0;
  clearInterval(S.statusTimer);
  S.statusTimer = null;

  if (ticking) {
    // A turn takes seconds. A ticking clock is the difference between "working" and "frozen".
    if (state !== 'listening') {
      S.statusTimer = setInterval(() => {
        const s = (performance.now() - S.statusStart) / 1000;
        el.statusElapsed.textContent = s.toFixed(1) + 's';
      }, 100);
    } else {
      el.statusElapsed.textContent = '';
    }
  } else {
    el.statusElapsed.textContent = '';
  }
}

function markTurnStart() { S.statusStart = performance.now(); }

/* ────────────────────────────── conversation stream ────────────────────────────── */

function clearEmptyState() {
  if (el.streamEmpty && el.streamEmpty.parentNode) el.streamEmpty.remove();
}

function scrollStream() {
  el.stream.scrollTop = el.stream.scrollHeight;
}

function addTurn(who, text, pending) {
  clearEmptyState();
  const wrap = elem('div', 'turn turn-' + who);

  const head = elem('div', 'turn-who');
  head.appendChild(icon(who === 'agent' ? 'i-speak' : 'i-mic'));
  head.appendChild(elem('span', null, who === 'agent' ? 'Agent' : 'Caller'));
  wrap.appendChild(head);

  const bub = elem('div', 'bubble' + (pending ? ' bubble-pending' : ''));
  if (pending) {
    bub.appendChild(elem('span', null, 'listening back … '));
    const d = elem('span', 'dots');
    d.appendChild(elem('i')); d.appendChild(elem('i')); d.appendChild(elem('i'));
    bub.appendChild(d);
  } else {
    bub.textContent = text;
  }
  wrap.appendChild(bub);

  el.stream.appendChild(wrap);
  scrollStream();
  return { wrap: wrap, bubble: bub };
}

function addNote(kind, text) {
  clearEmptyState();
  const n = elem('div', 'note note-' + kind);
  n.appendChild(icon('i-alert'));
  n.appendChild(elem('span', null, text));
  el.stream.appendChild(n);
  scrollStream();
}

/* ────────────────────────────── "information gathered" ────────────────────────────── */

const FIELDS = [
  { key: 'type',     label: 'Type',     askable: false },
  { key: 'severity', label: 'Severity', askable: false },
  { key: 'victims',  label: 'Victims',  askable: true  },
  { key: 'location', label: 'Location', askable: true  },
  { key: 'hazards',  label: 'Hazards',  askable: true  },
];

const factRows = {};

function buildFacts() {
  el.factList.textContent = '';
  FIELDS.forEach(f => {
    const li = elem('li', 'fact' + (f.askable ? ' fact-askable' : ''));
    li.dataset.field = f.key;
    li.dataset.state = 'unknown';
    li.appendChild(elem('span', 'fact-k', f.label));
    const v = elem('span', 'fact-v', 'not known yet');
    li.appendChild(v);
    const b = elem('span', 'fact-badge', f.askable ? 'missing' : 'unknown');
    li.appendChild(b);
    el.factList.appendChild(li);
    factRows[f.key] = { li: li, value: v, badge: b };
  });
}

function setFact(key, state, value, badgeText, withCheck) {
  const row = factRows[key];
  if (!row) return;
  row.li.dataset.state = state;
  row.value.textContent = value;
  row.badge.textContent = '';
  if (withCheck) row.badge.appendChild(icon('i-check'));
  row.badge.appendChild(elem('span', null, badgeText));
}

function renderFacts(result) {
  const inc   = (result && result.incident) || {};
  const slots = (result && result.slots) || {};
  const asking = result && result.asked_slot;

  // Type and severity are derived, not asked. Known simply means the extractor produced one.
  ['type', 'severity'].forEach(k => {
    if (isBlank(inc[k])) setFact(k, 'unknown', 'not known yet', 'unknown', false);
    else                 setFact(k, 'known', titleCase(txt(inc[k])), 'known', true);
  });

  // The three askable slots. `slots` is authoritative about known/asked — the incident
  // dict may carry a value the planner has decided not to trust (an unroutable location,
  // a victim count the caller never actually said), and the planner wins.
  let knownCount = 0;
  ['victims', 'location', 'hazards'].forEach(k => {
    const s = slots[k] || {};
    const known = s.known === true;
    const asked = s.asked === true;

    // Prefer the slot's own value, fall back to the incident field.
    let shown = txt(s.value);
    if (shown === '') shown = txt(inc[k]);

    if (known) {
      knownCount++;
      let display = shown;
      if (k === 'hazards' && display === '') display = 'none reported';
      if (display === '') display = 'confirmed';
      setFact(k, 'known', display, 'known', true);
    } else if (asked) {
      const heard = shown === '' ? 'asked — no usable answer yet'
                                 : 'asked — heard “' + shown + '”, not usable yet';
      setFact(k, 'asked', heard, 'still missing', false);
    } else {
      const heard = shown === '' ? 'not known yet'
                                 : '“' + shown + '” — not confirmed';
      setFact(k, 'unknown', heard, 'missing', false);
    }

    factRows[k].li.classList.toggle('fact-asking', asking === k);
  });

  el.slotMeta.textContent = knownCount + ' of 3 asked facts known';
}

/* ────────────────────────────── pipeline stages ────────────────────────────── */

let stageTicker = null;

function stagesRunning(label) {
  clearInterval(stageTicker);
  el.stages.textContent = '';
  const row = elem('div', 'stage-running');
  row.appendChild(elem('span', 'spinner'));
  const t = elem('span', null, label + ' — 0.0s');
  row.appendChild(t);
  el.stages.appendChild(row);
  el.stageMeta.textContent = 'running';

  const t0 = performance.now();
  stageTicker = setInterval(() => {
    t.textContent = label + ' — ' + ((performance.now() - t0) / 1000).toFixed(1) + 's';
  }, 100);
}

function renderStages(stages, turnNo) {
  clearInterval(stageTicker);
  stageTicker = null;
  el.stages.textContent = '';

  const list = Array.isArray(stages) ? stages : [];
  if (!list.length) {
    el.stages.appendChild(elem('p', 'empty', 'The server reported no stage timings for this turn.'));
    el.stageMeta.textContent = 'turn ' + turnNo;
    return;
  }

  const times = list.map(s => isNum(s.ms) ? s.ms : 0);
  const max = Math.max.apply(null, times.concat([1]));
  let total = 0;

  list.forEach((s, i) => {
    const ms = isNum(s.ms) ? s.ms : null;
    if (ms !== null) total += ms;

    const row = elem('div', 'stage');
    row.appendChild(elem('span', 'stage-name', txt(s.name) || 'stage ' + (i + 1)));
    row.appendChild(elem('span', 'stage-ms', ms === null ? 'no timing' : Math.round(ms) + ' ms'));
    const bar = elem('div', 'stage-bar');
    const fill = elem('i');
    fill.style.width = (ms === null ? 0 : clamp((ms / max) * 100, 1.5, 100)) + '%';
    bar.appendChild(fill);
    row.appendChild(bar);
    el.stages.appendChild(row);
  });

  const tot = elem('div', 'stage-total');
  tot.appendChild(elem('span', null, 'total'));
  tot.appendChild(elem('span', null, Math.round(total) + ' ms'));
  el.stages.appendChild(tot);

  el.stageMeta.textContent = 'turn ' + turnNo + ' · ' + list.length + ' stages';
}

/* ────────────────────────────── dispatch card ────────────────────────────── */

function cell(label, value, opts) {
  const d = elem('div', 'dsp-cell');
  d.appendChild(elem('dt', null, label));
  const dd = elem('dd', (opts && opts.cls) || null, value);
  d.appendChild(dd);
  return d;
}

/** A value we do not have is stated in words. Never a 0, never a fabricated dash-as-number. */
function cellOrMissing(label, value, format) {
  if (value === null || value === undefined || (typeof value === 'string' && value.trim() === '')) {
    return cell(label, 'not reported', { cls: 'missing' });
  }
  if (format) {
    const f = format(value);
    if (f === null) return cell(label, 'not reported', { cls: 'missing' });
    return cell(label, f.text, { cls: f.cls });
  }
  return cell(label, String(value));
}

function renderDispatch(d) {
  el.dispatchPanel.hidden = false;
  el.dispatchBody.textContent = '';

  if (!d || typeof d !== 'object') {
    el.dispatchPanel.dataset.available = 'false';
    el.dispatchMeta.textContent = 'no data';
    const r = elem('div', 'dsp-reason');
    r.appendChild(elem('b', null, 'No dispatch record'));
    r.appendChild(elem('span', null,
      'The turn closed without a dispatch object. Nothing is shown because nothing was computed.'));
    el.dispatchBody.appendChild(r);
    return;
  }

  const available = d.available === true;
  el.dispatchPanel.dataset.available = available ? 'true' : 'false';
  el.dispatchMeta.textContent = available ? 'assigned' : 'unavailable';

  const hero = elem('div', 'dsp-hero' + (available ? '' : ' dsp-hero-bad'));
  hero.appendChild(icon(available ? 'i-amb' : 'i-alert'));
  const ht = elem('div');
  ht.appendChild(elem('div', 'dsp-hero-t', available ? 'Units dispatched' : 'No dispatch available'));
  ht.appendChild(elem('div', 'dsp-hero-s', available
    ? 'Assigned by the fleet dispatcher from the optimizer’s build artifacts.'
    : 'The dispatcher declined to assign. No ETA, unit or hospital is shown.'));
  hero.appendChild(ht);
  el.dispatchBody.appendChild(hero);

  // Unit counts come from dispatch_policy and can be present even when the fleet
  // dispatcher cannot assign a vehicle, so render them whenever they exist.
  const units = d.units;
  if (units && typeof units === 'object' && Object.keys(units).length) {
    const wrap = elem('div', 'dsp-units');
    Object.keys(units).forEach(k => {
      const n = units[k];
      if (!isNum(n) || n <= 0) return;
      const chip = elem('span', 'unit-chip');
      chip.appendChild(elem('b', null, String(n)));
      chip.appendChild(elem('span', null, unitLabel(k, n)));
      wrap.appendChild(chip);
    });
    if (wrap.children.length) el.dispatchBody.appendChild(wrap);
  }

  if (!available) {
    const reason = txt(d.reason);
    const r = elem('div', 'dsp-reason');
    r.appendChild(elem('b', null, 'Why'));
    r.appendChild(elem('span', null, reason !== ''
      ? reason
      : 'The server reported the dispatcher as unavailable but gave no reason.'));
    el.dispatchBody.appendChild(r);
  } else {
    const a = d.assignment;
    if (!a || typeof a !== 'object') {
      const r = elem('div', 'dsp-reason');
      r.appendChild(elem('b', null, 'Incomplete'));
      r.appendChild(elem('span', null,
        'Dispatch reported as available but carried no assignment. No figures are shown.'));
      el.dispatchBody.appendChild(r);
    } else {
      const grid = elem('div', 'dsp-grid');
      grid.appendChild(cellOrMissing('Ambulance', a.unit_id));
      grid.appendChild(cellOrMissing('From base', a.base));
      // A base standing inside the caller's own zone computes an ETA of 0.0, and a card
      // that says "0.0 min" beside a real unit ID reads as an empty field rather than as
      // good news — the operator's eye stops on it. The value is not being changed, only
      // the way a sub-minute one is written; `session.py` phrases the spoken line the same
      // way, and the two must not disagree in front of the same operator.
      grid.appendChild(cellOrMissing('ETA to scene', a.eta_min, v =>
        isNum(v) ? { text: v < 1 ? 'under 1 min' : v.toFixed(1) + ' min', cls: 'num' } : null));

      // Road times sit BESIDE the modelled ones and are labelled differently, never in
      // place of them. They are two different claims: the modelled figure is a fitted
      // straight line, the road figure is an actual route. Showing one number and letting
      // the operator guess which they are looking at is how "about 10 minutes" gets quoted
      // in a review as though a map produced it.
      if (isNum(a.road_eta_min)) {
        grid.appendChild(cellOrMissing('By road, to scene', a.road_eta_min, v => ({
          text: v.toFixed(1) + ' min' + (isNum(a.road_km) ? ' · ' + a.road_km.toFixed(1) + ' km' : ''),
          cls: 'num',
        })));
      }
      if (isNum(a.road_hospital_min)) {
        grid.appendChild(cellOrMissing('By road, to hospital', a.road_hospital_min, v => ({
          text: v.toFixed(1) + ' min' + (isNum(a.road_hospital_km) ? ' · ' + a.road_hospital_km.toFixed(1) + ' km' : ''),
          cls: 'num',
        })));
      }
      grid.appendChild(cellOrMissing('Hospital', a.hospital));
      el.dispatchBody.appendChild(grid);

      const chain = elem('div', 'dsp-chain');
      const totalTxt = isNum(a.total_min) ? a.total_min.toFixed(1) + ' min' : null;
      if (a.chain_closes === true) {
        chain.className += ' dsp-chain-yes';
        chain.appendChild(elem('b', null, '30-minute chain closes'));
        chain.appendChild(elem('span', null, totalTxt
          ? 'Scene to hospital door in ' + totalTxt + ', inside the budget.'
          : 'Reported as closing; the server gave no total time.'));
      } else if (a.chain_closes === false) {
        chain.className += ' dsp-chain-no';
        chain.appendChild(elem('b', null, '30-minute chain does NOT close'));
        chain.appendChild(elem('span', null, totalTxt
          ? 'Scene to hospital door takes ' + totalTxt + ', over the budget.'
          : 'Reported as not closing; the server gave no total time.'));
      } else {
        chain.className += ' dsp-chain-unk';
        chain.appendChild(elem('b', null, '30-minute chain not reported'));
        chain.appendChild(elem('span', null, 'The server did not say whether the chain closes.'));
      }
      el.dispatchBody.appendChild(chain);

      // EVERY UNIT, EACH MEASURED FROM ITS OWN BASE.
      //
      // The card above is the LEAD. A multi-casualty dispatch draws from several stations —
      // Connaught Place pulls from Kamla Market, South Avenue and Tuglak Road — and until
      // this list existed the operator saw one unit and one drive time, with no way to tell
      // that the other two were coming from somewhere else entirely. `road_eta_min` here is
      // resolved per assignment, so each line is that vehicle's own route.
      //
      // Only shown when there is more than one: repeating the lead card as a one-line list
      // is noise, and noise on this panel is what stops it being read.
      const units = Array.isArray(d.assignments) ? d.assignments : [];
      if (units.length > 1) {
        const box = elem('div', 'dsp-note');
        box.appendChild(elem('b', null, 'All ' + units.length + ' units, by base'));
        units.forEach(u => {
          const bits = [u.unit_id || '(unnamed unit)'];
          if (u.base) bits.push('from ' + u.base);
          if (isNum(u.eta_min)) {
            bits.push('ETA ' + (u.eta_min < 1 ? 'under 1 min' : u.eta_min.toFixed(1) + ' min'));
          }
          if (isNum(u.road_eta_min)) {
            bits.push('by road ' + u.road_eta_min.toFixed(1) + ' min'
              + (isNum(u.road_km) ? ' · ' + u.road_km.toFixed(1) + ' km' : ''));
          }
          // Stated, not colour-coded: a unit that cannot make the budget is the reason an
          // operator would escalate, and it must survive being read in a hurry.
          if (u.within_budget === false) bits.push('MISSES the 30-minute budget');
          box.appendChild(elem('span', null, bits.join(' — ')));
        });
        el.dispatchBody.appendChild(box);
      }

      // TWO TIMES ON ONE CARD IS A TRAP UNLESS THE CARD SAYS WHICH IS WHICH.
      //
      // Measured on a real dispatch: modelled 10.0 min, by road 4.6 min over 2.4 km. The
      // road figure looks more authoritative — it came from a router, it has a distance
      // beside it — and it is the WRONG one to quote as a response time. OSRM drives at
      // free-flow speed limits; `traveltime_params.json` was fitted to 5,074 real Delhi
      // dispatch durations and lands at an effective 14.6 km/h, because that is what an
      // ambulance actually averages here. The modelled number is the realistic one and
      // the road number is the honest DISTANCE.
      //
      // Without this line an operator reads the smaller number as better news, and an
      // examiner reads it as a claim about live traffic. One sentence prevents both.
      if (isNum(a.road_eta_min) || isNum(a.road_hospital_min)) {
        const note = elem('div', 'dsp-note');
        note.appendChild(elem('b', null, 'About the two times'));
        note.appendChild(elem('span', null,
          'Road times are real routes at free-flow speed — they do not know about traffic. ' +
          'The modelled ETA is fitted to 5,074 real Delhi dispatch durations (about ' +
          '14.6 km/h) and is the realistic response time. Use the road figure for the ' +
          'distance, the modelled figure for the time.'));
        el.dispatchBody.appendChild(note);
      }
    }
  }

  const pre = txt(d.prearrival);
  if (pre !== '') {
    const det = elem('details', 'dsp-pre');
    det.open = true;
    det.appendChild(elem('summary', null, 'Pre-arrival note to hospital'));
    det.appendChild(elem('pre', null, pre));
    el.dispatchBody.appendChild(det);
  }

  el.dispatchPanel.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

/* ────────────────────────────── WAV encoding ────────────────────────────── */

/** Box-filtered decimation / linear interpolation. Only runs when the AudioContext
 *  refused our requested rate — normally the browser has already given us 16 kHz. */
function resample(input, inRate, outRate) {
  if (inRate === outRate) return input;
  const ratio = inRate / outRate;
  const n = Math.max(1, Math.floor(input.length / ratio));
  const out = new Float32Array(n);
  if (ratio > 1) {
    for (let i = 0; i < n; i++) {
      const a = Math.floor(i * ratio);
      const b = Math.min(input.length, Math.floor((i + 1) * ratio));
      let sum = 0, c = 0;
      for (let j = a; j < b; j++) { sum += input[j]; c++; }
      out[i] = c ? sum / c : 0;
    }
  } else {
    for (let i = 0; i < n; i++) {
      const pos = i * ratio;
      const i0 = Math.floor(pos), i1 = Math.min(i0 + 1, input.length - 1);
      const t = pos - i0;
      out[i] = input[i0] * (1 - t) + input[i1] * t;
    }
  }
  return out;
}

/** A real 16-bit PCM mono RIFF/WAVE file. The server decodes WAV; webm/opus would be
 *  rejected, and MediaRecorder cannot produce WAV in Chrome. */
function encodeWav(samples, sampleRate) {
  const bytes = samples.length * 2;
  const buf = new ArrayBuffer(44 + bytes);
  const dv = new DataView(buf);
  const str = (off, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(off + i, s.charCodeAt(i)); };

  str(0, 'RIFF');
  dv.setUint32(4, 36 + bytes, true);
  str(8, 'WAVE');
  str(12, 'fmt ');
  dv.setUint32(16, 16, true);            // PCM chunk size
  dv.setUint16(20, 1, true);             // format = PCM
  dv.setUint16(22, 1, true);             // mono
  dv.setUint32(24, sampleRate, true);
  dv.setUint32(28, sampleRate * 2, true); // byte rate
  dv.setUint16(32, 2, true);              // block align
  dv.setUint16(34, 16, true);             // bits per sample
  str(36, 'data');
  dv.setUint32(40, bytes, true);

  let o = 44;
  for (let i = 0; i < samples.length; i++) {
    let s = samples[i];
    s = s < -1 ? -1 : (s > 1 ? 1 : s);
    dv.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    o += 2;
  }
  return new Blob([dv], { type: 'audio/wav' });
}

/* ────────────────────────────── microphone ────────────────────────────── */

const Mic = {
  stream: null, ctx: null, source: null, analyser: null, proc: null,
  td: null,
  rate: 0,
  frameMs: 0,

  phase: 'off',          // off | calibrating | listening | capturing
  gated: false,          // true while the agent speaks; energy still measured for barge-in
  floor: 0.01,
  threshold: CFG.floorMin,
  level: 0,

  calStart: 0, calSum: 0, calN: 0,
  onsetRun: 0,
  silenceMs: 0,
  captured: [],
  capturedMs: 0,
  preroll: [],
  prerollMs: 0,

  bargeVoicedMs: 0,
  bargeArmedAt: 0,

  onUtterance: null,
  onBargeIn: null,

  async start() {
    if (this.ctx) return true;

    const md = navigator.mediaDevices;
    if (!md || !md.getUserMedia) throw new Error('This browser exposes no microphone API.');

    this.stream = await md.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,   // keeps the agent's own voice out of the barge-in detector
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });

    const AC = window.AudioContext || window.webkitAudioContext;
    // Ask for 16 kHz up front: the browser resamples properly, so we don't have to.
    try { this.ctx = new AC({ sampleRate: CFG.targetRate }); }
    catch (e) { this.ctx = new AC(); }
    if (this.ctx.state === 'suspended') { try { await this.ctx.resume(); } catch (e) {} }

    this.rate = this.ctx.sampleRate;
    this.source = this.ctx.createMediaStreamSource(this.stream);

    // The spec's energy source: a Web Audio AnalyserNode over the mic stream.
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 1024;
    this.analyser.smoothingTimeConstant = 0;
    this.td = new Float32Array(this.analyser.fftSize);
    this.source.connect(this.analyser);

    // ScriptProcessor gives us the raw PCM *and* an audio-clock tick that keeps running
    // when requestAnimationFrame would be throttled. Deprecated, but it is the only
    // zero-file option: AudioWorklet needs a second script, and this page ships three files.
    const N = 4096;
    this.proc = this.ctx.createScriptProcessor(N, 1, 1);
    this.frameMs = (N / this.rate) * 1000;
    this.proc.onaudioprocess = (e) => this._frame(e.inputBuffer.getChannelData(0));
    this.source.connect(this.proc);

    // A ScriptProcessor only fires when connected to a destination. Route it through a
    // muted gain node so nothing is ever played back.
    const mute = this.ctx.createGain();
    mute.gain.value = 0;
    this.proc.connect(mute);
    mute.connect(this.ctx.destination);

    this.phase = 'calibrating';
    this.calStart = performance.now();
    this.calSum = 0; this.calN = 0;
    setMeter('calibrating', 'Sampling the room …');
    return true;
  },

  stop() {
    try { if (this.proc) { this.proc.onaudioprocess = null; this.proc.disconnect(); } } catch (e) {}
    try { if (this.source) this.source.disconnect(); } catch (e) {}
    try { if (this.stream) this.stream.getTracks().forEach(t => t.stop()); } catch (e) {}
    try { if (this.ctx) this.ctx.close(); } catch (e) {}
    this.proc = this.source = this.stream = this.ctx = this.analyser = null;
    this.phase = 'off';
    this.gated = false;
    this.level = 0;
    this.captured = []; this.capturedMs = 0;
    this.preroll = []; this.prerollMs = 0;
    setMeter('off', 'Microphone off');
  },

  gate(on) {
    this.gated = on;
    if (on) {
      this.captured = []; this.capturedMs = 0;
      this.onsetRun = 0; this.silenceMs = 0;
      this.bargeVoicedMs = 0;
      this.bargeArmedAt = performance.now() + CFG.bargeArmMs;
      if (this.phase !== 'off') this.phase = 'listening';
    } else {
      this.onsetRun = 0; this.silenceMs = 0;
      this.bargeVoicedMs = 0;
    }
  },

  _rms() {
    this.analyser.getFloatTimeDomainData(this.td);
    let sum = 0;
    for (let i = 0; i < this.td.length; i++) sum += this.td[i] * this.td[i];
    return Math.sqrt(sum / this.td.length);
  },

  _setThreshold() {
    this.threshold = clamp(this.floor * CFG.floorMult, CFG.floorMin, CFG.floorMax);
  },

  _frame(chan) {
    const rms = this._rms();
    this.level = rms;
    const fm = this.frameMs;

    /* --- noise floor, sampled for ~300ms at mic open --- */
    if (this.phase === 'calibrating') {
      this.calSum += rms; this.calN++;
      if (performance.now() - this.calStart >= CFG.calibrateMs && this.calN > 0) {
        this.floor = this.calSum / this.calN;
        this._setThreshold();
        this.phase = 'listening';
        setMeter(S.live ? 'listening' : 'off',
                 S.live ? 'Listening' : 'Microphone ready');
      }
      return;
    }
    if (this.phase === 'off') return;

    /* --- agent is speaking: measure only, to catch a barge-in --- */
    if (this.gated) {
      const bargeThreshold = Math.max(this.threshold * CFG.bargeMult, CFG.floorMin * 2);
      if (rms > bargeThreshold) {
        this.bargeVoicedMs += fm;
        if (this.bargeVoicedMs >= CFG.bargeSustainMs && performance.now() >= this.bargeArmedAt) {
          this.bargeVoicedMs = 0;
          if (this.onBargeIn) this.onBargeIn();
        }
      } else {
        this.bargeVoicedMs = Math.max(0, this.bargeVoicedMs - fm);
      }
      return;
    }

    /* --- rolling pre-roll so the first syllable is never clipped off --- */
    const copy = new Float32Array(chan);
    this.preroll.push(copy);
    this.prerollMs += fm;
    while (this.prerollMs > CFG.prerollMs && this.preroll.length > 1) {
      this.preroll.shift();
      this.prerollMs -= fm;
    }

    if (this.phase === 'listening') {
      if (rms > this.threshold) {
        this.onsetRun++;
        if (this.onsetRun >= CFG.onsetFrames) {
          this.phase = 'capturing';
          this.captured = this.preroll.slice();
          this.capturedMs = this.prerollMs;
          this.silenceMs = 0;
          setMeter('capturing', 'Capturing speech');
        }
      } else {
        this.onsetRun = 0;
        // Adapt gently while nobody is talking, so a room that gets noisier does not
        // permanently deafen the detector — and one that goes quiet does not become
        // hair-triggered.
        this.floor += (rms - this.floor) * CFG.floorAdaptRate;
        this._setThreshold();
      }
      return;
    }

    if (this.phase === 'capturing') {
      this.captured.push(copy);
      this.capturedMs += fm;

      if (rms < this.threshold) this.silenceMs += fm;
      else this.silenceMs = 0;

      const tooLong = this.capturedMs >= CFG.maxUtteranceMs;
      if (this.silenceMs >= CFG.endSilenceMs || tooLong) {
        const frames = this.captured;
        const speechMs = this.capturedMs - this.silenceMs;
        this.captured = []; this.capturedMs = 0;
        this.silenceMs = 0; this.onsetRun = 0;
        this.phase = 'listening';
        setMeter('listening', 'Listening');

        if (speechMs < CFG.minSpeechMs) return;   // a cough is not an utterance
        this._emit(frames);
      }
    }
  },

  _emit(frames) {
    let total = 0;
    for (let i = 0; i < frames.length; i++) total += frames[i].length;
    const flat = new Float32Array(total);
    let o = 0;
    for (let i = 0; i < frames.length; i++) { flat.set(frames[i], o); o += frames[i].length; }

    const out = resample(flat, this.rate, CFG.targetRate);
    const blob = encodeWav(out, CFG.targetRate);
    if (this.onUtterance) this.onUtterance(blob, out.length / CFG.targetRate);
  },
};

/* ────────────────────────────── level meter ────────────────────────────── */

const METER_LABEL_ICON = { off: 'i-mic-off', gated: 'i-speak' };
const history = new Array(160).fill(0);
let meterState = 'off';

function setMeter(state, label) {
  meterState = state;
  el.meter.dataset.state = state;
  el.micLabel.textContent = label;
  const use = el.micIcon.querySelector('use');
  if (use) use.setAttribute('href', '#' + (METER_LABEL_ICON[state] || 'i-mic'));
}

function drawMeter() {
  const c = el.canvas;
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if (!w || !h) { requestAnimationFrame(drawMeter); return; }
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);

  const on = Mic.phase !== 'off';
  const lvl = on ? Mic.level : 0;
  history.push(lvl);
  history.shift();

  // Log-ish scale: speech sits in a narrow linear band and looks dead otherwise.
  const norm = v => clamp(Math.sqrt(clamp(v, 0, 0.5) / 0.5), 0, 1);

  const colour =
    !on                          ? '#25303f' :
    meterState === 'gated'       ? '#8a6420' :
    meterState === 'capturing'   ? '#3ddc97' :
    meterState === 'calibrating' ? '#4c9aff' : '#2f6b52';

  const bw = w / history.length;
  g.fillStyle = colour;
  for (let i = 0; i < history.length; i++) {
    const bh = Math.max(1.5, norm(history[i]) * (h - 6));
    g.fillRect(i * bw, (h - bh) / 2, Math.max(1, bw - 1), bh);
  }

  if (on && Mic.threshold > 0) {
    const y = (h - norm(Mic.threshold) * (h - 6)) / 2;
    g.strokeStyle = 'rgba(255,176,32,.55)';
    g.setLineDash([3, 3]);
    g.lineWidth = 1;
    g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke();
    g.beginPath(); g.moveTo(0, h - y); g.lineTo(w, h - y); g.stroke();
    g.setLineDash([]);
  }

  el.micLevelText.textContent = on
    ? (Math.round(norm(lvl) * 100) + '%  ·  floor ' + Mic.floor.toFixed(4))
    : '—';

  requestAnimationFrame(drawMeter);
}

/* ────────────────────────────── speech output ────────────────────────────── */

const Speaker = {
  supported: 'speechSynthesis' in window,
  voice: null,
  cancelled: false,
  active: false,

  voiceHi: null,

  pickVoice() {
    if (!this.supported) return;
    const vs = window.speechSynthesis.getVoices() || [];
    if (!vs.length) return;
    const score = v => {
      let s = 0;
      const lang = (v.lang || '').toLowerCase();
      if (lang.indexOf('en-in') === 0) s += 6;       // an Indian English voice fits a Delhi PSAP
      else if (lang.indexOf('en-gb') === 0) s += 4;
      else if (lang.indexOf('en') === 0) s += 3;
      if (v.localService) s += 2;                    // local voices need no network
      return s;
    };
    this.voice = vs.slice().sort((a, b) => score(b) - score(a))[0] || null;

    // A separate Hindi voice, because the agent now answers a Hindi caller in Hindi and
    // ONE voice cannot do both. Handing Devanagari to an en-US voice does not "sound
    // accented" — the engine has no glyphs for it and emits silence or noise, which on a
    // voice console reads as the app being broken.
    this.voiceHi = vs.filter(v => /^hi\b|^hi-/i.test(v.lang || ''))
                     .sort((a, b) => (b.localService ? 1 : 0) - (a.localService ? 1 : 0))[0] || null;
  },

  /** The voice for this particular line, chosen by the script the line is written in. */
  voiceFor(text) {
    const isHindi = /[ऀ-ॿ]/.test(text);
    if (!isHindi) return { voice: this.voice, lang: this.voice ? this.voice.lang : 'en-IN' };
    if (this.voiceHi) return { voice: this.voiceHi, lang: this.voiceHi.lang };
    // No Hindi voice on this machine. Still TAG the utterance hi-IN — some engines fetch
    // a remote voice for a language they lack — and say so once, since the fix is two
    // minutes of the operator's time and the questions remain readable meanwhile.
    banner('nohindivoice', 'info', 'No Hindi voice installed',
      elem('span', null, 'The agent’s Hindi questions appear in the transcript but cannot ' +
                         'be read aloud. Add one in Windows Settings → Time & Language → ' +
                         'Speech → Manage voices → Add voices → Hindi, then reload.'));
    return { voice: null, lang: 'hi-IN' };
  },

  cancel() {
    this.cancelled = true;
    if (this.supported) { try { window.speechSynthesis.cancel(); } catch (e) {} }
  },

  /** Chrome truncates long utterances, so speak sentence by sentence. Resolves when the
   *  last chunk finishes, is cancelled, or a watchdog fires — the turn loop must never
   *  hang on a voice engine that silently drops an utterance. */
  async speak(text) {
    const t = txt(text);
    if (!t) return;
    if (!this.supported) {
      banner('nospeech', 'info', 'This browser cannot speak',
        elem('span', null, 'speechSynthesis is unavailable, so the agent’s questions are ' +
                           'shown in the transcript but not read out loud.'));
      return;
    }

    this.cancelled = false;
    this.active = true;
    try { window.speechSynthesis.cancel(); } catch (e) {}

    // `।` (danda) as well as `.!?` — it is how a Hindi sentence ends, and without it the
    // agent's Hindi lines arrive as one long chunk, which is exactly the case Chrome
    // truncates and this splitting exists to avoid.
    const chunks = t.match(/[^.!?।\n]+[.!?।]*/g) || [t];
    const parts = [];
    let buf = '';
    chunks.forEach(c => {
      if ((buf + c).length > 180 && buf) { parts.push(buf.trim()); buf = c; }
      else buf += c;
    });
    if (buf.trim()) parts.push(buf.trim());

    for (let i = 0; i < parts.length; i++) {
      if (this.cancelled) break;
      await this._one(parts[i]);
    }
    this.active = false;
  },

  _one(part) {
    return new Promise(resolve => {
      let settled = false;
      const done = () => { if (!settled) { settled = true; clearTimeout(wd); resolve(); } };

      const u = new SpeechSynthesisUtterance(part);
      const pick = this.voiceFor(part);
      if (pick.voice) u.voice = pick.voice;
      if (pick.lang) u.lang = pick.lang;
      u.rate = 1.02;
      u.pitch = 1.0;
      u.onend = done;
      u.onerror = done;

      // ~13 chars/second plus slack. If the engine never reports back, we move on anyway.
      const wd = setTimeout(done, clamp(part.length * 90 + 2500, 2500, 22000));

      try { window.speechSynthesis.speak(u); }
      catch (e) { done(); }
    });
  },
};

if (Speaker.supported) {
  Speaker.pickVoice();
  window.speechSynthesis.addEventListener('voiceschanged', () => Speaker.pickVoice());
}

/* ────────────────────────────── HTTP ────────────────────────────── */

async function jsonOrThrow(res, what) {
  if (!res.ok) {
    let extra = '';
    try { extra = (await res.text()).slice(0, 300); } catch (e) {}
    throw new Error(what + ' failed: HTTP ' + res.status + (extra ? ' — ' + extra : ''));
  }
  return res.json();
}

const API = {
  health()  { return fetch('/api/health', { cache: 'no-store' }).then(r => jsonOrThrow(r, 'Health check')); },
  session() { return fetch('/api/session', { method: 'POST' }).then(r => jsonOrThrow(r, 'Starting the call')); },
  text(sessionId, text) {
    return fetch('/api/text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, text: text }),
    }).then(r => jsonOrThrow(r, 'Sending typed input'));
  },
  utterance(sessionId, blob) {
    const fd = new FormData();
    fd.append('session_id', sessionId);
    fd.append('audio', blob, 'utterance.wav');
    return fetch('/api/utterance', { method: 'POST', body: fd })
      .then(r => jsonOrThrow(r, 'Sending the recording'));
  },
};

/* ────────────────────────────── health ────────────────────────────── */

const DEP_LABEL = {
  whisper:   'Whisper (speech to text)',
  ollama:    'Ollama (the local model behind field extraction)',
  optimizer: 'Optimizer build artifacts (ambulance assignment)',
  policy:    'Dispatch policy (how many units to send)',
};

async function checkHealth() {
  let h;
  try {
    h = await API.health();
  } catch (e) {
    banner('healthfail', 'bad', 'Could not reach the console server',
      elem('span', null, String(e.message || e) +
        '  The page is loaded but /api/health did not answer, so nothing can be started yet.'));
    return null;
  }

  const detail = (h && h.detail) || {};
  const missing = Object.keys(DEP_LABEL).filter(k => h[k] === false);

  if (missing.length) {
    const body = document.createElement('div');
    body.appendChild(elem('span', null,
      'The console will still run, but these parts of the chain are not ready:'));
    const ul = document.createElement('ul');
    missing.forEach(k => {
      const li = document.createElement('li');
      li.appendChild(elem('strong', null, DEP_LABEL[k]));
      const why = txt(detail[k]);
      li.appendChild(elem('span', null, why ? ' — ' + why : ' — no reason given.'));
      ul.appendChild(li);
    });
    body.appendChild(ul);
    if (h.whisper === false) {
      body.appendChild(elem('span', null,
        'Without Whisper the microphone cannot be transcribed — use the typed input below.'));
    }
    banner('health', missing.indexOf('whisper') >= 0 || missing.indexOf('ollama') >= 0 ? 'bad' : 'warn',
      'Missing dependencies: ' + missing.join(', '), body);
  }

  return h;
}

/* ────────────────────────────── the turn loop ────────────────────────────── */

function beginTurnStatus(fromAudio) {
  markTurnStart();
  clearTimeout(S.thinkTimer);
  if (fromAudio) {
    setStatus('transcribing');
    stagesRunning('transcribing the clip');
    // We cannot see inside the server, so the hand-off from "Transcribing" to "Thinking"
    // is driven by the last measured `asr` stage rather than a guess that never updates.
    S.thinkTimer = setTimeout(() => {
      if (S.busy) { setStatus('thinking'); stagesRunning('extracting and planning'); }
    }, clamp(S.lastAsrMs, 600, 12000));
  } else {
    setStatus('thinking');
    stagesRunning('extracting and planning');
  }
}

async function runTurn(kind, payload) {
  if (!S.sessionId || S.busy || S.ended) return;
  S.busy = true;
  Mic.gate(true);
  setMeter('gated', 'Microphone held while the turn runs');

  const fromAudio = kind === 'audio';
  if (fromAudio) S.pendingBubble = addTurn('caller', '', true);
  else           addTurn('caller', payload);

  beginTurnStatus(fromAudio);

  let result = null;
  try {
    result = fromAudio ? await API.utterance(S.sessionId, payload)
                       : await API.text(S.sessionId, payload);
  } catch (e) {
    clearTimeout(S.thinkTimer);
    clearInterval(stageTicker);
    if (S.pendingBubble) { S.pendingBubble.wrap.remove(); S.pendingBubble = null; }
    el.stages.textContent = '';
    el.stages.appendChild(elem('p', 'empty', 'The turn did not come back.'));
    el.stageMeta.textContent = 'failed';
    addNote('handoff', 'The turn could not be sent: ' + (e.message || e) +
                       '  The call is still open — try again or type instead.');
    setStatus('error', 'Turn failed');
    S.busy = false;
    if (S.micOk && S.live) { Mic.gate(false); setMeter('listening', 'Listening'); setStatus('listening'); }
    return;
  }
  clearTimeout(S.thinkTimer);

  S.turns++;
  await applyResult(result);
  S.busy = false;
}

async function applyResult(r) {
  // Caller's words. The pending bubble is replaced by whatever Whisper actually heard.
  const heard = txt(r && r.transcript);
  if (S.pendingBubble) {
    if (heard) {
      S.pendingBubble.bubble.className = 'bubble';
      S.pendingBubble.bubble.textContent = heard;
    } else {
      S.pendingBubble.bubble.className = 'bubble bubble-pending';
      S.pendingBubble.bubble.textContent = 'nothing could be transcribed from that clip';
    }
    S.pendingBubble = null;
  }

  if (r && r.session_id) S.sessionId = r.session_id;

  renderFacts(r);
  renderStages(r && r.stages, S.turns);

  const asr = Array.isArray(r && r.stages) ? r.stages.filter(s => /asr|transcri/i.test(txt(s.name)))[0] : null;
  if (asr && isNum(asr.ms)) S.lastAsrMs = asr.ms + 300;

  // Non-fatal: the call carries on.
  const err = txt(r && r.error);
  if (err) addNote('error', err);

  if (r && r.handoff && r.handoff.triggered === true) {
    const why = txt(r.handoff.reason);
    addNote('handoff', 'Hand-off to a human call-taker was triggered' + (why ? ': ' + why : '.'));
  }

  el.turnMeta.textContent = S.turns + (S.turns === 1 ? ' turn' : ' turns');

  const says = txt(r && r.agent_says);
  if (says) addTurn('agent', says);

  const done = r && r.done === true;
  if (done) renderDispatch(r.dispatch);

  if (says) {
    setStatus('speaking');
    setMeter('gated', 'Microphone held while the agent speaks');
    Mic.gate(true);
    await Speaker.speak(says);
  }

  if (done) {
    finishCall();
  } else if (S.live) {
    resumeListening();
  }
}

function resumeListening() {
  if (!S.live || S.ended) return;
  if (S.micOk && Mic.phase !== 'off') {
    Mic.gate(false);
    setMeter('listening', 'Listening');
    setStatus('listening');
  } else {
    setStatus('typed');
    setMeter('off', 'No microphone — type the caller’s words below');
  }
}

/* Barge-in: the caller talks over the agent, so the agent stops talking. */
function onBargeIn() {
  if (!S.live || S.ended) return;
  if (!Speaker.active && !S.busy) return;
  if (S.busy && !Speaker.active) return;   // mid-request: nothing to interrupt
  Speaker.cancel();
  addNote('system', 'Caller spoke over the agent — stopped talking and reopened the microphone.');
  Mic.gate(false);
  setMeter('listening', 'Listening');
  setStatus('listening');
}

/* ────────────────────────────── call lifecycle ────────────────────────────── */

async function startCall() {
  if (S.live) return;

  el.btnStart.disabled = true;
  setStatus('connecting');
  S.ended = false;
  S.turns = 0;
  el.dispatchPanel.hidden = true;
  el.stream.textContent = '';
  el.turnMeta.textContent = 'starting';
  buildFacts();
  el.stages.textContent = '';
  el.stages.appendChild(elem('p', 'empty', 'Stage timings appear as each turn comes back.'));
  el.stageMeta.textContent = 'idle';

  let s;
  try {
    s = await API.session();
  } catch (e) {
    setStatus('error', 'Could not start');
    addNote('handoff', 'The call could not be started: ' + (e.message || e));
    el.btnStart.disabled = false;
    return;
  }

  S.sessionId = txt(s && s.session_id) || null;
  S.live = true;
  el.btnEnd.disabled = false;
  el.textInput.disabled = false;
  el.btnSend.disabled = false;

  // Open the mic BEFORE speaking, so the noise floor is sampled from the room and not
  // from the agent's own greeting.
  try {
    await Mic.start();
    S.micOk = true;
    Mic.onUtterance = (blob) => { if (!S.busy) runTurn('audio', blob); };
    Mic.onBargeIn = onBargeIn;
  } catch (e) {
    S.micOk = false;
    const body = document.createElement('div');
    body.appendChild(elem('span', null, String(e.message || e)));
    body.appendChild(elem('span', null,
      '  The call is still open — type the caller’s words in the box under the transcript ' +
      'and the same pipeline runs, minus transcription.'));
    banner('mic', 'warn', 'No microphone', body);
    setMeter('off', 'No microphone — use the typed input');
  }

  const greeting = txt(s && s.agent_says);
  if (greeting) {
    addTurn('agent', greeting);
    el.turnMeta.textContent = 'call open';
    setStatus('speaking');
    Mic.gate(true);
    setMeter(S.micOk ? 'gated' : 'off', S.micOk ? 'Microphone held while the agent speaks'
                                                : 'No microphone — use the typed input');
    await Speaker.speak(greeting);
  }

  resumeListening();
  if (S.micOk) el.textInput.focus({ preventScroll: true });
}

function finishCall() {
  S.ended = true;
  S.live = false;
  Speaker.cancel();
  Mic.stop();
  el.btnStart.disabled = false;
  el.btnEnd.disabled = true;
  el.textInput.disabled = true;
  el.btnSend.disabled = true;
  setStatus('done');
  el.turnMeta.textContent = S.turns + (S.turns === 1 ? ' turn · closed' : ' turns · closed');
  addNote('system', 'Every required fact was collected and the units were dispatched. Call closed.');
}

function endCall(byUser) {
  if (!S.live && !S.ended) return;
  S.ended = true;
  S.live = false;
  S.busy = false;
  Speaker.cancel();
  Mic.stop();
  clearTimeout(S.thinkTimer);
  clearInterval(stageTicker);
  el.btnStart.disabled = false;
  el.btnEnd.disabled = true;
  el.textInput.disabled = true;
  el.btnSend.disabled = true;
  setStatus('ended');
  if (byUser) addNote('system', 'Call ended by the operator.');
}

/* ────────────────────────────── wiring ────────────────────────────── */

el.btnStart.addEventListener('click', () => { startCall(); });
el.btnEnd.addEventListener('click', () => { endCall(true); });

el.textForm.addEventListener('submit', (ev) => {
  ev.preventDefault();
  const v = el.textInput.value.trim();
  if (!v || !S.live || S.busy) return;
  el.textInput.value = '';
  Speaker.cancel();          // typing over the agent is a barge-in too
  runTurn('text', v);
});

window.addEventListener('beforeunload', () => { Speaker.cancel(); Mic.stop(); });

/* ────────────────────────────── boot ────────────────────────────── */

buildFacts();
setStatus('idle');
requestAnimationFrame(drawMeter);
checkHealth();

/* Deliberately and narrowly exposed. The WAV encoder is the one piece of this file with a
 * byte-exact contract with the server, and it must be checkable without a microphone —
 * from the devtools console, or from console_test.py driving a browser. Read-only helpers;
 * nothing here touches call state. */
window.LiveCallConsole = { encodeWav: encodeWav, resample: resample, config: CFG };

if (!window.isSecureContext && location.hostname !== 'localhost' && location.hostname !== '127.0.0.1') {
  banner('insecure', 'warn', 'Microphone needs localhost or HTTPS',
    elem('span', null, 'Browsers only grant getUserMedia on a secure origin. Open the console at ' +
                       'http://localhost:8600 rather than by machine name or IP.'));
}

})();
