let widgetHost;

window.addEventListener('message', event => {
  if (event.source !== window.parent || event.data?.type !== 'handly-theme') return;
  const { theme } = event.data;
  if (theme !== 'light' && theme !== 'dark') return;
  document.documentElement.dataset.theme = theme;
  if (widgetHost) widgetHost.dataset.sdTheme = theme;
});

function playYouTube(container, id) {
  if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return;
  const url = new URL(`https://www.youtube-nocookie.com/embed/${id}`);
  url.search = new URLSearchParams({ autoplay: '1', mute: '1', loop: '1', playlist: id, playsinline: '1' });
  const player = document.createElement('iframe');
  player.title = 'Sign video';
  player.allow = 'autoplay; fullscreen';
  player.allowFullscreen = true;
  player.referrerPolicy = 'strict-origin-when-cross-origin';
  player.src = url;
  player.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;border:0';
  container.replaceChildren(player);
}

function preparePlayer() {
  for (const host of document.body.children) {
    const root = host.shadowRoot || host;
    const card = root.querySelector('.sde');
    const media = card?.querySelector('.sde-media');
    if (!media) continue;

    widgetHost = host;
    const theme = document.documentElement.dataset.theme;
    if (theme) host.dataset.sdTheme = theme;
    host.style.height = '100%';
    Object.assign(card.style, {
      height: '100%', boxSizing: 'border-box',
      margin: '0', minWidth: '0', maxWidth: 'none',
    });
    // The video is absolutely positioned inside a nested media container.
    // Give that container space through its immediate parent, not the outer widget.
    const layout = media.parentElement;
    Object.assign(layout.style, {
      display: 'flex', flexDirection: 'column', height: '100%', boxSizing: 'border-box',
    });
    for (const section of layout.children) {
      if (section !== media) Object.assign(section.style, { flexShrink: '0', padding: '6px 10px' });
    }
    Object.assign(media.style, { flex: '1 1 0', height: 'auto', minHeight: '96px', paddingBottom: '0' });

    const video = media.querySelector('video');
    if (video) {
      video.muted = true;
      video.loop = true;
      video.autoplay = true;
      const loop = card.querySelector('[data-sd-loop]');
      loop?.setAttribute('aria-pressed', 'true');
      loop?.classList.add('is-on');
      video.play()?.catch(() => {
        // If autoplay is blocked, the widget's Play button remains available.
      });
    } else {
      const youtube = media.matches('[data-sd-yt]') ? media : media.querySelector('[data-sd-yt]');
      if (youtube) playYouTube(youtube, youtube.dataset.sdYt);
    }
    return true;
  }
  return false;
}

if (!preparePlayer()) {
  const observer = new MutationObserver(() => {
    if (preparePlayer()) observer.disconnect();
  });
  observer.observe(document.body, { childList: true });
}
