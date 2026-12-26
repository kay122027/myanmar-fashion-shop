const header = document.querySelector('.site-header');
const menu = header.querySelector('.menu-toggle');
const nav = header.querySelector('#primary-nav');
const search = header.querySelector('#site-search');
const searchToggle = header.querySelector('.search-toggle');
const popovers = header.querySelectorAll('details');

function setMenu(open) {
  menu.setAttribute('aria-expanded', String(open));
  nav.classList.toggle('is-open', open);
}

function setSearch(open) {
  search.hidden = !open;
  searchToggle.setAttribute('aria-expanded', String(open));
  if (open) search.querySelector('input').focus();
}

menu.addEventListener('click', () => setMenu(!nav.classList.contains('is-open')));
searchToggle.addEventListener('click', () => setSearch(search.hidden));
search.querySelector('.close-search').addEventListener('click', () => {
  setSearch(false);
  searchToggle.focus();
});

function closeOutside(target) {
  for (const panel of popovers) {
    if (!panel.contains(target)) panel.open = false;
  }
  if (!menu.contains(target) && !nav.contains(target)) setMenu(false);
  if (!search.contains(target) && !searchToggle.contains(target)) setSearch(false);
}

document.addEventListener('click', event => closeOutside(event.target));
document.addEventListener('focusin', event => closeOutside(event.target));
header.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  const opened = header.querySelector('details[open]');
  if (opened) {
    opened.open = false;
    opened.querySelector('summary').focus();
  } else if (!search.hidden) {
    setSearch(false);
    searchToggle.focus();
  } else if (nav.classList.contains('is-open')) {
    setMenu(false);
    menu.focus();
  }
});

// Keep the active category visible when the row scrolls horizontally on phones.
const activeFilter = document.querySelector('.filters [aria-current]');
if (activeFilter) {
  const row = activeFilter.parentElement;
  row.scrollLeft = activeFilter.offsetLeft - row.offsetLeft - (row.clientWidth - activeFilter.offsetWidth) / 2;
}

const campaign = document.querySelector('.campaign');
if (campaign) {
  const slides = campaign.querySelectorAll('.campaign-slide');
  let index = 0;
  function step(amount) {
    slides[index].hidden = true;
    index = (index + amount + slides.length) % slides.length;
    slides[index].hidden = false;
    campaign.querySelector('.slide-page').textContent = String(index + 1).padStart(2, '0');
    campaign.querySelector('.slide-track span').style.transform = 'translateX(' + index * 100 + '%)';
  }
  campaign.querySelectorAll('[data-step]').forEach(button => {
    button.addEventListener('click', () => step(Number(button.dataset.step)));
  });
  let startX, startY;
  campaign.addEventListener('touchstart', ({touches}) => {
    startX = touches[0].clientX;
    startY = touches[0].clientY;
  }, {passive: true});
  campaign.addEventListener('touchend', ({changedTouches}) => {
    const dx = changedTouches[0].clientX - startX;
    const dy = changedTouches[0].clientY - startY;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) step(dx < 0 ? 1 : -1);
  });
}
