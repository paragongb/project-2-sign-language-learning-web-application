const player = document.querySelector('#dictionary-player');
const version = document.querySelector('#dictionary-version');

if (player) {
  function syncPlayerTheme() {
    // The sandbox gives the frame an opaque origin. This message carries only the theme.
    player.contentWindow?.postMessage({
      type: 'handly-theme',
      theme: document.documentElement.dataset.theme,
    }, '*');
  }

  player.addEventListener('load', syncPlayerTheme);
  document.addEventListener('handly-theme-change', syncPlayerTheme);
  syncPlayerTheme();
}

if (version) {
  const videos = JSON.parse(document.querySelector('#dictionary-videos').textContent);
  version.addEventListener('change', () => {
    const widget = videos[Number(version.value)];
    if (widget) player.srcdoc = widget;
  });
}

const dictionaryMenus = [...document.querySelectorAll('.dictionary-menu')];
document.addEventListener('click', event => {
  for (const menu of dictionaryMenus) {
    if (menu.open && !menu.contains(event.target)) menu.open = false;
  }
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  const menu = dictionaryMenus.find(item => item.open);
  if (menu) {
    menu.open = false;
    menu.querySelector('summary').focus();
  }
});
