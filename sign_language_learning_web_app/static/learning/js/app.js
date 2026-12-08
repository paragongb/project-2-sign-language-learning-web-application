const navToggle = document.querySelector('[data-nav-toggle]');
const mainNav = document.querySelector('[data-main-nav]');

function setNavigationOpen(isOpen) {
  mainNav.classList.toggle('is-open', isOpen);
  navToggle.setAttribute('aria-expanded', String(isOpen));
  navToggle.setAttribute('aria-label', isOpen ? 'Close navigation' : 'Open navigation');
}

navToggle?.addEventListener('click', event => {
  const isOpen = !mainNav.classList.contains('is-open');
  setNavigationOpen(isOpen);
  if (isOpen && event.detail === 0) mainNav.querySelector('a')?.focus();
});

mainNav?.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !mainNav.classList.contains('is-open')) return;
  setNavigationOpen(false);
  navToggle.focus();
});
