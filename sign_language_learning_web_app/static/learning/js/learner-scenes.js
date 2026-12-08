const surface = document.querySelector('[data-learner-scene]');

function handOutline(path) {
  path.moveTo(-.55, -1.88);
  path.bezierCurveTo(-.58, -1.44, -.63, -1.12, -.86, -.84);
  path.lineTo(-1.52, -.05);
  path.bezierCurveTo(-1.83, .34, -1.39, .70, -1.09, .43);
  path.lineTo(-.75, .12);
  path.bezierCurveTo(-.65, .03, -.55, .10, -.58, .27);
  path.lineTo(-.87, 1.89);
  path.bezierCurveTo(-.94, 2.34, -.43, 2.44, -.36, 2.00);
  path.lineTo(-.13, .99);
  path.bezierCurveTo(-.11, .92, -.06, .93, -.06, 1.02);
  path.lineTo(-.10, 2.42);
  path.bezierCurveTo(-.11, 2.86, .41, 2.86, .42, 2.42);
  path.lineTo(.43, 1.11);
  path.bezierCurveTo(.44, 1.04, .50, 1.04, .51, 1.12);
  path.lineTo(.68, 2.21);
  path.bezierCurveTo(.75, 2.63, 1.22, 2.52, 1.15, 2.12);
  path.lineTo(.99, .91);
  path.bezierCurveTo(.99, .84, 1.04, .82, 1.07, .90);
  path.lineTo(1.29, 1.64);
  path.bezierCurveTo(1.41, 1.99, 1.83, 1.83, 1.73, 1.49);
  path.lineTo(1.43, .37);
  path.bezierCurveTo(1.38, -.13, 1.43, -.62, 1.09, -1.08);
  path.bezierCurveTo(.89, -1.37, .87, -1.69, .88, -1.88);
  path.bezierCurveTo(.55, -2.10, -.25, -2.10, -.55, -1.88);
  path.closePath();
  return path;
}

function drawHandFallback() {
  const canvas = surface.querySelector('.hand-fallback');
  const ctx = canvas?.getContext('2d');
  if (!ctx || typeof Path2D === 'undefined') return;
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.rotate(.16);
  ctx.scale(70, -70);
  ctx.translate(0, -.29);
  const path = handOutline(new Path2D());
  const light = ctx.createLinearGradient(-1.8, 2.7, 2.1, -2);
  light.addColorStop(0, '#fff8e2');
  light.addColorStop(.48, '#d5d9ee');
  light.addColorStop(1, '#697ab9');
  ctx.shadowColor = '#110829';
  ctx.shadowBlur = 22;
  ctx.fillStyle = light;
  ctx.fill(path);
}

function metallic(THREE, color, roughness = .32) {
  return new THREE.MeshStandardMaterial({ color, roughness, metalness: .12 });
}

function createHand(THREE) {
  const object = new THREE.Group();
  const shape = handOutline(new THREE.Shape());
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: .28, bevelEnabled: true, bevelThickness: .13,
    bevelSize: .11, bevelSegments: 5, curveSegments: 14,
  });
  geometry.translate(0, -.29, -.14);
  const solid = new THREE.Mesh(geometry, metallic(THREE, 0xe1e1ed));
  object.add(solid);

  const skeleton = new THREE.Group();
  const points = [
    [.12, -1.68, .00], [-.51, -.69, .08], [-.83, -.38, .10], [-1.12, -.09, .11], [-1.42, .22, .10],
    [-.33, .63, .04], [-.45, 1.17, .02], [-.53, 1.63, .01], [-.59, 2.09, 0],
    [.18, .72, .10], [.18, 1.40, .08], [.18, 1.99, .05], [.17, 2.53, 0],
    [.68, .63, .02], [.78, 1.21, .02], [.85, 1.72, 0], [.93, 2.30, -.02],
    [1.05, .39, -.05], [1.23, .89, -.04], [1.36, 1.32, -.05], [1.49, 1.64, -.06],
  ].map(([x, y, z]) => new THREE.Vector3(x, y - .29, z));
  const edges = [
    [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20], [17, 0],
  ];
  const nodeMaterial = metallic(THREE, 0xf6ea64);
  const edgeMaterial = metallic(THREE, 0x9ab1ed);
  const sphere = new THREE.SphereGeometry(.085, 18, 12);
  for (const point of points) {
    const node = new THREE.Mesh(sphere, nodeMaterial);
    node.position.copy(point);
    skeleton.add(node);
  }
  for (const [a, b] of edges) {
    const direction = points[b].clone().sub(points[a]);
    const link = new THREE.Mesh(new THREE.CylinderGeometry(.025, .025, direction.length(), 8), edgeMaterial);
    link.position.copy(points[a]).lerp(points[b], .5);
    link.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    skeleton.add(link);
  }
  skeleton.visible = false;
  object.add(skeleton);
  return { object, solid, skeleton };
}

function addOrbits(THREE, scene) {
  for (const [radius, stretch, angle, color, opacity] of [
    [2.24, .64, -.52, 0xd1afff, .54],
    [2.18, .67, .64, 0xc7bcff, .29],
  ]) {
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(radius, .008, 8, 96),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity }),
    );
    ring.scale.y = stretch;
    ring.rotation.z = angle;
    ring.position.z = -.65;
    scene.add(ring);
  }
  for (const [x, y, z, radius, color] of [
    [-1.91, 1.36, .08, .12, 0xd5ed80],
    [1.78, -.90, .35, .15, 0xd9ef92],
    [1.83, 1.38, -.1, .07, 0xefc7ff],
    [-1.94, -.98, .24, .08, 0xf0a890],
    [.87, -1.97, -.40, .06, 0xc0acf9],
  ]) {
    const bead = new THREE.Mesh(new THREE.SphereGeometry(radius, 16, 12), metallic(THREE, color));
    bead.position.set(x, y, z);
    scene.add(bead);
  }
}

function createLessonObject(THREE) {
  const object = new THREE.Group();
  const geometry = new THREE.BoxGeometry(2.45, .38, 1.4, 1, 1, 1);
  for (const [x, y, z, turn, tone] of [
    [-.45, -.55, .22, -.12, 0x2343a7],
    [.0, -.1, .0, .16, 0x9db3ff],
    [.38, .35, -.14, -.05, 0xf6ea64],
  ]) {
    const block = new THREE.Mesh(geometry, metallic(THREE, tone));
    block.position.set(x, y, z);
    block.rotation.y = turn;
    object.add(block);
  }
  const marker = new THREE.Mesh(new THREE.TorusGeometry(.27, .065, 12, 36), metallic(THREE, 0x2343a7));
  marker.position.set(.63, .96, -.12);
  marker.rotation.x = .24;
  object.add(marker);
  return object;
}

function showScene(THREE) {
  const handScene = surface.dataset.learnerScene === 'hand';
  const canvas = surface.querySelector('[data-scene-canvas]');
  const stage = surface.matches('[data-scene-stage]') ? surface : surface.querySelector('[data-scene-stage]');
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = handScene ? 1.3 : 1.14;
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-3, 3, 3, -3, .1, 30);
  camera.position.set(0, handScene ? 0 : 2.8, 9);
  camera.lookAt(0, 0, 0);
  scene.add(new THREE.HemisphereLight(0xf7eaff, 0x7055a9, 2.3));
  const key = new THREE.DirectionalLight(0xffeddc, 2.6);
  key.position.set(-3, 4, 5);
  const side = new THREE.DirectionalLight(0x9da2ff, 1.0);
  side.position.set(4, 1, -2);
  scene.add(key, side);

  const hand = handScene ? createHand(THREE) : null;
  const object = hand?.object || createLessonObject(THREE);
  scene.add(object);
  if (handScene) addOrbits(THREE, scene);
  const start = handScene ? { x: -.09, y: -.34, z: -.20 } : { x: .24, y: -.37, z: -.16 };
  const target = { ...start };
  object.rotation.set(start.x, start.y, start.z);
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  let frame = 0;

  function render() {
    frame = 0;
    let moving = false;
    for (const axis of ['x', 'y', 'z']) {
      const remaining = target[axis] - object.rotation[axis];
      if (reducedMotion.matches || Math.abs(remaining) < .002) object.rotation[axis] = target[axis];
      else {
        object.rotation[axis] += remaining * .2;
        moving = true;
      }
    }
    renderer.render(scene, camera);
    if (moving) schedule();
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(render);
  }

  function resize() {
    const { width, height } = stage.getBoundingClientRect();
    if (!width || !height) return;
    const aspect = width / height;
    const halfHeight = handScene ? Math.max(2.6, 2.5 / aspect) : Math.max(1.35, 2.25 / aspect);
    camera.top = halfHeight;
    camera.bottom = -halfHeight;
    camera.left = -halfHeight * aspect;
    camera.right = halfHeight * aspect;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    schedule();
  }

  canvas.hidden = false;
  surface.classList.add('scene-ready');
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(stage);
  resize();
  canvas.addEventListener('webglcontextlost', () => {
    cancelAnimationFrame(frame);
    resizeObserver.disconnect();
    canvas.hidden = true;
    surface.classList.remove('scene-ready');
    surface.querySelectorAll('[data-scene-controls], [data-scene-hint]').forEach(node => { node.hidden = true; });
  });

  if (!hand) return;
  surface.querySelectorAll('[data-scene-controls], [data-scene-hint]').forEach(node => { node.hidden = false; });
  const modeButtons = surface.querySelectorAll('[data-hand-mode]');
  for (const button of modeButtons) button.addEventListener('click', () => {
    const landmarks = button.dataset.handMode === 'landmarks';
    hand.solid.visible = !landmarks;
    hand.skeleton.visible = landmarks;
    for (const modeButton of modeButtons) modeButton.setAttribute('aria-pressed', String(modeButton === button));
    schedule();
  });
  for (const button of surface.querySelectorAll('[data-hand-turn]')) button.addEventListener('click', () => {
    target.y += Number(button.dataset.handTurn) * .34;
    schedule();
  });
  surface.querySelector('[data-hand-reset]').addEventListener('click', () => {
    Object.assign(target, start);
    schedule();
  });

  let drag;
  canvas.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) return;
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add('is-dragging');
  });
  canvas.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId) return;
    target.y += (event.clientX - drag.x) * .012;
    target.x = THREE.MathUtils.clamp(target.x + (event.clientY - drag.y) * .012, -1.05, 1.05);
    drag.x = event.clientX;
    drag.y = event.clientY;
    schedule();
  });
  canvas.addEventListener('lostpointercapture', () => {
    drag = null;
    canvas.classList.remove('is-dragging');
  });
}

function loadScene() {
  if (surface.dataset.learnerScene === 'hand') drawHandFallback();
  if ('WebGL2RenderingContext' in window) {
    import('https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js')
      .then(showScene).catch(() => { /* The page keeps its illustrated fallback. */ });
  }
}

if (surface) {
  const disclosure = surface.closest('[data-scene-disclosure]');
  if (!disclosure || disclosure.open) loadScene();
  else disclosure.addEventListener('toggle', () => {
    if (disclosure.open) loadScene();
  }, { once: true });
}
