import { getVideoLandmarker } from './hand-landmarker.js?v=video-frames';

const model = 'mediapipe-hand-landmarker-float16-v1';
const connections = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8],
  [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16],
  [13, 17], [17, 18], [18, 19], [19, 20], [0, 17]];
const round = value => Math.round(value * 10000) / 10000;
const points = entries => entries.map(({ x, y, z }) => ({ x: round(x), y: round(y), z: round(z) }));

export function motionSequence(video, frames) {
  return { model, width: video.videoWidth, height: video.videoHeight, frames };
}

export function drawSkeleton(canvas, video, hands) {
  const width = video.videoWidth;
  const height = video.videoHeight;
  if (!width || !height) return;
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const context = canvas.getContext('2d');
  context.clearRect(0, 0, width, height);
  context.strokeStyle = '#42e2b5';
  context.fillStyle = 'white';
  context.lineWidth = Math.max(2, width / 260);
  for (const { landmarks } of hands) {
    context.beginPath();
    for (const [a, b] of connections) {
      context.moveTo(landmarks[a].x * width, landmarks[a].y * height);
      context.lineTo(landmarks[b].x * width, landmarks[b].y * height);
    }
    context.stroke();
    for (const { x, y } of landmarks) {
      context.beginPath();
      context.arc(x * width, y * height, Math.max(2, width / 210), 0, 2 * Math.PI);
      context.fill();
    }
  }
}

export function watchVideoFrames(video, signal, onFrame) {
  signal.throwIfAborted();
  const hasVideoCallbacks = typeof video.requestVideoFrameCallback === 'function';
  let callback;
  signal.addEventListener('abort', () => {
    if (hasVideoCallbacks) video.cancelVideoFrameCallback(callback);
    else cancelAnimationFrame(callback);
  }, { once: true });

  function schedule() {
    callback = hasVideoCallbacks ? video.requestVideoFrameCallback(read) : requestAnimationFrame(read);
  }

  function read(timestamp, metadata) {
    if (signal.aborted) return;
    schedule();
    if (video.readyState >= 2) onFrame(metadata?.mediaTime ?? video.currentTime, timestamp);
  }
  schedule();
}

export async function watchMotion(video, signal, onFrame, onError, sampleInterval = 0.065) {
  const detector = await getVideoLandmarker();
  const tracking = new AbortController();
  let lastTime = -Infinity;
  watchVideoFrames(video, AbortSignal.any([signal, tracking.signal]), (seconds, timestamp) => {
    if (video.paused || seconds <= lastTime || seconds - lastTime < sampleInterval) return;
    lastTime = seconds;
    try {
      const result = detector.detectForVideo(video, timestamp);
      const sides = result.handednesses || result.handedness;
      const hands = result.landmarks.map((landmarks, index) => ({
        handedness: sides[index][0].categoryName,
        landmarks: points(landmarks),
        world_landmarks: points(result.worldLandmarks[index]),
      }));
      onFrame(hands, seconds);
    } catch (error) {
      tracking.abort();
      onError(error);
    }
  });
}

export function collectAttempt(video, signal, onFrame) {
  return new Promise((resolve, reject) => {
    const sampling = new AbortController();
    const frames = [];
    let firstFrame;
    let timer;

    function finish(error) {
      clearTimeout(timer);
      sampling.abort();
      signal.removeEventListener('abort', cancel);
      if (error) reject(error);
      else if (frames.length < 6) reject(new Error('Keep your hands in view while performing the sign.'));
      else resolve(motionSequence(video, frames));
    }

    function cancel() { finish(signal.reason); }
    if (signal.aborted) {
      cancel();
      return;
    }
    signal.addEventListener('abort', cancel, { once: true });
    watchMotion(video, sampling.signal, (hands, seconds) => {
      firstFrame ??= seconds;
      onFrame(hands);
      if (hands.length) frames.push({ time: Math.round((seconds - firstFrame) * 1000), hands });
    }, finish).then(() => {
      if (!sampling.signal.aborted) timer = setTimeout(() => finish(), 3000);
    }).catch(finish);
  });
}
