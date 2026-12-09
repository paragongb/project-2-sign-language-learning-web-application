import { drawSkeleton, motionSequence, watchMotion } from './motion.js?v=short-signs';
import { createSignSegmenter } from './sign-segmentation.js?v=transcript-idle';

const app = document.querySelector('#translation-app');
const token = app.querySelector('[name="csrfmiddlewaretoken"]').value;

async function translate(url, fields, signal) {
  const response = await fetch(url, {
    method: 'POST',
    body: new URLSearchParams(fields),
    headers: { 'X-CSRFToken': token },
    signal,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Translation is unavailable. Try again.');
  return result;
}

const input = document.querySelector('#translation-input');
const count = document.querySelector('#translation-count');
const clearText = document.querySelector('#clear-text');
const signPictures = document.querySelector('#sign-pictures');
const textStatus = document.querySelector('#text-translation-status');
let textTimer;
let textRequest;

function displayPictures(segments) {
  const items = segments.map(({ label, image, video }) => {
    const item = document.createElement('li');
    if (video) {
      const clip = document.createElement('video');
      clip.src = video;
      clip.poster = image;
      clip.controls = true;
      clip.playsInline = true;
      clip.muted = true;
      clip.loop = true;
      clip.preload = 'none';
      clip.setAttribute('aria-label', `${label} sign video`);
      item.append(clip);
    } else if (image) {
      const picture = document.createElement('img');
      picture.src = image;
      picture.alt = `${label} sign`;
      picture.loading = 'lazy';
      item.append(picture);
    }
    const name = document.createElement('strong');
    name.textContent = label;
    item.append(name);
    if (!image) {
      const unavailable = document.createElement('small');
      unavailable.textContent = 'Sign unavailable';
      item.append(unavailable);
    }
    return item;
  });
  signPictures.replaceChildren(...items);
  const found = segments.filter(segment => segment.image).length;
  textStatus.textContent = found
    ? `${found} ${found === 1 ? 'sign' : 'signs'} found. View the signs in order.`
    : 'No saved signs match this text.';
}

function queueTextTranslation() {
  clearTimeout(textTimer);
  textRequest?.abort();
  const text = input.value.trim();
  count.textContent = `${input.value.length} / ${input.maxLength}`;
  clearText.disabled = !input.value;
  signPictures.replaceChildren();
  if (!text) {
    textStatus.textContent = 'Matching signs appear as you type.';
    return;
  }
  textStatus.textContent = 'Looking up signs…';
  textTimer = setTimeout(async () => {
    const request = new AbortController();
    textRequest = request;
    try {
      const { segments } = await translate(app.dataset.textUrl, { text }, request.signal);
      if (!request.signal.aborted) displayPictures(segments);
    } catch (error) {
      if (!request.signal.aborted) textStatus.textContent = error.message;
    }
  }, 220);
}

input.addEventListener('input', event => {
  if (!event.isComposing) queueTextTranslation();
});
input.addEventListener('compositionend', queueTextTranslation);
clearText.addEventListener('click', () => {
  input.value = '';
  queueTextTranslation();
  input.focus();
});

const video = document.querySelector('#translation-camera');
const skeleton = document.querySelector('#translation-skeleton');
const cameraPlaceholder = document.querySelector('#camera-placeholder');
const startCamera = document.querySelector('#start-translation-camera');
const stopCameraButton = document.querySelector('#stop-translation-camera');
const cameraStatus = document.querySelector('#camera-translation-status');
const transcript = document.querySelector('#translation-transcript');
const clearTranscript = document.querySelector('#clear-transcript');
const hasSamples = !startCamera.disabled;
const transcriptIdleMs = 10000;
let cameraSession;
let transcriptTimer;

function showCameraStatus(message) {
  if (cameraStatus.textContent !== message) cameraStatus.textContent = message;
}

function appendTranslation(label, matchPercent) {
  if (clearTranscript.disabled) transcript.replaceChildren();
  const word = document.createElement('span');
  word.className = 'translation-word';
  const score = document.createElement('small');
  score.textContent = `${matchPercent}%`;
  word.append(`${label} `, score);
  transcript.append(word, ' ');
  transcript.classList.add('has-text');
  clearTranscript.disabled = false;
}

function resetTranscript() {
  clearTimeout(transcriptTimer);
  if (cameraSession) cameraSession.revision++;
  transcript.textContent = 'Your signs will appear here.';
  transcript.classList.remove('has-text');
  clearTranscript.disabled = true;
}

function restartTranscriptTimer() {
  clearTimeout(transcriptTimer);
  transcriptTimer = setTimeout(resetTranscript, transcriptIdleMs);
}

function stopCamera(message = 'Camera closed.') {
  const session = cameraSession;
  cameraSession = null;
  if (session) {
    session.request.abort();
    session.stream?.getTracks().forEach(track => track.stop());
  }
  video.srcObject = null;
  video.hidden = skeleton.hidden = true;
  cameraPlaceholder.hidden = false;
  startCamera.disabled = !hasSamples;
  stopCameraButton.hidden = true;
  showCameraStatus(message);
}

function queueSign(session, frames) {
  const revision = session.revision;
  session.pending = session.pending.then(() => recognizeSign(session, frames, revision));
}

async function recognizeSign(session, frames, revision) {
  if (cameraSession !== session || revision !== session.revision) return;
  showCameraStatus('Checking the movement…');
  try {
    const { label, match_percent: matchPercent } = await translate(app.dataset.cameraUrl, {
      sequence: JSON.stringify(motionSequence(video, frames)),
    }, AbortSignal.any([session.request.signal, AbortSignal.timeout(10000)]));
    if (cameraSession !== session || revision !== session.revision) return;
    if (label) {
      appendTranslation(label, matchPercent);
      showCameraStatus('Ready for the next sign.');
    } else {
      const score = Number.isInteger(matchPercent) ? ` Closest saved example was ${matchPercent}% similar.` : '';
      showCameraStatus(`No clear match.${score} Show the sign again, then pause briefly.`);
    }
  } catch (error) {
    if (cameraSession === session && revision === session.revision) showCameraStatus(error.message);
  }
}

startCamera.addEventListener('click', async () => {
  if (!navigator.mediaDevices?.getUserMedia) {
    showCameraStatus('Camera access requires a supported browser on HTTPS or localhost.');
    return;
  }
  const session = { request: new AbortController(), pending: Promise.resolve(), revision: 0 };
  const trackSign = createSignSegmenter(frames => queueSign(session, frames), restartTranscriptTimer);
  cameraSession = session;
  startCamera.disabled = true;
  stopCameraButton.hidden = false;
  showCameraStatus('Waiting for camera permission…');
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
    if (cameraSession !== session) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    session.stream = stream;
    stream.getVideoTracks().forEach(track => track.addEventListener('ended', () => {
      if (cameraSession === session) stopCamera('The camera disconnected.');
    }));
    video.srcObject = stream;
    await video.play();
    if (cameraSession !== session) return;
    video.hidden = skeleton.hidden = false;
    cameraPlaceholder.hidden = true;
  } catch {
    if (cameraSession === session) stopCamera('Camera unavailable. Check your browser permissions and try again.');
    return;
  }
  showCameraStatus('Loading hand recognition…');
  try {
    await watchMotion(video, session.request.signal, (hands, seconds) => {
      drawSkeleton(skeleton, video, hands);
      trackSign(hands, seconds);
    }, () => {
      if (cameraSession === session) stopCamera('Live recognition stopped. Open the camera to try again.');
    });
    if (cameraSession !== session) return;
    showCameraStatus('Perform one sign, then pause briefly.');
  } catch {
    if (cameraSession === session) stopCamera('Hand recognition could not load. Check your connection and try again.');
  }
});
stopCameraButton.addEventListener('click', () => {
  stopCamera();
  startCamera.focus();
});
clearTranscript.addEventListener('click', () => {
  resetTranscript();
  if (cameraSession) showCameraStatus('Perform one sign, then pause briefly.');
});

const modes = [...document.querySelectorAll('[data-mode]')];
for (const button of modes) {
  button.addEventListener('click', () => {
    for (const mode of modes) {
      mode.setAttribute('aria-pressed', String(mode === button));
      document.getElementById(mode.getAttribute('aria-controls')).hidden = mode !== button;
    }
    if (button.dataset.mode === 'text' && cameraSession) stopCamera();
  });
}
window.addEventListener('pagehide', () => {
  clearTimeout(textTimer);
  textRequest?.abort();
  if (cameraSession) stopCamera();
});
