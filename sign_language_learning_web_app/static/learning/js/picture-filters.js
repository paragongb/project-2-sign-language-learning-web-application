const pictureFilters = document.querySelector('#picture-filters');
const pictureSearch = document.querySelector('#picture-search');
const pictureSort = document.querySelector('#picture-sort');
const sampleGrid = document.querySelector('#sample-grid');
const filterStatus = document.querySelector('#picture-filter-status');
let filterTimer;
let filterRequest;
let filterVersion = 0;

async function updatePictures() {
  const version = ++filterVersion;
  filterRequest?.abort();
  filterRequest = new AbortController();
  const url = new URL(pictureFilters.action || window.location.pathname, window.location.origin);
  const query = pictureSearch.value.trim();
  if (query) url.searchParams.set('q', query);
  if (pictureSort.value !== 'newest') url.searchParams.set('sort', pictureSort.value);
  sampleGrid.setAttribute('aria-busy', 'true');
  try {
    const response = await fetch(url, { signal: filterRequest.signal, headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    if (!response.ok) throw new Error('Unable to load saved pictures.');
    const documentCopy = new DOMParser().parseFromString(await response.text(), 'text/html');
    const updatedGrid = documentCopy.querySelector('#sample-grid');
    if (!updatedGrid) throw new Error('Unable to load saved pictures.');
    if (version !== filterVersion) return;
    sampleGrid.replaceChildren(...updatedGrid.childNodes);
    history.replaceState(null, '', url);
    filterStatus.hidden = true;
  } catch (error) {
    if (error.name !== 'AbortError' && version === filterVersion) {
      filterStatus.textContent = 'Could not update saved pictures. Please try again.';
      filterStatus.hidden = false;
    }
  } finally {
    if (version === filterVersion) sampleGrid.removeAttribute('aria-busy');
  }
}

pictureSearch.addEventListener('input', () => {
  clearTimeout(filterTimer);
  filterRequest?.abort();
  ++filterVersion;
  filterTimer = setTimeout(updatePictures, 250);
});
pictureSort.addEventListener('change', () => {
  clearTimeout(filterTimer);
  updatePictures();
});
pictureFilters.addEventListener('submit', event => {
  event.preventDefault();
  clearTimeout(filterTimer);
  updatePictures();
});
