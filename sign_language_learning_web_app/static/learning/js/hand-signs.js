import { getLandmarker } from './hand-landmarker.js';

const app = document.querySelector('#hand-sign-app');
const video = document.querySelector('#camera');
const canvas = document.querySelector('#sign-preview');
const empty = document.querySelector('#preview-empty');
const status = document.querySelector('#capture-status');
const snap = document.querySelector('#snap');
const stopButton = document.querySelector('#stop-camera');
const save = document.querySelector('#save-sign');
const upload = document.querySelector('#image-upload');
const form = document.querySelector('#sign-form');
const connections = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[17,18],[18,19],[19,20],[0,17]];
let stream = null;
let imageBlob = null;
let landmarkData = null;
let processing = false;

function closeCamera() {
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  video.srcObject = null;
  video.hidden = true;
  snap.disabled = true;
  stopButton.hidden = true;
  if (!imageBlob) empty.hidden = false;
}

function clearSample() {
  imageBlob = null;
  landmarkData = null;
  save.disabled = true;
}

async function processImage(blob) {
  if (processing) return;
  processing = true;
  clearSample();
  status.textContent = 'Detecting hand landmarks…';
  try {
    const bitmap = await createImageBitmap(blob, { imageOrientation: 'from-image' });
    const maxDimension = 1920;
    const scale = Math.min(1, maxDimension / Math.max(bitmap.width, bitmap.height));
    const original = document.createElement('canvas');
    original.width = Math.round(bitmap.width * scale);
    original.height = Math.round(bitmap.height * scale);
    original.getContext('2d').drawImage(bitmap, 0, 0, original.width, original.height);
    bitmap.close();
    const detector = await getLandmarker();
    const result = detector.detect(original);
    canvas.width = original.width;
    canvas.height = original.height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(original, 0, 0);
    canvas.hidden = false;
    empty.hidden = true;
    if (!result.landmarks.length) {
      status.textContent = 'No hand detected. Try a clearer picture with your hand fully visible.';
      return;
    }
    for (const points of result.landmarks) {
      ctx.strokeStyle = '#42e2b5'; ctx.fillStyle = '#ffffff';
      ctx.lineWidth = Math.max(2, canvas.width / 300);
      for (const [a, b] of connections) {
        ctx.beginPath(); ctx.moveTo(points[a].x * canvas.width, points[a].y * canvas.height);
        ctx.lineTo(points[b].x * canvas.width, points[b].y * canvas.height); ctx.stroke();
      }
      for (const point of points) {
        ctx.beginPath(); ctx.arc(point.x * canvas.width, point.y * canvas.height, Math.max(3, canvas.width / 180), 0, Math.PI * 2); ctx.fill();
      }
    }
    imageBlob = await new Promise(resolve => original.toBlob(resolve, 'image/jpeg', .92));
    if (!imageBlob) throw new Error('Unable to prepare image');
    landmarkData = {
      model: 'mediapipe-hand-landmarker-float16-v1',
      image_width: original.width, image_height: original.height,
      hands: result.landmarks.map((points, index) => ({
        handedness: result.handednesses[index][0].categoryName,
        handedness_score: result.handednesses[index][0].score,
        landmarks: points.map(({x, y, z}) => ({x, y, z})),
        world_landmarks: result.worldLandmarks[index].map(({x, y, z}) => ({x, y, z})),
      })),
    };
    save.disabled = false;
    status.textContent = `${result.landmarks.length} hand(s) detected. Check the points and save your sample.`;
  } catch (error) {
    console.error(error);
    status.textContent = 'Could not process the image. Check your internet connection and try again.';
  } finally { processing = false; }
}

document.querySelector('#start-camera').addEventListener('click', async () => {
  if (processing) return;
  closeCamera(); clearSample(); canvas.hidden = true; empty.hidden = true;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera unavailable');
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
    video.srcObject = stream; video.hidden = false; await video.play();
    snap.disabled = false; stopButton.hidden = false;
    status.textContent = 'Position your hand in view, then press Space or Take picture.';
  } catch (error) {
    closeCamera(); status.textContent = 'Camera unavailable. Allow camera access and try again, or upload a picture.';
  }
});

snap.addEventListener('click', () => {
  if (!stream || !video.videoWidth || processing) return;
  const frame = document.createElement('canvas'); frame.width = video.videoWidth; frame.height = video.videoHeight;
  frame.getContext('2d').drawImage(video, 0, 0); closeCamera();
  frame.toBlob(blob => { if (blob) processImage(blob); }, 'image/jpeg', .92);
});
stopButton.addEventListener('click', closeCamera);
document.addEventListener('keydown', event => {
  if (event.code === 'Space' && stream && !event.repeat && !/^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(document.activeElement.tagName) && !document.activeElement.isContentEditable) {
    event.preventDefault(); snap.click();
  }
});
upload.addEventListener('change', () => {
  const file = upload.files[0]; if (!file || processing) return;
  closeCamera();
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 10 * 1024 * 1024) {
    clearSample(); status.textContent = 'Choose a JPEG, PNG, or WebP image under 10 MB.'; upload.value = ''; return;
  }
  processImage(file); upload.value = '';
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!imageBlob || !landmarkData || !form.reportValidity()) return;
  save.disabled = true;
  const data = new FormData();
  data.append('label', document.querySelector('#sign-label').value.trim());
  data.append('image', imageBlob, 'hand-sign.jpg');
  data.append('landmarks', JSON.stringify(landmarkData));
  try {
    const response = await fetch(app.dataset.saveUrl, { method: 'POST', body: data, headers: { 'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not save sample.');
    window.location.reload();
  } catch (error) { status.textContent = error.message; save.disabled = false; }
});
window.addEventListener('pagehide', closeCamera);
