let landmarkerPromise;

export function getLandmarker() {
  if (!landmarkerPromise) {
    const cdn = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21';
    landmarkerPromise = import(`${cdn}/+esm`)
      .then(async ({ FilesetResolver, HandLandmarker }) => {
        const files = await FilesetResolver.forVisionTasks(`${cdn}/wasm`);
        return HandLandmarker.createFromOptions(files, {
          baseOptions: {
            modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task',
          },
          runningMode: 'IMAGE',
          numHands: 2,
        });
      }).catch(error => {
        landmarkerPromise = null;
        throw error;
      });
  }
  return landmarkerPromise;
}
