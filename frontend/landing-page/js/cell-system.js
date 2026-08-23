/**
 * AJO CELL SYSTEM ENGINE
 * Implements the signature cell state machine and multi-scale inspection
 */

(function () {
  'use strict';

  // State metadata dictionary
  const STATE_DEFINITIONS = {
    unfilled: {
      name: 'Unfilled',
      badgeClass: 'badge-dudu',
      description: 'Empty structural outline. No completed contribution has occurred yet.',
      meaning: 'Pending schedule initialization or upcoming cycle.',
      actionRequired: 'Awaiting member payment window opening.',
      structure: 'Hollow geometric perimeter'
    },
    due: {
      name: 'Due',
      badgeClass: 'badge-pupa',
      description: 'Partial interior mass. The commitment is approaching its cycle deadline.',
      meaning: 'Active obligation open for payment within grace window.',
      actionRequired: 'Payment due before cycle cutoff.',
      structure: '50% baseline mass fill'
    },
    complete: {
      name: 'Complete',
      badgeClass: 'badge-dudu',
      description: 'Full interior solid mass. The commitment has been verified and settled.',
      meaning: 'Double-entry ledger entry verified and credited.',
      actionRequired: 'None — obligation fully settled.',
      structure: '100% solid geometric mass'
    },
    pending: {
      name: 'Pending',
      badgeClass: 'badge-pupa',
      description: 'Solid visual mass with an unsettled perimeter boundary modifier.',
      meaning: 'Payment initiated / provider webhook verification in progress.',
      actionRequired: 'Awaiting banking network confirmation.',
      structure: 'Pulsing dashed boundary'
    },
    missed: {
      name: 'Missed',
      badgeClass: 'badge-dudu',
      description: 'Interrupted / broken structure. The commitment deadline passed without settlement.',
      meaning: 'Grace period expired; penalty applied and risk score updated.',
      actionRequired: 'Organizer review & late recovery procedure.',
      structure: 'Split diagonal traverse'
    },
    disputed: {
      name: 'Disputed',
      badgeClass: 'badge-alaari',
      description: 'Diagnostic modifier mark over the underlying state.',
      meaning: 'Transaction flagged for manual ledger audit or payment mismatch.',
      actionRequired: 'Reconciliation inspection active.',
      structure: 'Geometric hatched overlay'
    }
  };

  /**
   * 1. Initialize Hero Interactive Cells Grid
   */
  function initHeroGrid() {
    const heroGrid = document.getElementById('hero-cells-grid');
    const liveTag = document.getElementById('hero-state-tag');
    if (!heroGrid) return;

    // 24 cells for living collective system demonstration
    const cellStates = [
      'complete', 'complete', 'complete', 'complete', 'complete', 'due',
      'complete', 'complete', 'complete', 'complete', 'due', 'unfilled',
      'complete', 'complete', 'complete', 'pending', 'unfilled', 'unfilled',
      'complete', 'complete', 'due', 'unfilled', 'unfilled', 'unfilled'
    ];

    heroGrid.innerHTML = '';
    cellStates.forEach((state, idx) => {
      const cell = document.createElement('div');
      cell.className = 'ajo-cell';
      cell.setAttribute('data-state', state);
      cell.setAttribute('tabindex', '0');
      cell.setAttribute('role', 'button');
      cell.setAttribute('aria-label', `Cycle slot ${idx + 1}: ${STATE_DEFINITIONS[state].name}`);

      cell.addEventListener('mouseenter', () => {
        if (liveTag) {
          liveTag.textContent = `Slot ${idx + 1} — ${STATE_DEFINITIONS[state].name} (${STATE_DEFINITIONS[state].meaning})`;
        }
      });

      cell.addEventListener('click', () => {
        // Toggle to next state interactively
        const keys = Object.keys(STATE_DEFINITIONS);
        const nextState = keys[(keys.indexOf(state) + 1) % keys.length];
        cell.setAttribute('data-state', nextState);
        if (liveTag) {
          liveTag.textContent = `Slot ${idx + 1} — ${STATE_DEFINITIONS[nextState].name} (${STATE_DEFINITIONS[nextState].meaning})`;
        }
      });

      heroGrid.appendChild(cell);
    });
  }

  /**
   * 2. Initialize Section 04 Interactive State Transformer
   */
  function initStateTransformer() {
    const heroCell = document.getElementById('transformer-large-cell');
    const stateButtons = document.querySelectorAll('.state-selector-btn');
    const stateNameEl = document.getElementById('state-info-name');
    const stateDescEl = document.getElementById('state-info-desc');
    const stateBadgeEl = document.getElementById('state-info-badge');
    const stateMeaningEl = document.getElementById('state-meta-meaning');
    const stateActionEl = document.getElementById('state-meta-action');
    const stateStructureEl = document.getElementById('state-meta-structure');

    if (!heroCell || !stateButtons.length) return;

    function applyState(stateKey) {
      const def = STATE_DEFINITIONS[stateKey];
      if (!def) return;

      // Update large cell
      heroCell.setAttribute('data-state', stateKey);

      // Update active button
      stateButtons.forEach(btn => {
        if (btn.getAttribute('data-state-target') === stateKey) {
          btn.classList.add('is-selected');
        } else {
          btn.classList.remove('is-selected');
        }
      });

      // Update textual information
      if (stateNameEl) stateNameEl.textContent = def.name;
      if (stateDescEl) stateDescEl.textContent = def.description;
      if (stateBadgeEl) {
        stateBadgeEl.textContent = def.name;
        stateBadgeEl.className = `badge state-info-badge ${def.badgeClass}`;
      }
      if (stateMeaningEl) stateMeaningEl.textContent = def.meaning;
      if (stateActionEl) stateActionEl.textContent = def.actionRequired;
      if (stateStructureEl) stateStructureEl.textContent = def.structure;
    }

    stateButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        const targetState = btn.getAttribute('data-state-target');
        applyState(targetState);
      });
    });

    // Auto-cycle through states every 4 seconds unless user interacts
    let autoCycleIndex = 0;
    const states = Object.keys(STATE_DEFINITIONS);
    let autoInterval = setInterval(() => {
      autoCycleIndex = (autoCycleIndex + 1) % states.length;
      applyState(states[autoCycleIndex]);
    }, 4500);

    // Stop auto cycle on user interaction
    stateButtons.forEach(btn => {
      btn.addEventListener('click', () => clearInterval(autoInterval));
    });
    heroCell.addEventListener('click', () => {
      clearInterval(autoInterval);
      const current = heroCell.getAttribute('data-state') || 'unfilled';
      const next = states[(states.indexOf(current) + 1) % states.length];
      applyState(next);
    });
  }

  /**
   * 3. Initialize Scale Switcher (Single Commitment vs Collective Circle View)
   */
  function initScaleSwitcher() {
    const singleBtn = document.getElementById('scale-btn-single');
    const collectiveBtn = document.getElementById('scale-btn-collective');
    const singleView = document.getElementById('single-scale-view');
    const collectiveView = document.getElementById('collective-scale-view');

    if (!singleBtn || !collectiveBtn || !singleView || !collectiveView) return;

    singleBtn.addEventListener('click', () => {
      singleBtn.classList.add('is-selected');
      collectiveBtn.classList.remove('is-selected');
      singleView.classList.remove('is-hidden');
      collectiveView.classList.remove('is-visible');
    });

    collectiveBtn.addEventListener('click', () => {
      collectiveBtn.classList.add('is-selected');
      singleBtn.classList.remove('is-selected');
      singleView.classList.add('is-hidden');
      collectiveView.classList.add('is-visible');
    });
  }

  // Export module setup
  document.addEventListener('DOMContentLoaded', () => {
    initHeroGrid();
    initStateTransformer();
    initScaleSwitcher();
  });
})();
