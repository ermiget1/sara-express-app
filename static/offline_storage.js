// Offline & Device Local Storage Manager (IndexedDB)
// Supports Full Offline Mode on iPhone / PWA + Offline Action Queue & Auto-Sync

const DB_NAME = 'SettlementDeviceDB_v1';
const DB_VERSION = 2;
const STORES = [
  'drivers',
  'settlements',
  'settlement_loads',
  'settlement_deductions',
  'payments_1099',
  'settings',
  'meta',
  'offline_queue'
];

let dbPromise = null;

function openDeviceDB() {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);

    request.onupgradeneeded = (event) => {
      const db = event.target.result;
      STORES.forEach(storeName => {
        if (!db.objectStoreNames.contains(storeName)) {
          if (storeName === 'meta' || storeName === 'settings') {
            db.createObjectStore(storeName, { keyPath: 'key' });
          } else if (storeName === 'offline_queue') {
            db.createObjectStore(storeName, { keyPath: 'local_id', autoIncrement: true });
          } else {
            db.createObjectStore(storeName, { keyPath: 'id' });
          }
        }
      });
    };

    request.onsuccess = (event) => {
      resolve(event.target.result);
    };

    request.onerror = (event) => {
      console.error('IndexedDB error:', event.target.error);
      dbPromise = null;
      reject(event.target.error);
    };
  });
  return dbPromise;
}

// Clear and replace a store with new data array
async function saveToStore(storeName, dataArray) {
  const db = await openDeviceDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, 'readwrite');
    const store = tx.objectStore(storeName);
    store.clear();

    if (Array.isArray(dataArray)) {
      dataArray.forEach(item => {
        if (item !== null && item !== undefined) {
          store.put(item);
        }
      });
    } else if (typeof dataArray === 'object' && dataArray !== null) {
      Object.entries(dataArray).forEach(([k, v]) => {
        store.put({ key: k, value: v });
      });
    }

    tx.oncomplete = () => resolve();
    tx.onerror = (e) => reject(e.target.error);
  });
}

// Put a single item in a store (returns key if autoIncrement)
async function putInStore(storeName, item) {
  const db = await openDeviceDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, 'readwrite');
    const store = tx.objectStore(storeName);
    const req = store.put(item);
    req.onsuccess = () => resolve(req.result);
    tx.onerror = (e) => reject(e.target.error);
  });
}

// Delete a single item from a store by key
async function deleteFromStore(storeName, key) {
  const db = await openDeviceDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, 'readwrite');
    const store = tx.objectStore(storeName);
    store.delete(key);
    tx.oncomplete = () => resolve();
    tx.onerror = (e) => reject(e.target.error);
  });
}

// Get all items from a store
async function getAllFromStore(storeName) {
  const db = await openDeviceDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, 'readonly');
    const store = tx.objectStore(storeName);
    const request = store.getAll();

    request.onsuccess = () => resolve(request.result || []);
    request.onerror = (e) => reject(e.target.error);
  });
}

// Offline Queue Helpers
async function queueOfflineAction(action) {
  const payload = Object.assign({}, action, {
    created_at: new Date().toISOString()
  });
  const localId = await putInStore('offline_queue', payload);
  await refreshModalStats();
  await updateQueueBadge();
  return localId;
}

async function getOfflineQueue() {
  return await getAllFromStore('offline_queue');
}

async function removeOfflineAction(localId) {
  await deleteFromStore('offline_queue', localId);
}

async function updateQueueBadge() {
  try {
    const queue = await getOfflineQueue();
    const pendingEl = document.getElementById('modal-stat-queue');
    if (pendingEl) pendingEl.textContent = queue.length;
    const bannerEl = document.getElementById('offline-queue-banner-count');
    if (bannerEl) bannerEl.textContent = queue.length;
    return queue.length;
  } catch (e) {
    return 0;
  }
}

// Sync queued offline actions up to the server
async function syncOfflineQueue(silent = false) {
  if (!navigator.onLine) {
    if (!silent) alert('Still offline. Your queued changes are safely stored on your phone and will sync automatically when connected.');
    return { status: 'offline', synced_count: 0 };
  }

  try {
    const queue = await getOfflineQueue();
    if (!queue || queue.length === 0) {
      if (!silent) alert('No pending offline drafts to sync.');
      return { status: 'empty', synced_count: 0 };
    }

    updateDeviceBadge('syncing', `Syncing ${queue.length} offline draft(s)...`);

    const response = await fetch('/api/offline-sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ actions: queue })
    });

    if (response.status === 401 || response.redirected) {
      updateDeviceBadge('offline', 'Login required to sync');
      if (!silent) alert('Please log in first to sync your offline drafts to the server.');
      return { status: 'auth_required', synced_count: 0 };
    }

    const result = await response.json();
    if (result.status === 'success') {
      for (const s of (result.synced || [])) {
        if (s.local_id !== undefined && s.local_id !== null) {
          await removeOfflineAction(s.local_id);
        }
      }
      // Refresh full snapshot from server so IDs match server IDs
      await syncDataToDevice(true);
      await updateQueueBadge();

      if (!silent) {
        alert(`Synced ${result.synced_count} offline draft(s) to the server!`);
      }
    } else if (!silent) {
      alert('Offline sync error: ' + (result.message || 'Unknown error'));
    }
    return result;
  } catch (err) {
    console.warn('Offline queue sync error:', err);
    return { status: 'error', message: err.message };
  }
}

// Update the UI status badge in navbar
function updateDeviceBadge(state, text) {
  const badge = document.getElementById('device-storage-btn');
  const dot = document.getElementById('device-status-dot');
  const label = document.getElementById('device-status-text');
  if (!badge || !dot || !label) return;

  if (state === 'syncing') {
    badge.style.background = '#EFF6FF';
    badge.style.borderColor = '#BFDBFE';
    badge.style.color = '#1D4ED8';
    dot.style.background = '#3B82F6';
    label.textContent = text || 'Syncing...';
  } else if (state === 'saved') {
    badge.style.background = '#ECFDF5';
    badge.style.borderColor = '#A7F3D0';
    badge.style.color = '#065F46';
    dot.style.background = '#10B981';
    label.textContent = text || 'Saved on Phone';
  } else if (state === 'offline') {
    badge.style.background = '#FEF3C7';
    badge.style.borderColor = '#FDE68A';
    badge.style.color = '#92400E';
    dot.style.background = '#F59E0B';
    label.textContent = text || 'Offline Mode';
  } else {
    badge.style.background = '#FEF2F2';
    badge.style.borderColor = '#FECACA';
    badge.style.color = '#991B1B';
    dot.style.background = '#EF4444';
    label.textContent = text || 'Not Synced';
  }
}

// Format relative / clean time
function formatSyncTime(dateObj) {
  if (!dateObj) return 'Never';
  const hrs = dateObj.getHours();
  const mins = dateObj.getMinutes().toString().padStart(2, '0');
  const secs = dateObj.getSeconds().toString().padStart(2, '0');
  const ampm = hrs >= 12 ? 'PM' : 'AM';
  const h12 = hrs % 12 || 12;
  return `${h12.toString().padStart(2, '0')}:${mins}:${secs} ${ampm}`;
}

// Sync all data from server -> IndexedDB
async function syncDataToDevice(silent = false) {
  if (!navigator.onLine) {
    updateDeviceBadge('offline', 'Offline Ready (Tap to Open)');
    updateOfflineBanner();
    return false;
  }

  try {
    if (!silent) {
      updateDeviceBadge('syncing', 'Saving to Phone...');
    }

    const response = await fetch('/api/sync-data', { method: 'GET', headers: { 'Accept': 'application/json' } });
    if (response.status === 401 || response.redirected) {
      return false;
    }
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const data = await response.json();
    if (data.status !== 'success') {
      throw new Error(data.message || 'Sync error');
    }

    // Store synced server tables, preserving any local-only offline drafts (negative IDs)
    const queue = await getOfflineQueue();
    const pendingSettle = [];
    const pendingLoads = [];
    const pendingDeds = [];
    if (queue.length > 0) {
      const curSettles = await getAllFromStore('settlements');
      const curLoads = await getAllFromStore('settlement_loads');
      const curDeds = await getAllFromStore('settlement_deductions');
      curSettles.filter(s => s.is_offline_draft || Number(s.id) < 0).forEach(s => pendingSettle.push(s));
      curLoads.filter(l => Number(l.settlement_id) < 0 || Number(l.id) < 0).forEach(l => pendingLoads.push(l));
      curDeds.filter(d => Number(d.settlement_id) < 0 || Number(d.id) < 0).forEach(d => pendingDeds.push(d));
    }

    await Promise.all([
      saveToStore('drivers', data.drivers || []),
      saveToStore('settlements', (data.settlements || []).concat(pendingSettle)),
      saveToStore('settlement_loads', (data.settlement_loads || []).concat(pendingLoads)),
      saveToStore('settlement_deductions', (data.settlement_deductions || []).concat(pendingDeds)),
      saveToStore('payments_1099', data.payments_1099 || []),
      saveToStore('settings', data.settings || {}),
      saveToStore('meta', {
        last_synced: data.synced_at,
        company_name: data.company_name,
        local_saved_at: new Date().toISOString()
      })
    ]);

    const now = new Date();
    const timeStr = formatSyncTime(now);
    const pendingMsg = queue.length > 0 ? ` (${queue.length} queued)` : '';
    updateDeviceBadge('saved', `Saved to Phone (${timeStr})${pendingMsg}`);

    localStorage.setItem('local_device_last_saved', now.toISOString());
    localStorage.setItem('local_device_company', data.company_name || 'Transport App');

    refreshModalStats();

    if (!silent) {
      alert(`All company data has been saved securely to your phone's local storage!\n\nDrivers: ${(data.drivers || []).length}\nSettlements: ${(data.settlements || []).length}\n1099 Payments: ${(data.payments_1099 || []).length}`);
    }
    return true;
  } catch (err) {
    console.warn('Device auto-sync skipped or offline:', err);
    if (!navigator.onLine) {
      updateDeviceBadge('offline', 'Offline Ready (Tap to Open)');
    } else {
      const last = localStorage.getItem('local_device_last_saved');
      if (last) {
        updateDeviceBadge('saved', `Saved (${formatSyncTime(new Date(last))})`);
      }
    }
    return false;
  }
}

// Refresh stats shown inside the Device Storage Modal
async function refreshModalStats() {
  try {
    const drivers = await getAllFromStore('drivers');
    const settlements = await getAllFromStore('settlements');
    const payments = await getAllFromStore('payments_1099');
    const queue = await getOfflineQueue();
    const meta = await getAllFromStore('meta');

    const elDrivers = document.getElementById('modal-stat-drivers');
    const elSettles = document.getElementById('modal-stat-settlements');
    const elPays = document.getElementById('modal-stat-payments');
    const elQueue = document.getElementById('modal-stat-queue');
    const elTime = document.getElementById('modal-stat-time');
    const elSyncQueueBtn = document.getElementById('modal-sync-queue-btn');

    if (elDrivers) elDrivers.textContent = drivers.length;
    if (elSettles) elSettles.textContent = settlements.length;
    if (elPays) elPays.textContent = payments.length;
    if (elQueue) elQueue.textContent = queue.length;
    if (elSyncQueueBtn) {
      elSyncQueueBtn.style.display = queue.length > 0 ? 'flex' : 'none';
      elSyncQueueBtn.textContent = `⬆️ Sync ${queue.length} Offline Draft(s) to Server`;
    }

    if (elTime) {
      const savedMeta = meta.find(m => m.key === 'local_saved_at');
      if (savedMeta && savedMeta.value) {
        elTime.textContent = new Date(savedMeta.value).toLocaleString();
      } else {
        const ls = localStorage.getItem('local_device_last_saved');
        elTime.textContent = ls ? new Date(ls).toLocaleString() : 'Never';
      }
    }
  } catch (e) {
    console.error('Error refreshing modal stats:', e);
  }
}

// Download a JSON snapshot file directly to phone/computer
async function downloadDeviceBackupJson() {
  try {
    const drivers = await getAllFromStore('drivers');
    const settlements = await getAllFromStore('settlements');
    const loads = await getAllFromStore('settlement_loads');
    const deductions = await getAllFromStore('settlement_deductions');
    const payments = await getAllFromStore('payments_1099');
    const settingsArr = await getAllFromStore('settings');
    const offlineQueue = await getOfflineQueue();
    const settingsObj = {};
    settingsArr.forEach(s => { settingsObj[s.key] = s.value; });

    const payload = {
      exported_from: 'device_local_storage',
      exported_at: new Date().toISOString(),
      company_name: localStorage.getItem('local_device_company') || 'Company',
      settings: settingsObj,
      drivers: drivers,
      settlements: settlements,
      settlement_loads: loads,
      settlement_deductions: deductions,
      payments_1099: payments,
      offline_queue: offlineQueue
    };

    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const dateStr = new Date().toISOString().slice(0, 10);
    a.href = url;
    a.download = `device_backup_${(payload.company_name).replace(/[^a-zA-Z0-9]/g, '_')}_${dateStr}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } catch (e) {
    alert('Failed to download device backup: ' + e.message);
  }
}

// Upload a JSON snapshot back to the server to restore database
async function handleDeviceRestoreFile(event) {
  const file = event.target.files[0];
  if (!file) return;

  if (!confirm(`Restore data from "${file.name}" into the server database?\nThis will overwrite matching records with the device backup.`)) {
    event.target.value = '';
    return;
  }

  try {
    const text = await file.text();
    const payload = JSON.parse(text);

    const response = await fetch('/api/restore-from-device', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    const result = await response.json();
    if (result.status === 'success') {
      alert(result.message);
      window.location.reload();
    } else {
      alert('Restore error: ' + result.message);
    }
  } catch (e) {
    alert('Invalid backup file or connection error: ' + e.message);
  } finally {
    event.target.value = '';
  }
}

function updateOfflineBanner() {
  const banner = document.getElementById('global-offline-banner');
  if (!banner) return;
  if (!navigator.onLine) {
    banner.style.display = 'flex';
  } else {
    banner.style.display = 'none';
  }
}

// Open Device Storage Modal
function openDeviceStorageModal() {
  const modal = document.getElementById('device-storage-modal');
  if (modal) {
    modal.style.display = 'flex';
    refreshModalStats();
  }
}

// Close Device Storage Modal
function closeDeviceStorageModal() {
  const modal = document.getElementById('device-storage-modal');
  if (modal) {
    modal.style.display = 'none';
  }
}

// Auto-run on page load
window.addEventListener('DOMContentLoaded', async () => {
  updateOfflineBanner();
  const lastSaved = localStorage.getItem('local_device_last_saved');
  if (!navigator.onLine) {
    updateDeviceBadge('offline', 'Offline Ready (Tap to Open)');
  } else if (lastSaved) {
    updateDeviceBadge('saved', `Saved to Phone (${formatSyncTime(new Date(lastSaved))})`);
  }

  // Only trigger background server sync on main app pages when online
  if (navigator.onLine && !window.location.pathname.endsWith('offline_app.html')) {
    const q = await getOfflineQueue().catch(() => []);
    if (q.length > 0) {
      await syncOfflineQueue(true);
    } else {
      syncDataToDevice(true);
    }
  }
});

// Watch network status
window.addEventListener('offline', () => {
  updateOfflineBanner();
  updateDeviceBadge('offline', 'Offline Mode (Local Data)');
});

window.addEventListener('online', async () => {
  updateOfflineBanner();
  const q = await getOfflineQueue().catch(() => []);
  if (q.length > 0) {
    await syncOfflineQueue(true);
  } else {
    syncDataToDevice(true);
  }
});
// Send PDF + Subject Header + Body Text through Device Email App (iOS Share Sheet / Desktop mailto fallback)
async function sendEmailViaDeviceApp({ pdfUrl, filename, toEmail, subject, body, btnEl }) {
  const origHtml = btnEl ? btnEl.innerHTML : '';
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = '⏳ Preparing PDF...';
  }
  try {
    const resp = await fetch(pdfUrl);
    if (!resp.ok) throw new Error(`Failed to load PDF (${resp.status})`);
    const blob = await resp.blob();
    const pdfFile = new File([blob], filename, { type: 'application/pdf' });

    if (toEmail && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(toEmail).catch(() => {});
    }

    if (navigator.canShare && navigator.canShare({ files: [pdfFile] })) {
      await navigator.share({
        files: [pdfFile],
        title: subject,
        text: (toEmail ? `To: ${toEmail}\n\n` : '') + body
      });
      return;
    }

    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(objUrl), 5000);

    const mailtoUrl = `mailto:${encodeURIComponent(toEmail || '')}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    window.location.href = mailtoUrl;

    alert(`Opened your device email app with header & text pre-filled, and downloaded "${filename}".\n\nOn iPhone/iPad, selecting Mail from the Share Sheet attaches the PDF automatically; on desktop, attach the downloaded PDF from your Downloads folder.`);
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    alert('Could not open device email app: ' + (err.message || err));
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
    }
  }
}
// In-App PDF Preview Modal so iPhone PWA users always have a Close button
let currentPreviewPdfUrl = '';
let currentPreviewPdfName = 'document.pdf';

function openPdfPreviewModal(pdfUrl, title) {
  const modal = document.getElementById('pdf-preview-modal');
  const frame = document.getElementById('pdf-preview-frame');
  const titleEl = document.getElementById('pdf-preview-title');
  const dlLink = document.getElementById('pdf-preview-download');

  if (!modal || !frame) {
    window.location.href = pdfUrl;
    return;
  }

  currentPreviewPdfUrl = pdfUrl;
  const cleanTitle = (title || 'PDF Document').replace(/^📥\s*/, '').trim();
  currentPreviewPdfName = cleanTitle.replace(/[^a-zA-Z0-9_-]/g, '_') + '.pdf';

  if (titleEl) titleEl.textContent = cleanTitle;
  if (dlLink) {
    dlLink.href = pdfUrl;
    dlLink.setAttribute('download', currentPreviewPdfName);
  }
  frame.src = pdfUrl;
  modal.style.display = 'flex';
}

function closePdfPreviewModal() {
  const modal = document.getElementById('pdf-preview-modal');
  const frame = document.getElementById('pdf-preview-frame');
  if (modal) modal.style.display = 'none';
  if (frame) frame.src = '';
}

async function shareCurrentPreviewPdf() {
  if (!currentPreviewPdfUrl) return;
  try {
    const resp = await fetch(currentPreviewPdfUrl);
    if (!resp.ok) throw new Error('Failed to fetch PDF');
    const blob = await resp.blob();
    const file = new File([blob], currentPreviewPdfName, { type: 'application/pdf' });
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      await navigator.share({ files: [file], title: currentPreviewPdfName });
    } else {
      const a = document.createElement('a');
      a.href = currentPreviewPdfUrl;
      a.download = currentPreviewPdfName;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    }
  } catch (e) {
    if (e && e.name === 'AbortError') return;
    alert('Share/Download error: ' + (e.message || e));
  }
}

document.addEventListener('click', (e) => {
  const anchor = e.target.closest('a');
  if (!anchor) return;
  if (anchor.hasAttribute('data-direct-download') || anchor.hasAttribute('download')) return;
  const href = anchor.getAttribute('href') || '';
  if (/\/pdf(\?|$|\/)/i.test(href) || href.includes('/pdf-week/')) {
    e.preventDefault();
    openPdfPreviewModal(anchor.href, anchor.getAttribute('title') || anchor.textContent);
  }
});
