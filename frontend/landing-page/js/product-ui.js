/**
 * AJO PRODUCT UI SIMULATOR
 * Interactive Circle Dashboard demonstrating real-world collective commitment management
 */

(function () {
  'use strict';

  const CIRCLE_MEMBERS = [
    {
      id: 'mem-1',
      name: 'Adaora Eze',
      initials: 'AE',
      amount: '₦50,000',
      state: 'complete',
      cycleSlot: 1,
      statusLabel: 'Settled',
      dueDate: 'Cycle 1 (Paid)',
      trustLevel: 'Level 5 (Exceptional)',
      ledgerStatus: 'Reconciled • Ref #TX-8841',
      payoutReceived: true
    },
    {
      id: 'mem-2',
      name: 'Musa Bello',
      initials: 'MB',
      amount: '₦50,000',
      state: 'complete',
      cycleSlot: 2,
      statusLabel: 'Settled',
      dueDate: 'Cycle 2 (Paid)',
      trustLevel: 'Level 5 (Exceptional)',
      ledgerStatus: 'Reconciled • Ref #TX-8842',
      payoutReceived: true
    },
    {
      id: 'mem-3',
      name: 'Tolu Alabi',
      initials: 'TA',
      amount: '₦50,000',
      state: 'pending',
      cycleSlot: 3,
      statusLabel: 'Processing',
      dueDate: 'Initiated 14m ago',
      trustLevel: 'Level 4 (High)',
      ledgerStatus: 'Awaiting Webhook Confirm',
      payoutReceived: true
    },
    {
      id: 'mem-4',
      name: 'Chioma Okonjo',
      initials: 'CO',
      amount: '₦50,000',
      state: 'complete',
      cycleSlot: 4,
      statusLabel: 'Payout Eligible',
      dueDate: 'Cycle 4 Recipient',
      trustLevel: 'Level 5 (Exceptional)',
      ledgerStatus: 'Disbursement Pool ₦600,000',
      isCurrentRecipient: true,
      payoutReceived: false
    },
    {
      id: 'mem-5',
      name: 'Babatunde Raji',
      initials: 'BR',
      amount: '₦50,000',
      state: 'due',
      cycleSlot: 5,
      statusLabel: 'Due Today',
      dueDate: 'Due Friday, 18:00 WAT',
      trustLevel: 'Level 4 (High)',
      ledgerStatus: 'Obligation Scheduled',
      payoutReceived: false
    },
    {
      id: 'mem-6',
      name: 'Amina Yusuf',
      initials: 'AY',
      amount: '₦50,000',
      state: 'due',
      cycleSlot: 6,
      statusLabel: 'Due Today',
      dueDate: 'Due Friday, 18:00 WAT',
      trustLevel: 'Level 4 (High)',
      ledgerStatus: 'Obligation Scheduled',
      payoutReceived: false
    },
    {
      id: 'mem-7',
      name: 'Emeka Nwosu',
      initials: 'EN',
      amount: '₦50,000',
      state: 'unfilled',
      cycleSlot: 7,
      statusLabel: 'Upcoming',
      dueDate: 'Cycle 5 Open Date',
      trustLevel: 'Level 3 (Good)',
      ledgerStatus: 'Standby Slot',
      payoutReceived: false
    },
    {
      id: 'mem-8',
      name: 'Folake Adeleke',
      initials: 'FA',
      amount: '₦50,000',
      state: 'unfilled',
      cycleSlot: 8,
      statusLabel: 'Upcoming',
      dueDate: 'Cycle 5 Open Date',
      trustLevel: 'Level 4 (High)',
      ledgerStatus: 'Standby Slot',
      payoutReceived: false
    }
  ];

  function initProductDashboard() {
    const tableBody = document.getElementById('dashboard-members-tbody');
    const inspectorName = document.getElementById('inspector-member-name');
    const inspectorInitials = document.getElementById('inspector-member-initials');
    const inspectorSlot = document.getElementById('inspector-member-slot');
    const inspectorAmount = document.getElementById('inspector-member-amount');
    const inspectorStateBadge = document.getElementById('inspector-member-badge');
    const inspectorTrust = document.getElementById('inspector-member-trust');
    const inspectorLedger = document.getElementById('inspector-member-ledger');
    const inspectorDue = document.getElementById('inspector-member-due');
    const milestoneBanner = document.getElementById('inspector-milestone-banner');

    if (!tableBody) return;

    function renderMemberInspector(member) {
      if (inspectorName) inspectorName.textContent = member.name;
      if (inspectorInitials) inspectorInitials.textContent = member.initials;
      if (inspectorSlot) inspectorSlot.textContent = `Cycle Position: Slot #${member.cycleSlot}`;
      if (inspectorAmount) inspectorAmount.textContent = member.amount;
      if (inspectorTrust) inspectorTrust.textContent = member.trustLevel;
      if (inspectorLedger) inspectorLedger.textContent = member.ledgerStatus;
      if (inspectorDue) inspectorDue.textContent = member.dueDate;

      if (inspectorStateBadge) {
        inspectorStateBadge.textContent = member.statusLabel;
        if (member.state === 'complete') {
          inspectorStateBadge.className = 'badge badge-dudu';
        } else if (member.state === 'pending' || member.state === 'due') {
          inspectorStateBadge.className = 'badge badge-pupa';
        } else if (member.isCurrentRecipient) {
          inspectorStateBadge.className = 'badge badge-alaari';
        } else {
          inspectorStateBadge.className = 'badge badge-dudu';
        }
      }

      if (milestoneBanner) {
        if (member.isCurrentRecipient) {
          milestoneBanner.style.display = 'flex';
        } else {
          milestoneBanner.style.display = 'none';
        }
      }
    }

    // Populate rows
    tableBody.innerHTML = '';
    CIRCLE_MEMBERS.forEach((member, index) => {
      const row = document.createElement('tr');
      row.className = `member-row ${index === 3 ? 'is-active' : ''}`;
      row.setAttribute('data-member-id', member.id);

      row.innerHTML = `
        <td>
          <div class="member-name-cell">
            <div class="member-avatar">${member.initials}</div>
            <span>${member.name}</span>
          </div>
        </td>
        <td>
          <div class="ajo-cell" data-state="${member.state}" style="width: 22px; height: 22px;"></div>
        </td>
        <td class="numeral-financial">${member.amount}</td>
        <td>
          <span class="badge ${member.isCurrentRecipient ? 'badge-alaari' : (member.state === 'complete' ? 'badge-dudu' : 'badge-pupa')}">
            ${member.statusLabel}
          </span>
        </td>
      `;

      row.addEventListener('click', () => {
        document.querySelectorAll('.member-row').forEach(r => r.classList.remove('is-active'));
        row.classList.add('is-active');
        renderMemberInspector(member);
      });

      tableBody.appendChild(row);
    });

    // Default inspect Chioma (current recipient)
    renderMemberInspector(CIRCLE_MEMBERS[3]);
  }

  document.addEventListener('DOMContentLoaded', initProductDashboard);
})();
