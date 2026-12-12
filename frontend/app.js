const CONFIG = window.RENT_AND_DRIVE_CONFIG || {
  apiBaseUrl: "http://127.0.0.1:8000",
  entraClientId: "",
  entraTenantId: "common",
  ga4MeasurementId: "",
  environment: "local",
};

const state = {
  cars: [],
  selectedCar: null,
  isAvailable: false,
  bookings: [],
  user: null,
  token: null,
  msalInstance: null,
  pollTimer: null,
};

// ---------------- Google Analytics 4 ----------------
function initGA4() {
  const id = CONFIG.ga4MeasurementId;
  if (!id || !id.startsWith("G-")) return;

  window.dataLayer = window.dataLayer || [];
  window.gtag = function gtag() {
    window.dataLayer.push(arguments);
  };
  window.gtag("js", new Date());
  window.gtag("config", id);

  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(id)}`;
  document.head.appendChild(script);
}

function trackEvent(eventName, params = {}) {
  if (typeof window.gtag === "function") {
    window.gtag("event", eventName, params);
  }
}

// ---------------- UI Helpers ----------------
function showToast(message, type = "info") {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.className = `toast ${type}`;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    toast.classList.add("hidden");
  }, 5000);
}

function formatDateISO(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return d.toISOString().split("T")[0];
}

// ---------------- Auth (Microsoft Entra ID + Local Demo Mode) ----------------
async function initAuth() {
  const demoBtn = document.getElementById("demoLoginBtn");
  const entraBtn = document.getElementById("entraLoginBtn");

  if (CONFIG.environment === "local" && !CONFIG.entraClientId) {
    demoBtn.classList.remove("hidden");
    entraBtn.title = "Configure entraClientId in config.js to use Microsoft Entra ID locally";
  }

  if (CONFIG.entraClientId && window.msal) {
    state.msalInstance = new window.msal.PublicClientApplication({
      auth: {
        clientId: CONFIG.entraClientId,
        authority: `https://login.microsoftonline.com/${CONFIG.entraTenantId || "common"}`,
        redirectUri: window.location.origin,
      },
      cache: {
        cacheLocation: "sessionStorage",
      },
    });

    const accounts = state.msalInstance.getAllAccounts();
    if (accounts.length > 0) {
      await acquireEntraToken(accounts[0]);
    }
  }
}

async function acquireEntraToken(account) {
  try {
    const result = await state.msalInstance.acquireTokenSilent({
      scopes: ["openid", "profile", "email"],
      account,
    });
    setAuthenticatedUser(
      {
        name: account.name || account.username,
        email: account.username,
        mode: "entra_id",
      },
      result.idToken
    );
  } catch {
    // Silent acquisition failed; user can click sign in
  }
}

async function signInWithEntra() {
  if (!CONFIG.entraClientId) {
    showToast("Entra ID Client ID is not configured yet. Use Local Demo Sign-In for local testing.", "info");
    return;
  }
  if (!state.msalInstance) {
    await initAuth();
  }
  try {
    const result = await state.msalInstance.loginPopup({
      scopes: ["openid", "profile", "email"],
    });
    setAuthenticatedUser(
      {
        name: result.account.name || result.account.username,
        email: result.account.username,
        mode: "entra_id",
      },
      result.idToken
    );
    trackEvent("login_entra_id");
    showToast(`Signed in as ${result.account.username}`, "success");
  } catch (err) {
    showToast(`Microsoft sign-in failed: ${err.message}`, "error");
  }
}

function signInLocalDemo() {
  setAuthenticatedUser(
    { name: "Local Student", email: "student@rentanddrive.local", mode: "local_demo" },
    "local-demo-token"
  );
  showToast("Signed in with Local Demo Mode (Azure/Entra ID activates in cloud).", "info");
}

function setAuthenticatedUser(user, token) {
  state.user = user;
  state.token = token;

  document.getElementById("userPill").textContent = `${user.name} (${user.email})`;
  document.getElementById("userPill").classList.remove("hidden");
  document.getElementById("entraLoginBtn").classList.add("hidden");
  document.getElementById("demoLoginBtn").classList.add("hidden");
  document.getElementById("logoutBtn").classList.remove("hidden");
  document.getElementById("refreshBookingsBtn").classList.remove("hidden");
  document.getElementById("authHint").textContent = "Ready! Upload your driver's license & selfie after booking.";

  updateBookButtonState();
  loadMyBookings();
}

async function signOut() {
  if (state.msalInstance && state.user?.mode === "entra_id") {
    try {
      await state.msalInstance.logoutPopup();
    } catch {
      // Ignore popup cancel
    }
  }
  state.user = null;
  state.token = null;
  state.bookings = [];
  clearInterval(state.pollTimer);

  document.getElementById("userPill").classList.add("hidden");
  document.getElementById("logoutBtn").classList.add("hidden");
  document.getElementById("refreshBookingsBtn").classList.add("hidden");
  document.getElementById("entraLoginBtn").classList.remove("hidden");
  if (CONFIG.environment === "local" && !CONFIG.entraClientId) {
    document.getElementById("demoLoginBtn").classList.remove("hidden");
  }
  document.getElementById("authHint").textContent = "Sign in to create a booking and upload verification documents.";
  updateBookButtonState();
  renderBookings();
}

// ---------------- API Helper ----------------
async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) {
    headers.set("Authorization", `Bearer ${state.token}`);
    if (state.user?.mode === "local_demo") {
      headers.set("X-Demo-User", state.user.email);
    }
  }
  const response = await fetch(`${CONFIG.apiBaseUrl}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 204) return null;

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Request failed (${response.status})`);
  }
  return data;
}

// ---------------- Cars & Availability ----------------
async function loadHealthAndCars() {
  const envStatus = document.getElementById("envStatus");
  try {
    const [health, cars] = await Promise.all([apiFetch("/health"), apiFetch("/api/cars")]);
    envStatus.textContent = `API: ${health.env.toUpperCase()} • DB: ${health.database} • Storage: ${health.storage}`;
    state.cars = cars;
    renderCars();
    if (cars.length > 0) {
      selectCar(cars[0]);
    }
  } catch (err) {
    envStatus.textContent = "API unreachable";
    showToast(`Could not connect to backend API: ${err.message}`, "error");
  }
}

function renderCars() {
  const grid = document.getElementById("carGrid");
  grid.replaceChildren();

  for (const car of state.cars) {
    const card = document.createElement("article");
    card.className = `car-card${state.selectedCar?.id === car.id ? " selected" : ""}`;
    card.tabIndex = 0;

    const top = document.createElement("div");
    top.className = "car-top";

    const emoji = document.createElement("span");
    emoji.className = "car-emoji";
    emoji.textContent = car.image_emoji;

    const price = document.createElement("div");
    price.className = "car-price";
    price.textContent = `$${car.daily_price_usd}`;
    const perDay = document.createElement("small");
    perDay.textContent = " /day";
    price.appendChild(perDay);

    top.append(emoji, price);

    const title = document.createElement("h3");
    title.className = "car-name";
    title.textContent = car.name;

    const meta = document.createElement("div");
    meta.className = "car-meta";
    for (const label of [car.category, car.transmission, car.fuel, `${car.seats} seats`]) {
      const tag = document.createElement("span");
      tag.className = "car-tag";
      tag.textContent = label;
      meta.appendChild(tag);
    }

    card.append(top, title, meta);
    card.addEventListener("click", () => selectCar(car));
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectCar(car);
      }
    });

    grid.appendChild(card);
  }
}

function selectCar(car) {
  state.selectedCar = car;
  renderCars();

  const summary = document.getElementById("selectedCarSummary");
  summary.replaceChildren();
  const strong = document.createElement("strong");
  strong.textContent = `${car.image_emoji} ${car.name}`;
  const detail = document.createElement("div");
  detail.className = "muted";
  detail.textContent = `${car.category} • ${car.transmission} • $${car.daily_price_usd}/day`;
  summary.append(strong, detail);

  checkAvailability();
}

async function checkAvailability() {
  const box = document.getElementById("availabilityBox");
  const startDate = document.getElementById("startDate").value;
  const endDate = document.getElementById("endDate").value;

  state.isAvailable = false;
  updateBookButtonState();

  if (!state.selectedCar || !startDate || !endDate) {
    box.classList.add("hidden");
    return;
  }

  if (endDate <= startDate) {
    box.className = "availability-box busy";
    box.textContent = "Return date must be after pickup date.";
    return;
  }

  try {
    const res = await apiFetch(
      `/api/cars/${encodeURIComponent(state.selectedCar.id)}/availability?start_date=${encodeURIComponent(startDate)}&end_date=${encodeURIComponent(endDate)}`
    );
    state.isAvailable = res.available;
    if (res.available) {
      box.className = "availability-box ok";
      box.textContent = `Available! ${res.days} day(s) — Total: $${res.total_price_usd.toFixed(2)}`;
    } else {
      box.className = "availability-box busy";
      box.textContent = "Not available for these dates. Try different dates or another car.";
    }
  } catch (err) {
    box.className = "availability-box busy";
    box.textContent = err.message;
  }

  updateBookButtonState();
}

function updateBookButtonState() {
  const btn = document.getElementById("bookBtn");
  btn.disabled = !(state.user && state.selectedCar && state.isAvailable);
}

// ---------------- Bookings & Uploads ----------------
async function handleCreateBooking(e) {
  e.preventDefault();
  if (!state.user || !state.selectedCar) return;

  const startDate = document.getElementById("startDate").value;
  const endDate = document.getElementById("endDate").value;
  const notes = document.getElementById("bookingNotes").value.trim();

  try {
    const booking = await apiFetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        car_id: state.selectedCar.id,
        start_date: startDate,
        end_date: endDate,
        notes,
      }),
    });

    trackEvent("booking_created", {
      car_id: booking.car_id,
      days: booking.days,
      total_price_usd: booking.total_price_usd,
    });

    showToast("Booking created! Now upload your driver's license and selfie below to confirm.", "success");
    document.getElementById("bookingNotes").value = "";
    await loadMyBookings();
    await checkAvailability();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadMyBookings() {
  if (!state.user) return;
  try {
    state.bookings = await apiFetch("/api/bookings");
    renderBookings();
    manageAutoPolling();
  } catch (err) {
    showToast(`Failed to load bookings: ${err.message}`, "error");
  }
}

function manageAutoPolling() {
  clearInterval(state.pollTimer);
  const hasUnverifiedUpload = state.bookings.some(
    (b) =>
      b.status === "PENDING_VERIFICATION" &&
      Object.values(b.documents || {}).some((doc) => !doc.verified)
  );
  if (hasUnverifiedUpload) {
    state.pollTimer = setInterval(loadMyBookings, 2500);
  }
}

async function uploadDocument(bookingId, docType, fileInput, button) {
  const file = fileInput.files?.[0];
  if (!file) {
    showToast("Please choose an image or PDF file first.", "error");
    return;
  }

  button.disabled = true;
  button.textContent = "Uploading...";

  try {
    const formData = new FormData();
    formData.append("file", file);

    await apiFetch(`/api/bookings/${encodeURIComponent(bookingId)}/documents/${encodeURIComponent(docType)}`, {
      method: "POST",
      body: formData,
    });

    trackEvent("upload_verification_doc", {
      doc_type: docType,
      booking_id: bookingId,
    });

    showToast(
      `${docType === "driver_license" ? "Driver's license" : "Selfie"} uploaded! Serverless verification triggered.`,
      "success"
    );
    await loadMyBookings();
  } catch (err) {
    showToast(`Upload failed: ${err.message}`, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Upload";
  }
}

async function cancelBooking(bookingId) {
  try {
    await apiFetch(`/api/bookings/${encodeURIComponent(bookingId)}`, { method: "DELETE" });
    showToast("Booking cancelled.", "info");
    await loadMyBookings();
    await checkAvailability();
  } catch (err) {
    showToast(`Could not cancel booking: ${err.message}`, "error");
  }
}

function buildDocumentSlot(booking, docType, label) {
  const doc = booking.documents?.[docType];
  const box = document.createElement("div");
  box.className = "doc-box";

  const header = document.createElement("div");
  header.className = "doc-box-header";

  const title = document.createElement("span");
  title.textContent = label;

  const badge = document.createElement("span");
  badge.className = "status-badge " + (doc?.verified ? "status-CONFIRMED" : "status-PENDING_VERIFICATION");
  badge.textContent = doc ? (doc.verified ? "VERIFIED" : "VERIFYING...") : "REQUIRED";

  header.append(title, badge);
  box.appendChild(header);

  if (doc) {
    const meta = document.createElement("div");
    meta.className = "doc-meta";
    const details = [doc.original_filename];
    if (doc.detected_format) details.push(doc.detected_format);
    if (doc.dimensions) details.push(doc.dimensions);
    if (doc.file_size_bytes) details.push(`${(doc.file_size_bytes / 1024).toFixed(1)} KB`);
    if (doc.sha256) details.push(`SHA-256: ${doc.sha256.slice(0, 12)}…`);
    meta.textContent = details.join(" • ");

    const note = document.createElement("div");
    note.className = "doc-meta";
    note.textContent = doc.verification_note || "";
    box.append(meta, note);
  }

  if (booking.status !== "CANCELLED" && !doc?.verified) {
    const row = document.createElement("div");
    row.className = "doc-upload-row";

    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/png,image/jpeg,image/webp,application/pdf";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-primary";
    btn.textContent = doc ? "Re-upload" : "Upload";
    btn.addEventListener("click", () => uploadDocument(booking.id, docType, input, btn));

    row.append(input, btn);
    box.appendChild(row);
  }

  return box;
}

function renderBookings() {
  const container = document.getElementById("bookingsContainer");
  container.replaceChildren();

  if (!state.user) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "Sign in to view your bookings and upload verification photos.";
    container.appendChild(empty);
    return;
  }

  if (state.bookings.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No bookings yet. Select a car above to create your first booking!";
    container.appendChild(empty);
    return;
  }

  for (const booking of state.bookings) {
    const card = document.createElement("article");
    card.className = "booking-card";

    const header = document.createElement("div");
    header.className = "booking-header";

    const left = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.className = "booking-title";
    h3.textContent = `${booking.car_name} (${booking.id})`;

    const dates = document.createElement("div");
    dates.className = "booking-dates";
    dates.textContent = `${booking.start_date} → ${booking.end_date} • ${booking.days} day(s) • $${booking.total_price_usd.toFixed(2)}`;
    left.append(h3, dates);

    if (booking.notes) {
      const notesEl = document.createElement("div");
      notesEl.className = "booking-dates";
      notesEl.textContent = `Note: ${booking.notes}`;
      left.appendChild(notesEl);
    }

    const right = document.createElement("div");
    right.style.display = "flex";
    right.style.gap = "0.5rem";
    right.style.alignItems = "center";

    const statusBadge = document.createElement("span");
    statusBadge.className = `status-badge status-${booking.status}`;
    statusBadge.textContent = booking.status.replace("_", " ");
    right.appendChild(statusBadge);

    if (booking.status !== "CANCELLED") {
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn-danger-outline";
      cancelBtn.textContent = "Cancel";
      cancelBtn.addEventListener("click", () => cancelBooking(booking.id));
      right.appendChild(cancelBtn);
    }

    header.append(left, right);

    const docsGrid = document.createElement("div");
    docsGrid.className = "docs-grid";
    docsGrid.append(
      buildDocumentSlot(booking, "driver_license", "1. Driver's License Photo"),
      buildDocumentSlot(booking, "selfie", "2. Driver Selfie Photo")
    );

    card.append(header, docsGrid);
    container.appendChild(card);
  }
}

// ---------------- Bootstrap ----------------
document.addEventListener("DOMContentLoaded", async () => {
  initGA4();

  const startInput = document.getElementById("startDate");
  const endInput = document.getElementById("endDate");
  startInput.min = formatDateISO(0);
  startInput.value = formatDateISO(1);
  endInput.min = formatDateISO(1);
  endInput.value = formatDateISO(4);

  startInput.addEventListener("change", checkAvailability);
  endInput.addEventListener("change", checkAvailability);
  document.getElementById("bookingForm").addEventListener("submit", handleCreateBooking);
  document.getElementById("entraLoginBtn").addEventListener("click", signInWithEntra);
  document.getElementById("demoLoginBtn").addEventListener("click", signInLocalDemo);
  document.getElementById("logoutBtn").addEventListener("click", signOut);
  document.getElementById("refreshBookingsBtn").addEventListener("click", loadMyBookings);

  await initAuth();
  await loadHealthAndCars();
});
