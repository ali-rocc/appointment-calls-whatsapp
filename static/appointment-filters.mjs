// These filters only change the review table; they never change call eligibility.
export function normalizeSearch(value) {
  return String(value ?? '').normalize('NFKC').toLowerCase()
    .replace(/[\u064b-\u065f\u0670\u0640]/g, '')
    .replace(/[أإآ]/g, 'ا').replace(/ى/g, 'ي')
    .replace(/[٠-٩]/g, digit => String(digit.charCodeAt(0) - 0x660))
    .replace(/[۰-۹]/g, digit => String(digit.charCodeAt(0) - 0x6f0))
    .replace(/\s+/g, ' ').trim();
}

export function statusKey(status) {
  const value = normalizeSearch(status);
  if (['غير مؤكد', 'unconfirmed'].includes(value)) return 'unconfirmed';
  if (['مؤكد', 'confirmed'].includes(value)) return 'confirmed';
  return value;
}

export function filterAppointments(rows, filters = {}) {
  const tokens = normalizeSearch(filters.search).split(' ').filter(Boolean);
  return rows.filter(row => {
    if (filters.eligibility === 'eligible' && (row.reasons.length || row.call_id)) return false;
    if (filters.eligibility === 'excluded' && !row.reasons.length) return false;
    if (filters.eligibility === 'selected' && (row.reasons.length || row.call_id || !row.selected)) return false;
    if (filters.status && statusKey(row.status) !== filters.status) return false;
    if (filters.doctor && row.doctor !== filters.doctor) return false;
    if (filters.phone === 'present' && !row.phone) return false;
    if (filters.phone === 'missing' && row.phone) return false;
    const searchable = normalizeSearch([
      row.patient_name, row.appointment_id, row.file_number, row.phone, row.doctor
    ].join(' '));
    // Permit searching a Saudi mobile using either its local or international form.
    const localPhone = row.phone?.startsWith('+966') ? '0' + row.phone.slice(4) : '';
    return tokens.every(token => (searchable + ' ' + localPhone).includes(token));
  });
}
