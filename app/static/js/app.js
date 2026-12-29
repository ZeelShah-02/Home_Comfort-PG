// Home_Comfort Pg Client-Side Helpers

function toggleMobileSidebar() {
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  if (!sidebar || !backdrop) return;
  sidebar.classList.toggle('-translate-x-full');
  backdrop.classList.toggle('hidden');
}

function openModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.remove('hidden');
  el.classList.add('flex');
  document.body.classList.add('overflow-hidden');
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.add('hidden');
  el.classList.remove('flex');
  document.body.classList.remove('overflow-hidden');
}

// Fill demo credentials cleanly on Login page
function fillDemo(email, password) {
  const emailInput = document.getElementById('login-email');
  const passInput = document.getElementById('login-password');
  if (emailInput && passInput) {
    emailInput.value = email;
    passInput.value = password;
    emailInput.focus();
  }
}

// Toggle payment method tabs on simulated checkout page
function selectPaymentMethod(method) {
  document.querySelectorAll('.pm-tab').forEach(btn => {
    const active = btn.dataset.method === method;
    btn.classList.toggle('border-indigo-600', active);
    btn.classList.toggle('bg-indigo-50', active);
    btn.classList.toggle('text-indigo-700', active);
    btn.classList.toggle('border-slate-200', !active);
    btn.classList.toggle('bg-white', !active);
    btn.classList.toggle('text-slate-700', !active);
  });
  const hidden = document.getElementById('payment_method_input');
  if (hidden) hidden.value = method;

  ['UPI', 'Card', 'Net Banking'].forEach(m => {
    const key = m.toLowerCase().replace(' ', '_');
    const panel = document.getElementById(`panel_${key}`);
    if (panel) panel.classList.toggle('hidden', m !== method);
  });
}

// Auto-dismiss flash messages after 5s
document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => {
    document.querySelectorAll('[data-auto-dismiss]').forEach(el => {
      el.style.transition = 'opacity 0.4s ease, transform 0.4s ease';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-6px)';
      setTimeout(() => el.remove(), 400);
    });
  }, 5000);

  // Close open modals on Escape
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal-overlay.flex').forEach(m => closeModal(m.id));
    }
  });
});
