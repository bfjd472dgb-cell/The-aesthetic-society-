/* Katie AI Studio — upload raw footage, describe the Reel, review the AI's draft, approve, export.
 * Talks to the processing server in /server (FastAPI). All editing happens there. */
'use strict';
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const mb = (n) => `${(n / 1048576).toFixed(n > 1e8 ? 0 : 1)} MB`;
  const secs = (n) => `${Math.round(n)}s`;
  const CHUNK = 8 * 1024 * 1024;
  const CFG_KEY = 'katie-studio-cfg';
  const JOB_KEY = 'katie-studio-job';
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
    del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  };

  const app = $('#app');
  let cfg = store.get(CFG_KEY, { server: '', token: '' });
  let status = null; // /api/status payload
  let job = null;
  let pollTimer = null;
  const form = { profile: '', contentType: '', duration: 30, instruction: '', music: 'both', declaration: false, files: [] };
  const sharedFiles = {}; // prefetched exports for the iOS share sheet

  // ------------------------------------------------------------------ api
  async function api(path, { method = 'GET', json, body, headers = {} } = {}) {
    const h = { Authorization: `Bearer ${cfg.token}`, ...headers };
    if (json !== undefined) { h['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
    const r = await fetch(cfg.server.replace(/\/$/, '') + path, { method, headers: h, body });
    let data = null;
    try { data = await r.json(); } catch { /* empty */ }
    if (!r.ok) {
      const err = new Error(typeof data?.detail === 'string' ? data.detail : (r.status === 401 ? 'The access code is wrong.' : `Server error ${r.status}`));
      err.status = r.status; err.data = data;
      throw err;
    }
    return data;
  }
  const abs = (u) => cfg.server.replace(/\/$/, '') + u;

  function toast(msg) {
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    $('#toasts').appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  // ------------------------------------------------------------------ boot
  async function boot() {
    if (!cfg.server || !cfg.token) return renderConnect();
    try {
      status = await api('/api/status');
    } catch (e) {
      return renderConnect(e.message);
    }
    updateSpend();
    const saved = store.get(JOB_KEY, null);
    if (saved) {
      try { job = await api(`/api/jobs/${saved}`); return renderJob(); } catch { store.del(JOB_KEY); }
    }
    renderNew();
  }

  function updateSpend() {
    const b = status?.budget;
    const el = $('#spend');
    if (!b) { el.hidden = true; return; }
    el.hidden = false;
    el.textContent = `AI this month: $${b.spent_usd.toFixed(2)} of $${b.monthly_budget_usd.toFixed(0)}`;
  }

  // ------------------------------------------------------------------ connect
  function renderConnect(error = '') {
    stopPolling();
    app.innerHTML = `
      <section class="card">
        <h2>Connect your studio</h2>
        <p class="lede">Enter the address of your private editing server and its access code. They're saved on this device only.</p>
        ${error ? `<p class="note">${esc(error)}</p>` : ''}
        <label class="field"><span>Server address</span><input type="url" id="c-server" placeholder="https://katie-ai-studio.fly.dev" value="${esc(cfg.server)}" autocomplete="off"></label>
        <label class="field"><span>Access code</span><input type="password" id="c-token" value="${esc(cfg.token)}" autocomplete="off"></label>
        <div class="actions"><button class="btn btn-primary btn-lg" id="c-save">Connect</button></div>
      </section>
      <section class="card">
        <h2>No server yet?</h2>
        <p class="lede">You can still check that your iPhone's Photos picker works with the studio. Nothing is uploaded.</p>
        <div class="actions"><button class="btn" id="c-check">Try the video picker</button></div>
      </section>`;
    $('#c-check').addEventListener('click', renderPickerCheck);
    $('#c-save').addEventListener('click', async () => {
      cfg = { server: $('#c-server').value.trim(), token: $('#c-token').value.trim() };
      store.set(CFG_KEY, cfg);
      boot();
    });
  }

  // ------------------------------------------------------------------ new video
  function renderNew() {
    stopPolling();
    const profs = status.profiles;
    if (!form.profile) form.profile = (profs.find((p) => p.enabled) || profs[0] || {}).id || '';
    const prof = profs.find((p) => p.id === form.profile) || {};
    const L = status.limits;
    app.innerHTML = `
      <section class="card">
        <h2>Create a Reel</h2>
        <p class="lede">Upload raw clips, say what you want, and the AI will plan and edit a draft for you to review.</p>

        <h3>Brand profile</h3>
        <div class="radio-list" id="f-profile">
          ${profs.map((p) => `<label><input type="radio" name="profile" value="${p.id}" ${p.id === form.profile ? 'checked' : ''} ${p.enabled ? '' : 'disabled'}>
            <span><b>${esc(p.name)}</b><small>${esc(p.enabled ? p.description : p.disabled_reason)}</small></span></label>`).join('')}
        </div>

        <h3>What do you want?</h3>
        <label class="field"><textarea id="f-instruction" placeholder="e.g. Create a 30-second luxury educational Reel about why consultation matters, with subtitles and cinematic colour grading.">${esc(form.instruction)}</textarea></label>
        <div class="chips" id="f-examples" style="margin-top:8px">
          ${['30-second luxury educational Reel with subtitles and cinematic grading', 'Cinematic clinic Reel: slow, luxurious, music-led', 'Promotional Reel for the Foundation Aesthetics course — premium, one clear CTA', 'Personal branding: Katie on why she started the academy', 'Behind-the-scenes at a training day, documentary feel'].map((t) => `<button type="button" data-t="${esc(t)}">${esc(t)}</button>`).join('')}
        </div>

        <div class="row">
          <label class="field"><span>Content type</span>
            <select id="f-type"><option value="">Let the AI decide</option>
              ${Object.entries(prof.content_types || {}).map(([k, v]) => `<option value="${k}" ${form.contentType === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}
            </select></label>
          <label class="field"><span>Length</span>
            <select id="f-duration">
              ${[15, 30, 45, 60, 90].map((d) => `<option value="${d}" ${+form.duration === d ? 'selected' : ''}>${d} seconds</option>`).join('')}
            </select></label>
        </div>

        <h3>Music</h3>
        <div class="radio-list" id="f-music">
          ${[['both', 'Both versions', 'With licensed music, plus a music-free copy for trending sounds'],
             ['library', 'Licensed music', `AI picks from your library (${status.music.length} track${status.music.length === 1 ? '' : 's'})`],
             ['none', 'No music', 'Add a trending sound inside Instagram or TikTok']].map(([v, t, d]) => `
            <label><input type="radio" name="music" value="${v}" ${form.music === v ? 'checked' : ''}><span><b>${t}</b><small>${d}</small></span></label>`).join('')}
        </div>
        ${status.music.length ? '' : '<p class="hint">Your music library is empty — add licensed tracks in Settings, or choose “No music”.</p>'}

        <h3>Footage</h3>
        ${inAppBanner()}
        ${pickerButton('f-files', '+ Add videos from Photos')}
        <p class="hint">Tap, then choose <b>Photo Library</b> to pick from your Camera Roll. Select several clips at once.
          Up to ${L.max_clips} clips, each up to ${Math.round(L.max_clip_seconds / 60)} min / ${L.max_clip_mb} MB. 4K, HDR and MOV are fine.</p>
        <div class="clip-list" id="f-clips"></div>

        <label class="check"><input type="checkbox" id="f-decl" ${form.declaration ? 'checked' : ''}>
          <span>I confirm this is marketing footage with <b>no patients, patient-identifiable information or clinical treatment</b> of patients.</span></label>

        <div class="actions"><button class="btn btn-primary btn-lg" id="f-go">Create my edit</button></div>
        <p class="hint">Footage is processed on your private server and deleted automatically after ${L.retention_days} days (originals as soon as you export).</p>
      </section>
      <section class="card" id="recent-card" hidden><h3 style="margin-top:0">Recent videos</h3><div class="recent" id="recent"></div></section>`;

    $$('#f-profile input').forEach((i) => i.addEventListener('change', () => { form.profile = i.value; form.contentType = ''; renderNew(); }));
    $('#f-instruction').addEventListener('input', (e) => { form.instruction = e.target.value; });
    $$('#f-examples button').forEach((b) => b.addEventListener('click', () => { form.instruction = b.dataset.t; $('#f-instruction').value = form.instruction; }));
    $('#f-type').addEventListener('change', (e) => { form.contentType = e.target.value; });
    $('#f-duration').addEventListener('change', (e) => { form.duration = +e.target.value; });
    $$('#f-music input').forEach((i) => i.addEventListener('change', () => { form.music = i.value; }));
    $('#f-decl').addEventListener('change', (e) => { form.declaration = e.target.checked; });
    $('#f-files').addEventListener('change', (e) => {
      const picked = [...e.target.files];
      e.target.value = '';
      const room = L.max_clips - form.files.length;
      if (picked.length > room) toast(`Up to ${L.max_clips} clips per video — added the first ${Math.max(0, room)}`);
      for (const f of picked.slice(0, Math.max(0, room))) {
        const c = { file: f, progress: 0, state: 'waiting', meta: null };
        form.files.push(c);
        inspectVideo(f).then((m) => { c.meta = m; renderClipList(); });
      }
      renderClipList();
    });
    $('#f-go').addEventListener('click', createEdit);
    renderClipList();
    loadRecent();
  }

  function renderClipList() {
    const box = $('#f-clips');
    if (!box) return;
    box.innerHTML = form.files.map((c, i) => clipRow(c, `
        ${c.state === 'waiting' ? `<button class="btn btn-sm btn-ghost btn-danger" data-rm="${i}">Remove</button>` : esc(c.state)}`, true)).join('');
    $$('[data-rm]', box).forEach((b) => b.addEventListener('click', () => { form.files.splice(+b.dataset.rm, 1); renderClipList(); }));
  }

  // ------------------------------------------------------------------ iPhone video picking
  // The file input sits invisibly ON TOP of the button, so the tap lands on the input itself.
  // This is the most reliable way to get iOS Safari's full sheet (Photo Library / Take Video /
  // Choose File). accept="video/*" (MIME only, no file extensions) keeps Photo Library offered.
  function pickerButton(id, label) {
    return `<label class="btn btn-block picker">${esc(label)}
      <input type="file" id="${id}" accept="video/*" multiple aria-label="${esc(label)}"></label>`;
  }

  // In-app browsers (Instagram, Facebook, Gmail, Claude, GitHub…) often only offer Files.
  const IS_IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const IN_APP = IS_IOS && (!/Safari\//.test(navigator.userAgent) || /FBAN|FBAV|Instagram|GSA\/|Line\//.test(navigator.userAgent))
    && !window.navigator.standalone;
  function inAppBanner() {
    return IN_APP ? `<p class="note"><b>Open this page in Safari.</b> You're viewing it inside another app's browser, which may only let you pick from Files.
      Tap ••• or the share icon and choose <b>Open in Safari</b> (or add it to your Home Screen).</p>` : '';
  }

  function fmtDur(s) {
    if (!isFinite(s)) return '';
    const m = Math.floor(s / 60);
    return `${m}:${String(Math.round(s % 60)).padStart(2, '0')}`;
  }
  function resLabel(w, h) {
    const long = Math.max(w, h);
    if (!long) return '';
    return long >= 3800 ? '4K' : long >= 2500 ? '2.7K' : long >= 1900 ? '1080p' : long >= 1260 ? '720p' : `${w}×${h}`;
  }

  // Read duration, resolution and a thumbnail on the phone, before anything is uploaded.
  function inspectVideo(file) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(file);
      const v = document.createElement('video');
      const meta = { duration: NaN, width: 0, height: 0, thumb: '', playable: false };
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        v.removeAttribute('src');
        v.load();
        URL.revokeObjectURL(url);
        resolve(meta);
      };
      v.muted = true;
      v.playsInline = true;
      v.setAttribute('playsinline', '');
      v.preload = 'auto';
      v.addEventListener('loadedmetadata', () => {
        meta.duration = v.duration;
        meta.width = v.videoWidth;
        meta.height = v.videoHeight;
        meta.playable = true;
        try { v.currentTime = Math.min(0.5, (v.duration || 1) / 3); } catch { done(); }
      });
      v.addEventListener('seeked', () => {
        try {
          const c = document.createElement('canvas');
          const scale = 96 / Math.max(v.videoWidth, v.videoHeight, 1);
          c.width = Math.max(1, Math.round(v.videoWidth * scale));
          c.height = Math.max(1, Math.round(v.videoHeight * scale));
          c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
          meta.thumb = c.toDataURL('image/jpeg', 0.7);
        } catch { /* thumbnail is optional */ }
        done();
      });
      v.addEventListener('error', done);
      setTimeout(done, 6000);
      v.src = url;
    });
  }

  function clipRow(c, right, withBar) {
    const m = c.meta;
    const type = (c.file.type || '').replace('video/', '').replace('quicktime', 'MOV').toUpperCase()
      || (c.file.name.split('.').pop() || '').toUpperCase();
    const facts = [mb(c.file.size), type];
    if (m && m.playable) facts.unshift(`${resLabel(m.width, m.height)} · ${fmtDur(m.duration)}`);
    else if (m) facts.push('preview unavailable — will still upload');
    const low = m && m.playable && Math.max(m.width, m.height) < 1900;
    return `<div class="clip-row">
        <span class="t" style="${m && m.thumb ? `background-image:url('${m.thumb}')` : ''}"></span>
        <span class="n">${esc(c.file.name || 'Video')}</span>
        <span class="m r">${right}</span>
        <span class="m">${esc(facts.join(' · '))}</span>
        ${low ? '<span class="m warn">Lower than 1080p — iPhone may have compressed this clip on the way out of Photos.</span>' : ''}
        ${withBar ? `<div class="bar"><div style="width:${Math.round(c.progress * 100)}%"></div></div>` : ''}
      </div>`;
  }

  // Lets you try the Photos picker on your iPhone without a server: nothing is uploaded.
  function renderPickerCheck() {
    stopPolling();
    const picked = [];
    app.innerHTML = `
      <section class="card">
        <h2>Video picker check</h2>
        <p class="lede">Try selecting clips from your Camera Roll. Nothing leaves your phone — this only shows what your iPhone hands to the studio.</p>
        ${inAppBanner()}
        ${pickerButton('pc-files', '+ Choose videos from Photos')}
        <p class="hint">In the menu that appears, tap <b>Photo Library</b>. Tap several videos to select more than one, then <b>Add</b>.</p>
        <div class="clip-list" id="pc-list"></div>
        <p class="hint" id="pc-summary"></p>
        <div class="actions"><button class="btn" id="pc-back">Back</button></div>
      </section>`;
    const draw = () => {
      $('#pc-list').innerHTML = picked.map((c) => clipRow(c, '', false)).join('');
      const ready = picked.filter((c) => c.meta);
      $('#pc-summary').textContent = picked.length
        ? `${picked.length} clip${picked.length === 1 ? '' : 's'} selected, ${mb(picked.reduce((s, c) => s + c.file.size, 0))} in total.`
          + (ready.some((c) => c.meta.playable && Math.max(c.meta.width, c.meta.height) >= 3800) ? ' 4K came through at full resolution.' : '')
        : '';
    };
    $('#pc-files').addEventListener('change', (e) => {
      for (const f of e.target.files) {
        const c = { file: f, meta: null };
        picked.push(c);
        inspectVideo(f).then((m) => { c.meta = m; draw(); });
      }
      e.target.value = '';
      draw();
    });
    $('#pc-back').addEventListener('click', () => boot());
  }

  // iOS sometimes hands over a file without an extension; the server needs one.
  function uploadName(f) {
    const name = (f.name || 'clip').replace(/[\\/]/g, '_');
    if (/\.(mov|mp4|m4v|webm|mkv|3gp)$/i.test(name)) return name;
    return name + (/mp4/.test(f.type) ? '.mp4' : '.mov');
  }

  async function loadRecent() {
    try {
      const list = await api('/api/jobs');
      if (!list.length || !$('#recent')) return;
      $('#recent-card').hidden = false;
      $('#recent').innerHTML = list.slice(0, 8).map((j) => `<button data-id="${j.id}"><span>${esc(j.instruction || 'Untitled edit')}</span>
        <span class="s">${new Date(j.created * 1000).toLocaleString()} · ${esc(j.stage)} · ${j.clips} clip(s)</span></button>`).join('');
      $$('#recent button').forEach((b) => b.addEventListener('click', async () => {
        job = await api(`/api/jobs/${b.dataset.id}`);
        store.set(JOB_KEY, job.id);
        renderJob();
      }));
    } catch { /* ignore */ }
  }

  async function createEdit() {
    if (!form.files.length) return toast('Add at least one clip');
    if (!form.declaration) return toast('Please tick the footage confirmation');
    const go = $('#f-go');
    go.disabled = true;
    go.textContent = 'Uploading…';
    try {
      job = await api('/api/jobs', { method: 'POST', json: {
        profile_id: form.profile, instruction: form.instruction.trim(), content_type: form.contentType,
        target_duration: form.duration, music: form.music, declaration: true,
      } });
      store.set(JOB_KEY, job.id);
      for (const c of form.files) {
        c.state = 'uploading';
        renderClipList();
        const clip = await api(`/api/jobs/${job.id}/clips`, { method: 'POST', json: { name: uploadName(c.file), size: c.file.size } });
        await uploadFile(job.id, clip.id, c);
        c.state = 'uploaded ✓';
        renderClipList();
      }
      job = await api(`/api/jobs/${job.id}/start`, { method: 'POST' });
      form.files = [];
      form.instruction = '';
      form.declaration = false;
      renderJob();
    } catch (e) {
      toast(e.message);
      go.disabled = false;
      go.textContent = 'Create my edit';
    }
  }

  // Resumable chunked upload: survives flaky mobile connections.
  async function uploadFile(jobId, clipId, c) {
    const f = c.file;
    let offset = 0;
    let failures = 0;
    while (offset < f.size) {
      const chunk = f.slice(offset, Math.min(f.size, offset + CHUNK));
      try {
        const r = await fetch(abs(`/api/jobs/${jobId}/clips/${clipId}?offset=${offset}`), {
          method: 'PUT', headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/octet-stream' }, body: chunk,
        });
        if (r.status === 409) {
          const d = await r.json();
          offset = d.detail.received;
          continue;
        }
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          throw Object.assign(new Error(d.detail || `Upload failed (${r.status})`), { fatal: r.status < 500 });
        }
        const clip = await r.json();
        offset = clip.received;
        failures = 0;
        c.progress = offset / f.size;
        renderClipList();
      } catch (e) {
        if (e.fatal || ++failures > 6) throw e;
        c.state = `retrying (${failures})…`;
        renderClipList();
        await new Promise((res) => setTimeout(res, 1500 * failures));
        try {
          const j = await api(`/api/jobs/${jobId}`);
          offset = j.clips.find((x) => x.id === clipId)?.received ?? offset;
        } catch { /* keep offset */ }
        c.state = 'uploading';
      }
    }
  }

  // ------------------------------------------------------------------ job view
  function stopPolling() { clearTimeout(pollTimer); pollTimer = null; }
  function poll() {
    stopPolling();
    pollTimer = setTimeout(async () => {
      try {
        job = await api(`/api/jobs/${job.id}`);
        renderJob();
      } catch (e) {
        if (e.status === 404) { store.del(JOB_KEY); toast(e.message); return renderNew(); }
        poll();
      }
    }, 2500);
  }

  function renderJob() {
    const busy = ['queued', 'processing', 'exporting'].includes(job.status);
    if (busy) return renderProgress();
    stopPolling();
    if (job.status === 'done') return renderDone();
    if (job.status === 'review') return renderReview();
    if (job.status === 'uploading') {
      app.innerHTML = `<section class="card"><h2>Upload incomplete</h2><p class="lede">This video's upload didn't finish. Start again with the same clips.</p>
        <div class="actions"><button class="btn btn-primary" id="j-new">Start a new video</button><button class="btn btn-danger" id="j-del">Delete it</button></div></section>`;
      $('#j-new').addEventListener('click', newVideo);
      $('#j-del').addEventListener('click', deleteJob);
      return;
    }
    app.innerHTML = `<section class="card"><h2>That didn't work</h2><p class="note">${esc(job.error || 'Something went wrong.')}</p>
      <div class="actions"><button class="btn btn-primary" id="j-new">Start a new video</button><button class="btn" id="j-del">Delete</button></div></section>`;
    $('#j-new').addEventListener('click', newVideo);
    $('#j-del').addEventListener('click', deleteJob);
  }

  function renderProgress() {
    const pct = Math.round((job.progress || 0) * 100);
    const existing = $('#p-bar');
    if (existing) {
      existing.style.width = `${pct}%`;
      $('#p-stage').textContent = job.stage;
    } else {
      app.innerHTML = `<section class="card">
        <h2>${job.status === 'exporting' ? 'Exporting your Reel' : 'Editing your Reel'}</h2>
        <p class="stage-text" id="p-stage">${esc(job.stage)}</p>
        <div class="big-progress"><div id="p-bar" style="width:${pct}%"></div></div>
        <p class="hint">You can leave this page — the server keeps working. Come back any time; this video will reopen automatically.</p>
      </section>`;
    }
    poll();
  }

  function cutsBar(v) {
    const total = v.duration || 1;
    return `<div class="cuts">${v.cuts.map((c) => `<span class="${esc(c.purpose)}" style="width:${((c.src_end - c.src_start) / total) * 100}%" title="${esc(c.purpose)} · ${esc(c.clip_id)}"></span>`).join('')}</div>
      <div class="legend">${['hook', 'context', 'value', 'authority', 'cta', 'broll'].filter((p) => v.cuts.some((c) => c.purpose === p)).map((p) => `<span><i class="${p}"></i>${p === 'broll' ? 'b-roll' : p}</span>`).join('')}</div>`;
  }

  function renderReview() {
    const v = job.versions[job.current];
    const plan = v.plan;
    const flags = plan.compliance_flags || [];
    const blocking = new Set(job.blocking_flags.map((f) => f.index));
    const musicOk = plan.music.mode === 'library';
    const want = job.request.music;
    app.innerHTML = `
      <section class="card">
        <h2>Your draft is ready</h2>
        <p class="lede">${esc(job.request.instruction || 'Edited with your brand profile')}</p>
        <div class="player-wrap"><video class="player" src="${abs(v.draft_url)}" controls playsinline preload="metadata"></video></div>
        ${job.versions.length > 1 ? `<div class="versions">${job.versions.map((x) => `<button class="btn btn-sm ${x.version === job.current ? 'btn-primary' : ''}" data-v="${x.version}">Version ${x.version + 1}</button>`).join('')}</div>` : ''}
        <p class="hint" style="text-align:center">Draft preview (lower resolution). The export is full 1080 × 1920.</p>

        <h3>Why I edited it this way</h3>
        <p>${esc(plan.rationale)}</p>
        <p class="muted" style="font-size:13px">${secs(v.duration)} · ${v.cuts.length} cuts · ${(v.cutaways || []).length} B-roll · ${v.cuts.filter((c) => c.zoom && c.zoom !== 'none').length} zoom moves
          · ${v.cuts.filter((c) => c.transition_in && c.transition_in !== 'cut').map((c) => c.transition_in).join(', ') || 'straight cuts'}
          · grade: ${esc(plan.grade.replace(/_/g, ' '))} · captions ${plan.captions.enabled ? 'on' : 'off'}${v.cost_usd ? ` · AI cost $${v.cost_usd.toFixed(2)}` : ''}</p>
        ${cutsBar(v)}

        ${plan.style_learnings?.length ? `<h3>I'll remember</h3>${plan.style_learnings.map((x) => `<p class="note">${esc(x)}</p>`).join('')}<p class="hint">Saved to your house style when you approve this video. Edit or remove it in Settings.</p>` : ''}
        ${plan.questions?.length ? `<h3>Questions for you</h3>${plan.questions.map((q) => `<p class="note">${esc(q)}</p>`).join('')}` : ''}

        <h3>Music</h3>
        <p>${musicOk ? `Licensed track: <b>${esc((status.music.find((t) => t.id === plan.music.track_id) || {}).title || plan.music.track_id)}</b>.` : 'No library track used.'}
          ${plan.music.in_app_recommendation ? `<br><span class="muted">For the music-free version, try: ${esc(plan.music.in_app_recommendation)}</span>` : ''}</p>

        ${flags.length ? `<h3>Compliance check</h3>${flags.map((f, i) => `
          <div class="flag ${esc(f.severity)}"><strong>${f.severity === 'block' ? (blocking.has(i) ? 'Blocked' : 'Confirmed by you') : f.severity === 'review' ? 'Needs review' : 'Note'}</strong>
            ${esc(f.issue)} ${f.where ? `<div class="where">${esc(f.where)}</div>` : ''}
            ${blocking.has(i) ? `<label class="field"><span>Only if this is not patient footage, explain why (kept on record):</span>
              <input type="text" data-ov="${i}" placeholder="e.g. This is Nurse Katie demonstrating on a mannequin"></label>
              <button class="btn btn-sm" data-ovbtn="${i}" style="margin-top:6px">Confirm</button>` : ''}
          </div>`).join('')}
          <p class="hint">Anything marked “needs review” should be checked by a clinical or advertising reviewer before posting.</p>` : ''}

        <h3>Ask for changes</h3>
        <label class="field"><textarea id="r-text" placeholder="e.g. Open with the line about consultation, make it 20 seconds, and use a softer grade."></textarea></label>
        <div class="chips" id="r-quick" style="margin-top:8px">
          ${['Make it shorter', 'Stronger hook in the first 2 seconds', 'Warmer, more cinematic grade', 'Fewer on-screen titles', 'Add a clear call to action at the end', 'Turn captions off'].map((t) => `<button type="button">${t}</button>`).join('')}
        </div>
        <div class="actions"><button class="btn" id="r-go">Revise the edit</button></div>

        <h3>Approve &amp; export</h3>
        <label class="check"><input type="checkbox" id="a-music" ${musicOk && want !== 'none' ? 'checked' : ''} ${musicOk ? '' : 'disabled'}><span>With licensed music</span></label>
        <label class="check"><input type="checkbox" id="a-nomusic" ${want !== 'library' || !musicOk ? 'checked' : ''}><span>Music-free version (add a trending sound in the app)</span></label>
        <div class="actions"><button class="btn btn-primary btn-lg" id="a-go" ${blocking.size ? 'disabled' : ''}>Approve &amp; export</button>
          <button class="btn btn-ghost btn-danger" id="j-del">Delete</button></div>
        ${job.error ? `<p class="note">${esc(job.error)}</p>` : ''}
      </section>
      <div class="actions" style="justify-content:center"><button class="btn" id="j-new">Start a new video</button></div>`;

    $$('[data-v]').forEach((b) => b.addEventListener('click', async () => {
      job = await api(`/api/jobs/${job.id}/select`, { method: 'POST', json: { version: +b.dataset.v } });
      renderJob();
    }));
    $$('#r-quick button').forEach((b) => b.addEventListener('click', () => {
      const t = $('#r-text');
      t.value = t.value ? `${t.value.replace(/\.?\s*$/, '')}. ${b.textContent}` : b.textContent;
    }));
    $('#r-go').addEventListener('click', async () => {
      const text = $('#r-text').value.trim();
      if (text.length < 2) return toast('Describe what to change');
      try { job = await api(`/api/jobs/${job.id}/revise`, { method: 'POST', json: { request: text } }); renderJob(); } catch (e) { toast(e.message); }
    });
    $$('[data-ovbtn]').forEach((b) => b.addEventListener('click', async () => {
      const i = +b.dataset.ovbtn;
      const confirmation = $(`[data-ov="${i}"]`).value.trim();
      if (confirmation.length < 10) return toast('Please explain in a sentence');
      try { job = await api(`/api/jobs/${job.id}/override`, { method: 'POST', json: { index: i, confirmation } }); renderJob(); } catch (e) { toast(e.message); }
    }));
    $('#a-go').addEventListener('click', async () => {
      const outputs = [];
      if ($('#a-music').checked) outputs.push('music');
      if ($('#a-nomusic').checked) outputs.push('nomusic');
      if (!outputs.length) return toast('Choose at least one version');
      try { job = await api(`/api/jobs/${job.id}/approve`, { method: 'POST', json: { outputs } }); renderJob(); } catch (e) { toast(e.message); }
    });
    $('#j-del').addEventListener('click', deleteJob);
    $('#j-new').addEventListener('click', newVideo);
  }

  function renderDone() {
    const labels = { music: 'With licensed music', nomusic: 'Music-free (for trending sounds)' };
    app.innerHTML = `
      <section class="card">
        <h2>Your Reel is ready ✦</h2>
        <p class="lede">Full quality 1080 × 1920. On iPhone, tap “Save or share” and choose “Save Video” to add it to Photos.</p>
        ${Object.entries(job.final_urls).map(([k, u]) => `
          <h3>${labels[k] || k}</h3>
          <div class="player-wrap"><video class="player" src="${abs(u.play)}" controls playsinline preload="metadata"></video></div>
          <div class="actions" style="justify-content:center">
            <button class="btn btn-primary" data-share="${k}" disabled>Preparing…</button>
            <a class="btn" href="${abs(u.download)}" download>Download</a>
          </div>`).join('')}
        <p class="hint">Your original clips have already been deleted from the server. These exports are deleted automatically after ${status.limits.retention_days} days.</p>
        <div class="actions"><button class="btn btn-primary" id="j-new">Create another</button><button class="btn btn-danger" id="j-del">Delete from server now</button></div>
      </section>`;
    $('#j-new').addEventListener('click', newVideo);
    $('#j-del').addEventListener('click', deleteJob);
    for (const [k, u] of Object.entries(job.final_urls)) prepareShare(k, abs(u.play));
  }

  // iOS only allows the share sheet straight after a tap, so fetch the file first.
  async function prepareShare(kind, url) {
    const btn = $(`[data-share="${kind}"]`);
    if (!navigator.canShare) { btn.remove(); return; }
    try {
      if (!sharedFiles[url]) {
        const blob = await (await fetch(url)).blob();
        sharedFiles[url] = new File([blob], `aesthetic-society-${kind}.mp4`, { type: 'video/mp4' });
      }
      if (!navigator.canShare({ files: [sharedFiles[url]] })) { btn.remove(); return; }
      btn.disabled = false;
      btn.textContent = 'Save or share';
      btn.addEventListener('click', () => navigator.share({ files: [sharedFiles[url]], title: 'The Aesthetic Society' }).catch(() => {}));
    } catch { btn.remove(); }
  }

  function newVideo() { store.del(JOB_KEY); job = null; renderNew(); }
  async function deleteJob() {
    if (!confirm('Delete this video and all its footage from the server?')) return;
    try { await api(`/api/jobs/${job.id}`, { method: 'DELETE' }); } catch { /* already gone */ }
    toast('Deleted from the server');
    newVideo();
  }

  // ------------------------------------------------------------------ settings
  function showModal(html) {
    $('#modal-body').innerHTML = html;
    $('#modal').hidden = false;
  }
  function hideModal() { $('#modal').hidden = true; $('#modal-body').innerHTML = ''; }
  $('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') hideModal(); });

  async function openSettings() {
    if (!status) { renderConnect(); return; }
    try { status = await api('/api/status'); updateSpend(); } catch (e) { toast(e.message); }
    const b = status.budget;
    showModal(`
      <h2>Settings</h2>
      <h3>Spending</h3>
      <p>AI this month: <b>$${b.spent_usd.toFixed(2)}</b> of $${b.monthly_budget_usd.toFixed(2)} · per video max $${b.job_budget_usd.toFixed(2)} · today ${b.jobs_today}/${b.max_jobs_per_day} videos<br>
        <span class="muted">Model: ${esc(b.model)}. Limits are set on the server; a hard limit also applies in your Anthropic Console.</span></p>

      <h3>Licensed music library</h3>
      ${status.music.length ? status.music.map((t) => `<div class="track"><span>${esc(t.title)}<small>${esc(t.mood)} · ${Math.round(t.duration)}s · ${esc(t.licence)}</small></span>
        <button class="btn btn-sm btn-ghost btn-danger" data-delm="${t.id}">Remove</button></div>`).join('') : '<p class="muted">No tracks yet.</p>'}
      <label class="field"><span>Track file (MP3, M4A, WAV)</span><input type="file" id="m-file" accept="audio/*"></label>
      <div class="row"><label class="field"><span>Title</span><input type="text" id="m-title"></label>
        <label class="field"><span>Mood (helps the AI choose)</span><input type="text" id="m-mood" placeholder="warm piano, calm"></label></div>
      <label class="field"><span>Licence / source</span><input type="text" id="m-licence" placeholder="e.g. Epidemic Sound Business plan"></label>
      <label class="check"><input type="checkbox" id="m-ok"><span>I hold a commercial licence covering social media use of this track.</span></label>
      <div class="actions"><button class="btn" id="m-add">Add track</button></div>

      <h3>House style (what the AI has learned)</h3>
      <div id="style-box"><p class="muted">Loading…</p></div>
      <label class="field"><span>Add a rule for every future video</span><input type="text" id="st-text" placeholder="e.g. Never use on-screen titles on founder videos"></label>
      <div class="actions"><button class="btn btn-sm" id="st-add">Add rule</button></div>

      <h3>Brand logo</h3>
      ${status.profiles.filter((p) => p.enabled).map((p) => `<p>${esc(p.name)}: ${p.has_logo ? 'logo added ✓' : 'no logo yet'}</p>
        <input type="file" accept="image/png" data-logo="${p.id}" hidden>
        <div class="actions" style="margin-top:0"><button class="btn btn-sm" data-logobtn="${p.id}">${p.has_logo ? 'Replace' : 'Upload'} official logo (PNG)</button></div>`).join('')}

      <h3>Connection</h3>
      <p class="muted" style="word-break:break-all">${esc(cfg.server)}</p>
      <div class="actions"><button class="btn btn-sm" id="s-reconnect">Change server or access code</button><button class="btn btn-sm" id="s-close">Close</button></div>`);
    $('#s-close').addEventListener('click', hideModal);
    const pid = (status.profiles.find((p) => p.enabled) || {}).id;
    const drawStyle = (mem) => {
      const box = $('#style-box');
      if (!box) return;
      box.innerHTML = (mem.notes.length ? mem.notes.map((n) => `<div class="track"><span>${esc(n.text)}<small>${n.source === 'learned' ? 'learned from your revisions' : 'added by you'}</small></span>
        <button class="btn btn-sm btn-ghost btn-danger" data-delnote="${n.id}">Remove</button></div>`).join('') : '<p class="muted">Nothing yet. The AI learns from the changes you ask for, and you can add rules here.</p>')
        + (mem.approved.length ? `<p class="hint">${mem.approved.length} approved video${mem.approved.length === 1 ? '' : 's'} used as style references.</p>` : '');
      $$('[data-delnote]', box).forEach((btn) => btn.addEventListener('click', async () => {
        drawStyle(await api(`/api/style/${pid}/${btn.dataset.delnote}`, { method: 'DELETE' }));
      }));
    };
    if (pid) api(`/api/style/${pid}`).then(drawStyle).catch(() => {});
    $('#st-add').addEventListener('click', async () => {
      const text = $('#st-text').value.trim();
      if (text.length < 3) return toast('Write the rule first');
      try { drawStyle(await api(`/api/style/${pid}`, { method: 'POST', json: { text } })); $('#st-text').value = ''; } catch (e) { toast(e.message); }
    });
    $('#s-reconnect').addEventListener('click', () => { hideModal(); renderConnect(); });
    $$('[data-delm]').forEach((btn) => btn.addEventListener('click', async () => {
      await api(`/api/music/${btn.dataset.delm}`, { method: 'DELETE' });
      openSettings();
    }));
    $('#m-add').addEventListener('click', async () => {
      const f = $('#m-file').files[0];
      if (!f) return toast('Choose a track');
      const fd = new FormData();
      fd.append('file', f);
      fd.append('title', $('#m-title').value.trim() || f.name);
      fd.append('mood', $('#m-mood').value.trim());
      fd.append('licence', $('#m-licence').value.trim() || 'not stated');
      fd.append('licence_confirmed', $('#m-ok').checked ? 'true' : 'false');
      try { await api('/api/music', { method: 'POST', body: fd }); toast('Track added'); openSettings(); } catch (e) { toast(e.message); }
    });
    $$('[data-logobtn]').forEach((btn) => btn.addEventListener('click', () => $(`[data-logo="${btn.dataset.logobtn}"]`).click()));
    $$('[data-logo]').forEach((inp) => inp.addEventListener('change', async () => {
      const fd = new FormData();
      fd.append('file', inp.files[0]);
      try { await api(`/api/brand/${inp.dataset.logo}/logo`, { method: 'POST', body: fd }); toast('Logo saved'); openSettings(); } catch (e) { toast(e.message); }
    }));
  }
  $('#btn-settings').addEventListener('click', openSettings);

  boot();
})();
