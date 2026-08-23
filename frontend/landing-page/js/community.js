/**
 * AJO EARLY COMMUNITY ACCESS CONTROLLER
 * Handles early access registration modal, validation, and confirmation
 */

(function () {
  'use strict';

  function initCommunityModal() {
    const modalBackdrop = document.getElementById('community-modal');
    const openBtns = document.querySelectorAll('[data-open-community-modal]');
    const closeBtns = document.querySelectorAll('[data-close-community-modal]');
    const form = document.getElementById('community-registration-form');
    const formView = document.getElementById('community-form-view');
    const successView = document.getElementById('community-success-view');
    const toast = document.getElementById('toast-notification');
    const toastMsg = document.getElementById('toast-message');

    if (!modalBackdrop) return;

    function openModal() {
      modalBackdrop.classList.add('is-active');
      document.body.style.overflow = 'hidden';
    }

    function closeModal() {
      modalBackdrop.classList.remove('is-active');
      document.body.style.overflow = '';
      setTimeout(() => {
        if (formView && successView) {
          formView.style.display = 'block';
          successView.style.display = 'none';
        }
      }, 300);
    }

    function showToast(message) {
      if (!toast) return;
      if (toastMsg) toastMsg.textContent = message;
      toast.classList.add('is-visible');
      setTimeout(() => {
        toast.classList.remove('is-visible');
      }, 4000);
    }

    openBtns.forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        openModal();
      });
    });

    closeBtns.forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        closeModal();
      });
    });

    modalBackdrop.addEventListener('click', (e) => {
      if (e.target === modalBackdrop) {
        closeModal();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && modalBackdrop.classList.contains('is-active')) {
        closeModal();
      }
    });

    if (form) {
      form.addEventListener('submit', (e) => {
        e.preventDefault();

        const nameInput = document.getElementById('community-name');
        const emailInput = document.getElementById('community-email');
        const phoneInput = document.getElementById('community-phone');
        const roleSelect = document.getElementById('community-role');

        const name = nameInput ? nameInput.value.trim() : '';
        const email = emailInput ? emailInput.value.trim() : '';
        const phone = phoneInput ? phoneInput.value.trim() : '';
        const role = roleSelect ? roleSelect.value : 'organizer';

        if (!name || !email || !phone) {
          alert('Please provide your name, email, and phone number to request early access.');
          return;
        }

        // Save entry locally
        const entry = {
          name,
          email,
          phone,
          role,
          registeredAt: new Date().toISOString()
        };

        try {
          const existing = JSON.parse(localStorage.getItem('ajo_early_community') || '[]');
          existing.push(entry);
          localStorage.setItem('ajo_early_community', JSON.stringify(existing));
        } catch (err) {
          console.warn('LocalStorage save error:', err);
        }

        // Switch to success view
        if (formView && successView) {
          formView.style.display = 'none';
          successView.style.display = 'block';
        }

        showToast(`Welcome to Ajo, ${name}! Your early community spot is reserved.`);
        form.reset();
      });
    }
  }

  document.addEventListener('DOMContentLoaded', initCommunityModal);
})();
