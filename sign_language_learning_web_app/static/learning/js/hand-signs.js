import { drawSkeleton, motionSequence, watchMotion, watchVideoFrames } from './motion.js?v=short-signs';

const app = document.querySelector('#hand-sign-app');
const form = document.querySelector('#sign-form');
const video = document.querySelector('#sign-video-preview');
const canvas = document.querySelector('#sign-preview');
const empty = document.querySelector('#preview-empty');
const status = document.querySelector('#capture-status');
const save = document.querySelector('#save-sign');
const upload = document.querySelector('#video-upload');
const sampleGrid = document.querySelector('#sample-grid');
const savedPlayback = new WeakMap();
const maxBytes = 15 * 1024 * 1024;
const maxFrames = 720;
let task;
let playback;
let clip;
let url;
let busy = false;

function updateControls() {
  upload.disabled = busy;
  save.disabled = busy || !clip;
}

function clearVideo() {
  playback?.abort();
  video.pause();
  video.controls = false;
  video.removeAttribute('src');
  if (url) URL.revokeObjectURL(url);
  url = null;
  video.load();
  video.hidden = canvas.hidden = true;
  empty.hidden = false;
}

function capturePoster() {
  const frame = document.createElement('canvas');
  const scale = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));
  frame.width = Math.round(video.videoWidth * scale);
  frame.height = Math.round(video.videoHeight * scale);
  frame.getContext('2d').drawImage(video, 0, 0, frame.width, frame.height);
  return new Promise(resolve => frame.toBlob(resolve, 'image/jpeg', 0.85));
}

function drawPlaybackFrame(canvas, video, frames, seconds = video.currentTime) {
  const time = seconds * 1000;
  const frame = frames.reduce((nearest, candidate) =>
    Math.abs(candidate.time - time) < Math.abs(nearest.time - time) ? candidate : nearest);
  drawSkeleton(canvas, video, Math.abs(frame.time - time) <= 100 ? frame.hands : []);
}

function readPlayback(seconds) {
  if (clip) drawPlaybackFrame(canvas, video, clip.sequence.frames, seconds);
}

async function updateSavedPlayback(event) {
  const player = event.target;
  if (!player.matches('video[data-landmarks-url]')) return;
  let state = savedPlayback.get(player);
  if (!state) {
    state = {};
    savedPlayback.set(player, state);
  }
  const errorMessage = player.closest('.sample-card').querySelector('.landmark-playback-error');
  try {
    state.timeline ??= fetch(player.dataset.landmarksUrl).then(response => {
      if (!response.ok) throw new Error('Could not load saved landmarks.');
      return response.json();
    });
    const { frames } = await state.timeline;
    if (!player.isConnected) return;
    errorMessage.hidden = true;
    const overlay = player.nextElementSibling;
    const draw = seconds => drawPlaybackFrame(overlay, player, frames, seconds);
    draw();
    if (!player.paused && !player.ended && !state.playback) {
      state.playback = new AbortController();
      watchVideoFrames(player, state.playback.signal, draw);
    }
  } catch {
    state.timeline = null;
    errorMessage.hidden = false;
  }
}

function stopSavedPlayback(player) {
  const state = savedPlayback.get(player);
  if (state?.playback) {
    state.playback.abort();
    state.playback = null;
  }
}

sampleGrid.addEventListener('playing', updateSavedPlayback, true);
sampleGrid.addEventListener('seeked', updateSavedPlayback, true);
sampleGrid.addEventListener('pause', event => stopSavedPlayback(event.target), true);
sampleGrid.addEventListener('ended', event => stopSavedPlayback(event.target), true);
new MutationObserver(records => {
  for (const record of records) {
    for (const card of record.removedNodes) {
      const player = card.querySelector?.('video[data-landmarks-url]');
      if (player) {
        stopSavedPlayback(player);
        player.pause();
      }
    }
  }
}).observe(sampleGrid, { childList: true });

function waitForVideo(event, signal) {
  return new Promise((resolve, reject) => {
    const events = new AbortController();
    function done(error) {
      events.abort();
      signal.removeEventListener('abort', cancel);
      if (error) reject(error);
      else resolve();
    }
    function cancel() { done(signal.reason); }
    if (signal.aborted) {
      cancel();
      return;
    }
    signal.addEventListener('abort', cancel, { once: true });
    video.addEventListener(event, () => done(), { signal: events.signal, once: true });
    video.addEventListener('error', () => done(new Error('Your browser could not play this video.')), { signal: events.signal });
  });
}

upload.addEventListener('change', async () => {
  if (busy) return;
  clip = null;
  clearVideo();
  updateControls();
  const file = upload.files[0];
  if (!file) {
    status.textContent = 'Choose a video to begin.';
    return;
  }
  if (!file.size || file.size > maxBytes || !/\.(webm|mp4)$/i.test(file.name)) {
    upload.value = '';
    status.textContent = 'Choose a WebM or MP4 video up to 15 MB.';
    return;
  }
  const attempt = new AbortController();
  task = attempt;
  const signal = AbortSignal.any([attempt.signal, AbortSignal.timeout(60000)]);
  const frames = [];
  let firstPoster;
  let trackedPoster;
  busy = true;
  updateControls();
  status.textContent = 'Tracking hand movement across the clip…';
  try {
    const loaded = waitForVideo('loadedmetadata', signal);
    url = URL.createObjectURL(file);
    video.src = url;
    await loaded;
    if (!(video.duration > 0 && video.duration <= 6)) {
      throw new Error('Upload a clip up to 6 seconds that shows one sign.');
    }
    video.hidden = canvas.hidden = false;
    empty.hidden = true;
    // Slower scan playback gives the detector time to process the decoded frames.
    video.playbackRate = 0.25;
    await watchMotion(video, signal, (hands, seconds) => {
      const time = Math.round(seconds * 1000);
      if (time <= (frames.at(-1)?.time ?? -1)) return;
      if (frames.length >= maxFrames) {
        throw new Error('Choose a clip with at most 720 frames.');
      }
      drawSkeleton(canvas, video, hands);
      firstPoster ??= capturePoster();
      if (hands.length) trackedPoster ??= frames.length ? capturePoster() : firstPoster;
      frames.push({ time, hands });
    }, error => attempt.abort(error), 0);
    const finished = waitForVideo('ended', signal);
    await Promise.all([finished, video.play()]);
    const image = await (trackedPoster ?? firstPoster);
    signal.throwIfAborted();
    if (!image) throw new Error('A preview could not be made. Choose another clip.');
    clip = { file, sequence: motionSequence(video, frames), poster: image };
    video.controls = true;
    video.currentTime = 0;
    status.textContent = trackedPoster
      ? 'Review the clip and the hand markers, then save the sign.'
      : 'No hands were detected. You can still save the full clip.';
  } catch (error) {
    if (task === attempt) {
      clearVideo();
      upload.value = '';
      status.textContent = error.message;
    }
  } finally {
    if (task === attempt) {
      attempt.abort();
      task = null;
      video.playbackRate = 1;
      busy = false;
      updateControls();
    }
  }
});

video.addEventListener('play', () => {
  if (!clip) return;
  playback?.abort();
  playback = new AbortController();
  watchVideoFrames(video, playback.signal, readPlayback);
});
video.addEventListener('pause', () => playback?.abort());
video.addEventListener('seeked', () => readPlayback());

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!clip || busy || !form.reportValidity()) return;
  busy = true;
  updateControls();
  const data = new FormData(form);
  data.set('video', clip.file);
  data.set('poster', clip.poster, 'preview.jpg');
  data.set('sequence', new Blob([JSON.stringify(clip.sequence)], { type: 'application/json' }), 'landmarks.json');
  try {
    const response = await fetch(app.dataset.saveUrl, { method: 'POST', body: data });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not save the sign clip.');
    window.location.reload();
  } catch (error) {
    status.textContent = error.message;
    busy = false;
    updateControls();
  }
});

window.addEventListener('pagehide', () => {
  sampleGrid.querySelectorAll('video[data-landmarks-url]').forEach(stopSavedPlayback);
  task?.abort();
  task = null;
  clip = null;
  upload.value = '';
  busy = false;
  clearVideo();
  updateControls();
});
