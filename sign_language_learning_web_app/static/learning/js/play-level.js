import { getLandmarker } from './hand-landmarker.js';

const form = document.querySelector('#lesson-activity');
const { kind, activity } = form.dataset;
const check = document.querySelector('#check-activity');
const next = document.querySelector('#next-activity');
const feedback = document.querySelector('#activity-feedback');
const pictures = Array.from(form.querySelectorAll('[data-picture]'));
const words = Array.from(form.querySelectorAll('[data-word]'));
const pairs = new Map();
let pendingWord;
let answer;
let done = false;
let stream;
let cameraRevision = 0;

const imitationTimer = document.querySelector('#imitation-timer');
let imitationComplete = false;
if (imitationTimer) check.disabled = false;

async function practiceImitation() {
  const duration = imitationTimer.max;
  const started = performance.now();
  for (let second = 0; second < duration; second++) {
    imitationTimer.value = second;
    const remaining = duration - second;
    feedback.textContent = `Keep the pose. ${remaining} ${remaining === 1 ? 'second' : 'seconds'} left.`;
    const nextTick = started + (second + 1) * 1000;
    await new Promise(resolve => setTimeout(resolve, Math.max(0, nextTick - performance.now())));
  }
  imitationTimer.value = duration;
  imitationComplete = true;
  check.textContent = 'Finish practice';
  feedback.textContent = 'Practice complete.';
  return true;
}

function setPressed(button, pressed) {
  button.setAttribute('aria-pressed', String(pressed));
}

function drawConnections() {
  const canvas = document.querySelector('#match-lines');
  const bounds = canvas.parentElement.getBoundingClientRect();
  const pixelRatio = window.devicePixelRatio || 1;
  canvas.width = bounds.width * pixelRatio;
  canvas.height = bounds.height * pixelRatio;
  const context = canvas.getContext('2d');
  context.scale(pixelRatio, pixelRatio);
  context.strokeStyle = getComputedStyle(canvas).getPropertyValue('--blue').trim();
  context.lineWidth = 3;
  for (const [word, picture] of pairs) {
    const left = word.getBoundingClientRect();
    const right = picture.getBoundingClientRect();
    context.beginPath();
    context.moveTo(left.right - bounds.left, left.top + left.height / 2 - bounds.top);
    context.lineTo(right.left - bounds.left, right.top + right.height / 2 - bounds.top);
    context.stroke();
  }
}

if (kind === 'match') {
  new ResizeObserver(drawConnections).observe(document.querySelector('.match-board'));
  document.addEventListener('handly-theme-change', drawConnections);
  for (const word of words) {
    word.addEventListener('click', () => {
      words.forEach(button => setPressed(button, button === word && pendingWord !== word));
      pendingWord = pendingWord === word ? null : word;
    });
  }
  for (const picture of pictures) {
    picture.addEventListener('click', () => {
      if (!pendingWord) {
        feedback.textContent = 'Choose a word first.';
        return;
      }
      for (const [word, linkedPicture] of pairs) {
        if (linkedPicture === picture) pairs.delete(word);
      }
      pairs.set(pendingWord, picture);
      setPressed(pendingWord, false);
      pendingWord = null;
      pictures.forEach(button => setPressed(button, [...pairs.values()].includes(button)));
      answer = Object.fromEntries([...pairs].map(([word, image]) => [word.dataset.word, Number(image.dataset.picture)]));
      check.disabled = pairs.size !== words.length;
      feedback.textContent = `${pairs.size} of ${words.length} pairs connected.`;
      drawConnections();
    });
  }
}

if (kind === 'sentence') {
  const order = document.querySelector('#sentence-order');
  const choices = document.querySelector('#picture-choices');
  for (const picture of pictures) {
    picture.addEventListener('click', () => {
      const selected = picture.parentElement === order;
      (selected ? choices : order).append(picture);
      setPressed(picture, !selected);
      picture.focus();
      answer = Array.from(order.children, button => Number(button.dataset.picture));
      check.disabled = answer.length !== pictures.length;
      feedback.textContent = `${answer.length} of ${pictures.length} pictures placed.`;
    });
  }
}

if (kind === 'variation') {
  for (const picture of pictures) {
    picture.addEventListener('click', () => {
      pictures.forEach(button => setPressed(button, button === picture));
      answer = Number(picture.dataset.picture);
      check.disabled = false;
    });
  }
}

const video = document.querySelector('#practice-camera');
const openCamera = document.querySelector('#open-practice-camera');
const closeCamera = document.querySelector('#close-practice-camera');

function stopCamera() {
  cameraRevision++;
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  if (video) {
    video.srcObject = null;
    video.hidden = true;
    closeCamera.hidden = true;
    openCamera.disabled = done;
    check.disabled = true;
  }
}

openCamera?.addEventListener('click', async () => {
  const revision = ++cameraRevision;
  openCamera.disabled = true;
  feedback.textContent = 'Opening camera…';
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera unavailable');
    const camera = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
    if (revision !== cameraRevision) {
      camera.getTracks().forEach(track => track.stop());
      return;
    }
    stream = camera;
    video.srcObject = stream;
    await video.play();
    if (revision !== cameraRevision) return;
    video.hidden = false;
    closeCamera.hidden = false;
    check.disabled = false;
    feedback.textContent = 'Hold the sign in view, then select Check answer.';
  } catch {
    if (revision !== cameraRevision) return;
    stopCamera();
    feedback.textContent = 'Camera unavailable. Allow camera access and open it again.';
  }
});
closeCamera?.addEventListener('click', () => {
  stopCamera();
  feedback.textContent = 'Camera closed.';
});
window.addEventListener('pagehide', stopCamera);

async function cameraAnswer() {
  const frame = document.createElement('canvas');
  frame.width = video.videoWidth;
  frame.height = video.videoHeight;
  if (!frame.width || !frame.height) throw new Error('The camera is still starting. Try again.');
  frame.getContext('2d').drawImage(video, 0, 0);
  feedback.textContent = 'Checking your sign…';
  let result;
  try {
    result = (await getLandmarker()).detect(frame);
  } catch {
    throw new Error('Hand tracking could not start. Check your internet connection and try again.');
  }
  if (!result.landmarks.length) throw new Error('No hands detected. Keep your whole hand in view and try again.');
  const points = entries => entries.map(({ x, y, z }) => ({ x, y, z }));
  return { hands: result.landmarks.map((landmarks, index) => ({
    landmarks: points(landmarks),
    world_landmarks: points(result.worldLandmarks[index]),
  })) };
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (check.disabled || done) return;
  check.disabled = true;
  form.querySelectorAll('[data-picture], [data-word]').forEach(button => { button.disabled = true; });
  if (closeCamera) closeCamera.disabled = true;
  try {
    let submitted = answer;
    if (kind === 'sign') submitted = await cameraAnswer();
    if (kind === 'imitate') submitted = imitationComplete || await practiceImitation();
    const data = new FormData(form);
    data.set('activity', activity);
    data.set('answer', JSON.stringify(submitted));
    const response = await fetch(window.location.href, { method: 'POST', body: data });
    if (response.status === 409) throw new Error('The activity has changed. Refresh to continue.');
    if (!response.ok) throw new Error('Could not check the answer. Please try again.');
    const result = await response.json();
    if (result.correct) {
      done = true;
      feedback.textContent = kind === 'imitate' ? 'Practice complete.' : 'Correct!';
      stopCamera();
      check.hidden = true;
      next.hidden = false;
      next.focus();
    } else {
      feedback.textContent = kind === 'sign'
        ? 'The pose did not match closely enough. Try adjusting your hand shape or angle.'
        : 'Try again. You can change your choices before checking.';
    }
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    if (!done) {
      check.disabled = kind === 'sign' && !stream;
      form.querySelectorAll('[data-picture], [data-word]').forEach(button => { button.disabled = false; });
      if (closeCamera) closeCamera.disabled = false;
    }
  }
});
