document.addEventListener('DOMContentLoaded', () => {
  const search = document.getElementById('searchInput');
  const filter = document.getElementById('categoryFilter');
  const cards = [...document.querySelectorAll('.directory-card')];
  function updateCards() {
    const term = (search?.value || '').toLowerCase();
    const category = filter?.value || 'all';
    cards.forEach(card => {
      const matchesText = card.textContent.toLowerCase().includes(term);
      const matchesCategory = category === 'all' || card.dataset.category === category;
      card.hidden = !(matchesText && matchesCategory);
    });
  }
  search?.addEventListener('input', updateCards);
  filter?.addEventListener('change', updateCards);
  const dateInput = document.querySelector('input[type="date"]');
  if (dateInput) dateInput.min = new Date().toISOString().split('T')[0];
});