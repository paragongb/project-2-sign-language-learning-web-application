import { getLandmarker } from './hand-landmarker.js';

const app = document.querySelector('#translation-app');
const token = app.querySelector('[name="csrfmiddlewaretoken"]').value;

async function translate(url, fields, signal) {
  const response = await fetch(url, {
    method: 'POST',
    body: new URLSearchParams(fields),
    headers: { 'X-CSRFToken': token },
    signal,
  });
  if (!response.ok) throw new Error('Translation is unavailable. Try again.');
  return response.json();
}

const input = document.querySelector('#translation-input');
const count = document.querySelector('#translation-count');
const clearText = document.querySelector('#clear-text');
const signPictures = document.querySelector('#sign-pictures');
const textStatus = document.querySelector('#text-translation-status');
let textTimer;
let textRequest;

function displayPictures(segments) {
  const items = segments.map(({ label, image }) => {
    const item = document.createElement('li');
    if (image) {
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
    ? `${found} ${found === 1 ? 'sign' : 'signs'} found. Read the pictures in order.`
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
    textStatus.textContent = 'Matching pictures appear as you type.';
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
const cameraPlaceholder = document.querySelector('#camera-placeholder');
const startCamera = document.querySelector('#start-translation-camera');
const stopCameraButton = document.querySelector('#stop-translation-camera');
const cameraStatus = document.querySelector('#camera-translation-status');
const transcript = document.querySelector('#translation-transcript');
const clearTranscript = document.querySelector('#clear-transcript');
const hasSamples = !startCamera.disabled;
let cameraSession;
let words = [];
let candidate = null;
let candidateFrames = 0;
let lastSign = null;
let missedFrames = 0;

function showCameraStatus(message) {
  if (cameraStatus.textContent !== message) cameraStatus.textContent = message;
}

function resetRecognition() {
  candidate = null;
  candidateFrames = 0;
  lastSign = null;
  missedFrames = 0;
}

function renderTranscript() {
  transcript.textContent = words.length ? words.join(' ') : 'Your signs will appear here.';
  transcript.classList.toggle('has-text', words.length > 0);
  clearTranscript.disabled = !words.length;
}

function recordPrediction(label, hasHands) {
  if (!label) {
    candidate = null;
    candidateFrames = 0;
    if (++missedFrames >= 2) lastSign = null;
    showCameraStatus(hasHands ? 'No clear match in the Appendix.' : 'Bring your hands into view.');
    return;
  }
  missedFrames = 0;
  if (candidate !== label) {
    candidate = label;
    candidateFrames = 0;
  }
  if (++candidateFrames < 2) {
    showCameraStatus('Hold the pose briefly…');
    return;
  }
  if (label !== lastSign) {
    words.push(label);
    lastSign = label;
    renderTranscript();
  }
  showCameraStatus(`Recognized: ${label}`);
}

function stopCamera(message = 'Camera closed.') {
  const session = cameraSession;
  cameraSession = null;
  if (session) {
    clearTimeout(session.timer);
    session.request.abort();
    session.stream?.getTracks().forEach(track => track.stop());
  }
  video.srcObject = null;
  video.hidden = true;
  cameraPlaceholder.hidden = false;
  startCamera.disabled = !hasSamples;
  stopCameraButton.hidden = true;
  resetRecognition();
  showCameraStatus(message);
}

async function readFrame(session, detector) {
  if (cameraSession !== session) return;
  try {
    if (video.readyState >= 2 && video.currentTime !== session.lastFrame) {
      session.lastFrame = video.currentTime;
      const result = detector.detect(video);
      const hands = result.landmarks.map((landmarks, index) => ({
        landmarks,
        world_landmarks: result.worldLandmarks[index],
      }));
      let label = null;
      if (hands.length) {
        const result = await translate(app.dataset.cameraUrl, { pose: JSON.stringify({ hands }) }, session.request.signal);
        label = result.label;
      }
      if (cameraSession !== session) return;
      recordPrediction(label, hands.length > 0);
    }
    session.timer = setTimeout(() => readFrame(session, detector), 280);
  } catch {
    if (cameraSession === session) stopCamera('Live recognition stopped. Open the camera to try again.');
  }
}

startCamera.addEventListener('click', async () => {
  if (!navigator.mediaDevices?.getUserMedia) {
    showCameraStatus('Camera access requires a supported browser on HTTPS or localhost.');
    return;
  }
  const session = { request: new AbortController() };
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
    video.hidden = false;
    cameraPlaceholder.hidden = true;
  } catch {
    if (cameraSession === session) stopCamera('Camera unavailable. Check your browser permissions and try again.');
    return;
  }
  showCameraStatus('Loading hand recognition…');
  try {
    const detector = await getLandmarker();
    if (cameraSession !== session) return;
    showCameraStatus('Hold a sign in view.');
    readFrame(session, detector);
  } catch {
    if (cameraSession === session) stopCamera('Hand recognition could not load. Check your connection and try again.');
  }
});
stopCameraButton.addEventListener('click', () => {
  stopCamera();
  startCamera.focus();
});
clearTranscript.addEventListener('click', () => {
  words = [];
  renderTranscript();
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
