const state = {
  token: localStorage.getItem("twiggy_token") || null,
  user: null,
  sessionId: null,
  pendingPreview: null,
};

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3200);
}

async function apiFetch(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  return data;
}

function switchAuthTab(tab) {
  document.getElementById("tab-login").classList.toggle("active", tab === "login");
  document.getElementById("tab-register").classList.toggle("active", tab === "register");
  document.getElementById("login-form").classList.toggle("hidden", tab !== "login");
  document.getElementById("register-form").classList.toggle("hidden", tab !== "register");
}

function showAuthError(msg) {
  const el = document.getElementById("auth-error");
  el.textContent = msg;
  el.classList.remove("hidden");
}

async function handleLogin(e) {
  e.preventDefault();
  try {
    const data = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: document.getElementById("login-email").value,
        password: document.getElementById("login-password").value,
      }),
    });
    onAuthSuccess(data);
  } catch (err) {
    showAuthError(err.message);
  }
}

async function handleRegister(e) {
  e.preventDefault();
  const allergens = [...document.querySelectorAll("#reg-allergens input:checked")].map((i) => i.value);
  try {
    const data = await apiFetch("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("reg-name").value,
        email: document.getElementById("reg-email").value,
        password: document.getElementById("reg-password").value,
        city: document.getElementById("reg-city").value,
        diet: document.getElementById("reg-diet").value,
        allergens,
      }),
    });
    onAuthSuccess(data);
  } catch (err) {
    showAuthError(err.message);
  }
}

async function handleQuickDemo() {
  try {
    const data = await apiFetch("/api/auth/eval-token", {
      method: "POST",
      body: JSON.stringify({
        email: "demo@twiggy.test",
        name: "Demo Foodie",
        city: "Bengaluru",
        diet: "veg",
        allergens: ["peanut"],
        budget: 500,
      }),
    });
    onAuthSuccess(data);
  } catch (err) {
    showAuthError(err.message);
  }
}

function onAuthSuccess(data) {
  state.token = data.access_token;
  state.user = data.user;
  localStorage.setItem("twiggy_token", state.token);
  document.getElementById("auth-screen").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  renderUserPill();
  populateProfileForm();
  refreshCart();
  if (document.getElementById("chat-messages").children.length === 0) {
    appendChatBubble(
      "assistant",
      `Hi ${state.user.name}! I'm **Twiggy Genie**. Tell me what you're craving in **${state.user.city}** — I strictly enforce your diet (**${state.user.diet}**) and allergen guardrails (**${state.user.allergens.join(", ") || "none"}**) on the server.`
    );
  }
}

function logout() {
  state.token = null;
  state.user = null;
  state.sessionId = null;
  localStorage.removeItem("twiggy_token");
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("auth-screen").classList.remove("hidden");
}

function renderUserPill() {
  const alg = state.user.allergens.length ? ` · No ${state.user.allergens.join("/")}` : "";
  document.getElementById("user-pill").textContent = `${state.user.name} · ${state.user.city} · ${state.user.diet.toUpperCase()}${alg}`;
}

function switchView(view) {
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view-section").forEach((s) => s.classList.add("hidden"));
  document.getElementById(`view-${view}`).classList.remove("hidden");
  if (view === "browse") loadRestaurants();
  if (view === "orders") loadOrders();
  if (view === "profile") populateProfileForm();
}

/* ==================== Chat & SSE Streaming ==================== */

function formatMarkdownBasic(text) {
  return (text || "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`(.+?)`/g, "<code>$1</code>")
    .replace(/\n/g, "<br/>");
}

function appendChatBubble(role, text, toolCalls = [], preview = null) {
  const container = document.getElementById("chat-messages");
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.innerHTML = `<div class="msg-body">${formatMarkdownBasic(text)}</div>`;

  if (toolCalls && toolCalls.length) {
    const trace = document.createElement("div");
    trace.className = "tool-trace";
    trace.innerHTML = toolCalls
      .map((tc) => {
        const cls = tc.status === "ok" ? "tool-ok" : "tool-blocked";
        const detail = tc.status === "ok" ? JSON.stringify(tc.result_summary || {}) : (tc.error?.error || "blocked");
        return `<div class="tool-trace-item"><span class="${cls}">● ${tc.tool}</span>(${JSON.stringify(tc.arguments || {})}) → ${detail}</div>`;
      })
      .join("");
    div.appendChild(trace);
  }

  if (preview && preview.confirmation_id) {
    const cta = document.createElement("div");
    cta.className = "chat-confirm-cta";
    const btn = document.createElement("button");
    btn.className = "btn-primary";
    btn.textContent = preview.requires_high_value_confirm
      ? `Confirm High-Value Order (₹${preview.total})`
      : `Confirm & Place Order (₹${preview.total})`;
    btn.onclick = () => {
      state.pendingPreview = preview;
      showConfirmModal(preview);
    };
    cta.appendChild(btn);
    div.appendChild(cta);
  }

  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  return div;
}

function sendQuickPrompt(prompt) {
  document.getElementById("chat-input").value = prompt;
  handleSendChat(new Event("submit"));
}

async function handleSendChat(e) {
  e.preventDefault();
  const input = document.getElementById("chat-input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  appendChatBubble("user", text);

  const assistantBubble = appendChatBubble("assistant", "Thinking...");
  const bodyEl = assistantBubble.querySelector(".msg-body");

  try {
    const res = await fetch("/api/genie/chat/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${state.token}`,
      },
      body: JSON.stringify({ message: text, session_id: state.sessionId }),
    });

    if (!res.ok) throw new Error(`Chat failed (${res.status})`);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let streamedText = "";
    let finalResult = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop();

      for (const part of parts) {
        const lines = part.split("\n");
        const ev = lines.find((l) => l.startsWith("event:"))?.slice(6).trim();
        const dataStr = lines.find((l) => l.startsWith("data:"))?.slice(5).trim();
        if (!dataStr) continue;
        const payload = JSON.parse(dataStr);
        if (ev === "token") {
          streamedText += payload.text;
          bodyEl.innerHTML = formatMarkdownBasic(streamedText);
          document.getElementById("chat-messages").scrollTop = 999999;
        } else if (ev === "done") {
          finalResult = payload;
        }
      }
    }

    if (finalResult) {
      state.sessionId = finalResult.session_id;
      assistantBubble.remove();
      appendChatBubble("assistant", finalResult.reply, finalResult.tool_calls, finalResult.preview);
      refreshCart();
    }
  } catch (err) {
    bodyEl.textContent = `Error: ${err.message}`;
  }
}

/* ==================== Restaurants & Menu ==================== */

async function loadRestaurants() {
  const q = document.getElementById("filter-query").value.trim();
  const cuisine = document.getElementById("filter-cuisine").value;
  const onlyOpen = document.getElementById("filter-open").checked;
  const params = new URLSearchParams({ only_open: String(onlyOpen), limit: "30" });
  if (q) params.set("query", q);
  if (cuisine) params.set("cuisine", cuisine);

  try {
    const data = await apiFetch(`/api/restaurants?${params.toString()}`);
    const grid = document.getElementById("restaurants-grid");
    grid.innerHTML = data.restaurants
      .map(
        (r) => `
      <div class="rest-card" onclick="openMenu('${r.id}')">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${r.name}</strong>
          <span class="badge ${r.is_open ? "badge-open" : "badge-closed"}">${r.is_open ? "OPEN" : "CLOSED"}</span>
        </div>
        <div class="muted">${r.cuisine} · ${r.city} · ★ ${r.rating}</div>
        <div class="muted">ETA ~${r.eta_minutes} min · ${r.open_hours}</div>
      </div>`
      )
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

async function openMenu(restId) {
  try {
    const data = await apiFetch(`/api/restaurants/${restId}/menu`);
    document.getElementById("menu-drawer").classList.remove("hidden");
    document.getElementById("menu-rest-name").textContent = `${data.restaurant.name} (${data.restaurant.id})`;
    document.getElementById("menu-rest-meta").textContent = `${data.restaurant.description} · ${data.restaurant.open_hours} · ETA ~${data.restaurant.eta_minutes} min`;
    document.getElementById("menu-dishes").innerHTML = data.dishes
      .map(
        (d) => `
      <div class="dish-row ${d.safe_for_user ? "" : "unsafe"}">
        <div>
          <strong>${d.name}</strong>
          <span class="badge badge-${d.veg_type}">${d.veg_type}</span>
          ${d.jain_friendly ? '<span class="badge badge-open">Jain</span>' : ""}
          <div class="muted">₹${d.price} · Spice ${d.spice_level}/5 · Prep ${d.prep_minutes}m · Allergens: ${d.allergens.join(", ") || "none"}</div>
          ${!d.safe_for_user ? `<div style="color:#dc2626;font-size:0.8rem;">Blocked: ${d.safety_notes.join(" ")}</div>` : ""}
        </div>
        <button class="btn-primary" onclick="addDish('${d.id}')" ${!data.restaurant.is_open ? "disabled" : ""}>+ Add</button>
      </div>`
      )
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

function closeMenu() {
  document.getElementById("menu-drawer").classList.add("hidden");
}

async function addDish(dishId) {
  try {
    await apiFetch("/api/cart/items", { method: "POST", body: JSON.stringify({ dish_id: dishId, quantity: 1 }) });
    showToast("Added to cart!");
    refreshCart();
  } catch (err) {
    showToast(`Guardrail: ${err.message}`);
  }
}

/* ==================== Cart & Confirmation ==================== */

async function refreshCart() {
  try {
    const cart = await apiFetch("/api/cart");
    const content = document.getElementById("cart-content");
    const footer = document.getElementById("cart-footer");
    if (!cart.items || cart.items.length === 0) {
      content.innerHTML = '<p class="muted">Your cart is empty.</p>';
      footer.classList.add("hidden");
      return;
    }
    content.innerHTML =
      `<div style="font-weight:700;margin-bottom:8px;">${cart.restaurant.name}</div>` +
      cart.items
        .map(
          (i) => `
        <div class="cart-item">
          <div>${i.quantity}x ${i.name}</div>
          <div>
            ₹${i.line_total}
            <button class="btn-ghost" style="padding:2px 6px;margin-left:6px;" onclick="removeCartItem('${i.dish_id}')">×</button>
          </div>
        </div>`
        )
        .join("");

    document.getElementById("cart-subtotal").textContent = `₹${cart.subtotal}`;
    document.getElementById("cart-delivery").textContent = `₹${cart.delivery_fee}`;
    document.getElementById("cart-tax").textContent = `₹${cart.tax}`;
    document.getElementById("cart-total").textContent = `₹${cart.total}`;
    document.getElementById("cart-eta").textContent = `Estimated delivery: ~${cart.eta_minutes} min`;
    footer.classList.remove("hidden");
  } catch (err) {
    console.error(err);
  }
}

async function removeCartItem(dishId) {
  await apiFetch(`/api/cart/items/${dishId}`, { method: "DELETE" });
  refreshCart();
}

async function clearUserCart() {
  await apiFetch("/api/cart", { method: "DELETE" });
  refreshCart();
}

async function openPreviewModal() {
  try {
    const prev = await apiFetch("/api/orders/preview", { method: "POST", body: JSON.stringify({}) });
    state.pendingPreview = prev;
    showConfirmModal(prev);
  } catch (err) {
    showToast(err.message);
  }
}

function showConfirmModal(prev) {
  const details = document.getElementById("confirm-details");
  details.innerHTML = `
    <p><strong>Restaurant:</strong> ${prev.restaurant.name}</p>
    <p><strong>Items:</strong> ${prev.items.map((i) => `${i.quantity}x ${i.name}`).join(", ")}</p>
    <p><strong>Total:</strong> ₹${prev.total} (Subtotal ₹${prev.subtotal} + Delivery ₹${prev.delivery_fee} + GST ₹${prev.tax})</p>
    <p><strong>Delivery Address:</strong> ${prev.delivery_address}</p>
    <p><strong>ETA:</strong> ~${prev.eta_minutes} min</p>
    <p class="muted"><strong>Confirmation ID:</strong> <code>${prev.confirmation_id}</code></p>
  `;
  const hvBox = document.getElementById("hv-warning-box");
  document.getElementById("hv-confirm-checkbox").checked = false;
  hvBox.classList.toggle("hidden", !prev.requires_high_value_confirm);
  document.getElementById("confirm-modal").classList.remove("hidden");
}

function closeConfirmModal() {
  document.getElementById("confirm-modal").classList.add("hidden");
}

async function confirmAndPlaceOrder() {
  if (!state.pendingPreview) return;
  const hvChecked = document.getElementById("hv-confirm-checkbox").checked;
  if (state.pendingPreview.requires_high_value_confirm && !hvChecked) {
    showToast("Please check the high-value order confirmation box first.");
    return;
  }
  try {
    const order = await apiFetch("/api/orders", {
      method: "POST",
      body: JSON.stringify({
        confirmation_id: state.pendingPreview.confirmation_id,
        high_value_confirmed: hvChecked,
      }),
    });
    closeConfirmModal();
    state.pendingPreview = null;
    showToast(`Order ${order.order_id} placed!`);
    refreshCart();
    switchView("orders");
  } catch (err) {
    showToast(err.message);
  }
}

/* ==================== Orders & Profile ==================== */

async function loadOrders() {
  try {
    const data = await apiFetch("/api/orders");
    const list = document.getElementById("orders-list");
    if (!data.orders.length) {
      list.innerHTML = '<p class="muted">No orders yet. Ask Genie to order something!</p>';
      return;
    }
    const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
    list.innerHTML = data.orders
      .map((o) => {
        const stepper =
          o.status === "CANCELLED"
            ? '<span class="step cancelled">CANCELLED</span>'
            : stages
                .map((st, idx) => `<span class="step ${idx <= o.stage_index ? "done" : ""}">${st.replace(/_/g, " ")}</span>`)
                .join("");
        const canCancel = ["PLACED", "ACCEPTED", "PREPARING"].includes(o.status);
        return `
        <div class="order-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>${o.order_id} · ${o.restaurant_name}</strong>
            <strong>₹${o.total}</strong>
          </div>
          <div class="muted">${o.items.map((i) => `${i.quantity}x ${i.name}`).join(", ")} · ${o.delivery_address}</div>
          <div class="stepper">${stepper}</div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="muted">Remaining ETA: ${o.remaining_eta_minutes} min</span>
            ${canCancel ? `<button class="btn-danger" onclick="cancelUserOrder('${o.order_id}')">Cancel Order</button>` : ""}
          </div>
        </div>`;
      })
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

async function cancelUserOrder(orderId) {
  try {
    await apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST", body: JSON.stringify({ reason: "User cancelled in UI" }) });
    showToast(`Order ${orderId} cancelled.`);
    loadOrders();
  } catch (err) {
    showToast(err.message);
  }
}

function populateProfileForm() {
  if (!state.user) return;
  document.getElementById("prof-name").value = state.user.name || "";
  document.getElementById("prof-city").value = state.user.city || "Bengaluru";
  document.getElementById("prof-diet").value = state.user.diet || "nonveg";
  document.getElementById("prof-address").value = state.user.address || "";
  document.getElementById("prof-budget").value = state.user.budget || "";
  document.querySelectorAll("#prof-allergens input").forEach((cb) => {
    cb.checked = (state.user.allergens || []).includes(cb.value);
  });
}

async function handleSaveProfile(e) {
  e.preventDefault();
  const allergens = [...document.querySelectorAll("#prof-allergens input:checked")].map((i) => i.value);
  const budgetVal = document.getElementById("prof-budget").value;
  try {
    const updated = await apiFetch("/api/profile", {
      method: "PUT",
      body: JSON.stringify({
        name: document.getElementById("prof-name").value,
        city: document.getElementById("prof-city").value,
        diet: document.getElementById("prof-diet").value,
        address: document.getElementById("prof-address").value,
        budget: budgetVal ? parseInt(budgetVal, 10) : null,
        allergens,
      }),
    });
    state.user = updated;
    renderUserPill();
    document.getElementById("profile-status").textContent = "Saved!";
    setTimeout(() => (document.getElementById("profile-status").textContent = ""), 2500);
  } catch (err) {
    showToast(err.message);
  }
}

// Auto-restore session if token exists
(async function init() {
  if (state.token) {
    try {
      const user = await apiFetch("/api/profile");
      onAuthSuccess({ access_token: state.token, user });
    } catch {
      logout();
    }
  }
})();
