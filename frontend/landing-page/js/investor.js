/**
 * AJO INVESTOR THESIS & ARCHITECTURE DRAWER
 * Restrained investor view presenting architectural foundations and technical thesis
 */

(function () {
  'use strict';

  function initInvestorDrawer() {
    const drawerBackdrop = document.getElementById('investor-drawer');
    const openBtns = document.querySelectorAll('[data-open-investor-drawer]');
    const closeBtns = document.querySelectorAll('[data-close-investor-drawer]');

    if (!drawerBackdrop) return;

    function openDrawer() {
      drawerBackdrop.classList.add('is-active');
      document.body.style.overflow = 'hidden';
    }

    function closeDrawer() {
      drawerBackdrop.classList.remove('is-active');
      document.body.style.overflow = '';
    }

    openBtns.forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        openDrawer();
      });
    });

    closeBtns.forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        closeDrawer();
      });
    });

    drawerBackdrop.addEventListener('click', (e) => {
      if (e.target === drawerBackdrop) {
        closeDrawer();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && drawerBackdrop.classList.contains('is-active')) {
        closeDrawer();
      }
    });
  }

  document.addEventListener('DOMContentLoaded', initInvestorDrawer);
})();
