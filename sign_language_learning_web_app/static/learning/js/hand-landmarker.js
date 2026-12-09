let landmarkerPromise;

export function getVideoLandmarker() {
  if (!landmarkerPromise) {
    const cdn = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21';
    landmarkerPromise = import(`${cdn}/+esm`)
      .then(async ({ FilesetResolver, HandLandmarker }) => {
        const files = await FilesetResolver.forVisionTasks(`${cdn}/wasm`);
        const detector = await HandLandmarker.createFromOptions(files, {
          baseOptions: {
            modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task',
          },
          runningMode: 'VIDEO',
          numHands: 2,
        });
        try {
          await detector.setOptions({ runningMode: 'VIDEO' });
        } catch (error) {
          detector.close();
          throw error;
        }
        return detector;
      }).catch(error => {
        landmarkerPromise = null;
        throw error;
      });
  }
  return landmarkerPromise;
}
