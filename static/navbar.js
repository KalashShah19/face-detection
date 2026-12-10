/**
 * Shared mobile navbar hamburger toggle & logout handling.
 */
(function () {
  function initNavbar() {
    const navToggle = document.querySelector('#nav-toggle');
    const navLinks = document.querySelector('#nav-links');
    if (navToggle && navLinks) {
      navToggle.addEventListener('click', function (e) {
        e.stopPropagation();
        const isOpen = navLinks.classList.toggle('open');
        navToggle.classList.toggle('open', isOpen);
        navToggle.setAttribute('aria-expanded', isOpen);
      });

      // Close menu when clicking outside
      document.addEventListener('click', function (e) {
        if (!e.target.closest('.navbar') && navLinks.classList.contains('open')) {
          navLinks.classList.remove('open');
          navToggle.classList.remove('open');
          navToggle.setAttribute('aria-expanded', 'false');
        }
      });

      // Close menu when clicking a link
      navLinks.querySelectorAll('a:not(.nav-mobile-logout)').forEach(function (a) {
        a.addEventListener('click', function () {
          navLinks.classList.remove('open');
          navToggle.classList.remove('open');
          navToggle.setAttribute('aria-expanded', 'false');
        });
      });
    }

    // Attach logout handling to all logout links (desktop + mobile)
    const logoutLinks = document.querySelectorAll('#logout-link, .nav-mobile-logout');
    logoutLinks.forEach(function (link) {
      link.addEventListener('click', async function (e) {
        e.preventDefault();
        try {
          await fetch('/api/auth/logout', { method: 'POST' });
        } catch (_) {}
        window.location.href = '/login.html';
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initNavbar);
  } else {
    initNavbar();
  }
})();
