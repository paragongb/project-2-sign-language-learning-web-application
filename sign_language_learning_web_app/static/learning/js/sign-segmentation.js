const pauseSeconds = 0.35;
const missingHandSeconds = 0.25;
const maxSignSeconds = 3.8;
const minFrames = 6;
const movementLandmarks = [0, 4, 8, 12, 16, 20];

function hasMovement(anchor, hands) {
  return hands.some(hand => {
    const previous = anchor.find(candidate => candidate.handedness === hand.handedness);
    if (!previous) return false;
    const wrist = hand.landmarks[0];
    const middle = hand.landmarks[9];
    const palm = Math.max(0.02, Math.hypot(wrist.x - middle.x, wrist.y - middle.y));
    const distance = movementLandmarks.reduce((total, index) => {
      const before = previous.landmarks[index];
      const after = hand.landmarks[index];
      return total + Math.hypot(after.x - before.x, after.y - before.y, after.z - before.z);
    }, 0);
    return distance / (movementLandmarks.length * palm) >= 0.12;
  });
}

export function createSignSegmenter(onSign, onMotion) {
  let anchor = [];
  let preRoll = [];
  let frames = [];
  let lastMotion;
  let lastSeen;
  let waitForPause = false;

  function finish() {
    // Keep the movement, a small tail, and enough tracked frames for fast signs.
    const samples = [];
    let tracked = 0;
    for (const frame of frames) {
      if (tracked >= minFrames && frame.seconds - lastMotion > 0.12) break;
      samples.push(frame);
      if (frame.hands.length) tracked++;
    }
    while (samples.length && !samples.at(-1).hands.length) samples.pop();
    frames = [];
    if (tracked < minFrames) return;
    const start = samples[0].seconds;
    onSign(samples.map(({ seconds, hands }) => ({ time: Math.round((seconds - start) * 1000), hands })));
  }

  return (hands, seconds) => {
    const frame = { hands, seconds };
    if (!hands.length) {
      if (lastSeen === undefined) return;
      if (seconds - lastSeen >= missingHandSeconds) {
        if (frames.length) finish();
        anchor = preRoll = [];
        lastSeen = undefined;
        waitForPause = false;
      } else if (frames.length) {
        frames.push(frame);
      }
      return;
    }

    lastSeen = seconds;
    const moved = hasMovement(anchor, hands);
    if (moved || hands.length !== anchor.length || hands.some(hand =>
      !anchor.some(previous => previous.handedness === hand.handedness))) {
      anchor = hands;
    }
    if (moved) {
      lastMotion = seconds;
      if (!waitForPause) onMotion?.();
    }

    if (waitForPause) {
      if (seconds - lastMotion >= pauseSeconds) {
        waitForPause = false;
        preRoll = [frame];
      }
    } else if (frames.length) {
      frames.push(frame);
      const paused = seconds - lastMotion >= pauseSeconds;
      if (paused || seconds - frames[0].seconds >= maxSignSeconds) {
        finish();
        waitForPause = !paused;
        preRoll = paused ? [frame] : [];
      }
    } else if (moved) {
      frames = [...preRoll, frame];
      preRoll = [];
    } else {
      preRoll.push(frame);
      if (preRoll.length > 2) preRoll.shift();
    }
  };
}
